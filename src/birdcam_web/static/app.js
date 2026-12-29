const I18N = JSON.parse(document.getElementById("i18nData").textContent);

function t(key, vars = {}) {
    let text = I18N[key] || key;
    for (const [k, v] of Object.entries(vars)) {
        text = text.replace(`{${k}}`, v);
    }
    return text;
}

const isRu = I18N.lang_code === "ru";

const state = {
    currentView: "live",
    activeTab: "snapshots",
    eventsLayout: "list",
    filterDate: "",
    filterSpecies: "",
    events: [],
    recentEvents: [],
    eventDates: [],
    todaySummary: null,
    catalog: [],
    album: [],
    undiscovered: [],
    totalCatalog: 12,
    latestEventId: null,
    media: { snapshots: [], recordings: [] },
    mediaSignature: "",
    selectionMode: false,
    selectionEnteredAt: 0,
    selectedMap: new Map(),
    isRecording: false,
    recordingStartedAt: null,
    aiActiveVisit: null,
    aiClipRecording: false,
    go2rtcOnline: false,
    isTalking: false,
    talkStream: null,
    talkPc: null,
    talkWs: null,
    wasMutedBeforeTalk: true,
    selectedItem: null,
    selectedEvent: null,
    lastVerification: null,
    verifyPreviewActive: false,
    selectedPassportSpecies: null,
    ws: null,
    mediaSource: null,
    streamConnected: false,
    userToggledMute: false,
};

let selectionHistoryPushed = false;
let ignoringNextPopState = false;

const els = {
    views: {
        live: document.getElementById("viewLive"),
        events: document.getElementById("viewEvents"),
        album: document.getElementById("viewAlbum"),
        gallery: document.getElementById("viewGallery"),
    },
    navItems: document.querySelectorAll(".nav-item"),
    video: document.getElementById("liveVideo"),
    overlay: document.getElementById("videoOverlay"),
    overlayTitle: document.getElementById("overlayTitle"),
    overlayText: document.getElementById("overlayText"),
    statusPill: document.getElementById("statusPill"),
    statusText: document.getElementById("statusText"),
    recBadge: document.getElementById("recBadge"),
    recTimer: document.getElementById("recTimer"),
    talkBadge: document.getElementById("talkBadge"),
    storageText: document.getElementById("storageText"),
    storageFill: document.getElementById("storageFill"),
    btnSnapshot: document.getElementById("btnSnapshot"),
    btnRecord: document.getElementById("btnRecord"),
    btnMic: document.getElementById("btnMic"),
    btnMute: document.getElementById("btnMute"),
    iconMuted: document.getElementById("iconMuted"),
    iconUnmuted: document.getElementById("iconUnmuted"),
    btnFullscreen: document.getElementById("btnFullscreen"),
    btnReconnect: document.getElementById("btnReconnect"),
    recentVisitorsList: document.getElementById("recentVisitorsList"),
    btnAllEvents: document.getElementById("btnAllEvents"),
    btnSimulateBird: document.getElementById("btnSimulateBird"),
    btnSelectEvents: document.getElementById("btnSelectEvents"),
    btnEventsList: document.getElementById("btnEventsList"),
    btnEventsGrid: document.getElementById("btnEventsGrid"),
    todaySummaryCard: document.getElementById("todaySummaryCard"),
    filterDate: document.getElementById("filterDate"),
    filterSpecies: document.getElementById("filterSpecies"),
    btnResetFilters: document.getElementById("btnResetFilters"),
    eventsContainer: document.getElementById("eventsContainer"),
    albumProgress: document.getElementById("albumProgress"),
    albumGrid: document.getElementById("albumGrid"),
    undiscoveredSection: document.getElementById("undiscoveredSection"),
    undiscoveredGrid: document.getElementById("undiscoveredGrid"),
    tabSnapshots: document.getElementById("tabSnapshots"),
    tabRecordings: document.getElementById("tabRecordings"),
    btnSelectGallery: document.getElementById("btnSelectGallery"),
    countSnapshots: document.getElementById("countSnapshots"),
    countRecordings: document.getElementById("countRecordings"),
    mediaGrid: document.getElementById("mediaGrid"),
    selectionBar: document.getElementById("selectionBar"),
    selectionCount: document.getElementById("selectionCount"),
    btnBatchDownload: document.getElementById("btnBatchDownload"),
    btnBatchDelete: document.getElementById("btnBatchDelete"),
    btnSelectionCancel: document.getElementById("btnSelectionCancel"),
    modal: document.getElementById("mediaModal"),
    modalTitle: document.getElementById("modalTitle"),
    modalProtectedBanner: document.getElementById("modalProtectedBanner"),
    modalRecognizedBar: document.getElementById("modalRecognizedBar"),
    modalRecognizedText: document.getElementById("modalRecognizedText"),
    btnGalleryFixSpecies: document.getElementById("btnGalleryFixSpecies"),
    btnGalleryOpenEvent: document.getElementById("btnGalleryOpenEvent"),
    modalFixPanel: document.getElementById("modalFixPanel"),
    modalSpeciesSelect: document.getElementById("modalSpeciesSelect"),
    btnApplySpecies: document.getElementById("btnApplySpecies"),
    btnForceDeleteEvent: document.getElementById("btnForceDeleteEvent"),
    modalVerifyBanner: document.getElementById("modalVerifyBanner"),
    modalVerifyText: document.getElementById("modalVerifyText"),
    btnVerifyToggleFrame: document.getElementById("btnVerifyToggleFrame"),
    btnVerifyApplySpecies: document.getElementById("btnVerifyApplySpecies"),
    modalBody: document.getElementById("modalBody"),
    modalFixBtn: document.getElementById("modalFixBtn"),
    modalPromote: document.getElementById("modalPromote"),
    modalRecognize: document.getElementById("modalRecognize"),
    modalDownload: document.getElementById("modalDownload"),
    modalDelete: document.getElementById("modalDelete"),
    modalClose: document.getElementById("modalClose"),
    modalVariants: document.getElementById("modalVariants"),
    speciesModal: document.getElementById("speciesModal"),
    speciesModalTitle: document.getElementById("speciesModalTitle"),
    speciesModalSubtitle: document.getElementById("speciesModalSubtitle"),
    speciesModalClose: document.getElementById("speciesModalClose"),
    speciesModalBody: document.getElementById("speciesModalBody"),
    speciesModalFooter: document.getElementById("speciesModalFooter"),
    speciesModalEventsBtn: document.getElementById("speciesModalEventsBtn"),
    toast: document.getElementById("toast"),
    toastText: document.getElementById("toastText"),
    toastAction: document.getElementById("toastAction"),
};

document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
        const lang = btn.dataset.lang;
        document.cookie = `birdcam_lang=${lang}; path=/; max-age=31536000; SameSite=Lax`;
        window.location.reload();
    });
});

let toastTimer = null;
let currentToastAction = null;

els.toastAction.addEventListener("click", () => {
    const fn = currentToastAction;
    els.toast.classList.add("hidden");
    clearTimeout(toastTimer);
    if (fn) fn();
});

function showToast(message, isError = false, action = null) {
    els.toastText.textContent = message;
    els.toast.classList.toggle("error", isError);

    if (action && action.label && action.onClick) {
        currentToastAction = action.onClick;
        els.toastAction.textContent = action.label;
        els.toastAction.classList.remove("hidden");
    } else {
        currentToastAction = null;
        els.toastAction.classList.add("hidden");
    }

    els.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.add("hidden"), action ? 6500 : 3400);
}

