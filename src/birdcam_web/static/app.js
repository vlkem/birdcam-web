const I18N = JSON.parse(document.getElementById("i18nData").textContent);

function t(key, vars = {}) {
    let text = I18N[key] || key;
    for (const [k, v] of Object.entries(vars)) {
        text = text.replace(`{${k}}`, v);
    }
    return text;
}

const state = {
    activeTab: "snapshots",
    media: { snapshots: [], recordings: [] },
    isRecording: false,
    recordingStartedAt: null,
    selectedItem: null,
    ws: null,
    mediaSource: null,
    streamConnected: false,
    userToggledMute: false,
    mediaSignature: ""
};


const els = {
    video: document.getElementById("liveVideo"),
    overlay: document.getElementById("videoOverlay"),
    overlayTitle: document.getElementById("overlayTitle"),
    overlayText: document.getElementById("overlayText"),
    statusPill: document.getElementById("statusPill"),
    statusText: document.getElementById("statusText"),
    recBadge: document.getElementById("recBadge"),
    recTimer: document.getElementById("recTimer"),
    storageText: document.getElementById("storageText"),
    storageFill: document.getElementById("storageFill"),
    btnSnapshot: document.getElementById("btnSnapshot"),
    btnRecord: document.getElementById("btnRecord"),
    btnMute: document.getElementById("btnMute"),
    btnFullscreen: document.getElementById("btnFullscreen"),
    btnReconnect: document.getElementById("btnReconnect"),
    tabSnapshots: document.getElementById("tabSnapshots"),
    tabRecordings: document.getElementById("tabRecordings"),
    countSnapshots: document.getElementById("countSnapshots"),
    countRecordings: document.getElementById("countRecordings"),
    mediaGrid: document.getElementById("mediaGrid"),
    modal: document.getElementById("mediaModal"),
    modalTitle: document.getElementById("modalTitle"),
    modalBody: document.getElementById("modalBody"),
    modalDownload: document.getElementById("modalDownload"),
    modalDelete: document.getElementById("modalDelete"),
    modalClose: document.getElementById("modalClose"),
    toast: document.getElementById("toast"),
    iconMuted: document.getElementById("iconMuted"),
    iconUnmuted: document.getElementById("iconUnmuted"),
};

document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
        const lang = btn.dataset.lang;
        document.cookie = `birdcam_lang=${lang}; path=/; max-age=31536000; SameSite=Lax`;
        window.location.reload();
    });
});

let toastTimer = null;

function showToast(message, isError = false) {
    els.toast.textContent = message;
    els.toast.classList.toggle("error", isError);
    els.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.add("hidden"), 3200);
}

