from __future__ import annotations

import base64
import io
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np
import onnxruntime as ort
from ai_edge_litert.interpreter import Interpreter
from PIL import Image, ImageDraw, ImageFont

from birdcam_web.config import settings
from birdcam_web.species import SPECIES_CATALOG, get_species_info

logger = logging.getLogger(__name__)

COCO_BIRD_CLASS_ID = 14

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)

# Map iNaturalist scientific names to our localized SPECIES_CATALOG keys
SCIENTIFIC_TO_CATALOG_KEY: dict[str, str] = {
    "parus major": "great_tit",
    "cyanistes caeruleus": "blue_tit",
    "pyrrhula pyrrhula": "bullfinch",
    "passer montanus": "tree_sparrow",
    "passer domesticus": "house_sparrow",
    "sitta europaea": "nuthatch",
    "chloris chloris": "greenfinch",
    "carduelis chloris": "greenfinch",
    "garrulus glandarius": "eurasian_jay",
    "dendrocopos major": "great_spotted_woodpecker",
    "coccothraustes coccothraustes": "hawfinch",
    "acanthis flammea": "redpoll",
    "turdus merula": "blackbird",
}


@dataclass(slots=True)
class BirdBox:
    x1: int
    y1: int
    x2: int
    y2: int
    confidence: float

    @property
    def area(self) -> int:
        return max(0, self.x2 - self.x1) * max(0, self.y2 - self.y1)


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float = 0.45) -> list[int]:
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])

        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        area_i = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
        area_r = (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1])
        iou = inter / (area_i + area_r - inter + 1e-6)
        order = rest[iou <= iou_threshold]
    return keep