async function saveMediaToPhone(item) {
    const isMobile =
        navigator.maxTouchPoints > 0 || /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
    if (isMobile && navigator.canShare) {
        try {
            const resp = await fetch(item.url);
            const blob = await resp.blob();
            const defaultMime = item.media_type.endsWith("snapshots") ? "image/jpeg" : "video/mp4";
            const file = new File([blob], item.filename, { type: blob.type || defaultMime });
            if (navigator.canShare({ files: [file] })) {
                await navigator.share({ files: [file] });
                return;
            }
        } catch (err) {
            if (err.name === "AbortError") return;
        }
    }

    const link = document.createElement("a");
    link.href = `${item.url}?download=true`;
    link.download = item.filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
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

function speciesName(item) {
    return (isRu ? item.species_ru || item.name_ru : item.species_en || item.name_en) || "Bird";
}

function speciesSecondaryName(item) {
    return (isRu ? item.species_en || item.name_en : item.species_ru || item.name_ru) || "";
}

function friendlyGalleryTitle(item) {
    const isFav = item.filename.startsWith("fav_");
    if (item.media_type === "snapshots") {
        return isFav ? t("gallery_item_fav_photo") : t("gallery_item_snapshot");
    }
    return isFav ? t("gallery_item_fav_video") : t("gallery_item_recording");
}

function isEventCurrentlyRecording(ev) {
    return Boolean(
        state.aiClipRecording &&
        !ev.video_file &&
        state.recentEvents.length > 0 &&
        state.recentEvents[0].id === ev.id
    );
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

/* MULTI-SELECT HELPERS */
function makeSelectKey(mediaType, filename) {
    return `${mediaType}:${filename}`;
}

function updateSelectionUI() {
    const count = state.selectedMap.size;
    document.body.classList.toggle("selection-active", state.selectionMode);
    els.selectionBar.classList.toggle("hidden", !state.selectionMode);
    els.selectionCount.textContent = t("selected_count", { count });
    els.btnBatchDownload.disabled = count === 0;
    els.btnBatchDelete.disabled = count === 0;

    const btnText = state.selectionMode ? t("cancel_btn") : t("select_btn");
    els.btnSelectEvents.textContent = btnText;
    els.btnSelectGallery.textContent = btnText;
}

function enterSelectionMode() {
    if (state.selectionMode) return;
    state.selectionMode = true;
    state.selectionEnteredAt = Date.now();
    if (!window.history.state?.birdcamSelection) {
        window.history.pushState({ ...(window.history.state || {}), birdcamSelection: true }, "");
        selectionHistoryPushed = true;
    }
    updateSelectionUI();
}

function exitSelectionMode(fromPopState = false) {
    if (!state.selectionMode && state.selectedMap.size === 0) return;

    state.selectionMode = false;
    state.selectedMap.clear();
    document.querySelectorAll(".selectable-card.is-selected").forEach((el) => {
        el.classList.remove("is-selected");
        const check = el.querySelector(".select-check");
        if (check) check.textContent = "";
    });
    updateSelectionUI();

    if (!fromPopState && selectionHistoryPushed) {
        selectionHistoryPushed = false;
        if (window.history.state?.birdcamSelection) {
            ignoringNextPopState = true;
            window.history.back();
        }
    }
}

window.addEventListener("popstate", () => {
    if (ignoringNextPopState) {
        ignoringNextPopState = false;
        return;
    }
    if (els.speciesModal && !els.speciesModal.classList.contains("hidden")) {
        closeSpeciesModal();
        return;
    }
    if (!els.modal.classList.contains("hidden")) {
        closeModal();
        return;
    }
    if (state.selectionMode) {
        selectionHistoryPushed = false;
        exitSelectionMode(true);
    }
});

document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (els.speciesModal && !els.speciesModal.classList.contains("hidden")) {
        closeSpeciesModal();
    } else if (!els.modal.classList.contains("hidden")) {
        closeModal();
    } else if (state.selectionMode) {
        exitSelectionMode();
    }
});

document.addEventListener("click", (e) => {
    if (!state.selectionMode) return;
    if (Date.now() - state.selectionEnteredAt < 350) return;
    const interactive = e.target.closest(
        ".selectable-card, #selectionBar, .bottom-nav, .modal-content, button, a, select, input, label"
    );
    if (!interactive) {
        exitSelectionMode();
    }
});

function toggleCardSelection(card, itemRef) {
    if (!itemRef || !itemRef.filename) return;
    if (!state.selectionMode) {
        enterSelectionMode();
    }
    const key = makeSelectKey(itemRef.media_type, itemRef.filename);
    const check = card.querySelector(".select-check");
    if (state.selectedMap.has(key)) {
        state.selectedMap.delete(key);
        card.classList.remove("is-selected");
        if (check) check.textContent = "";
    } else {
        state.selectedMap.set(key, itemRef);
        card.classList.add("is-selected");
        if (check) check.textContent = "✓";
    }
    updateSelectionUI();
}

function attachSelectableBehavior(card, itemRef, onNormalClick) {
    card.classList.add("selectable-card");
    const check = document.createElement("div");
    check.className = "select-check";

    const key = itemRef?.filename ? makeSelectKey(itemRef.media_type, itemRef.filename) : null;
    if (key && state.selectedMap.has(key)) {
        card.classList.add("is-selected");
        check.textContent = "✓";
    }
    card.prepend(check);

    let pressTimer = null;
    let longPressTriggered = false;
    let startX = 0;
    let startY = 0;

    const clearTimer = () => {
        if (pressTimer) {
            clearTimeout(pressTimer);
            pressTimer = null;
        }
    };

    card.addEventListener(
        "touchstart",
        (e) => {
            if (!itemRef?.filename) return;
            longPressTriggered = false;
            const touch = e.touches[0];
            startX = touch.clientX;
            startY = touch.clientY;
            pressTimer = setTimeout(() => {
                longPressTriggered = true;
                navigator.vibrate?.(25);
                toggleCardSelection(card, itemRef);
            }, 430);
        },
        { passive: true }
    );

    card.addEventListener(
        "touchmove",
        (e) => {
            if (!pressTimer) return;
            const touch = e.touches[0];
            if (Math.abs(touch.clientX - startX) > 10 || Math.abs(touch.clientY - startY) > 10) {
                clearTimer();
            }
        },
        { passive: true }
    );

    card.addEventListener("touchend", clearTimer);
    card.addEventListener("touchcancel", clearTimer);

    card.addEventListener("contextmenu", (e) => {
        if (!itemRef?.filename) return;
        e.preventDefault();
        if (!longPressTriggered) {
            toggleCardSelection(card, itemRef);
        }
    });

    card.addEventListener("click", (e) => {
        if (longPressTriggered) {
            longPressTriggered = false;
            e.preventDefault();
            return;
        }
        if (state.selectionMode) {
            toggleCardSelection(card, itemRef);
            return;
        }
        onNormalClick();
    });
}

function switchView(viewName) {
    exitSelectionMode();
    if (viewName !== "live" && state.isTalking) {
        stopTalkback(false);
    }
    state.currentView = viewName;
    for (const [name, section] of Object.entries(els.views)) {
        section.classList.toggle("hidden", name !== viewName);
    }
    els.navItems.forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.view === viewName);
    });

    if (viewName === "events") refreshEvents();
    if (viewName === "album") refreshAlbum();
    if (viewName === "gallery") refreshMedia(true);
}

els.navItems.forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
});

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
        els.video.muted = true;
    }
    updateMuteButton();
    els.video.play().catch(() => { });
}

/* TWO-WAY AUDIO (MICROPHONE -> CAMERA SPEAKER VIA GO2RTC WEBRTC) */
function updateMicUI() {
    if (!els.btnMic) return;
    const label = els.btnMic.querySelector(".btn-label");
    label.textContent = state.isTalking ? t("stop_mic_btn") : t("mic_btn");
    els.btnMic.classList.toggle("btn-mic-active", state.isTalking);
    els.talkBadge.classList.toggle("hidden", !state.isTalking);
}

function stopTalkback(notify = true) {
    if (state.talkWs) {
        try {
            state.talkWs.close();
        } catch {
            // ignore
        }
        state.talkWs = null;
    }
    if (state.talkPc) {
        try {
            state.talkPc.close();
        } catch {
            // ignore
        }
        state.talkPc = null;
    }
    if (state.talkStream) {
        state.talkStream.getTracks().forEach((track) => track.stop());
        state.talkStream = null;
    }
    const wasActive = state.isTalking;
    state.isTalking = false;
    if (wasActive && !state.wasMutedBeforeTalk) {
        els.video.muted = false;
        updateMuteButton();
    }
    updateMicUI();
    if (wasActive && notify) {
        showToast(t("toast_mic_stopped"));
    }
}

