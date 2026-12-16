from __future__ import annotations

import base64
import io
import json
import logging
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageDraw, ImageFont

from birdcam_web.species import SPECIES_CATALOG, get_species_info

logger = logging.getLogger(__name__)

COCO_BIRD_CLASS_ID = 14
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)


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

    def detect_birds(self, jpeg_bytes: bytes, conf_threshold: float = 0.50) -> list[BirdBox]:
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


def _classify_offline_plumage(crop: Image.Image) -> tuple[str, float]:
    """Fast local HSV plumage heuristic when no cloud Vision API key is configured."""
    hsv = np.asarray(crop.resize((96, 96)).convert("HSV"), dtype=np.float32)
    # Focus on central 60% of the bounding box to minimize background snow/branches
    center = hsv[19:77, 19:77]
    h, s, v = center[:, :, 0], center[:, :, 1], center[:, :, 2]

    total = float(h.size)
    colorful = s > 65

    red_ratio = float(np.sum(colorful & ((h < 14) | (h > 238)))) / total
    yellow_ratio = float(np.sum(colorful & (h >= 24) & (h <= 52))) / total
    green_ratio = float(np.sum(colorful & (h > 52) & (h <= 98))) / total
    blue_ratio = float(np.sum((s > 45) & (h >= 132) & (h <= 185))) / total
    dark_ratio = float(np.sum(v < 58)) / total
    warm_brown_ratio = float(np.sum((s > 40) & (h >= 10) & (h < 28) & (v >= 55) & (v <= 195))) / total

    if red_ratio > 0.11:
        return "bullfinch", 0.89
    if blue_ratio > 0.07 and yellow_ratio > 0.08:
        return "blue_tit", 0.90
    if yellow_ratio > 0.10 and dark_ratio > 0.12:
        return "great_tit", 0.92
    if green_ratio > 0.12:
        return "greenfinch", 0.86
    if blue_ratio > 0.09 and warm_brown_ratio > 0.08:
        return "nuthatch", 0.86
    if dark_ratio > 0.55 and yellow_ratio < 0.05:
        return "blackbird", 0.85
    return "tree_sparrow", 0.84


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
        logger.warning("Gemini Vision fallback to local classifier: %s", exc)
    return None


def classify_bird_crop(
    jpeg_bytes: bytes,
    box: BirdBox,
    gemini_api_key: str = "",
) -> tuple[str, float]:
    with Image.open(io.BytesIO(jpeg_bytes)) as raw_img:
        img = raw_img.convert("RGB")
        w, h = img.size
        pad_w = int((box.x2 - box.x1) * 0.12)
        pad_h = int((box.y2 - box.y1) * 0.12)
        crop_box = (
            max(0, box.x1 - pad_w),
            max(0, box.y1 - pad_h),
            min(w, box.x2 + pad_w),
            min(h, box.y2 + pad_h),
        )
        crop = img.crop(crop_box)

    if gemini_api_key:
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=88)
        cloud_res = _classify_gemini_vision(buf.getvalue(), gemini_api_key)
        if cloud_res is not None:
            return cloud_res

    sp_key, sp_conf = _classify_offline_plumage(crop)
    combined_conf = round((box.confidence * 0.5) + (sp_conf * 0.5), 2)
    return sp_key, combined_conf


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

        # Crisp HUD corner accents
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