def _extract_square_crop(img: Image.Image, box: BirdBox, pad_ratio: float = 1.15) -> Image.Image:
    """Extract a square region around the bird without distorting aspect ratio."""
    cx = (box.x1 + box.x2) / 2.0
    cy = (box.y1 + box.y2) / 2.0
    side = max(box.x2 - box.x1, box.y2 - box.y1) * pad_ratio

    x1 = max(0, int(cx - side / 2.0))
    y1 = max(0, int(cy - side / 2.0))
    x2 = min(img.width, int(cx + side / 2.0))
    y2 = min(img.height, int(cy + side / 2.0))
    crop = img.crop((x1, y1, x2, y2))

    w, h = crop.size
    if w == h:
        return crop
    m = max(w, h)
    square = Image.new("RGB", (m, m), (114, 114, 114))
    square.paste(crop, ((m - w) // 2, (m - h) // 2))
    return square


class YoloBirdDetector:
    def __init__(self, model_path: Path) -> None:
        self.model_path = model_path
        self._session: ort.InferenceSession | None = None
        self._input_name: str = "images"
        self._warned_missing = False

    @property
    def is_ready(self) -> bool:
        return self._ensure_session() is not None

    def _ensure_session(self) -> ort.InferenceSession | None:
        if self._session is not None:
            return self._session
        if not self.model_path.is_file():
            if not self._warned_missing:
                logger.warning("YOLO ONNX model not found at %s", self.model_path)
                self._warned_missing = True
            return None

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._session = ort.InferenceSession(
            str(self.model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self._input_name = self._session.get_inputs()[0].name
        logger.info("Loaded YOLO ONNX bird detector from %s", self.model_path)
        return self._session

    def detect_birds(self, jpeg_bytes: bytes, conf_threshold: float = 0.45) -> list[BirdBox]:
        session = self._ensure_session()
        if session is None:
            return []

        with Image.open(io.BytesIO(jpeg_bytes)) as raw_img:
            img = raw_img.convert("RGB")
            orig_w, orig_h = img.size

            scale = min(640.0 / orig_w, 640.0 / orig_h)
            new_w = max(1, round(orig_w * scale))
            new_h = max(1, round(orig_h * scale))
            pad_x = (640 - new_w) // 2
            pad_y = (640 - new_h) // 2

            resized = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
            canvas = Image.new("RGB", (640, 640), (114, 114, 114))
            canvas.paste(resized, (pad_x, pad_y))

        arr = np.asarray(canvas, dtype=np.float32) / 255.0
        tensor = np.transpose(arr, (2, 0, 1))[np.newaxis, ...]

        outputs = session.run(None, {self._input_name: tensor})
        pred = np.squeeze(outputs[0], axis=0)
        if pred.shape[0] == 84:
            pred = pred.T

        bird_scores = pred[:, 4 + COCO_BIRD_CLASS_ID]
        mask = bird_scores >= conf_threshold
        if not np.any(mask):
            return []

        filtered = pred[mask]
        scores = bird_scores[mask]

        cx, cy, bw, bh = filtered[:, 0], filtered[:, 1], filtered[:, 2], filtered[:, 3]
        x1 = np.clip((cx - bw / 2.0 - pad_x) / scale, 0, orig_w)
        y1 = np.clip((cy - bh / 2.0 - pad_y) / scale, 0, orig_h)
        x2 = np.clip((cx + bw / 2.0 - pad_x) / scale, 0, orig_w)
        y2 = np.clip((cy + bh / 2.0 - pad_y) / scale, 0, orig_h)

        boxes = np.stack([x1, y1, x2, y2], axis=1)
        keep_indices = _nms(boxes, scores)

        min_area = int(orig_w * orig_h * 0.004)
        results: list[BirdBox] = []
        for idx in keep_indices:
            b = BirdBox(
                x1=int(boxes[idx, 0]),
                y1=int(boxes[idx, 1]),
                x2=int(boxes[idx, 2]),
                y2=int(boxes[idx, 3]),
                confidence=round(float(scores[idx]), 3),
            )
            if b.area >= min_area:
                results.append(b)
        return results


class InatBirdSpeciesClassifier:
    """Local iNaturalist MobileNetV2 TFLite neural network trained on 964 bird species."""

    def __init__(self, model_path: Path, labels_path: Path) -> None:
        self.model_path = model_path
        self.labels_path = labels_path
        self._interpreter: Interpreter | None = None
        self._input_index: int = 0
        self._output_index: int = 0
        self._input_size: tuple[int, int] = (224, 224)
        self._out_scale: float = 0.0
        self._out_zero_point: int = 0
        self._labels: dict[int, str] = {}
        self._bg_indices: set[int] = set()
        self._warned_missing = False

    def _ensure_loaded(self) -> Interpreter | None:
        if self._interpreter is not None:
            return self._interpreter
        if not self.model_path.is_file() or not self.labels_path.is_file():
            if not self._warned_missing:
                logger.warning(
                    "iNaturalist TFLite model/labels missing: %s / %s",
                    self.model_path,
                    self.labels_path,
                )
                self._warned_missing = True
            return None

        labels: dict[int, str] = {}
        bg_indices: set[int] = set()
        for line in self.labels_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(maxsplit=1)
            if len(parts) != 2:
                continue
            idx = int(parts[0])
            name = parts[1].strip()
            labels[idx] = name
            if name.lower() == "background":
                bg_indices.add(idx)

        self._labels = labels
        self._bg_indices = bg_indices

        interp = Interpreter(model_path=str(self.model_path), num_threads=2)
        interp.allocate_tensors()
        in_det = interp.get_input_details()[0]
        out_det = interp.get_output_details()[0]

        self._input_index = int(in_det["index"])
        self._output_index = int(out_det["index"])
        shape = in_det["shape"]
        if len(shape) == 4:
            self._input_size = (int(shape[2]), int(shape[1]))
        scale, zp = out_det["quantization"]
        self._out_scale = float(scale)
        self._out_zero_point = int(zp)
        self._interpreter = interp

        logger.info(
            "Loaded iNaturalist TFLite bird classifier (%d species, input=%s)",
            len(self._labels) - len(self._bg_indices),
            self._input_size,
        )
        return self._interpreter

    @staticmethod
    def _normalize_label(raw_label: str) -> str:
        # Format in inat_bird_labels.txt: "Parus major (Great Tit)"
        scientific = raw_label.split("(", maxsplit=1)[0].strip().lower()
        if scientific in SCIENTIFIC_TO_CATALOG_KEY:
            return SCIENTIFIC_TO_CATALOG_KEY[scientific]

        match = re.search(r"\(([^)]+)\)", raw_label)
        base = match.group(1).strip() if match else scientific
        return re.sub(r"[^a-z0-9]+", "_", base.lower()).strip("_") or "unknown_bird"

    def predict_top_k(self, square_crop: Image.Image, k: int = 3) -> list[tuple[str, str, float]]:
        interp = self._ensure_loaded()
        if interp is None:
            return [("unknown_bird", "background", 0.5)]

        resized = square_crop.convert("RGB").resize(self._input_size, Image.Resampling.BILINEAR)
        inp = np.asarray(resized, dtype=np.uint8)[np.newaxis, ...]

        interp.set_tensor(self._input_index, inp)
        interp.invoke()
        raw = interp.get_tensor(self._output_index)[0]

        if self._out_scale > 0:
            probs = self._out_scale * (raw.astype(np.float32) - self._out_zero_point)
        else:
            probs = raw.astype(np.float32) / 255.0
        probs = np.clip(probs, 0.0, 1.0)

        # Exclude background class since YOLO already localized the bird, then renormalize
        for bg_idx in self._bg_indices:
            if 0 <= bg_idx < probs.shape[0]:
                probs[bg_idx] = 0.0

        total = float(np.sum(probs))
        if total > 1e-6:
            probs = probs / total

        top_ids = np.argsort(probs)[::-1][:k]
        results: list[tuple[str, str, float]] = []
        for idx in top_ids:
            raw_label = self._labels.get(int(idx), f"species_{idx}")
            catalog_key = self._normalize_label(raw_label)
            results.append((catalog_key, raw_label, round(float(probs[int(idx)]), 4)))
        return results


_species_classifier: InatBirdSpeciesClassifier | None = None


def get_species_classifier() -> InatBirdSpeciesClassifier:
    global _species_classifier
    if _species_classifier is None:
        _species_classifier = InatBirdSpeciesClassifier(
            settings.species_model_path,
            settings.species_labels_path,
        )
    return _species_classifier


def _classify_gemini_vision(crop_jpeg: bytes, api_key: str) -> tuple[str, float] | None:
    keys_list = ", ".join(SPECIES_CATALOG.keys())
    prompt = (
        "Identify the bird species in this feeder photo. "
        f"Prefer one of these keys if it matches: [{keys_list}]. "
        "Otherwise return a snake_case English species key (e.g. 'waxwing'). "
        'Respond strictly in JSON: {"species_key": "...", "confidence": 0.95}'
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": "image/jpeg",
                            "data": base64.b64encode(crop_jpeg).decode("ascii"),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }
    try:
        with httpx.Client(timeout=6.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            sp_key = str(parsed.get("species_key", "")).strip().lower()
            conf = float(parsed.get("confidence", 0.9))
            if sp_key:
                return sp_key, min(max(conf, 0.5), 0.99)
    except Exception as exc:
        logger.warning("Gemini Vision fallback to local TFLite classifier: %s", exc)
    return None


def classify_bird_crop(
    jpeg_bytes: bytes,
    box: BirdBox,
    gemini_api_key: str = "",
) -> tuple[str, float]:
    with Image.open(io.BytesIO(jpeg_bytes)) as raw_img:
        img = raw_img.convert("RGB")
        square_crop = _extract_square_crop(img, box)

    # 1. Primary: real local iNaturalist MobileNetV2 TFLite model (964 species)
    top = get_species_classifier().predict_top_k(square_crop, k=1)
    sp_key, _, sp_conf = top[0]

    # 2. Optional cloud backup ONLY if API key is configured and local model is unsure
    if gemini_api_key and sp_conf < 0.65:
        buf = io.BytesIO()
        square_crop.save(buf, format="JPEG", quality=88)
        cloud_res = _classify_gemini_vision(buf.getvalue(), gemini_api_key)
        if cloud_res is not None:
            return cloud_res

    return sp_key, round(sp_conf, 2)


def draw_detection_overlay(
    jpeg_bytes: bytes,
    boxes: list[BirdBox],
    species_key: str,
    confidence: float,
    lang: str = "ru",
) -> bytes:
    with Image.open(io.BytesIO(jpeg_bytes)) as raw_img:
        img = raw_img.convert("RGB")

    draw = ImageDraw.Draw(img)
    w, h = img.size
    stroke = max(2, w // 320)
    corner_len = max(14, w // 36)
    accent = (34, 197, 94)
    badge_bg = (15, 23, 42)
    text_color = (248, 250, 252)

    info = get_species_info(species_key)
    label_name = info["name_ru"] if lang == "ru" else info["name_en"]
    label_text = f"{label_name} · {round(confidence * 100)}%"
    font = _load_font(size=max(14, w // 42))

    for idx, b in enumerate(boxes):
        draw.rectangle([b.x1, b.y1, b.x2, b.y2], outline=accent, width=stroke)

        c_width = stroke + 2
        for cx, cy, dx, dy in (
            (b.x1, b.y1, 1, 1),
            (b.x2, b.y1, -1, 1),
            (b.x1, b.y2, 1, -1),
            (b.x2, b.y2, -1, -1),
        ):
            draw.line([(cx, cy), (cx + dx * corner_len, cy)], fill=accent, width=c_width)
            draw.line([(cx, cy), (cx, cy + dy * corner_len)], fill=accent, width=c_width)

        if idx == 0:
            bbox = draw.textbbox((0, 0), label_text, font=font)
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
            pad_x, pad_y = 10, 6
            pill_w = tw + pad_x * 2
            pill_h = th + pad_y * 2

            px1 = min(max(4, b.x1), max(4, w - pill_w - 4))
            py1 = b.y1 - pill_h - 6 if b.y1 > pill_h + 10 else b.y1 + 6
            py1 = min(max(4, py1), max(4, h - pill_h - 4))

            draw.rounded_rectangle(
                [px1, py1, px1 + pill_w, py1 + pill_h],
                radius=8,
                fill=badge_bg,
                outline=accent,
                width=max(1, stroke - 1),
            )
            draw.text((px1 + pad_x, py1 + pad_y - bbox[1]), label_text, fill=text_color, font=font)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90)
    return out.getvalue()