async function startTalkback() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        showToast(t("toast_mic_https"), true);
        return;
    }

    let micStream;
    try {
        micStream = await navigator.mediaDevices.getUserMedia({
            audio: {
                echoCancellation: true,
                noiseSuppression: true,
                autoGainControl: true,
            },
            video: false,
        });
    } catch {
        showToast(t("toast_mic_denied"), true);
        return;
    }

    state.wasMutedBeforeTalk = els.video.muted;
    els.video.muted = true;
    updateMuteButton();

    state.talkStream = micStream;
    state.isTalking = true;
    updateMicUI();

    if (!state.go2rtcOnline) {
        showToast(t("toast_mic_demo"));
        return;
    }

    try {
        const pc = new RTCPeerConnection({
            iceServers: [{ urls: "stun:stun.l.google.com:19302" }],
        });
        state.talkPc = pc;

        micStream.getAudioTracks().forEach((track) => {
            pc.addTrack(track, micStream);
        });

        const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
        const ws = new WebSocket(`${proto}//${window.location.host}/api/ws`);
        state.talkWs = ws;

        pc.addEventListener("icecandidate", (ev) => {
            if (ws.readyState !== WebSocket.OPEN) return;
            const candidate = ev.candidate ? ev.candidate.candidate : "";
            ws.send(JSON.stringify({ type: "webrtc/candidate", value: candidate }));
        });

        ws.onopen = async () => {
            try {
                const offer = await pc.createOffer();
                await pc.setLocalDescription(offer);
                ws.send(JSON.stringify({ type: "webrtc/offer", value: offer.sdp }));
                showToast(t("toast_mic_started"));
            } catch (err) {
                showToast(err.message || "WebRTC error", true);
                stopTalkback(false);
            }
        };

        ws.onmessage = async (event) => {
            if (typeof event.data !== "string") return;
            try {
                const msg = JSON.parse(event.data);
                if (msg.type === "webrtc/answer" && msg.value) {
                    await pc.setRemoteDescription({ type: "answer", sdp: msg.value });
                } else if (msg.type === "webrtc/candidate" && msg.value) {
                    await pc.addIceCandidate({ candidate: msg.value, sdpMid: "0" }).catch(() => { });
                }
            } catch {
                // ignore non-json frames
            }
        };

        ws.onerror = () => {
            stopTalkback(false);
        };
    } catch (err) {
        showToast(err.message || "Microphone error", true);
        stopTalkback(false);
    }
}

window.addEventListener("pagehide", () => {
    if (state.isTalking) stopTalkback(false);
});

