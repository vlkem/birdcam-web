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
    album: [],
    totalCatalog: 12,
    latestEventId: null,
    media: { snapshots: [], recordings: [] },
    mediaSignature: "",
    selectionMode: false,
    selectionEnteredAt: 0,
    selectedMap: new Map(), // key -> { media_type, filename, url, all_files? }
    isRecording: false,
    recordingStartedAt: null,
    go2rtcOnline: false,
    isTalking: false,
    talkStream: null,
    talkPc: null,
    talkWs: null,
    wasMutedBeforeTalk: true,
    selectedItem: null,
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
    filterDate: document.getElementById("filterDate"),
    filterSpecies: document.getElementById("filterSpecies"),
    btnResetFilters: document.getElementById("btnResetFilters"),
    eventsContainer: document.getElementById("eventsContainer"),
    albumProgress: document.getElementById("albumProgress"),
    albumGrid: document.getElementById("albumGrid"),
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
    modalBody: document.getElementById("modalBody"),
    modalDownload: document.getElementById("modalDownload"),
    modalDelete: document.getElementById("modalDelete"),
    modalClose: document.getElementById("modalClose"),
    toast: document.getElementById("toast"),
    modalPromote: document.getElementById("modalPromote"),
    modalVariants: document.getElementById("modalVariants"),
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

function speciesName(item) {
    return (isRu ? item.species_ru || item.name_ru : item.species_en || item.name_en) || "Bird";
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

/* MULTI-SELECT HELPERS (History Back Swipe + Click Outside + Escape) */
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
    if (!els.modal.classList.contains("hidden")) {
        closeModal();
    } else if (state.selectionMode) {
        exitSelectionMode();
    }
});

// Tap / click on empty space outside cards & controls exits multi-select mode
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

        row.innerHTML = `
            <div class="recent-item-left">
                <div class="recent-thumb">
                    ${thumbSrc ? `<img src="${thumbSrc}" alt="${speciesName(ev)}" loading="lazy">` : "🐦"}
                </div>
                <span class="recent-title">${speciesName(ev)}</span>
                ${pct ? `<span class="ai-pill">${t("ai_badge", { pct })}</span>` : ""}
            </div>
            <span class="recent-meta">${formatDate(ev.created_at)}</span>
        `;

        row.addEventListener("click", () => {
            openEventModal(ev);
        });

        els.recentVisitorsList.appendChild(row);
    }
}

async function refreshStatus() {
    try {
        const data = await apiFetch("/api/status");
        const { camera, storage, recent_events: recent = [] } = data;

        state.go2rtcOnline = Boolean(camera.go2rtc_online);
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

        const sig = JSON.stringify(
            recent.map((r) => [r.id, r.video_file, r.snapshot_file, r.clean_snapshot_file])
        );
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

/* EVENTS */
function updateResetFilterButton() {
    const hasFilter = Boolean(state.filterDate || state.filterSpecies);
    els.btnResetFilters.classList.toggle("hidden", !hasFilter);
}

function populateDateFilter(dates) {
    const todayIso = new Date().toISOString().slice(0, 10);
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
        const itemRef = primary ? { ...primary, all_files: allFiles } : null;

        const pct = ev.confidence ? Math.round(ev.confidence * 100) : null;
        const info = document.createElement("div");
        info.className = "event-info";
        info.innerHTML = `
            <div class="event-title-row">
                <span class="event-species">${speciesName(ev)}</span>
                ${pct ? `<span class="ai-pill">${t("ai_badge", { pct })}</span>` : ""}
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
        attachSelectableBehavior(card, itemRef, () => {
            openEventModal(ev);
        });

        els.eventsContainer.appendChild(card);
    }
}

async function refreshEvents() {
    try {
        const params = new URLSearchParams();
        if (state.filterDate) params.set("date", state.filterDate);
        if (state.filterSpecies) params.set("species", state.filterSpecies);
        const qs = params.toString() ? `?${params.toString()}` : "";

        const [eventsData, albumData] = await Promise.all([
            apiFetch(`/api/events${qs}`),
            apiFetch("/api/album"),
        ]);
        state.events = eventsData.events || [];
        state.eventDates = eventsData.dates || [];
        state.album = albumData.species || [];
        state.totalCatalog = albumData.total_catalog || 12;

        populateDateFilter(state.eventDates);
        populateSpeciesFilter(state.album);
        renderEvents();
    } catch {
        // handled in apiFetch
    }
}

/* BIRD ALBUM */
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
        return;
    }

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
                    <span>${t("last_seen_label")}: ${formatDate(sp.last_seen)}</span>
                    <button type="button" class="btn btn-sm album-jump-btn">${t("view_visits_btn")}</button>
                </div>
            </div>
        `;

        card.querySelector(".album-jump-btn").addEventListener("click", () => {
            state.filterSpecies = sp.species_key;
            state.filterDate = "";
            switchView("events");
        });

        els.albumGrid.appendChild(card);
    }
}

async function refreshAlbum() {
    try {
        const data = await apiFetch("/api/album");
        state.album = data.species || [];
        state.totalCatalog = data.total_catalog || 12;
        renderAlbum();
    } catch {
        // handled in apiFetch
    }
}

/* GALLERY */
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
        attachSelectableBehavior(
            card,
            { media_type: item.media_type, filename: item.filename, url: item.url },
            () => openModal(item)
        );
        els.mediaGrid.appendChild(card);
    }
}