function formatBytes(bytes) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} ${t("mb")}`;
}

function formatDate(iso) {
    const date = new Date(iso);
    return date.toLocaleString(t("date_locale"), {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
    });
}

async function apiFetch(url, options = {}) {
    const resp = await fetch(url, options);
    if (resp.status === 401) {
        window.location.href = "/login";
        throw new Error("Session expired");
    }
    if (!resp.ok) {
        let detail = `Request failed (${resp.status})`;
        try {
            const data = await resp.json();
            if (data.detail) detail = data.detail;
        } catch {
            // ignore json parse errors
        }
        throw new Error(detail);
    }
    return resp.json();
}

function updateRecordingUI() {
    const label = els.btnRecord.querySelector(".btn-label");
    if (state.isRecording) {
        label.textContent = t("stop_record_btn");
        els.btnRecord.classList.add("btn-danger");
        els.recBadge.classList.remove("hidden");
    } else {
        label.textContent = t("record_btn");
        els.btnRecord.classList.remove("btn-danger");
        els.recBadge.classList.add("hidden");
        els.recTimer.textContent = "00:00";
    }
}

function tickRecordingTimer() {
    if (!state.isRecording || !state.recordingStartedAt) return;
    const elapsedSec = Math.max(0, Math.floor((Date.now() - state.recordingStartedAt.getTime()) / 1000));
    const mins = String(Math.floor(elapsedSec / 60)).padStart(2, "0");
    const secs = String(elapsedSec % 60).padStart(2, "0");
    els.recTimer.textContent = `${mins}:${secs}`;
}

function updateMuteButton() {
    const label = els.btnMute.querySelector(".btn-label");
    label.textContent = els.video.muted ? t("unmute_btn") : t("mute_btn");
    els.iconMuted.classList.toggle("hidden", !els.video.muted);
    els.iconUnmuted.classList.toggle("hidden", els.video.muted);
}

function startPlaybackWithSmartAudio() {
    if (!state.userToggledMute) {
        els.video.muted = false;
    }
    updateMuteButton();

    els.video.play().catch(() => {
        // Browser blocked autoplay with audio — start muted and unmute on first interaction
        els.video.muted = true;
        updateMuteButton();
        els.video.play().catch(() => { });

        const unlockAudio = () => {
            if (state.userToggledMute) return;
            els.video.muted = false;
            updateMuteButton();
            els.video.play().catch(() => { });
        };

        document.addEventListener("click", unlockAudio, { once: true });
        document.addEventListener("touchstart", unlockAudio, { once: true });
    });
}


function connectStream() {
    disconnectStream();

    if (!("MediaSource" in window)) {
        return;
    }

    const ms = new MediaSource();
    state.mediaSource = ms;
    els.video.src = URL.createObjectURL(ms);

    ms.addEventListener("sourceopen", () => {
        const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
        const ws = new WebSocket(`${proto}//${window.location.host}/api/ws`);
        ws.binaryType = "arraybuffer";
        state.ws = ws;

        let sourceBuffer = null;
        const queue = [];

        function appendNext() {
            if (!sourceBuffer || sourceBuffer.updating || queue.length === 0) return;
            try {
                sourceBuffer.appendBuffer(queue.shift());
            } catch {
                // ignore quota/state errors during reconnect
            }
        }

        ws.onopen = () => {
            ws.send(JSON.stringify({ type: "mse" }));
        };

        ws.onmessage = (event) => {
            if (typeof event.data === "string") {
                const msg = JSON.parse(event.data);
                if (msg.type === "mse" && !sourceBuffer && ms.readyState === "open") {
                    try {
                        sourceBuffer = ms.addSourceBuffer(msg.value);
                        sourceBuffer.mode = "segments";
                        sourceBuffer.addEventListener("updateend", appendNext);
                    } catch {
                        disconnectStream();
                    }
                }
            } else if (event.data instanceof ArrayBuffer) {
                queue.push(event.data);
                appendNext();
                if (!state.streamConnected) {
                    state.streamConnected = true;
                    els.overlay.classList.add("hidden");
                    startPlaybackWithSmartAudio();
                }
            }
        };

        ws.onclose = () => {
            state.streamConnected = false;
            state.ws = null;
        };

        ws.onerror = () => {
            disconnectStream();
        };
    });
}

function disconnectStream() {
    if (state.ws) {
        state.ws.close();
        state.ws = null;
    }
    state.mediaSource = null;
    state.streamConnected = false;
    els.video.removeAttribute("src");
    els.video.load();
}

async function refreshStatus() {
    try {
        const data = await apiFetch("/api/status");
        const { camera, storage } = data;

        els.statusPill.classList.remove("online", "sleeping");
        if (camera.go2rtc_online) {
            els.statusPill.classList.add("online");
            els.statusText.textContent = camera.mode === "demo" ? t("status_demo_live") : t("status_online");
            if (!state.streamConnected && !state.ws) {
                connectStream();
            }
        } else if (camera.mode === "demo") {
            els.statusPill.classList.add("online");
            els.statusText.textContent = t("status_demo_ready");
            els.overlay.classList.remove("hidden");
            els.overlayTitle.textContent = t("overlay_demo_title");
            els.overlayText.textContent = t("overlay_demo_text");
        } else {
            els.statusPill.classList.add("sleeping");
            els.statusText.textContent = t("status_sleeping");
            els.overlay.classList.remove("hidden");
            els.overlayTitle.textContent = t("overlay_sleep_title");
            els.overlayText.textContent = t("overlay_sleep_text");
        }

        els.storageText.textContent = `${storage.used_mb} ${t("mb")} / ${storage.max_gb} ${t("gb")}`;
        els.storageFill.style.width = `${storage.used_percent}%`;

        state.isRecording = camera.is_recording;
        state.recordingStartedAt = camera.recording_started_at ? new Date(camera.recording_started_at) : null;
        updateRecordingUI();
    } catch {
        // handled in apiFetch
    }
}