/* LIVE MSE STREAM */
function connectStream() {
    disconnectStream();
    if (!("MediaSource" in window)) return;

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

function buildEventFilesList(ev) {
    const files = [];
    if (ev.video_file && ev.video_url) {
        files.push({ media_type: "event_recordings", filename: ev.video_file, url: ev.video_url });
    }
    if (ev.clean_snapshot_file && ev.clean_snapshot_url) {
        files.push({
            media_type: "event_snapshots",
            filename: ev.clean_snapshot_file,
            url: ev.clean_snapshot_url,
        });
    }
    if (ev.snapshot_file && ev.snapshot_url) {
        files.push({ media_type: "event_snapshots", filename: ev.snapshot_file, url: ev.snapshot_url });
    }
    return files;
}

function renderRecentVisitors(recent) {
    els.recentVisitorsList.innerHTML = "";
    if (!recent || recent.length === 0) {
        const empty = document.createElement("div");
        empty.className = "recent-empty";
        empty.textContent = t("no_visitors_yet");
        els.recentVisitorsList.appendChild(empty);
        return;
    }

    for (const ev of recent) {
        const row = document.createElement("div");
        row.className = "recent-item";
        const pct = ev.confidence ? Math.round(ev.confidence * 100) : null;
        const thumbSrc = ev.snapshot_url || ev.clean_snapshot_url;
        const recNow = isEventCurrentlyRecording(ev);
        const isManual = ev.source === "manual";

        row.innerHTML = `
            <div class="recent-item-left">
                <div class="recent-thumb">
                    ${thumbSrc ? `<img src="${thumbSrc}" alt="${speciesName(ev)}" loading="lazy">` : "🐦"}
                </div>
                <span class="recent-title">${speciesName(ev)}</span>
                ${pct ? `<span class="ai-pill">${t("ai_badge", { pct })}</span>` : ""}
                ${isManual ? `<span class="manual-pill">${t("manual_badge")}</span>` : ""}
                ${ev.is_protected ? `<span class="protected-pill">${t("protected_badge")}</span>` : ""}
                ${recNow ? `<span class="rec-pill">${t("visit_recording_badge")}</span>` : ""}
            </div>
            <span class="recent-meta">${formatDate(ev.created_at)}</span>
        `;

        row.addEventListener("click", () => openEventModal(ev));
        els.recentVisitorsList.appendChild(row);
    }
}

async function refreshStatus() {
    try {
        const data = await apiFetch("/api/status");
        const { camera, storage, ai = {}, recent_events: recent = [], today_summary: summary } = data;

        const isOnline = camera.mode === "demo" ? Boolean(camera.go2rtc_online) : Boolean(camera.camera_online);
        state.go2rtcOnline = isOnline;
        state.aiActiveVisit = ai.active_visit || null;
        state.aiClipRecording = Boolean(ai.clip_recording || camera.is_event_recording);
        if (summary) state.todaySummary = summary;

        els.statusPill.classList.remove("online", "sleeping");
        if (isOnline) {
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
            if (state.streamConnected || state.ws) {
                disconnectStream();
            }
            els.statusPill.classList.add("sleeping");
            els.statusText.textContent = t("status_sleeping");
            els.overlay.classList.remove("hidden");
            els.overlayTitle.textContent = t("overlay_sleep_title");
            els.overlayText.textContent = t("overlay_sleep_text");
        }

        els.storageText.textContent = `${storage.used_mb} ${t("mb")} / ${storage.max_gb} ${t("gb")}`;
        els.storageFill.style.width = `${storage.used_percent}%`;

        const sig = JSON.stringify({
            rec: state.aiClipRecording,
            items: recent.map((r) => [
                r.id,
                r.species_key,
                r.confidence,
                r.video_file,
                r.snapshot_file,
                r.is_protected,
            ]),
        });
        if (sig !== state.latestEventId) {
            state.latestEventId = sig;
            state.recentEvents = recent;
            renderRecentVisitors(recent);
            if (state.currentView === "events") refreshEvents();
            if (state.currentView === "album") refreshAlbum();
        }

        state.isRecording = camera.is_recording;
        state.recordingStartedAt = camera.recording_started_at ? new Date(camera.recording_started_at) : null;
        updateRecordingUI();
    } catch {
        // handled in apiFetch
    }
}

/* EVENTS & TODAY'S FEEDER DIARY */
function renderTodaySummary() {
    if (!els.todaySummaryCard) return;
    const s = state.todaySummary;
    if (!s || !s.visits_today) {
        els.todaySummaryCard.innerHTML = `
            <div class="summary-title">🐦 ${t("diary_title")}</div>
            <div class="summary-empty">${t("diary_empty")}</div>
        `;
        return;
    }

    const topGuest = isRu ? s.top_species_ru : s.top_species_en;
    const topLabel = topGuest ? `${topGuest} (${s.top_species_count})` : "—";

    els.todaySummaryCard.innerHTML = `
        <div class="summary-title">🐦 ${t("diary_title")}</div>
        <div class="summary-grid">
            <div class="summary-stat">
                <div class="summary-val">${s.visits_today}</div>
                <div class="summary-lbl">${t("diary_visits")}</div>
            </div>
            <div class="summary-stat">
                <div class="summary-val">${s.unique_species_today}</div>
                <div class="summary-lbl">${t("diary_species")}</div>
            </div>
            <div class="summary-stat">
                <div class="summary-val">${s.peak_hour || "—"}</div>
                <div class="summary-lbl">${t("diary_peak_hour")}</div>
            </div>
            <div class="summary-stat">
                <div class="summary-val" title="${topLabel}">${topLabel}</div>
                <div class="summary-lbl">${t("diary_top_guest")}</div>
            </div>
        </div>
    `;
}

function updateResetFilterButton() {
    const hasFilter = Boolean(state.filterDate || state.filterSpecies);
    els.btnResetFilters.classList.toggle("hidden", !hasFilter);
}

function populateDateFilter(dates) {
    const now = new Date();
    const todayIso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    const current = state.filterDate;
    els.filterDate.innerHTML = `<option value="">${t("all_dates")}</option>`;
    for (const d of dates) {
        const opt = document.createElement("option");
        opt.value = d;
        opt.textContent = d === todayIso ? `${t("today")} (${d})` : d;
        els.filterDate.appendChild(opt);
    }
    els.filterDate.value = dates.includes(current) ? current : "";
    state.filterDate = els.filterDate.value;
}

function populateSpeciesFilter(albumItems) {
    const current = state.filterSpecies;
    els.filterSpecies.innerHTML = `<option value="">${t("all_species")}</option>`;
    for (const sp of albumItems) {
        const opt = document.createElement("option");
        opt.value = sp.species_key;
        opt.textContent = `${speciesName(sp)} (${sp.visits_count})`;
        els.filterSpecies.appendChild(opt);
    }
    els.filterSpecies.value = albumItems.some((s) => s.species_key === current) ? current : "";
    state.filterSpecies = els.filterSpecies.value;
}

function renderEvents() {
    renderTodaySummary();
    updateResetFilterButton();
    els.eventsContainer.className = state.eventsLayout === "grid" ? "events-grid" : "events-list";
    els.btnEventsList.classList.toggle("active", state.eventsLayout === "list");
    els.btnEventsGrid.classList.toggle("active", state.eventsLayout === "grid");

    els.eventsContainer.innerHTML = "";
    if (state.events.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = t("empty_events");
        els.eventsContainer.appendChild(empty);
        return;
    }

    for (const ev of state.events) {
        const card = document.createElement("div");
        card.className = "event-card";

        const allFiles = buildEventFilesList(ev);
        const primary = allFiles[0] || null;
        const itemRef = primary
            ? { ...primary, all_files: allFiles, is_protected: Boolean(ev.is_protected) }
            : null;

        const pct = ev.confidence ? Math.round(ev.confidence * 100) : null;
        const recNow = isEventCurrentlyRecording(ev);
        const isManual = ev.source === "manual";

        const info = document.createElement("div");
        info.className = "event-info";
        info.innerHTML = `
            <div class="event-title-row">
                <span class="event-species">${speciesName(ev)}</span>
                ${pct ? `<span class="ai-pill">${t("ai_badge", { pct })}</span>` : ""}
                ${isManual ? `<span class="manual-pill">${t("manual_badge")}</span>` : ""}
                ${ev.is_protected ? `<span class="protected-pill">${t("protected_badge")}</span>` : ""}
                ${recNow ? `<span class="rec-pill">${t("visit_recording_badge")}</span>` : ""}
            </div>
            <div class="event-time">${formatDate(ev.created_at)}</div>
        `;

        const thumb = document.createElement("div");
        thumb.className = "event-thumb";
        const thumbUrl = ev.snapshot_url || ev.clean_snapshot_url;
        if (thumbUrl) {
            const img = document.createElement("img");
            img.src = thumbUrl;
            img.alt = speciesName(ev);
            img.loading = "lazy";
            thumb.appendChild(img);
        } else {
            thumb.textContent = "🐦";
        }

        card.append(info, thumb);
        attachSelectableBehavior(card, itemRef, () => openEventModal(ev));
        els.eventsContainer.appendChild(card);
    }
}

async function refreshEvents() {
    try {
        const params = new URLSearchParams();
        if (state.filterDate) params.set("date", state.filterDate);
        if (state.filterSpecies) params.set("species", state.filterSpecies);
        params.set("limit", "150");
        const qs = `?${params.toString()}`;

        const [eventsData, albumData] = await Promise.all([
            apiFetch(`/api/events${qs}`),
            apiFetch("/api/album"),
        ]);
        state.events = eventsData.events || [];
        state.eventDates = eventsData.dates || [];
        if (eventsData.today_summary) state.todaySummary = eventsData.today_summary;
        if (eventsData.catalog) state.catalog = eventsData.catalog;

        state.album = albumData.species || [];
        state.undiscovered = albumData.undiscovered || [];
        state.totalCatalog = albumData.total_catalog || 12;

        populateDateFilter(state.eventDates);
        populateSpeciesFilter(state.album);
        renderEvents();
    } catch {
        // handled in apiFetch
    }
}

/* BIRD ALBUM + UNDISCOVERED SILHOUETTES + SPECIES PASSPORT */
const SILHOUETTE_SVG = `
<svg class="bird-silhouette" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M21.5 7.2l-2.1-.6c-.5-2.3-2.5-4.1-5-4.1-2.8 0-5.1 2.2-5.2 5L3.3 15c-.5.6-.1 1.5.7 1.5h4.3l-1.5 3.8c-.2.5.2 1 .7 1 .3 0 .6-.2.7-.5L10 17h2.2l-.9 3.1c-.1.5.2 1 .7 1 .3 0 .6-.2.7-.5l1.2-3.7c3.3-.6 5.7-3.5 5.7-6.9 0-.6-.1-1.2-.2-1.7l2.1-.6c.4-.1.4-.4 0-.5z"/>
</svg>
`;

function closeSpeciesModal() {
    if (!els.speciesModal) return;
    els.speciesModal.classList.add("hidden");
    els.speciesModalBody.innerHTML = "";
    els.speciesModalFooter.classList.add("hidden");
    state.selectedPassportSpecies = null;
}

async function openSpeciesPassport(sp, isDiscovered) {
    if (!els.speciesModal) return;
    state.selectedPassportSpecies = sp.species_key;
    els.speciesModalTitle.textContent = speciesName(sp);
    els.speciesModalSubtitle.textContent = speciesSecondaryName(sp);
    els.speciesModalBody.innerHTML = "";

    const diet = isRu ? sp.diet_ru : sp.diet_en;
    const fact = isRu ? sp.fact_ru : sp.fact_en;

    const hero = document.createElement("div");
    hero.className = `passport-hero${isDiscovered ? "" : " is-undiscovered"}`;
    if (isDiscovered && sp.cover_url) {
        const img = document.createElement("img");
        img.src = sp.cover_url;
        img.alt = speciesName(sp);
        hero.appendChild(img);
    } else {
        hero.innerHTML = SILHOUETTE_SVG;
    }

    const badge = document.createElement("span");
    badge.className = `passport-status-badge${isDiscovered ? " discovered" : ""}`;
    badge.textContent = isDiscovered ? t("passport_discovered_badge") : t("undiscovered_badge");
    hero.appendChild(badge);
    els.speciesModalBody.appendChild(hero);

    if (isDiscovered) {
        const bestPct = sp.best_confidence ? `${Math.round(sp.best_confidence * 100)}%` : "—";
        const stats = document.createElement("div");
        stats.className = "passport-stats-grid";
        stats.innerHTML = `
            <div class="passport-stat-card">
                <div class="passport-stat-val">${sp.visits_count}</div>
                <div class="passport-stat-lbl">${t("passport_visits")}</div>
            </div>
            <div class="passport-stat-card">
                <div class="passport-stat-val">${bestPct}</div>
                <div class="passport-stat-lbl">${t("passport_best_ai")}</div>
            </div>
            <div class="passport-stat-card">
                <div class="passport-stat-val">${formatDate(sp.first_seen)}</div>
                <div class="passport-stat-lbl">${t("first_seen_label")}</div>
            </div>
            <div class="passport-stat-card">
                <div class="passport-stat-val">${formatDate(sp.last_seen)}</div>
                <div class="passport-stat-lbl">${t("last_seen_label")}</div>
            </div>
        `;
        els.speciesModalBody.appendChild(stats);
    } else {
        const hint = document.createElement("div");
        hint.className = "passport-hint-box";
        hint.textContent = t("passport_undiscovered_hint");
        els.speciesModalBody.appendChild(hint);
    }

    const factsBox = document.createElement("div");
    factsBox.className = "passport-facts";
    factsBox.innerHTML = `
        <div><strong>${isDiscovered ? t("diet_label") : t("attract_tip_label")}:</strong> ${diet}</div>
        <div><strong>${t("fact_label")}:</strong> ${fact}</div>
    `;
    els.speciesModalBody.appendChild(factsBox);

    if (isDiscovered) {
        els.speciesModalFooter.classList.remove("hidden");
        const recentWrap = document.createElement("div");
        recentWrap.className = "passport-recent-wrap";
        recentWrap.innerHTML = `<div class="passport-recent-heading">${t("passport_recent_title")}</div>`;

        const shotsGrid = document.createElement("div");
        shotsGrid.className = "passport-shots-grid";
        recentWrap.appendChild(shotsGrid);
        els.speciesModalBody.appendChild(recentWrap);

        els.speciesModal.classList.remove("hidden");

        try {
            const evData = await apiFetch(
                `/api/events?species=${encodeURIComponent(sp.species_key)}&limit=6`
            );
            const items = evData.events || [];
            if (items.length === 0) {
                shotsGrid.innerHTML = `<div class="passport-recent-empty">${t("passport_recent_empty")}</div>`;
            } else {
                for (const ev of items) {
                    const shot = document.createElement("button");
                    shot.type = "button";
                    shot.className = "passport-shot";
                    const thumb = ev.clean_snapshot_url || ev.snapshot_url;
                    const hasVideo = Boolean(ev.video_url && ev.video_file);
                    shot.innerHTML = `
                        ${thumb ? `<img src="${thumb}" alt="${speciesName(ev)}" loading="lazy">` : `<span class="passport-shot-fallback">🐦</span>`}
                        ${hasVideo ? `<span class="passport-shot-play">▶</span>` : ""}
                        <span class="passport-shot-caption">${formatDate(ev.created_at)}</span>
                    `;
                    shot.addEventListener("click", () => {
                        closeSpeciesModal();
                        openEventModal(ev);
                    });
                    shotsGrid.appendChild(shot);
                }
            }
        } catch {
            // ignore
        }
    } else {
        els.speciesModalFooter.classList.add("hidden");
        els.speciesModal.classList.remove("hidden");
    }
}

function renderAlbum() {
    els.albumProgress.textContent = t("album_progress", {
        found: state.album.length,
        total: state.totalCatalog,
    });
    els.albumGrid.innerHTML = "";

    if (state.album.length === 0) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.textContent = t("empty_album");
        els.albumGrid.appendChild(empty);
    } else {
        for (const sp of state.album) {
            const card = document.createElement("div");
            card.className = "album-card";

            const diet = isRu ? sp.diet_ru : sp.diet_en;
            const fact = isRu ? sp.fact_ru : sp.fact_en;

            card.innerHTML = `
                <div class="album-cover">
                    ${sp.cover_url ? `<img src="${sp.cover_url}" alt="${speciesName(sp)}" loading="lazy">` : "🐦"}
                    <span class="album-visits">${t("visits_badge", { count: sp.visits_count })}</span>
                </div>
                <div class="album-body">
                    <h3 class="album-title">${speciesName(sp)}</h3>
                    <div class="album-detail"><strong>${t("diet_label")}:</strong> ${diet}</div>
                    <div class="album-detail"><strong>${t("fact_label")}:</strong> ${fact}</div>
                    <div class="album-footer">
                        <div class="album-dates">
                            <span>${t("first_seen_label")}: ${formatDate(sp.first_seen)}</span>
                            <span>${t("last_seen_label")}: ${formatDate(sp.last_seen)}</span>
                        </div>
                        <button type="button" class="btn btn-sm album-jump-btn">${t("view_visits_btn")}</button>
                    </div>
                </div>
            `;

            card.querySelector(".album-jump-btn").addEventListener("click", (e) => {
                e.stopPropagation();
                state.filterSpecies = sp.species_key;
                state.filterDate = "";
                switchView("events");
            });

            card.addEventListener("click", () => openSpeciesPassport(sp, true));
            els.albumGrid.appendChild(card);
        }
    }

    els.undiscoveredGrid.innerHTML = "";
    if (state.undiscovered.length === 0) {
        els.undiscoveredSection.classList.add("hidden");
        return;
    }

    els.undiscoveredSection.classList.remove("hidden");
    for (const sp of state.undiscovered) {
        const card = document.createElement("div");
        card.className = "album-card undiscovered-card";
        const diet = isRu ? sp.diet_ru : sp.diet_en;
        const fact = isRu ? sp.fact_ru : sp.fact_en;

        card.innerHTML = `
            <div class="album-cover undiscovered-cover">
                ${SILHOUETTE_SVG}
                <span class="undiscovered-pill">${t("undiscovered_badge")}</span>
            </div>
            <div class="album-body">
                <h3 class="album-title">${speciesName(sp)}</h3>
                <div class="album-detail"><strong>${t("attract_tip_label")}:</strong> ${diet}</div>
                <div class="album-detail"><strong>${t("fact_label")}:</strong> ${fact}</div>
            </div>
        `;
        card.addEventListener("click", () => openSpeciesPassport(sp, false));
        els.undiscoveredGrid.appendChild(card);
    }
}