async function refreshMedia(force = false) {
    try {
        const data = await apiFetch("/api/media");
        const signature = JSON.stringify({
            s: (data.snapshots || []).map((i) => i.filename),
            r: (data.recordings || []).map((i) => i.filename),
        });
        if (!force && signature === state.mediaSignature) return;
        state.mediaSignature = signature;
        state.media = data;
        renderGallery();
    } catch {
        // handled in apiFetch
    }
}

function renderModalContent(item) {
    state.selectedItem = item;
    els.modalDownload.href = `${item.url}?download=true`;
    els.modalBody.innerHTML = "";

    const isEventMedia =
        item.media_type === "event_snapshots" || item.media_type === "event_recordings";
    els.modalPromote.classList.toggle("hidden", !isEventMedia);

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

function openModal(item, variants = null) {
    els.modalTitle.textContent = item.title || item.filename;
    els.modalVariants.innerHTML = "";

    if (variants && variants.length >= 1) {
        els.modalVariants.classList.remove("hidden");
        variants.forEach((v, idx) => {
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
        renderModalContent(variants[0].item);
    } else {
        els.modalVariants.classList.add("hidden");
        renderModalContent(item);
    }

    els.modal.classList.remove("hidden");
}

function openEventModal(ev) {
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
    openModal(variants[0].item, variants);
}

function closeModal() {
    els.modal.classList.add("hidden");
    els.modalBody.innerHTML = "";
    els.modalVariants.innerHTML = "";
    els.modalVariants.classList.add("hidden");
    state.selectedItem = null;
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
        showToast(t("toast_batch_deleted", { count: res.deleted }));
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
        const link = document.createElement("a");
        link.href = `${items[0].url}?download=true`;
        link.download = items[0].filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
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
        const allPhotos =
            downloadFiles.length <= 10 &&
            downloadFiles.every((i) => i.media_type.endsWith("snapshots"));
        if (allPhotos && navigator.canShare) {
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
        await apiFetch("/api/snapshot", { method: "POST" });
        showToast(t("toast_snapshot_saved"));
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
            await apiFetch("/api/record/stop", { method: "POST" });
            showToast(t("toast_record_saved"));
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
        await apiFetch("/api/media/promote", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                media_type: state.selectedItem.media_type,
                filename: state.selectedItem.filename,
            }),
        });
        showToast(t("toast_saved_to_gallery"));
        els.modalPromote.classList.add("hidden");
        await Promise.all([refreshMedia(true), refreshStatus()]);
    } catch (err) {
        showToast(err.message, true);
    } finally {
        els.modalPromote.disabled = false;
    }
});

els.modalDelete.addEventListener("click", async () => {
    if (!state.selectedItem) return;
    if (!confirm(t("confirm_delete", { filename: state.selectedItem.filename }))) return;
    try {
        await apiFetch(state.selectedItem.url, { method: "DELETE" });
        showToast(t("toast_deleted"));
        closeModal();
        await Promise.all([refreshMedia(true), refreshStatus(), refreshEvents(), refreshAlbum()]);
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

async function initPushUI() {
    if (!btnPush) return;

    const params = new URLSearchParams(window.location.search);
    if (params.get("view") === "events") {
        switchView("events");
        window.history.replaceState({}, "", "/");
    }

    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
        btnPush.addEventListener("click", () => showToast(t("push_unsupported"), true));
        return;
    }

    navigator.serviceWorker.addEventListener("message", (event) => {
        if (event.data?.type === "OPEN_VIEW" && event.data.view) {
            switchView(event.data.view);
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