function renderGallery() {
    const items = state.media[state.activeTab] || [];
    els.countSnapshots.textContent = state.media.snapshots.length;
    els.countRecordings.textContent = state.media.recordings.length;

    els.tabSnapshots.classList.toggle("active", state.activeTab === "snapshots");
    els.tabRecordings.classList.toggle("active", state.activeTab === "recordings");

    els.mediaGrid.innerHTML = "";

    if (items.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = state.activeTab === "snapshots" ? t("empty_snapshots") : t("empty_recordings");
        els.mediaGrid.appendChild(empty);
        return;
    }

    for (const item of items) {
        const card = document.createElement("div");
        card.className = "media-card";
        card.addEventListener("click", () => openModal(item));

        const thumb = document.createElement("div");
        thumb.className = "media-thumb";

        if (item.media_type === "snapshots") {
            const img = document.createElement("img");
            img.src = item.url;
            img.alt = item.filename;
            img.loading = "lazy";
            thumb.appendChild(img);
        } else {
            const icon = document.createElement("div");
            icon.className = "video-thumb-icon";
            icon.textContent = "▶";
            thumb.appendChild(icon);
        }

        const meta = document.createElement("div");
        meta.className = "media-meta";
        meta.innerHTML = `
            <div class="media-name">${item.filename}</div>
            <div class="media-sub">
                <span>${formatDate(item.created_at)}</span>
                <span>${formatBytes(item.size_bytes)}</span>
            </div>
        `;

        card.append(thumb, meta);
        els.mediaGrid.appendChild(card);
    }
}

async function refreshMedia() {
    try {
        const data = await apiFetch("/api/media");
        const signature = JSON.stringify({
            s: (data.snapshots || []).map((i) => i.filename),
            r: (data.recordings || []).map((i) => i.filename),
        });
        if (signature === state.mediaSignature) return;
        state.mediaSignature = signature;
        state.media = data;
        renderGallery();
    } catch {
        // handled in apiFetch
    }
}


function openModal(item) {
    state.selectedItem = item;
    els.modalTitle.textContent = item.filename;
    els.modalDownload.href = `${item.url}?download=true`;
    els.modalBody.innerHTML = "";

    if (item.media_type === "snapshots") {
        const img = document.createElement("img");
        img.src = item.url;
        img.alt = item.filename;
        els.modalBody.appendChild(img);
    } else {
        const video = document.createElement("video");
        video.src = item.url;
        video.controls = true;
        video.autoplay = true;
        video.playsInline = true;
        els.modalBody.appendChild(video);
    }

    els.modal.classList.remove("hidden");
}

function closeModal() {
    els.modal.classList.add("hidden");
    els.modalBody.innerHTML = "";
    state.selectedItem = null;
}

els.btnSnapshot.addEventListener("click", async () => {
    els.btnSnapshot.disabled = true;
    try {
        await apiFetch("/api/snapshot", { method: "POST" });
        showToast(t("toast_snapshot_saved"));
        state.activeTab = "snapshots";
        await Promise.all([refreshMedia(), refreshStatus()]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnSnapshot.disabled = false;
    }
});

els.btnRecord.addEventListener("click", async () => {
    els.btnRecord.disabled = true;
    try {
        if (!state.isRecording) {
            await apiFetch("/api/record/start", { method: "POST" });
            showToast(t("toast_record_started"));
        } else {
            await apiFetch("/api/record/stop", { method: "POST" });
            showToast(t("toast_record_saved"));
            state.activeTab = "recordings";
        }
        await Promise.all([refreshStatus(), refreshMedia()]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnRecord.disabled = false;
    }
});

els.btnMute.addEventListener("click", () => {
    state.userToggledMute = true;
    els.video.muted = !els.video.muted;
    updateMuteButton();
});

els.btnFullscreen.addEventListener("click", () => {
    if (els.video.requestFullscreen) {
        els.video.requestFullscreen();
    } else if (els.video.webkitEnterFullscreen) {
        els.video.webkitEnterFullscreen();
    }
});

els.btnReconnect.addEventListener("click", () => {
    showToast(t("toast_reconnecting"));
    connectStream();
});

els.tabSnapshots.addEventListener("click", () => {
    state.activeTab = "snapshots";
    renderGallery();
});

els.tabRecordings.addEventListener("click", () => {
    state.activeTab = "recordings";
    renderGallery();
});

els.modalClose.addEventListener("click", closeModal);
els.modal.addEventListener("click", (e) => {
    if (e.target === els.modal) closeModal();
});

els.modalDelete.addEventListener("click", async () => {
    if (!state.selectedItem) return;
    if (!confirm(t("confirm_delete", { filename: state.selectedItem.filename }))) return;
    try {
        await apiFetch(state.selectedItem.url, { method: "DELETE" });
        showToast(t("toast_deleted"));
        closeModal();
        await Promise.all([refreshMedia(), refreshStatus()]);
    } catch (err) {
        showToast(err.message, true);
    }
});

refreshStatus();
refreshMedia();
setInterval(refreshStatus, 5000);
setInterval(refreshMedia, 5000);
setInterval(tickRecordingTimer, 1000);