async function refreshAlbum() {
    try {
        const data = await apiFetch("/api/album");
        state.album = data.species || [];
        state.undiscovered = data.undiscovered || [];
        state.totalCatalog = data.total_catalog || 12;
        renderAlbum();
    } catch {
        // handled in apiFetch
    }
}

/* SHARED FAMILY GALLERY */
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
        const displayTitle = friendlyGalleryTitle(item);
        const linkedEv = item.recognized_event || null;

        const thumb = document.createElement("div");
        thumb.className = "media-thumb";

        if (item.media_type === "snapshots") {
            const img = document.createElement("img");
            img.src = item.url;
            img.alt = displayTitle;
            img.loading = "lazy";
            thumb.appendChild(img);
        } else if (item.thumb_url) {
            const img = document.createElement("img");
            img.src = item.thumb_url;
            img.alt = displayTitle;
            img.loading = "lazy";
            const playBadge = document.createElement("span");
            playBadge.className = "video-play-badge";
            playBadge.textContent = "▶";
            thumb.append(img, playBadge);
        } else {
            const icon = document.createElement("div");
            icon.className = "video-thumb-icon";
            icon.textContent = "▶";
            thumb.appendChild(icon);
        }

        if (linkedEv) {
            const spBadge = document.createElement("span");
            spBadge.className = "media-species-badge";
            spBadge.textContent = `✓ ${speciesName(linkedEv)}`;
            thumb.appendChild(spBadge);
        }

        const meta = document.createElement("div");
        meta.className = "media-meta";
        meta.innerHTML = `
            <div class="media-name" title="${item.filename}">${displayTitle}</div>
            <div class="media-sub">
                <span>${formatDate(item.created_at)}</span>
                <span>${formatBytes(item.size_bytes)}</span>
            </div>
        `;

        card.append(thumb, meta);
        const modalItem = {
            ...item,
            title: `${displayTitle} · ${formatDate(item.created_at)}`,
        };
        attachSelectableBehavior(
            card,
            { media_type: item.media_type, filename: item.filename, url: item.url },
            () => {
                state.selectedEvent = null;
                openModal(modalItem);
            }
        );
        els.mediaGrid.appendChild(card);
    }
}

async function refreshMedia(force = false) {
    try {
        const data = await apiFetch("/api/media");
        const signature = JSON.stringify({
            s: (data.snapshots || []).map((i) => [
                i.filename,
                i.recognized_event?.id || null,
                i.recognized_event?.species_key || null,
            ]),
            r: (data.recordings || []).map((i) => [
                i.filename,
                i.thumb_url,
                i.recognized_event?.id || null,
                i.recognized_event?.species_key || null,
            ]),
        });
        if (!force && signature === state.mediaSignature) return;
        state.mediaSignature = signature;
        state.media = data;
        renderGallery();
    } catch {
        // handled in apiFetch
    }
}

/* MODAL + SPECIES CORRECTION + PROTECTION + VERIFY-ONLY RECOGNITION */
function getEditableModalEvent() {
    return state.selectedEvent || state.selectedItem?.recognized_event || null;
}

async function ensureCatalogLoaded() {
    if (state.catalog.length > 0) return;
    try {
        const data = await apiFetch("/api/events?limit=1");
        if (data.catalog) state.catalog = data.catalog;
    } catch {
        // ignore
    }
}

async function populateFixSpeciesSelect(currentKey) {
    await ensureCatalogLoaded();
    els.modalSpeciesSelect.innerHTML = "";
    for (const sp of state.catalog) {
        const opt = document.createElement("option");
        opt.value = sp.species_key;
        opt.textContent = speciesName(sp);
        if (sp.species_key === currentKey) opt.selected = true;
        els.modalSpeciesSelect.appendChild(opt);
    }
}

function renderOriginalMediaInModal(item) {
    els.modalBody.innerHTML = "";
    if (!item) return;
    if (item.media_type.endsWith("snapshots")) {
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
}

function updateGalleryRecognizedBar(item) {
    if (!els.modalRecognizedBar) return;
    const linkedEv = !state.selectedEvent && item ? item.recognized_event : null;
    if (!linkedEv) {
        els.modalRecognizedBar.classList.add("hidden");
        els.modalRecognizedText.innerHTML = "";
        return;
    }

    const pct = linkedEv.confidence ? Math.round(linkedEv.confidence * 100) : null;
    els.modalRecognizedText.innerHTML = `
        <span>🐦 ${t("recognized_bar_label")}: <strong>${speciesName(linkedEv)}</strong></span>
        ${pct ? `<span class="ai-pill">${t("ai_badge", { pct })}</span>` : ""}
    `;
    els.modalRecognizedBar.classList.remove("hidden");
}

function updateVerifyBannerUI() {
    if (!els.modalVerifyBanner) return;
    const v = state.lastVerification;
    if (!v || state.selectedEvent || !state.selectedItem) {
        els.modalVerifyBanner.classList.add("hidden");
        return;
    }

    const pct = Math.round((v.confidence || 0) * 100);
    els.modalVerifyText.textContent = t("verify_result_banner", {
        species: speciesName(v),
        pct,
    });
    els.btnVerifyToggleFrame.textContent = state.verifyPreviewActive
        ? t("verify_back_media_btn")
        : t("verify_show_frame_btn");

    const linkedEv = state.selectedItem.recognized_event;
    if (linkedEv && v.species_key && v.species_key !== linkedEv.species_key) {
        els.btnVerifyApplySpecies.textContent = t("verify_apply_species_btn", {
            species: speciesName(v),
        });
        els.btnVerifyApplySpecies.classList.remove("hidden");
    } else {
        els.btnVerifyApplySpecies.classList.add("hidden");
    }

    els.modalVerifyBanner.classList.remove("hidden");
}

function renderModalContent(item) {
    state.selectedItem = item;
    state.lastVerification = null;
    state.verifyPreviewActive = false;

    els.modalDownload.href = `${item.url}?download=true`;
    if (els.modalVerifyBanner) els.modalVerifyBanner.classList.add("hidden");

    const isEventMedia =
        item.media_type === "event_snapshots" || item.media_type === "event_recordings";
    const isManualEvent = Boolean(state.selectedEvent && state.selectedEvent.source === "manual");
    const canPromoteToGallery = isEventMedia && !isManualEvent;
    els.modalPromote.classList.toggle("hidden", !canPromoteToGallery);

    const isRecognizableGalleryMedia =
        (item.media_type === "snapshots" || item.media_type === "recordings") &&
        !item.filename.startsWith("fav_");

    updateGalleryRecognizedBar(item);

    if (els.modalRecognize) {
        els.modalRecognize.classList.toggle("hidden", !isRecognizableGalleryMedia);
        els.modalRecognize.disabled = false;
        const hasLinked = Boolean(item.recognized_event);
        els.modalRecognize.classList.toggle("btn-primary", !hasLinked);
        els.modalRecognize.textContent = hasLinked
            ? t("re_recognize_bird_btn")
            : t("recognize_bird_btn");
    }

    renderOriginalMediaInModal(item);
}

function openModal(item, variants = null, recordingLive = false) {
    els.modalTitle.textContent = item.title || item.filename;
    els.modalVariants.innerHTML = "";
    els.modalFixPanel.classList.add("hidden");

    const ev = state.selectedEvent;
    els.modalFixBtn.classList.toggle("hidden", !ev);
    els.modalProtectedBanner.classList.toggle("hidden", !(ev && ev.is_protected));
    els.modalDelete.classList.toggle("btn-locked", Boolean(ev && ev.is_protected));

    if ((variants && variants.length >= 1) || recordingLive) {
        els.modalVariants.classList.remove("hidden");
        (variants || []).forEach((v, idx) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = `variant-tab${idx === 0 ? " active" : ""}`;
            btn.textContent = v.label;
            btn.addEventListener("click", () => {
                els.modalVariants.querySelectorAll(".variant-tab").forEach((b) => {
                    b.classList.remove("active");
                });
                btn.classList.add("active");
                renderModalContent(v.item);
            });
            els.modalVariants.appendChild(btn);
        });

        if (recordingLive) {
            const recSpan = document.createElement("span");
            recSpan.className = "variant-recording-pill";
            recSpan.title = t("visit_recording_hint");
            recSpan.textContent = t("visit_recording_badge");
            els.modalVariants.appendChild(recSpan);
        }

        renderModalContent(variants[0].item);
    } else {
        els.modalVariants.classList.add("hidden");
        renderModalContent(item);
    }

    els.modal.classList.remove("hidden");
}

function openEventModal(ev) {
    state.selectedEvent = ev;
    const title = `${speciesName(ev)} · ${formatDate(ev.created_at)}`;
    const variants = [];
    if (ev.video_url && ev.video_file) {
        variants.push({
            label: t("variant_video"),
            item: { title, filename: ev.video_file, url: ev.video_url, media_type: "event_recordings" },
        });
    }
    if (ev.clean_snapshot_url && ev.clean_snapshot_file) {
        variants.push({
            label: t("variant_photo"),
            item: {
                title,
                filename: ev.clean_snapshot_file,
                url: ev.clean_snapshot_url,
                media_type: "event_snapshots",
            },
        });
    }
    if (ev.snapshot_url && ev.snapshot_file) {
        variants.push({
            label: t("variant_ai"),
            item: { title, filename: ev.snapshot_file, url: ev.snapshot_url, media_type: "event_snapshots" },
        });
    }
    if (variants.length === 0) return;
    openModal(variants[0].item, variants, isEventCurrentlyRecording(ev));
}

function closeModal() {
    els.modal.classList.add("hidden");
    els.modalBody.innerHTML = "";
    els.modalVariants.innerHTML = "";
    els.modalVariants.classList.add("hidden");
    els.modalFixPanel.classList.add("hidden");
    els.modalProtectedBanner.classList.add("hidden");
    if (els.modalRecognizedBar) els.modalRecognizedBar.classList.add("hidden");
    if (els.modalVerifyBanner) els.modalVerifyBanner.classList.add("hidden");
    state.selectedItem = null;
    state.selectedEvent = null;
    state.lastVerification = null;
    state.verifyPreviewActive = false;
}

async function toggleFixSpeciesPanel() {
    const targetEv = getEditableModalEvent();
    if (!targetEv) return;
    const willOpen = els.modalFixPanel.classList.contains("hidden");
    if (willOpen) {
        await populateFixSpeciesSelect(targetEv.species_key);
        els.modalFixPanel.classList.remove("hidden");
    } else {
        els.modalFixPanel.classList.add("hidden");
    }
}

async function applySpeciesChange(eventId, newSpeciesKey) {
    const updatedEv = await apiFetch(`/api/events/${eventId}/species`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ species_key: newSpeciesKey }),
    });
    showToast(t("toast_species_updated", { species: speciesName(updatedEv) }));

    if (state.selectedEvent) {
        openEventModal(updatedEv);
    } else if (state.selectedItem) {
        state.selectedItem.recognized_event = updatedEv;
        els.modalFixPanel.classList.add("hidden");
        updateGalleryRecognizedBar(state.selectedItem);
        updateVerifyBannerUI();
    }

    await Promise.all([refreshStatus(), refreshEvents(), refreshAlbum(), refreshMedia(true)]);
}

els.modalFixBtn.addEventListener("click", toggleFixSpeciesPanel);

if (els.btnGalleryFixSpecies) {
    els.btnGalleryFixSpecies.addEventListener("click", toggleFixSpeciesPanel);
}

if (els.btnGalleryOpenEvent) {
    els.btnGalleryOpenEvent.addEventListener("click", () => {
        const linkedEv = state.selectedItem?.recognized_event;
        if (linkedEv) openEventModal(linkedEv);
    });
}

els.btnApplySpecies.addEventListener("click", async () => {
    const targetEv = getEditableModalEvent();
    if (!targetEv) return;
    const newSpecies = els.modalSpeciesSelect.value;
    if (!newSpecies) return;

    els.btnApplySpecies.disabled = true;
    try {
        await applySpeciesChange(targetEv.id, newSpecies);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnApplySpecies.disabled = false;
    }
});

els.btnForceDeleteEvent.addEventListener("click", async () => {
    const targetEv = getEditableModalEvent();
    if (!targetEv) return;
    if (!confirm(t("confirm_false_alarm"))) return;

    els.btnForceDeleteEvent.disabled = true;
    try {
        await apiFetch(`/api/events/${targetEv.id}?force=true`, { method: "DELETE" });
        showToast(t("toast_deleted"));
        if (state.selectedEvent) {
            closeModal();
        } else if (state.selectedItem) {
            state.selectedItem.recognized_event = null;
            els.modalFixPanel.classList.add("hidden");
            renderModalContent(state.selectedItem);
        }
        await Promise.all([refreshStatus(), refreshEvents(), refreshAlbum(), refreshMedia(true)]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnForceDeleteEvent.disabled = false;
    }
});

if (els.btnVerifyToggleFrame) {
    els.btnVerifyToggleFrame.addEventListener("click", () => {
        const v = state.lastVerification;
        if (!v || !state.selectedItem) return;
        state.verifyPreviewActive = !state.verifyPreviewActive;
        if (state.verifyPreviewActive) {
            els.modalBody.innerHTML = "";
            const img = document.createElement("img");
            img.src = v.preview_data_url;
            img.alt = speciesName(v);
            els.modalBody.appendChild(img);
        } else {
            renderOriginalMediaInModal(state.selectedItem);
        }
        updateVerifyBannerUI();
    });
}

if (els.btnVerifyApplySpecies) {
    els.btnVerifyApplySpecies.addEventListener("click", async () => {
        const v = state.lastVerification;
        const linkedEv = state.selectedItem?.recognized_event;
        if (!v || !linkedEv) return;

        els.btnVerifyApplySpecies.disabled = true;
        try {
            await applySpeciesChange(linkedEv.id, v.species_key);
        } catch (err) {
            showToast(err.message, true);
        } finally {
            els.btnVerifyApplySpecies.disabled = false;
        }
    });
}

if (els.modalRecognize) {
    els.modalRecognize.addEventListener("click", async () => {
        const item = state.selectedItem;
        if (!item || (item.media_type !== "snapshots" && item.media_type !== "recordings")) return;

        const isVerifyOnly = Boolean(item.recognized_event);

        els.modalRecognize.disabled = true;
        els.modalRecognize.textContent = isVerifyOnly
            ? t("verifying_bird_btn")
            : t("recognizing_bird_btn");

        try {
            const res = await apiFetch("/api/media/recognize", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    media_type: item.media_type,
                    filename: item.filename,
                    verify_only: isVerifyOnly,
                }),
            });

            if (isVerifyOnly) {
                if (!res.detected || !res.verification) {
                    showToast(t("toast_verify_no_bird"), true);
                    return;
                }
                const v = res.verification;
                const pct = Math.round((v.confidence || 0) * 100);
                state.lastVerification = v;
                state.verifyPreviewActive = true;

                els.modalBody.innerHTML = "";
                const img = document.createElement("img");
                img.src = v.preview_data_url;
                img.alt = speciesName(v);
                els.modalBody.appendChild(img);

                updateVerifyBannerUI();
                showToast(t("toast_verify_result", { species: speciesName(v), pct }));
                return;
            }

            if (!res.detected || !res.event) {
                showToast(t("toast_no_bird_found"), true);
                return;
            }

            item.recognized_event = res.event;
            if (res.camera_already_captured) {
                showToast(t("toast_camera_already_captured", { species: speciesName(res.event) }));
            } else if (res.already_recognized) {
                showToast(t("toast_already_recognized", { species: speciesName(res.event) }));
            } else {
                showToast(t("toast_bird_recognized", { species: speciesName(res.event) }));
            }

            openEventModal(res.event);
            if (!res.camera_already_captured && !res.already_recognized) {
                const aiTab = els.modalVariants.querySelector(".variant-tab:last-of-type");
                if (aiTab) aiTab.click();
            }
            await Promise.all([refreshStatus(), refreshEvents(), refreshAlbum(), refreshMedia(true)]);
        } catch (err) {
            showToast(err.message, true);
        } finally {
            els.modalRecognize.disabled = false;
            const hasLinkedNow = Boolean(item.recognized_event);
            els.modalRecognize.classList.toggle("btn-primary", !hasLinkedNow);
            els.modalRecognize.textContent = hasLinkedNow
                ? t("re_recognize_bird_btn")
                : t("recognize_bird_btn");
        }
    });
}

if (els.speciesModalClose) {
    els.speciesModalClose.addEventListener("click", closeSpeciesModal);
}
if (els.speciesModal) {
    els.speciesModal.addEventListener("click", (e) => {
        if (e.target === els.speciesModal) closeSpeciesModal();
    });
}
if (els.speciesModalEventsBtn) {
    els.speciesModalEventsBtn.addEventListener("click", () => {
        const key = state.selectedPassportSpecies;
        closeSpeciesModal();
        if (key) {
            state.filterSpecies = key;
            state.filterDate = "";
            switchView("events");
        }
    });
}

/* BATCH ACTIONS */
function toggleSelectionModeBtn() {
    if (state.selectionMode) {
        exitSelectionMode();
    } else {
        enterSelectionMode();
    }
}

els.btnSelectEvents.addEventListener("click", toggleSelectionModeBtn);
els.btnSelectGallery.addEventListener("click", toggleSelectionModeBtn);
els.btnSelectionCancel.addEventListener("click", () => exitSelectionMode());

els.btnBatchDelete.addEventListener("click", async () => {
    const selectedEntries = Array.from(state.selectedMap.values());
    if (selectedEntries.length === 0) return;

    if (selectedEntries.every((e) => e.is_protected)) {
        showToast(t("toast_all_selected_protected"), true);
        return;
    }

    if (!confirm(t("confirm_batch_delete", { count: selectedEntries.length }))) return;

    const payloadItems = [];
    for (const entry of selectedEntries) {
        if (entry.all_files && entry.all_files.length > 0) {
            for (const f of entry.all_files) {
                payloadItems.push({ media_type: f.media_type, filename: f.filename });
            }
        } else {
            payloadItems.push({ media_type: entry.media_type, filename: entry.filename });
        }
    }

    els.btnBatchDelete.disabled = true;
    try {
        const res = await apiFetch("/api/media/batch-delete", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ items: payloadItems }),
        });
        exitSelectionMode();
        if (res.skipped_protected > 0) {
            showToast(
                t("toast_batch_deleted_with_skipped", {
                    deleted: res.deleted,
                    skipped: res.skipped_protected,
                })
            );
        } else {
            showToast(t("toast_batch_deleted", { count: res.deleted }));
        }
        await Promise.all([refreshStatus(), refreshMedia(true), refreshEvents(), refreshAlbum()]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnBatchDelete.disabled = false;
    }
});

els.btnBatchDownload.addEventListener("click", async () => {
    const items = Array.from(state.selectedMap.values());
    if (items.length === 0) return;

    if (items.length === 1 && (!items[0].all_files || items[0].all_files.length <= 1)) {
        await saveMediaToPhone(items[0]);
        exitSelectionMode();
        return;
    }

    const downloadFiles = [];
    for (const entry of items) {
        if (entry.all_files && entry.all_files.length > 0) {
            for (const f of entry.all_files) downloadFiles.push(f);
        } else {
            downloadFiles.push(entry);
        }
    }

    els.btnBatchDownload.disabled = true;
    try {
        const isMobile =
            navigator.maxTouchPoints > 0 || /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
        const allPhotos =
            downloadFiles.length <= 10 &&
            downloadFiles.every((i) => i.media_type.endsWith("snapshots"));

        if (isMobile && allPhotos && navigator.canShare) {
            try {
                const files = await Promise.all(
                    downloadFiles.map(async (i) => {
                        const r = await fetch(i.url);
                        const blob = await r.blob();
                        return new File([blob], i.filename, { type: blob.type || "image/jpeg" });
                    })
                );
                if (navigator.canShare({ files })) {
                    await navigator.share({ files });
                    exitSelectionMode();
                    return;
                }
            } catch (shareErr) {
                if (shareErr.name === "AbortError") return;
            }
        }

        const resp = await fetch("/api/media/batch-download", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                items: downloadFiles.map((i) => ({ media_type: i.media_type, filename: i.filename })),
            }),
        });
        if (!resp.ok) throw new Error(`Download failed (${resp.status})`);
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "birdcam_media.zip";
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        exitSelectionMode();
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnBatchDownload.disabled = false;
    }
});

/* EVENT LISTENERS */
els.btnAllEvents.addEventListener("click", () => switchView("events"));

if (els.btnSimulateBird) {
    els.btnSimulateBird.addEventListener("click", async () => {
        els.btnSimulateBird.disabled = true;
        try {
            const ev = await apiFetch("/api/events/simulate", { method: "POST" });
            showToast(t("toast_bird_detected", { species: speciesName(ev) }));
            await Promise.all([refreshStatus(), refreshEvents(), refreshAlbum(), refreshMedia(true)]);
        } catch (err) {
            showToast(err.message, true);
        } finally {
            els.btnSimulateBird.disabled = false;
        }
    });
}

els.btnEventsList.addEventListener("click", () => {
    state.eventsLayout = "list";
    renderEvents();
});

els.btnEventsGrid.addEventListener("click", () => {
    state.eventsLayout = "grid";
    renderEvents();
});

els.filterDate.addEventListener("change", () => {
    state.filterDate = els.filterDate.value;
    refreshEvents();
});

els.filterSpecies.addEventListener("change", () => {
    state.filterSpecies = els.filterSpecies.value;
    refreshEvents();
});

els.btnResetFilters.addEventListener("click", () => {
    state.filterDate = "";
    state.filterSpecies = "";
    els.filterDate.value = "";
    els.filterSpecies.value = "";
    refreshEvents();
});

els.btnSnapshot.addEventListener("click", async () => {
    els.btnSnapshot.disabled = true;
    try {
        const item = await apiFetch("/api/snapshot", { method: "POST" });
        showToast(t("toast_snapshot_saved"), false, {
            label: t("toast_save_to_phone_btn"),
            onClick: () => saveMediaToPhone(item),
        });
        state.activeTab = "snapshots";
        await Promise.all([refreshMedia(true), refreshStatus()]);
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
            const item = await apiFetch("/api/record/stop", { method: "POST" });
            showToast(t("toast_record_saved"), false, {
                label: t("toast_save_to_phone_btn"),
                onClick: () => saveMediaToPhone(item),
            });
            state.activeTab = "recordings";
        }
        await Promise.all([refreshStatus(), refreshMedia(true)]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.btnRecord.disabled = false;
    }
});

if (els.btnMic) {
    els.btnMic.addEventListener("click", async () => {
        if (state.isTalking) {
            stopTalkback(true);
        } else {
            await startTalkback();
        }
    });
}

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
    exitSelectionMode();
    state.activeTab = "snapshots";
    renderGallery();
});

els.tabRecordings.addEventListener("click", () => {
    exitSelectionMode();
    state.activeTab = "recordings";
    renderGallery();
});

els.modalClose.addEventListener("click", closeModal);
els.modal.addEventListener("click", (e) => {
    if (e.target === els.modal) closeModal();
});

els.modalPromote.addEventListener("click", async () => {
    if (!state.selectedItem) return;
    els.modalPromote.disabled = true;
    try {
        const res = await apiFetch("/api/media/promote", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                media_type: state.selectedItem.media_type,
                filename: state.selectedItem.filename,
            }),
        });
        showToast(res.already_exists ? t("toast_already_in_gallery") : t("toast_saved_to_gallery"));
        els.modalPromote.classList.add("hidden");
        await Promise.all([refreshMedia(true), refreshStatus()]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.modalPromote.disabled = false;
    }
});

els.modalDelete.addEventListener("click", async () => {
    if (state.selectedEvent) {
        if (state.selectedEvent.is_protected) {
            showToast(t("toast_protected_cannot_delete"), true);
            await populateFixSpeciesSelect(state.selectedEvent.species_key);
            els.modalFixPanel.classList.remove("hidden");
            return;
        }
        if (!confirm(t("confirm_delete_event", { species: speciesName(state.selectedEvent) }))) {
            return;
        }
        try {
            await apiFetch(`/api/events/${state.selectedEvent.id}`, { method: "DELETE" });
            showToast(t("toast_deleted"));
            closeModal();
            await Promise.all([refreshStatus(), refreshEvents(), refreshAlbum(), refreshMedia(true)]);
        } catch (err) {
            showToast(err.message, true);
        }
        return;
    }

    if (!state.selectedItem) return;
    if (!confirm(t("confirm_delete", { filename: state.selectedItem.filename }))) return;
    try {
        await apiFetch(state.selectedItem.url, { method: "DELETE" });
        showToast(t("toast_deleted"));
        closeModal();
        await Promise.all([refreshMedia(true), refreshStatus()]);
    } catch (err) {
        showToast(err.message, true);
    }
});

updateMuteButton();
updateMicUI();
refreshStatus();
refreshMedia();
setInterval(refreshStatus, 5000);
setInterval(refreshMedia, 5000);
setInterval(tickRecordingTimer, 1000);

/* WEB PUSH NOTIFICATIONS */
const btnPush = document.getElementById("btnPush");

function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const rawData = window.atob(base64);
    return Uint8Array.from([...rawData].map((ch) => ch.charCodeAt(0)));
}

async function openFromNotification(viewName, rawEventId) {
    const eventId = rawEventId ? Number(rawEventId) : null;
    if (viewName === "events" && eventId) {
        state.filterDate = "";
        state.filterSpecies = "";
    }
    switchView(viewName);
    if (!eventId) return;

    try {
        const data = await apiFetch("/api/events?limit=50");
        const found = (data.events || []).find((ev) => ev.id === eventId);
        if (found) openEventModal(found);
    } catch {
        // ignore
    }
}

async function initPushUI() {
    if (!btnPush) return;

    const params = new URLSearchParams(window.location.search);
    if (params.get("view")) {
        const targetView = params.get("view");
        const targetEventId = params.get("event_id");
        window.history.replaceState({}, "", "/");
        openFromNotification(targetView, targetEventId);
    }

    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
        btnPush.addEventListener("click", () => showToast(t("push_unsupported"), true));
        return;
    }

    navigator.serviceWorker.addEventListener("message", (event) => {
        if (event.data?.type === "OPEN_VIEW" && event.data.view) {
            openFromNotification(event.data.view, event.data.eventId);
        }
    });

    try {
        const reg = await navigator.serviceWorker.register("/sw.js");
        const existingSub = await reg.pushManager.getSubscription();
        btnPush.classList.toggle("active", Boolean(existingSub));

        btnPush.addEventListener("click", async () => {
            btnPush.disabled = true;
            try {
                const currentSub = await reg.pushManager.getSubscription();
                if (currentSub) {
                    await apiFetch("/api/push/unsubscribe", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ endpoint: currentSub.endpoint }),
                    });
                    await currentSub.unsubscribe();
                    btnPush.classList.remove("active");
                    showToast(t("push_disabled"));
                    return;
                }

                const permission = await Notification.requestPermission();
                if (permission !== "granted") {
                    showToast(t("push_denied"), true);
                    return;
                }

                const { public_key: publicKey } = await apiFetch("/api/push/vapid-public-key");
                const newSub = await reg.pushManager.subscribe({
                    userVisibleOnly: true,
                    applicationServerKey: urlBase64ToUint8Array(publicKey),
                });

                await apiFetch("/api/push/subscribe", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(newSub.toJSON()),
                });

                btnPush.classList.add("active");
                showToast(t("push_enabled"));
            } catch (err) {
                showToast(err.message, true);
            } finally {
                btnPush.disabled = false;
            }
        });
    } catch {
        btnPush.addEventListener("click", () => showToast(t("push_unsupported"), true));
    }
}

initPushUI();
