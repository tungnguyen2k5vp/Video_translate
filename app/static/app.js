function escapeHtml(value) { const span = document.createElement("span"); span.textContent = value ?? ""; return span.innerHTML; }
const STEP_LABELS = {
  VALIDATING_SOURCE: "Kiểm tra nguồn video",
  FETCHING_TRANSCRIPT: "Lấy transcript có sẵn",
  TRANSCRIBING: "Nhận dạng lời nói từ audio",
  TRANSLATING: "Dịch theo ngữ cảnh",
  POST_PROCESSING: "Chuẩn hóa phụ đề",
  COMPLETED: "Hoàn tất",
  PAUSED: "Đã tạm dừng",
  FAILED: "Có lỗi cần xử lý",
  CANCELLED: "Đã hủy",
};

const STATUS_LABELS = {
  QUEUED: "ĐANG CHỜ",
  RUNNING: "ĐANG XỬ LÝ",
  CANCELLING: "ĐANG HỦY",
  PAUSED: "TẠM DỪNG",
  COMPLETED: "HOÀN TẤT",
  FAILED: "THẤT BẠI",
  CANCELLED: "ĐÃ HỦY",
};

const DUBBING_STAGE_LABELS = {
  QUEUED: "Đang chờ",
  PREPARING: "Chuẩn bị phụ đề tiếng Việt",
  SUBTITLE_READY: "Đã đọc phụ đề tiếng Việt",
  TTS_GENERATING: "Đang tạo giọng đọc AI",
  TTS_ALIGNING: "Đang đồng bộ lời đọc",
  AUDIO_MIXING: "Đang trộn âm thanh",
  VIDEO_RENDERING: "Đang xuất video lồng tiếng",
  WEB_READY: "Sẵn sàng phát trực tiếp",
  COMPLETED: "Hoàn tất lồng tiếng",
  FAILED: "Lồng tiếng thất bại",
  CANCELLED: "Đã hủy lồng tiếng",
};

const VIEW_TITLES = {
  "view-home": "Tổng quan",
  "view-video": "Dịch video",
  "view-realtime": "Dịch trực tiếp",
  "view-history": "Lịch sử phiên",
  "view-trash": "Thùng rác",
  "view-settings": "Thuật ngữ & Cài đặt",
};

const state = {
  player: null,
  playerReady: false,
  pendingVideoId: null,
  currentJob: null,
  cues: [],
  filteredCues: [],
  activeCueIndex: -1,
  syncTimer: null,
  eventSource: null,
  pollTimer: null,
  cueRefreshTimer: null,
  selectionVersion: 0,
  cueRequestVersion: 0,
  previewRequestedJobs: new Set(),
  dubbingSyncTimer: null,
  dubbingPlaybackMode: null,
  currentView: "view-home",
  theme: "light",
  autoFollowCue: true,
  autoFollowPaused: false,
  autoFollowResumeTimer: null,
  cueFilter: "all",
  subtitlePreset: "classic_cinema",
  historySearch: "",
  historyStatusFilter: "all",
  historyViewMode: "grid",
  allHistoryJobs: [],
  subtitleViewMode: localStorage.getItem("vietsub_view_mode") || "bilingual",
  isCinemaMode: false,
  playbackSpeed: 1.0,
  loopA: null,
  loopB: null,
  isLooping: false,
  undoStack: [],
  redoStack: [],
  timelineZoom: 1.0,
  timelineVisible: true,
  bookmarks: [],
  savedPhrases: [],
  activeWordIndex: -1,
  realtime: {
    socket: null, active: false, manuallyPaused: false, recorder: null, stream: null,
    audioContext: null, analyser: null, levelTimer: null, captureTimer: null,
    reconnectTimer: null, reconnectAttempt: 0, rms: 0, ttsQueue: [], ttsPlaying: false,
    sourceMode: "browser", sourceUrl: null, positionTimer: null, sessionId: null, chunkSequence: 0,
    animationFrameId: null,
  },
  historyMode: "active",
};

const FORM_DRAFT_KEY = "vietsub-form-draft";
const THEME_KEY = "vietsub-theme";

const elements = Object.fromEntries(
  [
    "translation-form", "live-translation-form", "flow-offline", "flow-live", "video-url", "live-video-url", "source-language", "target-language",
    "translation-provider", "quality-profile", "auto-transcribe", "submit-button", "message",
    "live-source-language", "live-latency", "live-translation-provider", "live-tts", "live-submit-button",
    "player-placeholder", "player-placeholder-title", "player-placeholder-hint",
    "source-link", "youtube-player", "html5-player", "dubbing-audio-player", "realtime-tts-player", "subtitle-overlay",
    "subtitle-original", "subtitle-vi",
    "resume-playback-banner", "resume-playback-time", "btn-resume-playback", "btn-dismiss-resume",
    "btn-cinema-mode", "select-subtitle-view-mode", "select-playback-speed",
    "btn-replay-cue", "btn-loop-set-a", "btn-loop-set-b", "btn-loop-toggle", "btn-loop-clear", "ab-loop-badge", "btn-add-bookmark",
    "visual-subtitle-timeline", "timeline-time-display", "btn-timeline-zoom-out", "timeline-zoom-level", "btn-timeline-zoom-in", "btn-toggle-timeline", "timeline-ruler", "timeline-track", "timeline-playhead",
    "subtab-saved-btn", "saved-tab-panel", "bookmark-list", "saved-phrase-list", "bookmark-count-badge", "btn-export-phrases-json", "btn-export-phrases-txt",
    "btn-undo-edit", "btn-redo-edit",
    "word-context-popover", "popover-word-text", "popover-close-btn", "popover-meaning-text", "popover-copy-btn", "popover-save-phrase-btn",
    "modal-translation-compare", "compare-modal-cue-tag", "compare-source-text", "compare-current-text", "compare-suggested-text", "btn-keep-current-translation", "btn-accept-new-translation", "btn-close-compare-modal",
    "command-palette-modal", "command-palette-input", "command-palette-list",
    "video-meta", "cue-count", "transcript-list", "search-transcript",
    "download-srt", "download-vtt", "export-mp4", "show-original", "font-size",
    "font-size-value", "background-opacity", "background-opacity-value",
    "job-progress", "job-status", "progress-title", "progress-description",
    "progress-percent", "progress-bar", "progress-step", "progress-segments",
    "progress-eta", "progress-updated", "job-error", "pause-job", "cancel-job", "retry-job",
    "export-progress", "export-progress-bar", "export-progress-text",
    "dubbing-panel", "dubbing-status", "dubbing-voice", "dubbing-rate",
    "dubbing-voice-volume", "dubbing-voice-volume-value", "dubbing-original-volume", "dubbing-original-volume-value", "dubbing-preserve-background",
    "dubbing-include-subtitles", "dubbing-mode", "dubbing-start", "dubbing-cancel",
    "dubbing-play", "dubbing-play-background", "dubbing-stop", "dubbing-download-video", "dubbing-download-subtitled",
    "dubbing-download-audio", "dubbing-progress", "dubbing-progress-bar",
    "dubbing-progress-text", "dubbing-error",
    "realtime-panel", "realtime-status", "realtime-hint", "realtime-source-language", "realtime-latency",
    "realtime-tts", "realtime-context", "realtime-start", "realtime-pause", "realtime-stop", "realtime-error",
    "history-list", "refresh-history", "show-deleted",
    "advanced-settings", "capabilities-summary", "glossary-form", "glossary-language", "glossary-source",
    "glossary-target", "glossary-protect", "glossary-list", "speaker-settings", "speaker-list",
  ].map((id) => [id, document.getElementById(id)]),
);

// Window YouTube API callback
window.onYouTubeIframeAPIReady = () => {
  if (state.pendingVideoId) createPlayer(state.pendingVideoId);
};

/* -----------------------------------------------------------------------------
   VIEW ROUTING & NAVIGATION
   ----------------------------------------------------------------------------- */
function switchView(viewId, updateHash = true) {
  if (!document.getElementById(viewId)) return;
  state.currentView = viewId;

  // Toggle active class on all view containers
  document.querySelectorAll(".view-container").forEach((container) => {
    container.classList.toggle("is-active", container.id === viewId);
  });

  // Update desktop sidebar navigation buttons
  document.querySelectorAll(".sidebar-nav .nav-item").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.view === viewId);
  });

  // Update mobile bottom navigation buttons
  document.querySelectorAll(".mobile-bottom-nav .mobile-nav-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.view === viewId);
  });

  // Update topbar breadcrumb
  const breadcrumb = document.getElementById("breadcrumb-current-view");
  if (breadcrumb) {
    breadcrumb.textContent = VIEW_TITLES[viewId] || "Trang";
  }

  // Update hash if requested
  if (updateHash) {
    const hash = viewId.replace("view-", "");
    history.replaceState(null, "", `#${hash}`);
  }

  // View specific callbacks
  if (viewId === "view-history") {
    state.historyMode = "active";
    if (elements["show-deleted"]) elements["show-deleted"].textContent = "Thùng rác";
    void loadHistory();
  } else if (viewId === "view-trash") {
    state.historyMode = "deleted";
    if (elements["show-deleted"]) elements["show-deleted"].textContent = "Phiên đang có";
    void loadHistory();
  } else if (viewId === "view-settings") {
    void refreshGlossary();
  } else if (viewId === "view-realtime") {
    startWaveformCanvas();
  }
}

// Navigation event listeners
document.querySelectorAll("[data-view]").forEach((trigger) => {
  trigger.addEventListener("click", () => {
    const targetView = trigger.dataset.view;
    if (targetView) switchView(targetView);
    // Close mobile drawer if open
    document.getElementById("app-sidebar")?.classList.remove("is-open");
  });
});

document.getElementById("brand-home-link")?.addEventListener("click", (e) => {
  e.preventDefault();
  switchView("view-home");
});

document.getElementById("trash-back-to-history-btn")?.addEventListener("click", () => {
  switchView("view-history");
});

document.getElementById("home-view-all-history-btn")?.addEventListener("click", () => {
  switchView("view-history");
});

// Mobile hamburger button
document.getElementById("mobile-menu-btn")?.addEventListener("click", () => {
  document.getElementById("app-sidebar")?.classList.toggle("is-open");
});

// Sidebar collapse system
const SIDEBAR_COLLAPSED_KEY = "vietsub-sidebar-collapsed";

function setSidebarCollapsed(collapsed) {
  const sidebar = document.getElementById("app-sidebar");
  const main = document.querySelector(".app-main-wrapper");
  const collapseBtn = document.getElementById("sidebar-collapse-btn");
  const topbarToggleBtn = document.getElementById("topbar-sidebar-toggle-btn");

  if (!sidebar || !main) return;

  sidebar.classList.toggle("is-collapsed", collapsed);
  main.classList.toggle("is-collapsed", collapsed);

  // Clear any inline styles so CSS classes have full deterministic control
  sidebar.style.width = "";
  main.style.marginLeft = "";

  const titleText = collapsed ? "Mở rộng thanh điều hướng (Ctrl + B)" : "Thu gọn thanh điều hướng (Ctrl + B)";
  if (collapseBtn) {
    collapseBtn.setAttribute("aria-label", titleText);
    collapseBtn.setAttribute("title", titleText);
    collapseBtn.classList.toggle("is-collapsed", collapsed);
  }
  if (topbarToggleBtn) {
    topbarToggleBtn.setAttribute("aria-label", titleText);
    topbarToggleBtn.setAttribute("title", titleText);
    topbarToggleBtn.classList.toggle("is-collapsed", collapsed);
  }

  try {
    localStorage.setItem(SIDEBAR_COLLAPSED_KEY, collapsed ? "true" : "false");
  } catch {}
}

function toggleSidebar() {
  const sidebar = document.getElementById("app-sidebar");
  const isCurrentlyCollapsed = sidebar?.classList.contains("is-collapsed");
  setSidebarCollapsed(!isCurrentlyCollapsed);
}

// Sidebar collapse & topbar toggle triggers
document.getElementById("sidebar-collapse-btn")?.addEventListener("click", (e) => {
  e.stopPropagation();
  toggleSidebar();
});

document.getElementById("topbar-sidebar-toggle-btn")?.addEventListener("click", (e) => {
  e.stopPropagation();
  toggleSidebar();
});

/* -----------------------------------------------------------------------------
   THEME SWITCHER SYSTEM (LIGHT DEFAULT, DARK, SYSTEM)
   ----------------------------------------------------------------------------- */
function applyTheme(theme) {
  state.theme = theme;
  localStorage.setItem(THEME_KEY, theme);

  let effectiveTheme = theme;
  if (theme === "system") {
    effectiveTheme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  document.documentElement.setAttribute("data-theme", effectiveTheme);

  // Update theme button states
  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.themeValue === theme);
  });
}

// System color scheme change listener
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
  if (state.theme === "system") {
    document.documentElement.setAttribute("data-theme", e.matches ? "dark" : "light");
  }
});

// Theme button event listeners
document.querySelectorAll(".theme-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    applyTheme(btn.dataset.themeValue || "light");
  });
});

/* -----------------------------------------------------------------------------
   TOAST NOTIFICATION SYSTEM
   ----------------------------------------------------------------------------- */
function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;

  const toast = document.createElement("div");
  toast.className = `toast-item ${type}`;

  const iconSvg = type === "success"
    ? `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.5" style="color: var(--success); flex-shrink: 0;"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" /><polyline points="22 4 12 14.01 9 11.01" /></svg>`
    : type === "error"
    ? `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.5" style="color: var(--danger); flex-shrink: 0;"><circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="12" /><line x1="12" y1="16" x2="12.01" y2="16" /></svg>`
    : `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.5" style="color: var(--primary); flex-shrink: 0;"><circle cx="12" cy="12" r="10" /><line x1="12" y1="16" x2="12" y2="12" /><line x1="12" y1="8" x2="12.01" y2="8" /></svg>`;

  toast.innerHTML = `
    ${iconSvg}
    <span style="flex: 1; line-height: 1.4;">${message}</span>
    <button type="button" style="background: transparent; border: none; color: var(--text-muted); padding: 2px; cursor: pointer;" aria-label="Đóng">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18" /><line x1="6" y1="6" x2="18" y2="18" /></svg>
    </button>
  `;

  toast.querySelector("button").addEventListener("click", () => toast.remove());
  container.appendChild(toast);

  window.setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(10px)";
    toast.style.transition = "all 200ms ease";
    window.setTimeout(() => toast.remove(), 200);
  }, 3500);
}

function showMessage(text, type = "error") {
  if (elements.message) {
    elements.message.hidden = false;
    elements.message.className = `message ${type === "success" ? "success" : ""}`;
    elements.message.textContent = text;
  }
  showToast(text, type);
}

/* -----------------------------------------------------------------------------
   HOME FLOW CHOICE CARDS & QUICK START
   ----------------------------------------------------------------------------- */
document.getElementById("choice-card-offline")?.addEventListener("click", () => {
  document.getElementById("choice-card-offline")?.classList.add("is-selected");
  document.getElementById("choice-card-live")?.classList.remove("is-selected");
  setTranslationFlow("offline");
  elements["video-url"]?.focus();
});

document.getElementById("choice-card-live")?.addEventListener("click", () => {
  document.getElementById("choice-card-live")?.classList.add("is-selected");
  document.getElementById("choice-card-offline")?.classList.remove("is-selected");
  switchView("view-realtime");
});

// URL input platform auto-detection badge
elements["video-url"].addEventListener("input", () => {
  updateProviderAvailability();
  detectUrlPlatform();
  saveFormDraft();
});

function detectUrlPlatform() {
  const url = elements["video-url"].value.trim();
  const badge = document.getElementById("detected-platform-badge");
  if (!badge) return;

  if (!url) {
    badge.classList.remove("is-visible");
    return;
  }

  try {
    const host = new URL(url).hostname.replace(/^www\./, "");
    let platform = "Video Link";
    if (host.includes("youtube.com") || host.includes("youtu.be")) platform = "YouTube";
    else if (host.includes("tiktok.com")) platform = "TikTok";
    else if (host.includes("douyin.com")) platform = "Douyin";
    else if (host.includes("facebook.com") || host.includes("fb.watch")) platform = "Facebook";
    else if (host.includes("bilibili.com")) platform = "Bilibili";
    else if (host.includes("vimeo.com")) platform = "Vimeo";
    else if (host.includes("twitter.com") || host.includes("x.com")) platform = "X / Twitter";

    badge.textContent = platform;
    badge.classList.add("is-visible");
  } catch {
    badge.classList.remove("is-visible");
  }
}

// Paste button
document.getElementById("paste-url-btn")?.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      elements["video-url"].value = text.trim();
      updateProviderAvailability();
      detectUrlPlatform();
      saveFormDraft();
      showToast("Đã dán liên kết từ bộ nhớ tạm", "success");
    }
  } catch {
    elements["video-url"].focus();
  }
});

for (const id of [
  "source-language", "target-language", "translation-provider", "quality-profile", "auto-transcribe",
  "dubbing-voice", "dubbing-rate", "dubbing-voice-volume", "dubbing-original-volume",
  "dubbing-preserve-background", "dubbing-include-subtitles", "dubbing-mode",
]) {
  if (elements[id]) {
    elements[id].addEventListener("change", saveFormDraft);
    elements[id].addEventListener("input", saveFormDraft);
  }
}

/* -----------------------------------------------------------------------------
   WORKSPACE SUB-TABS (UNDER VIDEO PLAYER)
   ----------------------------------------------------------------------------- */
document.querySelectorAll(".workspace-subtabs .subtab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".workspace-subtabs .subtab-btn").forEach((b) => b.classList.remove("is-active"));
    btn.classList.add("is-active");

    const targetId = btn.dataset.target;
    document.querySelectorAll(".subtab-content-panel").forEach((panel) => {
      panel.hidden = panel.id !== targetId;
    });
  });
});

// Voice selection cards
document.querySelectorAll(".voice-card").forEach((card) => {
  card.addEventListener("click", () => {
    document.querySelectorAll(".voice-card").forEach((c) => c.classList.remove("is-selected"));
    card.classList.add("is-selected");
    const voice = card.dataset.voice;
    if (voice && elements["dubbing-voice"]) {
      elements["dubbing-voice"].value = voice;
      saveFormDraft();
    }
  });
});

/* -----------------------------------------------------------------------------
   REALTIME AUDIO & WAVEFORM VISUALIZER
   ----------------------------------------------------------------------------- */
function startWaveformCanvas() {
  const canvas = document.getElementById("live-waveform-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  function renderWave() {
    canvas.width = canvas.parentElement?.clientWidth || 400;
    canvas.height = canvas.parentElement?.clientHeight || 54;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const isLive = state.realtime.active && !state.realtime.manuallyPaused;
    const baseAmp = isLive ? Math.max(12, Math.min(canvas.height / 2 - 4, state.realtime.rms * 180 + 12)) : 4;
    const time = Date.now() / 250;

    ctx.beginPath();
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = isLive ? "rgba(83, 101, 237, 0.85)" : "rgba(148, 163, 184, 0.35)";

    const midY = canvas.height / 2;
    for (let x = 0; x < canvas.width; x += 4) {
      const y = midY + Math.sin(x * 0.05 + time) * (isLive ? baseAmp * Math.sin(x * 0.02) : 2);
      if (x === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    if (state.currentView === "view-realtime") {
      state.realtime.animationFrameId = requestAnimationFrame(renderWave);
    }
  }

  if (state.realtime.animationFrameId) cancelAnimationFrame(state.realtime.animationFrameId);
  renderWave();
}

/* -----------------------------------------------------------------------------
   REALTIME EVENT LISTENERS
   ----------------------------------------------------------------------------- */
elements["realtime-start"].addEventListener("click", () => void startRealtime());
elements["realtime-pause"].addEventListener("click", () => {
  state.realtime.manuallyPaused = !state.realtime.manuallyPaused;
  syncRealtimeWithPlayer();
  renderRealtimeControls();
});
elements["realtime-stop"].addEventListener("click", stopRealtime);
elements["html5-player"].addEventListener("play", syncRealtimeWithPlayer);
elements["html5-player"].addEventListener("pause", syncRealtimeWithPlayer);
elements["html5-player"].addEventListener("seeking", () => {
  if (state.realtime.active) sendRealtime({ type: "seek", position: elements["html5-player"].currentTime });
});
elements["realtime-tts-player"].addEventListener("ended", () => {
  state.realtime.ttsPlaying = false;
  void playNextRealtimeTts();
});

function setTranslationFlow(flow) {
  const isLive = flow === "live";
  elements["translation-form"].hidden = isLive;
  elements["live-translation-form"].hidden = !isLive;
  elements["flow-offline"].classList.toggle("is-active", !isLive);
  elements["flow-live"].classList.toggle("is-active", isLive);
  elements["flow-offline"].setAttribute("aria-selected", String(!isLive));
  elements["flow-live"].setAttribute("aria-selected", String(isLive));
}

elements["flow-offline"].addEventListener("click", () => setTranslationFlow("offline"));
elements["flow-live"].addEventListener("click", () => setTranslationFlow("live"));

elements["live-translation-form"].addEventListener("submit", (event) => {
  event.preventDefault();
  void startServerRealtime();
});

elements["translation-form"].addEventListener("submit", async (event) => {
  event.preventDefault();
  saveFormDraft();
  setLoading(true);
  showMessage("Đã tạo phiên. Bạn có thể rời trang; tiến trình vẫn được lưu tự động.", "success");
  try {
    const payload = await fetchJson("/api/v1/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        video_url: elements["video-url"].value.trim(),
        source_language: elements["source-language"].value,
        target_language: elements["target-language"].value,
        translation_provider: elements["translation-provider"].value,
        quality_profile: elements["quality-profile"].value,
        auto_transcribe: elements["auto-transcribe"].checked,
      }),
    });
    // Switch to video workspace view immediately
    switchView("view-video");
    const selectedJob = await selectJob(payload.job_id, true);
    if (!selectedJob) return;
    showMessage(
      payload.reused
        ? `Đã mở lại phiên ${platformLabel(selectedJob.source_platform)} · ID ${selectedJob.video_id}; không chạy lại các phần đã hoàn thành.`
        : "Pipeline đã bắt đầu. Phụ đề sẽ xuất hiện dần khi xử lý.",
      "success",
    );
  } catch (error) {
    showMessage(error.message || "Không thể tạo phiên dịch.");
  } finally {
    setLoading(false);
  }
});

elements["pause-job"].addEventListener("click", async () => {
  const jobId = state.currentJob?.id;
  const selection = state.selectionVersion;
  if (!jobId) return;
  try {
    await fetchJson(`/api/v1/jobs/${jobId}/pause`, { method: "POST" });
    await refreshCurrentJob(jobId, selection);
  } catch (error) {
    showMessage(error.message);
  }
});

elements["cancel-job"].addEventListener("click", async () => {
  const jobId = state.currentJob?.id;
  const selection = state.selectionVersion;
  if (!jobId) return;
  try {
    await fetchJson(`/api/v1/jobs/${jobId}/cancel`, { method: "POST" });
    await refreshCurrentJob(jobId, selection);
  } catch (error) {
    showMessage(error.message);
  }
});

elements["retry-job"].addEventListener("click", async () => {
  const jobId = state.currentJob?.id;
  if (!jobId) return;
  try {
    await fetchJson(`/api/v1/jobs/${jobId}/resume`, { method: "POST" });
    await selectJob(jobId, false);
  } catch (error) {
    showMessage(error.message);
  }
});

elements["refresh-history"].addEventListener("click", loadHistory);

elements["show-deleted"].addEventListener("click", () => {
  state.historyMode = state.historyMode === "active" ? "deleted" : "active";
  elements["show-deleted"].textContent = state.historyMode === "active" ? "Thùng rác" : "Phiên đang có";
  void loadHistory();
});

elements["history-list"].addEventListener("click", (event) => {
  const actionButton = event.target.closest("button[data-job-action]");
  if (actionButton) {
    void changeJobArchive(actionButton.dataset.jobId, actionButton.dataset.jobAction);
    return;
  }
  const button = event.target.closest("button[data-job-id]");
  if (button) {
    switchView("view-video");
    void selectJob(button.dataset.jobId, true).catch((error) => showMessage(error.message));
  }
});

// Home recent sessions delegation
document.getElementById("home-recent-sessions-list")?.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-job-id]");
  if (button) {
    switchView("view-video");
    void selectJob(button.dataset.jobId, true).catch((error) => showMessage(error.message));
  }
});

elements["download-srt"].addEventListener("click", () => downloadSubtitle("srt"));
elements["download-vtt"].addEventListener("click", () => downloadSubtitle("vtt"));

elements["export-mp4"].addEventListener("click", async () => {
  const job = state.currentJob;
  const selection = state.selectionVersion;
  if (!job) return;
  if (job.export_status === "COMPLETED") {
    window.location.assign(job.download_urls.mp4);
    return;
  }
  elements["export-mp4"].disabled = true;
  try {
    const stylePayload = {
      preset: state.subtitlePreset || "classic-cinema",
      fontSize: elements["font-size"]?.value ? Number(elements["font-size"].value) : 18,
      fontFamily: elements["font-family-select"]?.value || "Inter",
      position: elements["subtitle-position-select"]?.value || "bottom",
      primaryColor: elements["subtitle-color-picker"]?.value || "#ffffff",
      bgOpacity: elements["background-opacity"]?.value ? Number(elements["background-opacity"].value) : 65,
    };
    const updated = await fetchJson(`/api/v1/jobs/${job.id}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(stylePayload),
    });
    if (!isActiveSelection(job.id, selection)) return;
    state.currentJob = updated;
    applyJob(updated);
    watchJob(job.id, selection);
  } catch (error) {
    showMessage(error.message || "Không thể bắt đầu xuất video.");
    elements["export-mp4"].disabled = false;
  }
});

elements["dubbing-start"].addEventListener("click", async () => {
  const job = state.currentJob;
  const selection = state.selectionVersion;
  if (!job || job.status !== "COMPLETED") return;
  const dubbing = job.dubbing;
  if (dubbing?.status === "COMPLETED") {
    await playDubbing(job);
    return;
  }
  elements["dubbing-start"].disabled = true;
  try {
    const result = await fetchJson(`/api/v1/jobs/${job.id}/dubbing`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        voice: elements["dubbing-voice"].value,
        rate: Number(elements["dubbing-rate"].value),
        voice_volume: Number(elements["dubbing-voice-volume"].value),
        preserve_background: elements["dubbing-preserve-background"].checked,
        original_voice_volume: Number(elements["dubbing-original-volume"].value),
        include_subtitles: elements["dubbing-include-subtitles"].checked,
        mode: elements["dubbing-mode"].value,
      }),
    });
    if (!isActiveSelection(job.id, selection)) return;
    showMessage(result.reused ? "Đã mở lại bản lồng tiếng đã có trong bộ nhớ đệm." : "Đã bắt đầu lồng tiếng Việt AI.", "success");
    await refreshCurrentJob(job.id, selection);
    watchJob(job.id, selection);
  } catch (error) {
    showMessage(error.message || "Không thể bắt đầu lồng tiếng.");
  } finally {
    if (isActiveSelection(job.id, selection)) elements["dubbing-start"].disabled = false;
  }
});

elements["dubbing-cancel"].addEventListener("click", async () => {
  const job = state.currentJob;
  const dubbing = job?.dubbing;
  if (!job || !dubbing) return;
  try {
    await fetchJson(`/api/v1/dubbing/${dubbing.id}/cancel`, { method: "POST" });
    await refreshCurrentJob(job.id);
  } catch (error) {
    showMessage(error.message || "Không thể hủy lồng tiếng.");
  }
});

elements["dubbing-play"].addEventListener("click", () => {
  if (state.currentJob) void playDubbing(state.currentJob, false);
});

elements["dubbing-play-background"].addEventListener("click", async () => {
  const job = state.currentJob;
  const dubbing = job?.dubbing;
  if (!job || !dubbing) return;
  if (state.dubbingPlaybackMode) stopDubbingPlayback();
  elements["dubbing-play-background"].disabled = true;
  try {
    const result = await fetchJson(`/api/v1/jobs/${job.id}/dubbing`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        voice: dubbing.voice,
        rate: dubbing.rate,
        voice_volume: dubbing.voice_volume,
        preserve_background: true,
        original_voice_volume: (Number(dubbing.original_voice_volume || 0) > 0 && Number(dubbing.original_voice_volume || 0) <= 0.2)
          ? 0.60
          : (Number(dubbing.original_voice_volume || 0) || 0.60),
        include_subtitles: dubbing.include_subtitles,
        mode: "background_only",
      }),
    });
    const refreshed = await refreshCurrentJob(job.id);
    if (result.reused && refreshed?.dubbing?.mode === "background_only" && refreshed.dubbing.render_status === "COMPLETED") {
      await playDubbing(refreshed, true);
      return;
    }
    showMessage("Đang chuẩn bị bản giảm giọng gốc; các đoạn giọng Việt sẽ dùng lại cache.", "success");
    watchJob(job.id);
  } catch (error) {
    showMessage(error.message || "Không thể chuẩn bị bản âm nền + Việt.");
  } finally {
    elements["dubbing-play-background"].disabled = false;
  }
});

elements["dubbing-stop"].addEventListener("click", stopDubbingPlayback);

function updateDubbingVolumeReadouts() {
  elements["dubbing-voice-volume-value"].textContent = `${Math.round(Number(elements["dubbing-voice-volume"].value) * 100)}%`;
  elements["dubbing-original-volume-value"].textContent = `${Math.round(Number(elements["dubbing-original-volume"].value) * 100)}%`;
}

function applySourceVolume() {
  const dubbing = state.currentJob?.dubbing;
  const requested = Math.max(0, Math.min(1, Number(elements["dubbing-original-volume"].value)));
  if (state.dubbingPlaybackMode === "background") {
    elements["html5-player"].volume = requested;
    return;
  }
  if (state.dubbingPlaybackMode === "original" && dubbing?.preserve_background) {
    state.player?.setVolume?.(Math.round(requested * 100));
    if (!elements["html5-player"].hidden) elements["html5-player"].volume = requested;
  }
}

elements["dubbing-voice-volume"].addEventListener("input", updateDubbingVolumeReadouts);
elements["dubbing-original-volume"].addEventListener("input", () => {
  updateDubbingVolumeReadouts();
  applySourceVolume();
});

elements["html5-player"].addEventListener("pause", () => {
  if (state.dubbingPlaybackMode === "original") elements["dubbing-audio-player"].pause();
});

elements["dubbing-download-video"].addEventListener("click", async () => {
  const job = state.currentJob;
  const dubbing = job?.dubbing;
  if (!job || !dubbing) return;
  if (dubbing.render_status === "COMPLETED") {
    window.location.assign(dubbing.download_urls.video);
    return;
  }
  elements["dubbing-download-video"].disabled = true;
  try {
    await fetchJson(`/api/v1/dubbing/${dubbing.id}/export`, { method: "POST" });
    await refreshCurrentJob(job.id);
    watchJob(job.id);
  } catch (error) {
    showMessage(error.message || "Không thể bắt đầu tạo video tải về.");
  } finally {
    elements["dubbing-download-video"].disabled = false;
  }
});

/* -----------------------------------------------------------------------------
   SUBTITLE STYLE STUDIO & PRESET ENGINE
   ----------------------------------------------------------------------------- */
const SUBTITLE_PRESETS = {
  classic_cinema: {
    fontFamily: "Georgia, serif, var(--font-sans)",
    fontSize: "32",
    opacity: "75",
    color: "#FACC15",
    position: "bottom",
  },
  clean_minimal: {
    fontFamily: "var(--font-sans)",
    fontSize: "28",
    opacity: "45",
    color: "#FFFFFF",
    position: "bottom",
  },
  youtube: {
    fontFamily: "'Roboto', var(--font-sans)",
    fontSize: "30",
    opacity: "85",
    color: "#FFFFFF",
    position: "bottom",
  },
  creator_bold: {
    fontFamily: "var(--font-sans)",
    fontSize: "34",
    opacity: "80",
    color: "#10B981",
    position: "bottom",
  },
  bilingual: {
    fontFamily: "var(--font-sans)",
    fontSize: "30",
    opacity: "70",
    color: "#FACC15",
    position: "bottom",
  },
  shorts: {
    fontFamily: "var(--font-sans)",
    fontSize: "38",
    opacity: "85",
    color: "#FFFFFF",
    position: "shorts",
  },
};

function applySubtitlePreset(presetKey) {
  const preset = SUBTITLE_PRESETS[presetKey];
  if (!preset) return;
  state.subtitlePreset = presetKey;
  localStorage.setItem("vietsub-subtitle-preset", presetKey);

  document.querySelectorAll(".preset-pill-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.preset === presetKey);
  });

  const overlay = elements["subtitle-overlay"];
  if (overlay) {
    overlay.dataset.preset = presetKey;
    overlay.dataset.position = preset.position;
  }

  if (elements["font-size"]) {
    elements["font-size"].value = preset.fontSize;
    elements["font-size-value"].value = `${preset.fontSize}px`;
    document.documentElement.style.setProperty("--subtitle-size", `${preset.fontSize}px`);
    localStorage.setItem("vietsub-font-size", preset.fontSize);
  }
  if (elements["background-opacity"]) {
    elements["background-opacity"].value = preset.opacity;
    elements["background-opacity-value"].value = `${preset.opacity}%`;
    document.documentElement.style.setProperty("--subtitle-opacity", Number(preset.opacity) / 100);
    localStorage.setItem("vietsub-opacity", preset.opacity);
  }
  const fontSelect = document.getElementById("subtitle-font-family");
  if (fontSelect) fontSelect.value = preset.fontFamily;
  const posSelect = document.getElementById("subtitle-position");
  if (posSelect) posSelect.value = preset.position;
  const colorInput = document.getElementById("subtitle-text-color");
  if (colorInput) colorInput.value = preset.color;
}

// Preset pills click listener
document.querySelectorAll(".preset-pill-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    applySubtitlePreset(btn.dataset.preset);
    showToast(`Đã áp dụng mẫu: ${btn.textContent.trim()}`, "success");
  });
});

document.getElementById("reset-subtitle-style-btn")?.addEventListener("click", () => {
  applySubtitlePreset("classic_cinema");
  showToast("Đã khôi phục kiểu phụ đề mặc định", "info");
});

document.getElementById("subtitle-font-family")?.addEventListener("change", (e) => {
  const font = e.target.value;
  document.documentElement.style.setProperty("--subtitle-font", font);
  if (elements["subtitle-overlay"]) elements["subtitle-overlay"].style.fontFamily = font;
  localStorage.setItem("vietsub-font-family", font);
});

document.getElementById("subtitle-position")?.addEventListener("change", (e) => {
  const pos = e.target.value;
  if (elements["subtitle-overlay"]) elements["subtitle-overlay"].dataset.position = pos;
  localStorage.setItem("vietsub-position", pos);
});

document.getElementById("subtitle-text-color")?.addEventListener("input", (e) => {
  const color = e.target.value;
  if (elements["subtitle-vi"]) elements["subtitle-vi"].style.color = color;
  localStorage.setItem("vietsub-color", color);
});

/* -----------------------------------------------------------------------------
   SUBTITLE PANEL V3 ACTIONS & AUTO-FOLLOW
   ----------------------------------------------------------------------------- */
document.querySelectorAll(".cue-filter-pill").forEach((pill) => {
  pill.addEventListener("click", () => {
    document.querySelectorAll(".cue-filter-pill").forEach((p) => p.classList.remove("is-active"));
    pill.classList.add("is-active");
    state.cueFilter = pill.dataset.filter || "all";
    filterTranscript();
  });
});

document.getElementById("toggle-auto-follow-btn")?.addEventListener("click", () => {
  state.autoFollowCue = !state.autoFollowCue;
  state.autoFollowPaused = false;
  const btn = document.getElementById("toggle-auto-follow-btn");
  if (btn) {
    btn.classList.toggle("is-active", state.autoFollowCue);
    btn.textContent = state.autoFollowCue ? "Cuộn: BẬT" : "Cuộn: TẮT";
  }
  showToast(state.autoFollowCue ? "Tự động cuộn theo video: BẬT" : "Tự động cuộn theo video: TẮT", "info");
});

document.getElementById("jump-to-active-cue-btn")?.addEventListener("click", () => {
  state.autoFollowPaused = false;
  const btn = document.getElementById("toggle-auto-follow-btn");
  if (btn && state.autoFollowCue) btn.textContent = "Cuộn: BẬT";
  const activeRow = document.querySelector(`.cue-item-card[data-cue-index="${state.activeCueIndex}"], .cue-row[data-cue-index="${state.activeCueIndex}"]`);
  if (activeRow) {
    scrollCueRowIntoView(activeRow, "center");
  } else {
    showToast("Chưa có câu nào đang phát tại thời điểm này", "info");
  }
});

document.getElementById("copy-transcript-btn")?.addEventListener("click", async () => {
  if (!state.cues.length) {
    showToast("Chưa có phụ đề để sao chép", "error");
    return;
  }
  const showOrig = elements["show-original"]?.checked;
  const text = state.cues.map((c) => {
    const time = toClock(c.start);
    return showOrig
      ? `[${time}] ${c.original_text}\n-> ${c.translated_text || "(chưa dịch)"}`
      : `[${time}] ${c.translated_text || "(chưa dịch)"}`;
  }).join("\n\n");
  try {
    await navigator.clipboard.writeText(text);
    showToast("Đã sao chép toàn bộ phụ đề vào bộ nhớ tạm", "success");
  } catch {
    showToast("Không thể truy cập clipboard", "error");
  }
});

elements["transcript-list"].addEventListener("wheel", () => {
  if (state.autoFollowCue && !state.autoFollowPaused) {
    state.autoFollowPaused = true;
    const btn = document.getElementById("toggle-auto-follow-btn");
    if (btn) btn.textContent = "Cuộn: Tạm dừng";
    if (state.autoFollowResumeTimer) clearTimeout(state.autoFollowResumeTimer);
    state.autoFollowResumeTimer = setTimeout(() => {
      state.autoFollowPaused = false;
      if (btn && state.autoFollowCue) btn.textContent = "Cuộn: BẬT";
    }, 6000);
  }
});

elements["search-transcript"].addEventListener("input", filterTranscript);

elements["show-original"].addEventListener("change", () => {
  localStorage.setItem("vietsub-show-original", String(elements["show-original"].checked));
  elements["subtitle-original"].hidden = !elements["show-original"].checked;
  document.querySelectorAll(".cue-original-text, .cue-original").forEach((node) => {
    node.hidden = !elements["show-original"].checked;
  });
});

elements["font-size"].addEventListener("input", () => {
  const value = `${elements["font-size"].value}px`;
  document.documentElement.style.setProperty("--subtitle-size", value);
  elements["font-size-value"].value = value;
  localStorage.setItem("vietsub-font-size", elements["font-size"].value);
});

elements["background-opacity"].addEventListener("input", () => {
  const rawValue = elements["background-opacity"].value;
  document.documentElement.style.setProperty("--subtitle-opacity", Number(rawValue) / 100);
  elements["background-opacity-value"].value = `${rawValue}%`;
  localStorage.setItem("vietsub-opacity", rawValue);
});

/* -----------------------------------------------------------------------------
   CONTRACT CRITICAL FUNCTIONS (DO NOT MODIFY ORDER / SIGNATURES)
   ----------------------------------------------------------------------------- */
async function selectJob(jobId, scrollToProgress = false) {
  const selection = ++state.selectionVersion;
  const selectedJobId = String(jobId);
  closeUpdates();
  localStorage.setItem("vietsub-active-job", selectedJobId);
  const job = await fetchJson(`/api/v1/jobs/${selectedJobId}`);
  if (state.selectionVersion !== selection) return null;
  if (state.currentJob?.id !== job.id) {
    state.undoStack = [];
    state.redoStack = [];
    state._pendingCompareCue = null;
    state._newSuggestedTranslation = null;
    elements["modal-translation-compare"].hidden = true;
    updateUndoRedoUI();
  }
  state.currentJob = job;
  populateFormFromJob(job);
  state.cueRequestVersion += 1;
  state.cues = [];
  state.filteredCues = [];
  state.activeCueIndex = -1;
  elements["search-transcript"].value = "";
  applyJob(job);
  await refreshCues(selectedJobId, selection);
  if (!isActiveSelection(selectedJobId, selection)) return null;
  void loadBookmarks(selectedJobId);
  checkResumePlaybackPosition(selectedJobId);
  if (["QUEUED", "RUNNING", "CANCELLING"].includes(job.status)
    || ["QUEUED", "RUNNING"].includes(job.export_status)
    || ["QUEUED", "RUNNING"].includes(job.dubbing?.status)) {
    watchJob(selectedJobId, selection);
  }
  if (!isActiveSelection(selectedJobId, selection)) return null;
  if (scrollToProgress) {
    elements["job-progress"].scrollIntoView({ behavior: "smooth", block: "center" });
  }
  return job;
}

function isActiveSelection(jobId, selection) {
  return state.selectionVersion === selection && state.currentJob?.id === jobId;
}

function watchJob(jobId, selection = state.selectionVersion) {
  if (!isActiveSelection(jobId, selection)) return;
  closeUpdates();
  const source = new EventSource(`/api/v1/jobs/${jobId}/events`);
  state.eventSource = source;
  source.addEventListener("job", (event) => {
    if (state.eventSource !== source || !isActiveSelection(jobId, selection)) return;
    let job;
    try {
      job = JSON.parse(event.data);
    } catch {
      return;
    }
    if (job.id !== jobId) return;
    state.currentJob = job;
    applyJob(job);
    scheduleCueRefresh(jobId, selection);
    if (isFullyTerminal(job)) {
      closeUpdates();
      loadHistory();
    }
  });
  source.onerror = () => {
    source.close();
    if (state.eventSource !== source || !isActiveSelection(jobId, selection)) return;
    state.eventSource = null;
    schedulePoll(jobId, selection);
  };
}

function schedulePoll(jobId, selection = state.selectionVersion) {
  if (!isActiveSelection(jobId, selection)) return;
  if (state.pollTimer) window.clearTimeout(state.pollTimer);
  state.pollTimer = window.setTimeout(async () => {
    state.pollTimer = null;
    try {
      const job = await fetchJson(`/api/v1/jobs/${jobId}`);
      if (!isActiveSelection(jobId, selection) || job.id !== jobId) return;
      state.currentJob = job;
      applyJob(job);
      scheduleCueRefresh(jobId, selection);
      if (!isFullyTerminal(job)) schedulePoll(jobId, selection);
      else loadHistory();
    } catch {
      schedulePoll(jobId, selection);
    }
  }, 1800);
}

function closeUpdates() {
  if (state.eventSource) state.eventSource.close();
  state.eventSource = null;
  if (state.pollTimer) window.clearTimeout(state.pollTimer);
  state.pollTimer = null;
  if (state.cueRefreshTimer) window.clearTimeout(state.cueRefreshTimer);
  state.cueRefreshTimer = null;
}

function isFullyTerminal(job) {
  return ["COMPLETED", "FAILED", "CANCELLED"].includes(job.status)
    && ["NOT_STARTED", "COMPLETED", "FAILED"].includes(job.export_status)
    && ["NOT_STARTED", "COMPLETED", "FAILED"].includes(job.preview_status)
    && (!job.dubbing || (["COMPLETED", "FAILED", "CANCELLED"].includes(job.dubbing.status)
      && !["QUEUED", "RUNNING"].includes(job.dubbing.render_status)));
}

async function refreshCurrentJob(jobId = state.currentJob?.id, selection = state.selectionVersion) {
  if (!jobId) return null;
  const job = await fetchJson(`/api/v1/jobs/${jobId}`);
  if (!isActiveSelection(jobId, selection) || job.id !== jobId) return null;
  state.currentJob = job;
  applyJob(job);
  return job;
}

async function resumeAfterServerRestart(job) {
  if (!job) return;
  const selection = state.selectionVersion;
  try {
    if (job.status === "PAUSED" && job.error_code === "server_restarted") {
      await fetchJson(`/api/v1/jobs/${job.id}/resume`, { method: "POST" });
      await refreshCurrentJob(job.id, selection);
      watchJob(job.id, selection);
      showMessage("Đã tự tiếp tục phiên dịch bị gián đoạn khi máy chủ cập nhật.", "success");
      return;
    }
    const dubbing = job.dubbing;
    if (job.status === "COMPLETED" && dubbing?.status === "FAILED" && dubbing.error_code === "server_restarted") {
      await fetchJson(`/api/v1/jobs/${job.id}/dubbing`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          voice: dubbing.voice,
          rate: dubbing.rate,
          voice_volume: dubbing.voice_volume,
          preserve_background: dubbing.preserve_background,
          original_voice_volume: dubbing.original_voice_volume,
          include_subtitles: dubbing.include_subtitles,
          mode: dubbing.mode,
        }),
      });
      await refreshCurrentJob(job.id, selection);
      watchJob(job.id, selection);
      showMessage("Đã tự tiếp tục lồng tiếng sau khi máy chủ cập nhật; các đoạn đã tạo sẽ dùng cache.", "success");
    }
  } catch (error) {
    console.warn("Không thể tự tiếp tục phiên sau khi khởi động lại", error);
  }
}

function updateStepperPipeline(step, status, progress = 0) {
  const steps = ["step-node-1", "step-node-2", "step-node-3", "step-node-4", "step-node-5"];
  steps.forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.classList.remove("is-active", "is-completed");
    }
  });

  const stepOrder = {
    VALIDATING_SOURCE: 1,
    FETCHING_TRANSCRIPT: 2,
    TRANSCRIBING: 2,
    TRANSLATING: 3,
    POST_PROCESSING: 4,
    COMPLETED: 5,
  };

  const failedStep = Number(progress) >= 92 ? 4 : (Number(progress) >= 55 ? 3 : (Number(progress) >= 20 ? 2 : 1));
  const currentStepNum = status === "FAILED"
    ? failedStep
    : (stepOrder[step] || (status === "COMPLETED" ? 5 : 1));
  for (let i = 1; i <= 5; i++) {
    const node = document.getElementById(`step-node-${i}`);
    if (!node) continue;
    if (i < currentStepNum || status === "COMPLETED") {
      node.classList.add("is-completed");
    } else if (i === currentStepNum) {
      node.classList.add("is-active");
    }
  }
}

function applyJob(job) {
  if (state.currentJob?.id !== job.id) return;
  elements["job-progress"].hidden = false;
  const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
  elements["job-status"].textContent = STATUS_LABELS[job.status] || job.status;
  elements["job-status"].dataset.status = job.status;
  elements["progress-title"].textContent = STEP_LABELS[job.step] || job.step;
  elements["progress-description"].textContent = progressDescription(job);
  elements["progress-percent"].textContent = `${Math.round(progress)}%`;
  elements["progress-bar"].style.width = `${progress}%`;
  elements["progress-bar"].parentElement.setAttribute("aria-valuenow", String(Math.round(progress)));
  elements["progress-step"].textContent = STEP_LABELS[job.step] || job.step;
  elements["progress-segments"].textContent = `${job.completed_segments || 0} / ${job.total_segments || 0}`;
  elements["progress-eta"].textContent = formatEta(job.eta_seconds, job.status);
  elements["progress-updated"].textContent = formatTime(job.updated_at);
  elements["cancel-job"].hidden = !["QUEUED", "RUNNING", "CANCELLING"].includes(job.status);
  elements["cancel-job"].disabled = job.status === "CANCELLING";
  elements["pause-job"].hidden = !["QUEUED", "RUNNING"].includes(job.status);
  elements["retry-job"].hidden = !["FAILED", "PAUSED", "CANCELLED"].includes(job.status);

  // Update visual stepper pipeline
  updateStepperPipeline(job.step, job.status, progress);

  // Update active job indicator in sidebar
  const activeJobIndicator = document.getElementById("active-job-indicator");
  if (activeJobIndicator) {
    activeJobIndicator.hidden = !["QUEUED", "RUNNING"].includes(job.status);
  }

  const hasError = Boolean(job.error_message) && job.status !== "COMPLETED";
  elements["job-error"].hidden = !hasError;
  if (hasError) {
    const isTransFail = ["translation_failed", "translation_rate_limited"].includes(job.error_code) || (job.error_message && job.error_message.includes("dịch"));
    const friendlyTitle = isTransFail
      ? "Sự cố trong quá trình dịch thuật"
      : (job.error_code === "subtitle_mapping_incomplete"
        ? "Chưa thể hoàn tất các mốc phụ đề"
        : job.error_code === "source_has_no_caption_api"
        ? "Video không có sẵn phụ đề API"
        : (job.error_code === "audio_transcription_failed"
          ? "Không thể nhận dạng giọng nói từ audio"
          : "Đã xảy ra sự cố trong quá trình xử lý"));

    const translationReason = [
      job.error_details?.reason || "",
      ...(Array.isArray(job.error_details?.diagnostics) ? job.error_details.diagnostics : []),
    ].join(" ");
    const isGoogleRateLimited = /too many requests|rate limit|\b429\b/i.test(translationReason);
    const isNetworkBlocked = /winerror 10013|forbidden by its access permissions|err_network_access_denied/i.test(translationReason);
    const friendlyExplanation = isNetworkBlocked
      ? "Môi trường chạy đang chặn kết nối tới nguồn video. Hãy khởi động app bằng start.ps1 trong PowerShell thông thường rồi thử lại; phiên và liên kết video vẫn được giữ."
      : (isTransFail && isGoogleRateLimited
      ? "Bộ dịch đã hết hạn mức. Transcript và phần đã dịch vẫn được giữ. Chọn Tự động để sử dụng bộ dịch dự phòng; nếu tất cả đều lỗi, kiểm tra trạng thái bộ dịch trong Cài đặt trước khi tiếp tục từ checkpoint."
      : (isTransFail
        ? "Bộ máy dịch gặp sự cố tạm thời. Transcript và các câu đã dịch trước đó vẫn được lưu để tiếp tục từ checkpoint."
        : job.error_message));
    const preservedTranscriptMessage = isNetworkBlocked
      ? "Audio chưa tải được do quyền truy cập mạng; phiên và liên kết video vẫn được giữ để thử lại."
      : `Transcript đã lưu ${job.total_segments || 0} câu; bản dịch đã lưu ${job.completed_segments || 0} / ${job.total_segments || 0} câu.`;

    elements["job-error"].innerHTML = `
      <div class="friendly-error-card">
        <div class="error-diagnosis-header">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
          <strong>${friendlyTitle}</strong>
          ${job.error_code ? `<span class="status-badge" style="background: rgba(220, 38, 38, 0.15); color: var(--danger); font-size: 0.72rem;">Mã: ${job.error_code}</span>` : ""}
        </div>
        <p class="error-diagnosis-body">${friendlyExplanation}</p>
        <div class="error-preservation-notice">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg>
          <span>${preservedTranscriptMessage}</span>
        </div>
        <div class="error-recovery-actions">
          <button id="error-quick-retry-btn" class="btn btn-primary btn-xs" type="button">Tiếp tục từ checkpoint</button>
        </div>
      </div>
    `;

    document.getElementById("error-quick-retry-btn")?.addEventListener("click", () => {
      elements["retry-job"].click();
    });

  }

  renderSourcePlayer(job);
  const platform = platformLabel(job.source_platform);
  const sourceLabel = job.source_kind === "whisper" ? `Whisper từ audio · ${platform}` : "Caption YouTube";
  elements["video-meta"].textContent = job.source_language
    ? `${sourceLabel} · ${job.source_language_name || job.source_language} · ${providerLabel(job.provider_used || job.provider_requested)}`
    : `${platform} · ${job.title || job.video_id}`;

  const completed = job.status === "COMPLETED";
  elements["download-srt"].disabled = !completed;
  elements["download-vtt"].disabled = !completed;
  elements["export-mp4"].disabled = !completed || ["QUEUED", "RUNNING"].includes(job.export_status);
  elements["export-mp4"].textContent = job.export_status === "COMPLETED" ? "Tải MP4" : "Xuất MP4";
  renderMediaProgress(job);
  renderDubbing(job);
}

function renderDubbing(job) {
  const completed = job.status === "COMPLETED";
  const dubbing = job.dubbing;
  elements["dubbing-panel"].hidden = !completed;
  if (!completed) return;
  const active = ["QUEUED", "RUNNING"].includes(dubbing?.status);
  const done = dubbing?.status === "COMPLETED";
  const failed = ["FAILED", "CANCELLED"].includes(dubbing?.status);
  const renderActive = ["QUEUED", "RUNNING"].includes(dubbing?.render_status);
  const renderDone = dubbing?.render_status === "COMPLETED";
  const renderFailed = dubbing?.render_status === "FAILED";
  elements["dubbing-status"].textContent = dubbing ? (DUBBING_STAGE_LABELS[dubbing.stage] || dubbing.status) : "Sẵn sàng";
  elements["dubbing-start"].disabled = active;
  elements["dubbing-start"].textContent = done ? "Phát bản lồng tiếng" : (active ? "Đang lồng tiếng…" : "Tạo lồng tiếng");
  elements["dubbing-cancel"].hidden = !active;
  elements["dubbing-progress"].hidden = !dubbing || (!active && !failed && !renderActive && !renderFailed);
  elements["dubbing-error"].hidden = !failed && !renderFailed;
  if (dubbing) {
    const progress = Math.round(Number(dubbing.progress) || 0);
    elements["dubbing-progress-bar"].style.width = `${progress}%`;
    elements["dubbing-progress-text"].textContent = active
      ? `${DUBBING_STAGE_LABELS[dubbing.stage] || dubbing.stage} · ${progress}% · ${dubbing.completed_segments || 0}/${dubbing.total_segments || 0} đoạn`
      : `Lồng tiếng dừng ở ${progress}%`;
    if (failed) elements["dubbing-error"].textContent = `${dubbing.error_message || "Không thể hoàn tất lồng tiếng."}${dubbing.error_code ? ` · Mã: ${dubbing.error_code}` : ""}`;
  }
  elements["dubbing-download-video"].hidden = !done;
  elements["dubbing-download-video"].disabled = renderActive;
  elements["dubbing-download-video"].textContent = renderDone ? "Tải video" : (renderActive ? "Đang tạo video…" : "Tạo video tải về");
  elements["dubbing-download-subtitled"].hidden = !renderDone;
  if (renderDone) elements["dubbing-download-subtitled"].href = dubbing.download_urls.subtitled;
  elements["dubbing-download-audio"].hidden = !done;
  if (done) elements["dubbing-download-audio"].href = dubbing.download_urls.audio;
  if (renderActive) {
    elements["dubbing-progress-bar"].style.width = `${Math.round(dubbing.render_progress || 0)}%`;
    elements["dubbing-progress-text"].textContent = `Đang tạo video tải về · ${Math.round(dubbing.render_progress || 0)}%`;
  }
  if (renderFailed) elements["dubbing-error"].textContent = `Không thể tạo video tải về: ${dubbing.render_error || "Lỗi không xác định"}`;
  elements["dubbing-play"].hidden = !done;
  elements["dubbing-play-background"].hidden = !done;
  elements["dubbing-stop"].hidden = !done || !state.dubbingPlaybackMode;
  elements["dubbing-play-background"].disabled = renderActive;
  elements["dubbing-play-background"].textContent = (dubbing && dubbing.mode === "background_only" && renderDone)
    ? "Phát âm nền + Việt"
    : (renderActive ? "Đang chuẩn bị âm nền…" : "Phát âm nền + Việt");
  if (done && dubbing && dubbing.mode === "background_only" && !renderDone) {
    elements["dubbing-status"].textContent = renderActive
      ? "Đang chuẩn bị âm nền không lời"
      : "Cần tạo lại âm nền";
  }
  if (done && dubbing) {
    elements["dubbing-voice"].value = dubbing.voice;
    // Update voice card selected state
    document.querySelectorAll(".voice-card").forEach((card) => {
      card.classList.toggle("is-selected", card.dataset.voice === dubbing.voice);
    });
    elements["dubbing-rate"].value = String(dubbing.rate);
    const savedOriginalVolume = Number(dubbing.original_voice_volume || 0);
    elements["dubbing-original-volume"].value = String(
      savedOriginalVolume > 0 && savedOriginalVolume <= 0.2 ? 0.60 : (savedOriginalVolume || 0.60),
    );
    updateDubbingVolumeReadouts();
  }
}

async function playDubbing(job, preferBackground = true) {
  const dubbing = job?.dubbing;
  if (dubbing?.status !== "COMPLETED" || !dubbing.download_urls?.audio) return;
  const audio = elements["dubbing-audio-player"];
  if (preferBackground && dubbing.mode === "background_only" && dubbing.render_status === "COMPLETED") {
    audio.pause();
    if (state.dubbingSyncTimer) window.clearInterval(state.dubbingSyncTimer);
    const html5Player = elements["html5-player"];
    const mediaUrl = dubbing.download_urls.video;
    if (!html5Player.src.endsWith(mediaUrl)) {
      html5Player.src = mediaUrl;
      html5Player.load();
    }
    if (state.player?.stopVideo) state.player.stopVideo();
    elements["youtube-player"].classList.add("hidden");
    elements["player-placeholder"].classList.add("hidden");
    html5Player.hidden = false;
    html5Player.volume = Math.max(0, Math.min(1, Number(elements["dubbing-original-volume"].value)));
    elements["subtitle-overlay"].hidden = false;
    try {
      await html5Player.play();
      state.dubbingPlaybackMode = "background";
      elements["dubbing-stop"].hidden = false;
      elements["dubbing-stop"].textContent = "Dừng bản nền + Việt";
      startSubtitleSync();
      showMessage("Đang phát bản giảm giọng gốc, giữ âm nền và giọng Việt.", "success");
    } catch {
      showMessage("Hãy bấm Play trên video để bắt đầu phát bản lồng tiếng.");
    }
    return;
  }
  if (!preferBackground && (job.source_platform || "youtube") === "youtube" && job.video_id) {
    const localPlayer = elements["html5-player"];
    const localTime = !localPlayer.hidden ? localPlayer.currentTime : null;
    localPlayer.pause();
    localPlayer.hidden = true;
    elements["youtube-player"].classList.remove("hidden");
    createPlayer(job.video_id);
    if (Number.isFinite(localTime) && state.player?.seekTo) state.player.seekTo(localTime, true);
  }
  if (!audio.src.endsWith(dubbing.download_urls.audio)) {
    audio.src = dubbing.download_urls.audio;
    audio.load();
  }
  const currentTime = getPlaybackTime();
  if (currentTime !== null) audio.currentTime = currentTime;
  try {
    const savedVolume = Number(dubbing.original_voice_volume || 0);
    const sourceVolume = dubbing.preserve_background
      ? (savedVolume > 0 && savedVolume <= 0.2 ? 0.60 : Math.min(1, savedVolume || 0.60))
      : 0;
    if (state.player?.playVideo && !elements["youtube-player"].classList.contains("hidden")) {
      state.player.setVolume?.(Math.round(sourceVolume * 100));
      state.player.playVideo();
    } else if (!elements["html5-player"].hidden) {
      elements["html5-player"].volume = sourceVolume;
      await elements["html5-player"].play();
    }
    await audio.play();
    state.dubbingPlaybackMode = "original";
    elements["dubbing-stop"].hidden = false;
    elements["dubbing-stop"].textContent = "Tắt giọng Việt";
    startDubbingSync();
    showMessage("Đang phát giọng Việt đồng bộ trực tiếp với video.", "success");
  } catch {
    showMessage("Trình duyệt đã chặn phát tự động. Hãy bấm Play trên video rồi bấm lại Phát lồng tiếng.");
  }
}

function stopDubbingPlayback() {
  const audio = elements["dubbing-audio-player"];
  if (state.dubbingPlaybackMode === "background") {
    elements["html5-player"].pause();
  } else {
    audio.pause();
    state.player?.setVolume?.(100);
    if (!elements["html5-player"].hidden) elements["html5-player"].volume = 1;
  }
  if (state.dubbingSyncTimer) window.clearInterval(state.dubbingSyncTimer);
  state.dubbingSyncTimer = null;
  state.dubbingPlaybackMode = null;
  elements["dubbing-stop"].hidden = true;
}

function startDubbingSync() {
  if (state.dubbingSyncTimer) window.clearInterval(state.dubbingSyncTimer);
  state.dubbingSyncTimer = window.setInterval(() => {
    const audio = elements["dubbing-audio-player"];
    if (state.dubbingPlaybackMode !== "original" || !audio.src) return;
    const youtubePlaying = state.player?.getPlayerState?.() === 1;
    const html5Playing = !elements["html5-player"].hidden && !elements["html5-player"].paused;
    if (!youtubePlaying && !html5Playing) {
      if (!audio.paused) audio.pause();
      return;
    }
    const videoTime = getPlaybackTime();
    if (videoTime === null) return;
    if (Math.abs(audio.currentTime - videoTime) > 0.16) audio.currentTime = videoTime;
    if (audio.paused) audio.play().catch(() => {});
  }, 180);
}

function realtimeCaptureSupported() {
  const player = elements["html5-player"];
  return !player.hidden && typeof player.captureStream === "function" && window.MediaRecorder;
}

function realtimeWebSocketUrl() {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/api/v1/realtime/ws`;
}

function setRealtimeStatus(text, error = "") {
  elements["realtime-status"].textContent = text;
  elements["realtime-error"].hidden = !error;
  elements["realtime-error"].textContent = error;

  // Add semantic styling
  const pill = elements["realtime-status"];
  pill.classList.remove("is-live", "is-listening", "is-paused");
  if (text.includes("Đang dịch") || text.includes("Đang nghe")) {
    pill.classList.add("is-listening");
  } else if (text.includes("Tạm dừng")) {
    pill.classList.add("is-paused");
  }
}

function renderRealtimeControls() {
  const { active, manuallyPaused } = state.realtime;
  elements["realtime-start"].hidden = active;
  elements["realtime-pause"].hidden = !active;
  elements["realtime-stop"].hidden = !active;
  elements["realtime-pause"].textContent = manuallyPaused ? "Tiếp tục" : "Tạm dừng";
}

function extractYouTubeVideoId(value) {
  try {
    const url = new URL(value);
    if (url.hostname.endsWith("youtu.be")) return url.pathname.split("/").filter(Boolean)[0] || null;
    if (url.hostname.includes("youtube.com")) return url.searchParams.get("v") || url.pathname.match(/\/(?:live|shorts|embed)\/([^/?]+)/)?.[1] || null;
  } catch { /* validation is handled by the form */ }
  return null;
}

function prepareLiveSourcePlayer(sourceUrl) {
  clearCurrentJob();
  elements["video-meta"].textContent = "Nguồn trực tiếp · phụ đề từng đoạn";
  elements["source-link"].href = sourceUrl;
  elements["source-link"].hidden = false;
  const videoId = extractYouTubeVideoId(sourceUrl);
  if (videoId) {
    elements["player-placeholder"].classList.add("hidden");
    elements["youtube-player"].classList.remove("hidden");
    elements["subtitle-overlay"].hidden = false;
    createPlayer(videoId);
    return;
  }
  elements["player-placeholder"].classList.remove("hidden");
  elements["player-placeholder-title"].textContent = "Đang dịch nguồn trực tiếp";
  elements["player-placeholder-hint"].textContent = "Mở video gốc để xem đồng thời; phụ đề sẽ hiện tại đây theo từng đoạn.";
  elements["subtitle-overlay"].hidden = false;
}

async function startServerRealtime() {
  const sourceUrl = elements["live-video-url"].value.trim();
  if (!sourceUrl) return;
  try { new URL(sourceUrl); }
  catch { showMessage("Liên kết livestream chưa hợp lệ."); return; }
  if (state.realtime.active) stopRealtime();
  prepareLiveSourcePlayer(sourceUrl);
  state.realtime.sourceMode = "server";
  state.realtime.sourceUrl = sourceUrl;
  state.realtime.active = true;
  state.realtime.manuallyPaused = false;
  state.realtime.reconnectAttempt = 0;
  renderRealtimeControls();
  elements["realtime-hint"].textContent = "Server lấy audio theo các đoạn ngắn, nhận dạng và dịch ngay; không chờ livestream kết thúc.";
  setRealtimeStatus("Đang kết nối audio trực tiếp…");
  showMessage("Đã mở chế độ trực tiếp. Audio được lấy từng đoạn ngắn nên không cần chờ livestream kết thúc.", "success");
  connectRealtimeSocket();
}

async function startRealtime() {
  if (state.realtime.active) return;
  if (!realtimeCaptureSupported()) {
    const isYoutube = !elements["youtube-player"].classList.contains("hidden");
    setRealtimeStatus("Không thể capture", isYoutube
      ? "YouTube không cho trang web lấy audio từ iframe do giới hạn bảo mật trình duyệt. VietSub Flow vẫn đồng bộ phụ đề/caption sẵn; để dùng ASR trực tiếp, hãy phát bản HTML5 do tool tạo hoặc một nguồn video cùng miền."
      : "Trình duyệt hoặc video hiện tại không cung cấp audio stream để nhận dạng trực tiếp.");
    return;
  }
  try {
    const stream = elements["html5-player"].captureStream();
    if (!stream.getAudioTracks().length) throw new Error("Video không có audio track có thể capture.");
    state.realtime.stream = stream;
    state.realtime.sourceMode = "browser";
    state.realtime.sourceUrl = null;
    state.realtime.active = true;
    state.realtime.manuallyPaused = false;
    state.realtime.reconnectAttempt = 0;
    setupRealtimeAnalyser(stream);
    renderRealtimeControls();
    setRealtimeStatus("Đang kết nối…");
    connectRealtimeSocket();
  } catch (error) {
    stopRealtime();
    setRealtimeStatus("Không thể bắt đầu", error.message || "Không thể lấy audio từ video.");
  }
}

function setupRealtimeAnalyser(stream) {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass) return;
  const context = new AudioContextClass();
  const analyser = context.createAnalyser();
  analyser.fftSize = 1024;
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Uint8Array(analyser.fftSize);
  state.realtime.audioContext = context;
  state.realtime.analyser = analyser;
  state.realtime.levelTimer = window.setInterval(() => {
    analyser.getByteTimeDomainData(samples);
    let total = 0;
    for (const sample of samples) { const value = (sample - 128) / 128; total += value * value; }
    state.realtime.rms = Math.sqrt(total / samples.length);
  }, 120);
}

function connectRealtimeSocket() {
  if (!state.realtime.active) return;
  const socket = new WebSocket(realtimeWebSocketUrl());
  state.realtime.socket = socket;
  socket.onopen = () => {
    if (state.realtime.socket !== socket || !state.realtime.active) { socket.close(); return; }
    state.realtime.reconnectAttempt = 0;
    const serverSource = state.realtime.sourceMode === "server";
    sendRealtime({
      type: "init", source_language: serverSource ? elements["live-source-language"].value : elements["realtime-source-language"].value,
      target_language: "vi", translation_provider: serverSource ? elements["live-translation-provider"].value : elements["translation-provider"].value,
      latency_mode: serverSource ? elements["live-latency"].value : elements["realtime-latency"].value,
      enable_tts: serverSource ? elements["live-tts"].checked : elements["realtime-tts"].checked,
      context_segments: elements["realtime-context"].checked ? 8 : 1,
      resume_session_id: state.realtime.sessionId || undefined,
      capture_mode: serverSource ? "server-source" : "browser",
      video_url: serverSource ? state.realtime.sourceUrl : undefined,
    });
  };
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (state.realtime.socket !== socket) { if (message.type === "stopped") socket.close(); return; }
    handleRealtimeMessage(message);
  };
  socket.onerror = () => setRealtimeStatus("Đang kết nối lại…");
  socket.onclose = () => {
    if (!state.realtime.active || state.realtime.socket !== socket) return;
    const delay = Math.min(8000, 400 * (2 ** state.realtime.reconnectAttempt++)) + Math.round(Math.random() * 250);
    state.realtime.reconnectTimer = window.setTimeout(connectRealtimeSocket, delay);
  };
}

function sendRealtime(message) {
  const socket = state.realtime.socket;
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(message));
}

function handleRealtimeMessage(message) {
  if (message.type === "ready") {
    if (state.realtime.sessionId !== message.session_id) state.realtime.lastFinalSequence = 0;
    state.realtime.sessionId = message.session_id;
    setRealtimeStatus("Đang nghe…");
    syncRealtimeWithPlayer();
  } else if (message.type === "partial") {
    setRealtimeStatus("Đang nhận dạng…");
    appendLiveFeedBubble(message.text, true);
  } else if (message.type === "status") {
    setRealtimeStatus(message.detail || "Đang nghe…");
  } else if (message.type === "final") {
    if (message.sequence && message.sequence <= (state.realtime.lastFinalSequence || 0)) return;
    state.realtime.lastFinalSequence = message.sequence || state.realtime.lastFinalSequence;
    const actualProvider = providerLabel(message.provider_used);
    setRealtimeStatus(`Đang dịch · ${actualProvider}${message.context_used === false ? " · Theo câu" : ""}`);
    if (message.provider_used && state.realtime.lastProvider !== message.provider_used) {
      if (message.provider_events?.length || state.realtime.lastProvider) showToast(`Đã chuyển sang ${actualProvider}; tiếp tục câu đang dịch.`, "info");
      state.realtime.lastProvider = message.provider_used;
    }
    displayRealtimeSubtitle(message);
    appendLiveFeedBubble(message.translated_text || message.source_text, false, message.source_text);
    if (message.tts_url) {
      state.realtime.ttsQueue.push(message.tts_url);
      void playNextRealtimeTts();
    }
  } else if (message.type === "reset") {
    elements["subtitle-original"].textContent = "";
    elements["subtitle-vi"].textContent = "";
    elements["subtitle-overlay"].style.opacity = "0";
    document.querySelector(".live-bubble-card.partial")?.remove();
  } else if (message.type === "stopped") {
    state.realtime.socket?.close();
  } else if (message.type === "error") {
    if (message.code === "live_source_ended") {
      elements["video-url"].value = state.realtime.sourceUrl || elements["video-url"].value;
      setTranslationFlow("offline");
      showMessage("Livestream này đã kết thúc nên đã chuyển về luồng Dịch video có sẵn. Bấm “Dịch video” để tạo phụ đề, lịch sử và file tải xuống.", "success");
      stopRealtime();
      return;
    }
    setRealtimeStatus("Cần thử lại", message.message || "Không thể xử lý audio trực tiếp.");
    state.realtime.manuallyPaused = true;
    stopRealtimeRecorder();
    renderRealtimeControls();
  }
}

function appendLiveFeedBubble(text, isPartial, originalText = "") {
  text = escapeHtml(text || "");
  originalText = escapeHtml(originalText);
  const feed = document.getElementById("live-subtitles-feed");
  if (!feed) return;

  // Clear initial empty state if present
  const empty = feed.querySelector(".empty-state-box");
  if (empty) feed.replaceChildren();

  // If partial, update or create single partial bubble
  let partialBubble = feed.querySelector(".live-bubble-card.partial");
  if (isPartial) {
    if (!partialBubble) {
      partialBubble = document.createElement("div");
      partialBubble.className = "live-bubble-card partial";
      feed.appendChild(partialBubble);
    }
    partialBubble.innerHTML = `<span style="font-size: 0.88rem; color: var(--primary); font-style: italic;">🎙️ ${text}</span>`;
    feed.scrollTop = feed.scrollHeight;
    return;
  }

  // Final bubble
  if (partialBubble) partialBubble.remove();
  const bubble = document.createElement("div");
  bubble.className = "live-bubble-card";
  bubble.innerHTML = `
    <strong style="color: var(--text-primary); font-size: 0.95rem;">${text}</strong>
    ${originalText ? `<span style="color: var(--text-muted); font-size: 0.82rem;">${originalText}</span>` : ""}
  `;
  feed.appendChild(bubble);
  while (feed.children.length > 100) feed.firstElementChild.remove();
  feed.scrollTop = feed.scrollHeight;
}

function displayRealtimeSubtitle(segment) {
  elements["subtitle-original"].textContent = segment.source_text || "";
  elements["subtitle-vi"].textContent = segment.translated_text || "";
  elements["subtitle-overlay"].hidden = false;
  elements["subtitle-overlay"].style.opacity = "1";
}

function isRealtimeVideoPlaying() {
  if (!elements["html5-player"].hidden) return !elements["html5-player"].paused;
  return state.playerReady && typeof state.player?.getPlayerState === "function" && state.player.getPlayerState() === 1;
}

function startRealtimePositionTimer() {
  if (state.realtime.positionTimer) return;
  state.realtime.positionTimer = window.setInterval(() => {
    const position = getPlaybackTime();
    if (position !== null) sendRealtime({ type: "position", position });
  }, 700);
}

function syncRealtimeWithPlayer() {
  if (!state.realtime.active) return;
  if (state.realtime.sourceMode === "server" && elements["youtube-player"].classList.contains("hidden") && elements["html5-player"].hidden) {
    sendRealtime({ type: "resume" });
    startRealtimePositionTimer();
    return;
  }
  const playing = isRealtimeVideoPlaying();
  if (!playing || state.realtime.manuallyPaused) {
    stopRealtimeRecorder();
    sendRealtime({ type: "pause" });
    elements["realtime-tts-player"].pause();
    if (!state.realtime.manuallyPaused) setRealtimeStatus("Tạm dừng theo video");
    return;
  }
  sendRealtime({ type: "resume" });
  if (state.realtime.sourceMode === "server") {
    const position = getPlaybackTime();
    if (position !== null) sendRealtime({ type: "position", position });
    startRealtimePositionTimer();
    void playNextRealtimeTts();
    return;
  }
  startRealtimeRecorder();
  void playNextRealtimeTts();
}

function startRealtimeRecorder() {
  if (!state.realtime.active || state.realtime.recorder || !state.realtime.stream) return;
  const mode = elements["realtime-latency"].value;
  const milliseconds = mode === "fast" ? 1100 : (mode === "accurate" ? 2600 : 1800);
  const chunks = [];
  const options = ["audio/webm;codecs=opus", "audio/webm"].find((value) => MediaRecorder.isTypeSupported(value));
  const recorder = new MediaRecorder(state.realtime.stream, options ? { mimeType: options } : undefined);
  const start = getPlaybackTime() || 0;
  recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
  recorder.onstop = async () => {
    if (state.realtime.recorder === recorder) state.realtime.recorder = null;
    if (!chunks.length || !state.realtime.active || state.realtime.manuallyPaused) return;
    const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
    const audio = await blobToBase64(blob);
    const end = getPlaybackTime() || start + milliseconds / 1000;
    sendRealtime({
      type: "audio", chunk_id: crypto.randomUUID(), client_sequence: ++state.realtime.chunkSequence,
      audio, start, end, duration: Math.max(.1, end - start), rms: state.realtime.rms,
    });
    window.setTimeout(startRealtimeRecorder, 40);
  };
  recorder.start();
  state.realtime.recorder = recorder;
  state.realtime.captureTimer = window.setTimeout(() => { if (recorder.state === "recording") recorder.stop(); }, milliseconds);
}

function stopRealtimeRecorder() {
  if (state.realtime.captureTimer) window.clearTimeout(state.realtime.captureTimer);
  state.realtime.captureTimer = null;
  const recorder = state.realtime.recorder;
  if (recorder?.state === "recording") recorder.stop();
  state.realtime.recorder = null;
}

function blobToBase64(blob) {
  return blob.arrayBuffer().then((buffer) => {
    const bytes = new Uint8Array(buffer); let binary = "";
    for (let index = 0; index < bytes.length; index += 0x8000) binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
    return btoa(binary);
  });
}

async function playNextRealtimeTts() {
  const audio = elements["realtime-tts-player"];
  if (state.realtime.ttsPlaying || !state.realtime.ttsQueue.length || state.realtime.manuallyPaused) return;
  if (!isRealtimeVideoPlaying()) return;
  state.realtime.ttsPlaying = true;
  audio.src = state.realtime.ttsQueue.shift();
  try { await audio.play(); } catch { state.realtime.ttsPlaying = false; }
}

function stopRealtime() {
  const realtime = state.realtime;
  realtime.active = false;
  realtime.manuallyPaused = false;
  stopRealtimeRecorder();
  if (realtime.levelTimer) window.clearInterval(realtime.levelTimer);
  if (realtime.reconnectTimer) window.clearTimeout(realtime.reconnectTimer);
  if (realtime.positionTimer) window.clearInterval(realtime.positionTimer);
  if (realtime.animationFrameId) cancelAnimationFrame(realtime.animationFrameId);
  realtime.levelTimer = realtime.reconnectTimer = realtime.positionTimer = realtime.animationFrameId = null;
  realtime.stream?.getTracks().forEach((track) => track.stop());
  realtime.stream = null;
  realtime.audioContext?.close?.();
  realtime.audioContext = realtime.analyser = null;
  if (realtime.socket?.readyState === WebSocket.OPEN) realtime.socket.send(JSON.stringify({ type: "stop" }));
  const stoppingSocket = realtime.socket;
  window.setTimeout(() => stoppingSocket?.close(), 5000);
  realtime.sourceMode = "browser";
  realtime.sourceUrl = null;
  realtime.sessionId = null;
  realtime.lastProvider = null;
  realtime.chunkSequence = 0;
  elements["realtime-hint"].textContent = "Hệ thống lấy audio ngắn trực tiếp từ luồng phát, nhận dạng giọng nói bằng Whisper và dịch sang tiếng Việt theo ngữ cảnh hội thoại.";
  realtime.ttsQueue = []; realtime.ttsPlaying = false;
  const tts = elements["realtime-tts-player"]; tts.pause(); tts.removeAttribute("src");
  setRealtimeStatus("Đã dừng");
  renderRealtimeControls();
}

function progressDescription(job) {
  if (job.metrics?.fallback_provider) return `Đang dùng ${job.metrics.fallback_provider}: ${job.metrics.fallback_reason || "provider chính gặp lỗi"}. Checkpoint đã được giữ.`;
  if (job.status === "COMPLETED") return "Phụ đề đã được lưu. Bạn có thể tải SRT, VTT hoặc xuất MP4.";
  if (job.status === "PAUSED") return "Phiên vẫn còn nguyên dữ liệu và có thể tiếp tục từ checkpoint gần nhất.";
  if (job.status === "FAILED") return "Dữ liệu đã hoàn thành trước lỗi vẫn được giữ lại; bấm thử lại để tiếp tục.";
  if (job.step === "TRANSCRIBING") return "Video không có caption; Whisper đang nghe audio chất lượng tối ưu cho giọng nói.";
  if (job.step === "TRANSLATING") return "Đang dịch theo batch, giữ timestamp và bỏ qua những đoạn đã hoàn thành.";
  return "Tiến trình được lưu tự động; bạn có thể đóng trang an toàn.";
}

function renderMediaProgress(job) {
  const active = ["QUEUED", "RUNNING"].includes(job.export_status);
  const failed = job.export_status === "FAILED";
  const previewActive = ["QUEUED", "RUNNING"].includes(job.preview_status);
  const previewFailed = job.preview_status === "FAILED";
  const showingExport = active || failed;
  elements["export-progress"].hidden = !showingExport && !previewActive && !previewFailed;
  const progress = showingExport ? job.export_progress : job.preview_progress;
  elements["export-progress-bar"].style.width = `${Math.round(progress || 0)}%`;
  elements["export-progress-text"].textContent = showingExport
    ? (failed
      ? `Xuất MP4 thất bại: ${job.export_error || "Lỗi không xác định"}`
      : `Đang tải và gắn phụ đề vào video · ${Math.round(job.export_progress || 0)}%`)
    : (previewFailed
      ? `Không tạo được bản xem nhanh: ${job.preview_error || "Lỗi không xác định"}`
      : `Đang tải bản xem để phát trực tiếp · ${Math.round(job.preview_progress || 0)}%`);
}

function scheduleCueRefresh(jobId = state.currentJob?.id, selection = state.selectionVersion) {
  if (!jobId || !isActiveSelection(jobId, selection)) return;
  if (state.cueRefreshTimer) return;
  state.cueRefreshTimer = window.setTimeout(async () => {
    state.cueRefreshTimer = null;
    await refreshCues(jobId, selection);
  }, 420);
}

async function refreshCues(jobId = state.currentJob?.id, selection = state.selectionVersion) {
  if (!jobId || !isActiveSelection(jobId, selection)) return;
  const requestVersion = ++state.cueRequestVersion;
  try {
    const payload = await fetchJson(`/api/v1/jobs/${jobId}/cues`);
    if (!isActiveSelection(jobId, selection) || requestVersion !== state.cueRequestVersion) return;
    state.cues = payload.cues;
    filterTranscript();
    renderVisualTimeline(state.cues);
    elements["cue-count"].textContent = `${state.cues.length} đoạn`;
    const speakerPanel = document.getElementById("speaker-settings");
    const speakerFingerprint = [...new Set(state.cues.map((cue) => cue.speaker_id).filter(Boolean))].sort().join(",");
    if (speakerPanel.dataset.jobId !== jobId || speakerPanel.dataset.speakers !== speakerFingerprint) {
      speakerPanel.dataset.jobId = jobId;
      speakerPanel.dataset.speakers = speakerFingerprint;
      void refreshSpeakers(jobId);
    }
  } catch (error) {
    if (isActiveSelection(jobId, selection)) {
      console.warn("Không thể cập nhật phụ đề", error);
    }
  }
}

async function refreshSpeakers(jobId) {
  const panel = document.getElementById("speaker-settings");
  const list = document.getElementById("speaker-list");
  if (!jobId || state.currentJob?.id !== jobId) {
    panel.hidden = true;
    return;
  }
  try {
    const data = await fetchJson(`/api/v1/jobs/${jobId}/speakers`);
    if (state.currentJob?.id !== jobId) return;
    panel.hidden = false;
    list.replaceChildren();
    for (const speaker of data.speakers) {
      const row = document.createElement("div");
      row.className = "speaker-row";
      row.style.display = "flex";
      row.style.gap = "8px";
      row.style.alignItems = "center";
      const id = document.createElement("strong");
      id.textContent = speaker.speaker_id;
      id.style.minWidth = "100px";
      const label = document.createElement("input");
      label.value = speaker.label;
      label.maxLength = 80;
      label.className = "glossary-input";
      label.setAttribute("aria-label", `Tên ${speaker.speaker_id}`);
      const voice = document.createElement("select");
      voice.className = "select-control";
      voice.style.width = "auto";
      for (const [value, title] of [["", "Giọng mặc định"], ["vi-VN-HoaiMyNeural", "Hoài My"], ["vi-VN-NamMinhNeural", "Nam Minh"]]) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = title;
        voice.append(option);
      }
      voice.value = speaker.voice || "";
      const save = document.createElement("button");
      save.type = "button";
      save.className = "btn btn-secondary btn-sm";
      save.textContent = "Lưu";
      save.addEventListener("click", async () => {
        try {
          await fetchJson(`/api/v1/jobs/${jobId}/speakers/${speaker.speaker_id}`, {
            method: "PUT", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({label: label.value, voice: voice.value || null}),
          });
          save.textContent = "Đã lưu";
          showToast("Đã cập nhật thông tin người nói", "success");
        } catch (error) { save.textContent = error.message; }
      });
      row.append(id, label, voice, save);
      list.append(row);
    }
    const add = document.createElement("button");
    add.type = "button";
    add.className = "btn btn-secondary btn-sm";
    add.style.marginTop = "8px";
    add.textContent = "+ Thêm người nói";
    add.addEventListener("click", async () => {
      const id = prompt("Mã người nói (ví dụ SPEAKER_00):")?.trim();
      if (!id) return;
      try {
        await fetchJson(`/api/v1/jobs/${jobId}/speakers/${encodeURIComponent(id)}`, {
          method: "PUT", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({label: id, voice: null}),
        });
        await refreshSpeakers(jobId);
      } catch (error) { alert(error.message); }
    });
    list.append(add);
  } catch { panel.hidden = true; }
}

async function assignSpeakerToCue(cue) {
  const jobId = state.currentJob?.id;
  if (!jobId) return;
  const speakerId = prompt("Nhập mã người nói đã tạo (để trống để bỏ gán):", cue.speaker_id || "");
  if (speakerId === null) return;
  try {
    await fetchJson(`/api/v1/jobs/${jobId}/cues/${cue.cue_index}/speaker`, {
      method: "PUT", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({speaker_id: speakerId.trim() || null}),
    });
    await refreshCues(jobId);
    showToast("Đã gán người nói thành công", "success");
  } catch (error) { alert(error.message); }
}

function filterTranscript() {
  const query = elements["search-transcript"].value.trim().toLocaleLowerCase("vi");
  let list = state.cues;
  if (state.cueFilter === "review") {
    list = list.filter((c) => (c.qa_warnings && c.qa_warnings.length > 0) || !c.translated_text);
  } else if (state.cueFilter === "manual") {
    list = list.filter((c) => c.manual_translation);
  } else if (state.cueFilter === "untranslated") {
    list = list.filter((c) => !c.translated_text);
  }
  state.filteredCues = query
    ? list.filter((cue) => `${cue.original_text} ${cue.translated_text}`.toLocaleLowerCase("vi").includes(query))
    : list;
  renderTranscript(state.filteredCues);
}

function renderTranscript(cues) {
  elements["transcript-list"].replaceChildren();
  if (!cues.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state-box";
    empty.innerHTML = `
      <div class="empty-state-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" /></svg>
      </div>
      <h4>${state.cues.length ? "Không tìm thấy nội dung phù hợp" : "Chưa có phụ đề"}</h4>
      <p>${state.cues.length ? "Thử tìm kiếm với từ khóa khác hoặc đổi bộ lọc." : "Phụ đề sẽ xuất hiện dần tại đây sau khi bắt đầu dịch."}</p>
    `;
    elements["transcript-list"].append(empty);
    return;
  }
  const fragment = document.createDocumentFragment();
  cues.forEach((cue) => {
    const row = document.createElement("div");
    row.className = "cue-item-card cue-row";
    row.tabIndex = 0;
    row.dataset.cueIndex = cue.cue_index;
    row.addEventListener("keydown", (event) => {
      if (event.target === row && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        seekToTime(cue.start);
      }
    });
    if (cue.cue_index === state.activeCueIndex) {
      row.classList.add("is-active", "active", "is-active-playback");
    }
    row.title = "Nhấp để tua · Nhấp đúp để sửa trực tiếp · Nhấp từ để tra nghĩa";

    row.addEventListener("dblclick", (event) => {
      event.preventDefault();
      startInlineCueEdit(cue, row);
    });

    row.addEventListener("contextmenu", (event) => {
      if (!state.currentJob?.id) return;
      event.preventDefault();
      void assignSpeakerToCue(cue);
    });

    row.addEventListener("click", (e) => {
      if (e.target.closest("button") || e.target.closest(".inline-cue-editor") || e.target.closest(".word-token")) return;
      seekToTime(cue.start);
    });

    const time = document.createElement("span");
    time.className = "cue-time-stamp cue-time";
    time.textContent = toClock(cue.start);
    time.title = `${toClock(cue.start)} → ${toClock(cue.start + cue.duration)}`;

    const body = document.createElement("div");
    body.className = "cue-body";

    const translated = document.createElement("span");
    translated.className = `cue-translated-text cue-translation${cue.translated_text ? "" : " pending"}${cue.manual_translation ? " is-manual" : ""}`;
    translated.textContent = cue.translated_text || "Đang xử lý…";

    const original = document.createElement("div");
    original.className = "cue-original-text cue-original";
    original.hidden = normalizeSubtitleViewMode(state.subtitleViewMode) === "vi";

    // Word tokens for Karaoke & Context Lookup
    if (cue.words && Array.isArray(cue.words) && cue.words.length > 0) {
      original.replaceChildren();
      cue.words.forEach((w, wIdx) => {
        const token = document.createElement("span");
        token.className = "word-token";
        token.dataset.wordIndex = wIdx;
        token.dataset.start = w.start;
        token.dataset.end = w.end;
        token.textContent = w.word + " ";
        token.addEventListener("click", (e) => {
          e.stopPropagation();
          showWordPopover(w.word, cue, token);
        });
        original.appendChild(token);
      });
    } else {
      original.textContent = cue.original_text;
      original.addEventListener("mouseup", (e) => {
        const selection = window.getSelection().toString().trim();
        if (selection && selection.length < 60) {
          showWordPopover(selection, cue, original);
        }
      });
    }

    body.append(translated, original);

    if (cue.speaker_id || cue.qa_warnings?.length) {
      const meta = document.createElement("div");
      meta.className = "cue-metadata-pills cue-metadata";
      if (cue.speaker_id) {
        const spk = document.createElement("span");
        spk.className = "speaker-badge";
        spk.textContent = cue.speaker_id;
        meta.appendChild(spk);
      }
      if (cue.qa_warnings?.length) {
        const qa = document.createElement("span");
        qa.className = "qa-warning-badge";
        qa.textContent = `⚠ ${cue.qa_warnings.join(", ")}`;
        meta.appendChild(qa);
      }
      body.append(meta);
    }

    // Hover Action Bar with V6 Interactions
    const hoverBar = document.createElement("div");
    hoverBar.className = "cue-action-hover-bar";

    // 1. Edit
    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "cue-action-btn";
    editBtn.title = "Sửa trực tiếp (Inline Edit)";
    editBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg><span>Sửa</span>`;
    editBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      startInlineCueEdit(cue, row);
    });

    // 2. Replay
    const replayBtn = document.createElement("button");
    replayBtn.type = "button";
    replayBtn.className = "cue-action-btn";
    replayBtn.title = "Nghe lại câu này";
    replayBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg><span>Nghe lại</span>`;
    replayBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      replayCue(cue);
    });

    // 3. Retranslate & Compare
    const compareBtn = document.createElement("button");
    compareBtn.type = "button";
    compareBtn.className = "cue-action-btn";
    compareBtn.title = "Dịch lại & So sánh bản dịch";
    compareBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="m5 8 6 6"/><path d="m4 14 6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/><path d="m22 22-5-10-5 10"/><path d="M14 18h6"/></svg><span>Dịch lại</span>`;
    compareBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      openTranslationCompare(cue);
    });

    // 4. Split
    const splitBtn = document.createElement("button");
    splitBtn.type = "button";
    splitBtn.className = "cue-action-btn";
    splitBtn.title = "Tách câu làm đôi (Split)";
    splitBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/></svg><span>Tách</span>`;
    splitBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      splitCueDialog(cue);
    });

    // 5. Merge (if not last)
    if (cue.cue_index < state.cues.length - 1) {
      const mergeBtn = document.createElement("button");
      mergeBtn.type = "button";
      mergeBtn.className = "cue-action-btn";
      mergeBtn.title = "Gộp với câu tiếp theo (Merge)";
      mergeBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="m8 6 4-4 4 4"/><path d="M12 2v10.3a4 4 0 0 1-1.17 2.83L7.2 18.7"/><path d="m16 18-4 4-4-4"/></svg><span>Gộp</span>`;
      mergeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        mergeCueDialog(cue);
      });
      hoverBar.appendChild(mergeBtn);
    }

    // 6. Bookmark
    const bmkBtn = document.createElement("button");
    bmkBtn.type = "button";
    bmkBtn.className = "cue-action-btn";
    bmkBtn.title = "Lưu câu vào Dấu trang";
    bmkBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><path d="m19 21-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`;
    bmkBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      addBookmarkForCue(cue);
    });

    // 7. Copy
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "cue-action-btn";
    copyBtn.title = "Sao chép câu";
    copyBtn.innerHTML = `<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`;
    copyBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        await navigator.clipboard.writeText(cue.translated_text || cue.original_text);
        showToast("Đã sao chép nội dung câu", "success");
      } catch {
        showToast("Không thể sao chép", "error");
      }
    });

    hoverBar.append(editBtn, replayBtn, compareBtn, splitBtn, bmkBtn, copyBtn);

    row.append(time, body, hoverBar);
    fragment.append(row);
  });
  elements["transcript-list"].append(fragment);
}

async function loadHistory() {
  try {
    const payload = await fetchJson(`/api/v1/jobs?limit=100&deleted=${state.historyMode === "deleted"}`);
    state.allHistoryJobs = payload.jobs || [];
    renderHistoryFiltered();
    // Update badge in sidebar
    const countBadge = document.getElementById("history-total-count");
    if (countBadge && state.historyMode !== "deleted") {
      countBadge.textContent = state.allHistoryJobs.length;
    }
    // Render top 4 on home screen
    if (state.historyMode !== "deleted") {
      renderHomeRecentSessions(state.allHistoryJobs.slice(0, 4));
    }
    return payload.jobs;
  } catch (error) {
    elements["history-list"].textContent = `Không tải được lịch sử: ${error.message}`;
  }
}

function renderHistoryFiltered() {
  let jobs = state.allHistoryJobs || [];
  if (state.historyStatusFilter && state.historyStatusFilter !== "all") {
    if (state.historyStatusFilter === "FAILED") {
      jobs = jobs.filter((j) => ["FAILED", "CANCELLED"].includes(j.status));
    } else if (state.historyStatusFilter === "RUNNING") {
      jobs = jobs.filter((j) => ["QUEUED", "RUNNING"].includes(j.status));
    } else {
      jobs = jobs.filter((j) => j.status === state.historyStatusFilter);
    }
  }
  if (state.historySearch) {
    const q = state.historySearch.toLocaleLowerCase("vi");
    jobs = jobs.filter((j) =>
      (j.title || "").toLocaleLowerCase("vi").includes(q) ||
      (j.video_id || "").toLocaleLowerCase("vi").includes(q) ||
      (j.video_url || "").toLocaleLowerCase("vi").includes(q)
    );
  }
  renderHistory(jobs);
}

function renderHomeRecentSessions(jobs) {
  const container = document.getElementById("home-recent-sessions-list");
  if (!container) return;
  container.replaceChildren();

  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state-box";
    empty.style.gridColumn = "1 / -1";
    empty.innerHTML = `
      <div class="empty-state-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10" /><polyline points="12 6 12 12 16 14" /></svg>
      </div>
      <h4>Chưa có phiên gần đây</h4>
      <p>Dán link ở trên để bắt đầu phiên dịch đầu tiên của bạn.</p>
    `;
    container.appendChild(empty);
    return;
  }

  jobs.forEach((job) => {
    const card = document.createElement("article");
    card.className = "history-session-card";
    const platform = platformLabel(job.source_platform);
    const progress = Math.round(job.progress || 0);

    card.innerHTML = `
      <div class="history-session-card-top">
        <div style="display: flex; gap: 10px; align-items: center; min-width: 0;">
          <div class="history-platform-avatar">${platformShort(job.source_platform)}</div>
          <div style="min-width: 0;">
            <strong style="display: block; font-size: 0.92rem; color: var(--text-primary); overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">${job.title || `Video ${job.video_id}`}</strong>
            <span class="history-session-meta">${platform} · ${formatDate(job.updated_at)}</span>
          </div>
        </div>
        <span class="status-badge" data-status="${job.status}">${STATUS_LABELS[job.status] || job.status}</span>
      </div>
      <div class="history-mini-progress">
        <div class="history-mini-progress-fill" style="width: ${progress}%;"></div>
      </div>
      <div style="display: flex; justify-content: space-between; align-items: center;">
        <span style="font-size: 0.78rem; color: var(--text-muted);">${job.completed_segments || 0}/${job.total_segments || 0} đoạn</span>
        <button type="button" class="btn btn-primary btn-sm" data-job-id="${job.id}">
          <span>Mở phiên</span>
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><polyline points="9 18 15 12 9 6" /></svg>
        </button>
      </div>
    `;
    container.appendChild(card);
  });
}

function renderHistory(jobs) {
  const target = state.historyMode === "deleted"
    ? (document.getElementById("trash-cards-container") || elements["history-list"])
    : elements["history-list"];

  target.replaceChildren();

  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state-box";
    empty.style.gridColumn = "1 / -1";
    empty.innerHTML = `
      <div class="empty-state-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10" /><polyline points="12 6 12 12 16 14" /></svg>
      </div>
      <h4>${state.historyMode === "deleted" ? "Thùng rác đang trống" : (state.historySearch ? "Không tìm thấy phiên phù hợp" : "Chưa có phiên dịch nào")}</h4>
      <p>${state.historyMode === "deleted" ? "Không có phiên nào bị xóa trong thùng rác." : (state.historySearch ? "Thử tìm kiếm với từ khóa khác hoặc xóa bộ lọc." : "Dán link video ở trang chủ để bắt đầu phiên dịch đầu tiên.")}</p>
    `;
    target.append(empty);
    return;
  }

  const fragment = document.createDocumentFragment();
  jobs.forEach((job) => {
    const card = document.createElement("article");
    card.className = "history-session-card history-card";
    if (state.currentJob?.id === job.id) card.classList.add("current");

    const visual = document.createElement("div");
    visual.className = "history-platform-avatar history-visual";
    visual.textContent = platformShort(job.source_platform);

    const body = document.createElement("div");
    body.style.display = "flex";
    body.style.flexDirection = "column";
    body.style.gap = "6px";
    body.style.minWidth = "0";
    body.style.flex = "1";

    const top = document.createElement("div");
    top.className = "history-session-card-top history-card-top";

    const title = document.createElement("strong");
    title.textContent = job.title || `Video ${job.video_id}`;
    title.style.overflow = "hidden";
    title.style.textOverflow = "ellipsis";
    title.style.whiteSpace = "nowrap";

    const badge = document.createElement("span");
    badge.className = "status-badge history-status";
    badge.dataset.status = job.status;
    badge.textContent = STATUS_LABELS[job.status] || job.status;

    top.append(title, badge);

    const meta = document.createElement("p");
    meta.className = "history-session-meta";
    meta.textContent = `${job.source_language_name || job.source_language_requested} → ${languageLabel(job.target_language)} · ${job.completed_segments}/${job.total_segments} đoạn · ${formatDate(job.updated_at)}`;

    const miniTrack = document.createElement("div");
    miniTrack.className = "history-mini-progress history-progress";
    const miniBar = document.createElement("div");
    miniBar.className = "history-mini-progress-fill";
    miniBar.style.width = `${Math.round(job.progress || 0)}%`;
    miniTrack.append(miniBar);

    body.append(top, meta, miniTrack);

    const actions = document.createElement("div");
    actions.className = "history-card-actions";
    if (state.historyMode === "deleted") {
      const restore = document.createElement("button");
      restore.type = "button";
      restore.className = "btn btn-secondary btn-sm history-open";
      restore.dataset.jobId = job.id;
      restore.dataset.jobAction = "restore";
      restore.textContent = "Khôi phục";
      actions.append(restore);
    } else {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "btn btn-primary btn-sm history-open";
      open.dataset.jobId = job.id;
      open.textContent = ["PAUSED", "FAILED", "CANCELLED"].includes(job.status) ? "Tiếp tục" : "Mở phiên";

      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-secondary btn-sm history-delete";
      remove.dataset.jobId = job.id;
      remove.dataset.jobAction = "delete";
      remove.textContent = "Xóa";

      actions.append(open, remove);
    }

    card.append(visual, body, actions);
    fragment.append(card);
  });
  target.append(fragment);
}

async function changeJobArchive(jobId, action) {
  const isRestore = action === "restore";
  try {
    await fetchJson(`/api/v1/jobs/${jobId}/${isRestore ? "restore" : "delete"}`, { method: "POST" });
    if (!isRestore && state.currentJob?.id === jobId) clearCurrentJob();
    await loadHistory();
    showMessage(isRestore ? "Đã khôi phục phiên vào lịch sử." : "Đã chuyển phiên vào thùng rác. Bạn có thể khôi phục bất cứ lúc nào.", "success");
  } catch (error) {
    showMessage(error.message || "Không thể cập nhật phiên dịch.");
  }
}

function clearCurrentJob() {
  if (state.realtime.active) stopRealtime();
  state.selectionVersion += 1;
  state.cueRequestVersion += 1;
  closeUpdates();
  localStorage.removeItem("vietsub-active-job");
  state.currentJob = null;
  state.cues = [];
  state.filteredCues = [];
  state.activeCueIndex = -1;
  elements["job-progress"].hidden = true;
  elements["cue-count"].textContent = "0 đoạn";
  elements["transcript-list"].replaceChildren();
  elements["html5-player"].pause();
  elements["html5-player"].removeAttribute("src");
  elements["html5-player"].load();
  elements["html5-player"].hidden = true;
  elements["youtube-player"].classList.add("hidden");
  elements["subtitle-overlay"].hidden = true;
  elements["source-link"].hidden = true;
  elements["player-placeholder"].classList.remove("hidden");
  elements["player-placeholder-title"].textContent = "Video sẽ xuất hiện tại đây";
  elements["player-placeholder-hint"].textContent = "Dán liên kết ở trang chủ hoặc chọn một phiên trong lịch sử";
}

function createPlayer(videoId) {
  if (!window.YT?.Player) {
    state.pendingVideoId = videoId;
    return;
  }
  if (state.player && state.pendingVideoId === videoId) return;
  state.pendingVideoId = videoId;
  if (state.player) {
    state.player.loadVideoById(videoId);
    return;
  }
  state.player = new YT.Player("youtube-player", {
    videoId,
    playerVars: { rel: 0, modestbranding: 1, playsinline: 1 },
    events: {
      onReady: () => {
        state.playerReady = true;
        startSubtitleSync();
      },
      onStateChange: handleYoutubeStateChange,
    },
  });
}

function handleYoutubeStateChange(event) {
  startSubtitleSync();
  if (state.realtime.active) syncRealtimeWithPlayer();
  const audio = elements["dubbing-audio-player"];
  if (!audio.src || state.dubbingPlaybackMode !== "original") return;
  if (event.data === 1) {
    window.setTimeout(() => {
      const time = getPlaybackTime();
      if (time !== null && Math.abs(audio.currentTime - time) > 0.04) audio.currentTime = time;
      audio.play().catch(() => {});
    }, 80);
  } else if (event.data === 2 || event.data === 0 || event.data === -1 || event.data === 5) {
    audio.pause();
  }
}

function renderSourcePlayer(job) {
  const isYouTube = (job.source_platform || "youtube") === "youtube";
  const exported = job.export_status === "COMPLETED";
  const previewReady = job.preview_status === "COMPLETED";
  const canAutoPreview = job.source_platform === "douyin"
    && ["TRANSLATING", "POST_PROCESSING", "COMPLETED"].includes(job.step);
  const html5Player = elements["html5-player"];
  elements["source-link"].href = job.video_url;
  elements["source-link"].hidden = false;

  if (isYouTube && job.video_id) {
    html5Player.pause();
    html5Player.hidden = true;
    html5Player.removeAttribute("src");
    elements["player-placeholder"].classList.add("hidden");
    elements["youtube-player"].classList.remove("hidden");
    elements["subtitle-overlay"].hidden = false;
    createPlayer(job.video_id);
    return;
  }

  state.playerReady = false;
  state.pendingVideoId = null;
  if (state.player?.stopVideo) state.player.stopVideo();
  elements["youtube-player"].classList.add("hidden");
  if (exported || previewReady) {
    const mediaUrl = exported ? job.download_urls.mp4 : job.download_urls.preview;
    elements["player-placeholder"].classList.add("hidden");
    if (!html5Player.src.endsWith(mediaUrl)) {
      html5Player.src = mediaUrl;
      html5Player.load();
    }
    html5Player.hidden = false;
    elements["subtitle-overlay"].hidden = !previewReady;
    if (previewReady) startSubtitleSync();
  } else {
    html5Player.pause();
    html5Player.hidden = true;
    html5Player.removeAttribute("src");
    elements["subtitle-overlay"].hidden = true;
    elements["player-placeholder"].classList.remove("hidden");
    if (canAutoPreview) {
      if (job.preview_status === "FAILED") {
        elements["player-placeholder-title"].textContent = "Chưa tạo được bản xem nhanh Douyin";
        elements["player-placeholder-hint"].textContent = "Bạn vẫn có thể tải SRT/VTT hoặc bấm Xuất MP4. Mở lại phiên để thử tải bản xem nhanh lần nữa.";
      } else {
        elements["player-placeholder-title"].textContent = "Đang chuẩn bị bản xem Douyin";
        elements["player-placeholder-hint"].textContent = "Đang tải luồng hình/tiếng để phát ngay với phụ đề động; không chờ render MP4.";
        requestInlinePreview(job);
      }
    } else {
      elements["player-placeholder-title"].textContent = `${platformLabel(job.source_platform)} đang được xử lý`;
      elements["player-placeholder-hint"].textContent = "Xem phụ đề theo danh sách bên cạnh hoặc xuất MP4 để phát ngay tại đây.";
    }
  }
}

function requestInlinePreview(job) {
  if (job.preview_status !== "NOT_STARTED" || state.previewRequestedJobs.has(job.id)) return;
  state.previewRequestedJobs.add(job.id);
  const selection = state.selectionVersion;
  fetchJson(`/api/v1/jobs/${job.id}/preview`, { method: "POST" })
    .then((updated) => {
      if (!isActiveSelection(job.id, selection)) return;
      state.currentJob = updated;
      applyJob(updated);
      watchJob(job.id, selection);
    })
    .catch((error) => {
      state.previewRequestedJobs.delete(job.id);
      showMessage(error.message || "Không thể tạo bản xem Douyin trong ứng dụng.");
    });
}

function startSubtitleSync() {
  if (state.syncTimer) window.clearInterval(state.syncTimer);
  state.syncTimer = window.setInterval(syncSubtitle, 160);
}

function scrollCueRowIntoView(row, block = "nearest") {
  const container = elements["transcript-list"];
  if (!row || !container || !container.contains(row) || state.isCinemaMode) return;

  const containerRect = container.getBoundingClientRect();
  const rowRect = row.getBoundingClientRect();
  const visibleTop = containerRect.top + container.clientTop;
  const visibleBottom = visibleTop + container.clientHeight;
  let nextScrollTop = container.scrollTop;

  if (block === "center") {
    nextScrollTop += rowRect.top + rowRect.height / 2 - (visibleTop + visibleBottom) / 2;
  } else if (rowRect.top < visibleTop) {
    nextScrollTop += rowRect.top - visibleTop;
  } else if (rowRect.bottom > visibleBottom) {
    nextScrollTop += rowRect.bottom - visibleBottom;
  } else {
    return;
  }

  container.scrollTo({ top: Math.max(0, nextScrollTop), behavior: "smooth" });
}

function seekToTime(seconds) {
  const target = Math.max(0, Number(seconds) || 0);
  if (state.playerReady && state.player?.seekTo) {
    state.player.seekTo(target, true);
    state.player.playVideo();
  } else if (!elements["html5-player"].hidden) {
    elements["html5-player"].currentTime = target;
    elements["html5-player"].play().catch((error) => {
      if (!["AbortError", "NotAllowedError"].includes(error.name)) showToast("Không thể phát video. Hãy thử lại.", "error");
    });
  }
}

function syncSubtitle() {
  if (!state.cues.length) return;
  const currentTime = getPlaybackTime();
  if (currentTime === null) return;

  // 1. A-B Loop Enforce
  if (state.isLooping && state.loopA !== null && state.loopB !== null && state.loopB > state.loopA) {
    if (currentTime >= state.loopB || currentTime < state.loopA - 0.25) {
      seekToTime(state.loopA);
      return;
    }
  }

  // 2. Playback position throttled persistence (every 2.5s)
  if (state.currentJob?.id && (!state._lastPosSave || Date.now() - state._lastPosSave > 2500)) {
    state._lastPosSave = Date.now();
    try {
      localStorage.setItem(`vietsub_pos_${state.currentJob.id}`, String(currentTime));
    } catch {}
  }

  // 3. Update Visual Subtitle Timeline Playhead
  updateTimelinePlayhead(currentTime);

  const cueIndex = findActiveCue(currentTime);

  // 4. Word-Level Karaoke Highlight (runs every frame for active cue)
  if (cueIndex >= 0 && state.cues[cueIndex]?.words?.length) {
    updateWordKaraoke(cueIndex, currentTime);
  }

  renderSubtitleOverlay(cueIndex);

  // 5. Cue Change Handler
  if (cueIndex === state.activeCueIndex) return;
  state.activeCueIndex = cueIndex;

  // Update transcript row active highlight
  document.querySelectorAll(".cue-item-card.is-active, .cue-row.active").forEach((row) => {
    row.classList.remove("is-active", "active", "is-active-playback");
  });
  const activeRow = document.querySelector(`.cue-item-card[data-cue-index="${cueIndex}"], .cue-row[data-cue-index="${cueIndex}"]`);
  if (activeRow) {
    activeRow.classList.add("is-active", "active", "is-active-playback");
    if (state.autoFollowCue && !state.autoFollowPaused && !state.isCinemaMode) {
      scrollCueRowIntoView(activeRow);
    }
  }

  // Update timeline cue block highlight
  document.querySelectorAll(".timeline-cue-block.is-active").forEach((b) => b.classList.remove("is-active"));
  if (cueIndex >= 0) {
    document.querySelector(`.timeline-cue-block[data-cue-index="${cueIndex}"]`)?.classList.add("is-active");
  }
}

function getPlaybackTime() {
  const html5Player = elements["html5-player"];
  if (!html5Player.hidden && Number.isFinite(html5Player.currentTime)) {
    return html5Player.currentTime;
  }
  if (state.playerReady && typeof state.player?.getCurrentTime === "function") {
    return state.player.getCurrentTime();
  }
  return null;
}

function findActiveCue(currentTime) {
  let low = 0;
  let high = state.cues.length - 1;
  let candidate = -1;
  while (low <= high) {
    const middle = Math.floor((low + high) / 2);
    if (state.cues[middle].start <= currentTime) {
      candidate = middle;
      low = middle + 1;
    } else high = middle - 1;
  }
  if (candidate < 0) return -1;
  const cue = state.cues[candidate];
  return currentTime <= cue.start + cue.duration + 0.25 ? candidate : -1;
}

function downloadSubtitle(format) {
  if (state.currentJob?.status === "COMPLETED") {
    window.location.assign(state.currentJob.download_urls[format]);
  }
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  let payload = null;
  try { payload = await response.json(); } catch { payload = {}; }
  if (!response.ok) throw new Error(formatApiError(payload));
  return payload;
}

function formatApiError(payload) {
  if (typeof payload?.detail === "string") return payload.detail;
  if (payload?.message) {
    const reason = payload.details?.transcription_error || payload.details?.reason;
    return `${payload.message}${reason ? ` ${reason}` : ""}`;
  }
  if (Array.isArray(payload?.detail)) return "Liên kết hoặc lựa chọn chưa hợp lệ.";
  return "Máy chủ không thể xử lý yêu cầu.";
}

function setLoading(loading) {
  elements["submit-button"].disabled = loading;
  elements["submit-button"].querySelector("span").textContent = loading ? "Đang tạo…" : "Dịch video";
}

function providerLabel(provider) {
  return { auto: "Tự động có dự phòng", contextual: "LLM ngữ cảnh", gemini: "Gemini", groq: "Groq", azure: "Azure", local: "Dịch cục bộ", lara: "Lara", youtube: "YouTube", google: "Google", iflytek: "iFlytek", original: "Bản gốc" }[provider] || provider || "Đang chọn";
}

function platformLabel(platform) {
  return {
    youtube: "YouTube", tiktok: "TikTok", douyin: "Douyin", facebook: "Facebook",
    instagram: "Instagram", vimeo: "Vimeo", bilibili: "Bilibili", x: "X/Twitter",
    dailymotion: "Dailymotion",
  }[platform] || (platform ? platform.charAt(0).toUpperCase() + platform.slice(1) : "Video");
}

function platformShort(platform) {
  return {
    youtube: "YT", tiktok: "TT", douyin: "DY", facebook: "FB", instagram: "IG",
    vimeo: "VM", bilibili: "BL", x: "X", dailymotion: "DM",
  }[platform] || "WEB";
}

function updateProviderAvailability() {
  const youtubeOption = elements["translation-provider"].querySelector('option[value="youtube"]');
  if (!youtubeOption) return;
  let isYouTube = false;
  try {
    const host = new URL(elements["video-url"].value.trim()).hostname.replace(/^www\./, "");
    isYouTube = host === "youtu.be" || host === "youtube.com" || host.endsWith(".youtube.com");
  } catch {
    isYouTube = false;
  }
  youtubeOption.disabled = !isYouTube;
  if (!isYouTube && elements["translation-provider"].value === "youtube") {
    elements["translation-provider"].value = "auto";
  }
}

function languageLabel(language) {
  return { vi: "Tiếng Việt", en: "Tiếng Anh", zh: "Tiếng Trung", "zh-CN": "Trung giản thể", "zh-TW": "Trung phồn thể" }[language] || language;
}

async function refreshGlossary() {
  const list = document.getElementById("glossary-list");
  const sourceLanguage = document.getElementById("glossary-language").value;
  const targetLanguage = elements["target-language"].value;
  try {
    const query = new URLSearchParams({ source_language: sourceLanguage, target_language: targetLanguage });
    const data = await fetchJson(`/api/v1/glossary?${query}`);
    list.replaceChildren();
    if (!data.terms.length) {
      list.textContent = "Chưa có thuật ngữ cho cặp ngôn ngữ này.";
      return;
    }
    for (const term of data.terms) {
      const row = document.createElement("div");
      row.className = "glossary-item-row glossary-row";
      const description = document.createElement("span");
      description.textContent = `${term.source_term} → ${term.do_not_translate ? "giữ nguyên" : term.preferred_translation}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-danger btn-sm secondary-button";
      remove.textContent = "Xóa";
      remove.addEventListener("click", async () => {
        try {
          await fetchJson(`/api/v1/glossary/terms/${term.id}`, { method: "DELETE" });
          await refreshGlossary();
          showToast("Đã xóa thuật ngữ", "success");
        } catch (error) { list.textContent = error.message; }
      });
      row.append(description, remove);
      list.append(row);
    }
  } catch (error) { list.textContent = error.message; }
}

document.getElementById("advanced-settings").addEventListener("toggle", (event) => {
  if (event.target.open) void refreshGlossary();
});
document.getElementById("glossary-language").addEventListener("change", () => void refreshGlossary());
elements["target-language"].addEventListener("change", () => {
  if (document.getElementById("advanced-settings").open) void refreshGlossary();
});
document.getElementById("glossary-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const source = document.getElementById("glossary-source");
  const target = document.getElementById("glossary-target");
  const protect = document.getElementById("glossary-protect");
  try {
    await fetchJson("/api/v1/glossary/terms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source_language: document.getElementById("glossary-language").value,
        target_language: elements["target-language"].value,
        source_term: source.value.trim(),
        preferred_translation: target.value.trim(),
        do_not_translate: protect.checked,
      }),
    });
    source.value = "";
    target.value = "";
    await refreshGlossary();
    showToast("Đã thêm thuật ngữ vào từ điển", "success");
  } catch (error) { document.getElementById("glossary-list").textContent = error.message; }
});

function showCapabilities(capabilities) {
  document.getElementById("capabilities-summary").textContent = [
    `ASR: ${capabilities.asr?.default?.available ? "FasterWhisper" : "chưa cài"}`,
    `Chính xác: ${capabilities.asr?.precision?.available ? "WhisperX" : "cần cài WhisperX"}`,
    `Tách âm AI: ${capabilities.stem_separation?.available ? "sẵn sàng" : "tùy chọn, chưa bật"}`,
    `FFmpeg: ${capabilities.ffmpeg?.available ? "sẵn sàng" : "chưa cài"}`,
    `Google: ${capabilities.translation?.google?.status || "chưa kiểm tra"}${capabilities.translation?.google?.retry_after_seconds ? ` (${capabilities.translation.google.retry_after_seconds}s cooldown)` : ""}`,
    ...["local", "gemini", "groq", "azure"].map((name) => `${providerLabel(name)}: ${capabilities.translation?.[name]?.status === "not_configured" ? "chưa cấu hình" : capabilities.translation?.[name]?.available ? "sẵn sàng" : "tạm chưa sẵn sàng"}`),
    `Edge TTS: ${capabilities.tts?.edge_health?.status || "chưa kiểm tra"}`,
    `ASR ${capabilities.asr?.runtime?.device ? "thực tế" : "dự kiến"}: ${capabilities.asr?.runtime?.device || capabilities.compute?.device || "cpu"} ${capabilities.asr?.runtime?.compute_type || capabilities.compute?.compute_type || ""}`,
  ].join(" · ");
  const mode = elements["dubbing-mode"];
  if (!mode.querySelector('option[value="ai_background"]')) {
    const option = document.createElement("option");
    option.value = "ai_background";
    option.textContent = "AI tách giọng gốc, giữ âm nền + Việt";
    option.disabled = !capabilities.stem_separation?.available;
    option.title = option.disabled ? "Cài audio-separator và bật ENABLE_AI_STEM_SEPARATION=true" : "";
    mode.append(option);
  }
  for (const select of [elements["translation-provider"], elements["live-translation-provider"]]) {
    for (const name of ["lara", "iflytek", "contextual", "gemini", "groq", "azure", "local"]) {
      const option = select.querySelector(`option[value="${name}"]`);
      if (option) option.disabled = !capabilities.translation?.[name]?.available;
      if (option?.disabled && select.value === name) select.value = "auto";
    }
  }
}

function ensureLanguageOptions() {
  const additions = [
    ["zh-CN", "Trung giản thể (Simplified)"],
    ["zh-TW", "Trung phồn thể (Taiwan)"],
  ];
  for (const id of ["source-language", "target-language"]) {
    const select = elements[id];
    for (const [value, label] of additions) {
      if (select.querySelector(`option[value="${value}"]`)) continue;
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.append(option);
    }
  }
}

function formatEta(seconds, status) {
  if (status === "COMPLETED") return "Đã xong";
  if (status === "FAILED") return "Đã dừng do lỗi";
  if (status === "CANCELLED") return "Đã hủy";
  if (status === "PAUSED") return "Đang tạm dừng";
  if (!Number.isFinite(Number(seconds))) return "Đang tính…";
  const total = Math.max(0, Math.round(Number(seconds)));
  if (total < 60) return `~${total} giây`;
  return `~${Math.ceil(total / 60)} phút`;
}

function formatTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(value));
}

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function toClock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(total / 60);
  const remaining = total % 60;
  return `${String(minutes).padStart(2, "0")}:${String(remaining).padStart(2, "0")}`;
}

function saveFormDraft() {
  const draft = {
    videoUrl: elements["video-url"].value,
    sourceLanguage: elements["source-language"].value,
    targetLanguage: elements["target-language"].value,
    provider: elements["translation-provider"].value,
    qualityProfile: elements["quality-profile"].value,
    autoTranscribe: elements["auto-transcribe"].checked,
    dubbingVoice: elements["dubbing-voice"].value,
    dubbingRate: elements["dubbing-rate"].value,
    dubbingVoiceVolume: elements["dubbing-voice-volume"].value,
    dubbingOriginalVolume: elements["dubbing-original-volume"].value,
    dubbingPreserveBackground: elements["dubbing-preserve-background"].checked,
    dubbingIncludeSubtitles: elements["dubbing-include-subtitles"].checked,
    dubbingMode: elements["dubbing-mode"].value,
  };
  localStorage.setItem(FORM_DRAFT_KEY, JSON.stringify(draft));
}

function setSavedSelect(id, value) {
  const select = elements[id];
  if (value !== undefined && [...select.options].some((option) => option.value === String(value))) {
    select.value = String(value);
  }
}

function restoreFormDraft() {
  try {
    const draft = JSON.parse(localStorage.getItem(FORM_DRAFT_KEY) || "{}");
    if (draft.videoUrl) elements["video-url"].value = draft.videoUrl;
    setSavedSelect("source-language", draft.sourceLanguage);
    setSavedSelect("target-language", draft.targetLanguage);
    setSavedSelect("translation-provider", draft.provider);
    setSavedSelect("quality-profile", draft.qualityProfile);
    if (typeof draft.autoTranscribe === "boolean") elements["auto-transcribe"].checked = draft.autoTranscribe;
    setSavedSelect("dubbing-voice", draft.dubbingVoice);
    setSavedSelect("dubbing-rate", draft.dubbingRate);
    setSavedSelect("dubbing-mode", draft.dubbingMode);
    for (const [id, value] of [["dubbing-voice-volume", draft.dubbingVoiceVolume], ["dubbing-original-volume", draft.dubbingOriginalVolume]]) {
      if (value !== undefined && elements[id]) elements[id].value = value;
    }
    if (typeof draft.dubbingPreserveBackground === "boolean") elements["dubbing-preserve-background"].checked = draft.dubbingPreserveBackground;
    if (typeof draft.dubbingIncludeSubtitles === "boolean") elements["dubbing-include-subtitles"].checked = draft.dubbingIncludeSubtitles;
  } catch {
    localStorage.removeItem(FORM_DRAFT_KEY);
  }
}

function populateFormFromJob(job) {
  if (!job) return;
  elements["video-url"].value = job.video_url || elements["video-url"].value;
  setSavedSelect("source-language", job.source_language_requested);
  setSavedSelect("target-language", job.target_language);
  setSavedSelect("translation-provider", job.provider_requested);
  setSavedSelect("quality-profile", job.quality_profile);
  if (typeof job.auto_transcribe === "boolean") elements["auto-transcribe"].checked = job.auto_transcribe;
  updateProviderAvailability();
  detectUrlPlatform();
  saveFormDraft();
}

function restoreSettings() {
  const fontSize = localStorage.getItem("vietsub-font-size") || "32";
  const opacity = localStorage.getItem("vietsub-opacity") || "72";
  const showOriginal = localStorage.getItem("vietsub-show-original") !== "false";
  const preset = localStorage.getItem("vietsub-subtitle-preset") || "classic_cinema";
  const font = localStorage.getItem("vietsub-font-family");
  const pos = localStorage.getItem("vietsub-position");
  const color = localStorage.getItem("vietsub-color");

  if (elements["font-size"]) {
    elements["font-size"].value = fontSize;
    elements["font-size-value"].value = `${fontSize}px`;
    document.documentElement.style.setProperty("--subtitle-size", `${fontSize}px`);
  }
  if (elements["background-opacity"]) {
    elements["background-opacity"].value = opacity;
    elements["background-opacity-value"].value = `${opacity}%`;
    document.documentElement.style.setProperty("--subtitle-opacity", Number(opacity) / 100);
  }
  if (elements["show-original"]) elements["show-original"].checked = showOriginal;

  applySubtitlePreset(preset);
  if (font) {
    document.documentElement.style.setProperty("--subtitle-font", font);
    const fontSelect = document.getElementById("subtitle-font-family");
    if (fontSelect) fontSelect.value = font;
  }
  if (pos && elements["subtitle-overlay"]) {
    elements["subtitle-overlay"].dataset.position = pos;
    const posSelect = document.getElementById("subtitle-position");
    if (posSelect) posSelect.value = pos;
  }
  if (color) {
    if (elements["subtitle-vi"]) elements["subtitle-vi"].style.color = color;
    const colorInput = document.getElementById("subtitle-text-color");
    if (colorInput) colorInput.value = color;
  }

  // Restore history view mode
  const savedViewMode = localStorage.getItem("vietsub-history-view-mode") || "grid";
  if (savedViewMode === "list") {
    document.getElementById("history-view-list-btn")?.click();
  }
}

/* -----------------------------------------------------------------------------
   HISTORY SEARCH, STATUS FILTERS & VIEW MODE
   ----------------------------------------------------------------------------- */
document.getElementById("history-search-input")?.addEventListener("input", (e) => {
  state.historySearch = e.target.value.trim().toLocaleLowerCase("vi");
  renderHistoryFiltered();
});

document.querySelectorAll(".history-status-pill").forEach((pill) => {
  pill.addEventListener("click", () => {
    document.querySelectorAll(".history-status-pill").forEach((p) => p.classList.remove("is-active"));
    pill.classList.add("is-active");
    state.historyStatusFilter = pill.dataset.statusFilter || "all";
    renderHistoryFiltered();
  });
});

document.getElementById("history-view-grid-btn")?.addEventListener("click", () => {
  document.getElementById("history-view-grid-btn")?.classList.add("is-active");
  document.getElementById("history-view-list-btn")?.classList.remove("is-active");
  const list = elements["history-list"];
  if (list) {
    list.classList.remove("view-list");
    list.classList.add("view-grid");
  }
  localStorage.setItem("vietsub-history-view-mode", "grid");
});

document.getElementById("history-view-list-btn")?.addEventListener("click", () => {
  document.getElementById("history-view-list-btn")?.classList.add("is-active");
  document.getElementById("history-view-grid-btn")?.classList.remove("is-active");
  const list = elements["history-list"];
  if (list) {
    list.classList.remove("view-grid");
    list.classList.add("view-list");
  }
  localStorage.setItem("vietsub-history-view-mode", "list");
});

/* -----------------------------------------------------------------------------
   INTERACTIVE DEMO (HOME VIEW)
   ----------------------------------------------------------------------------- */
document.querySelectorAll(".demo-mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".demo-mode-btn").forEach((b) => b.classList.remove("is-active"));
    btn.classList.add("is-active");
    const mode = btn.dataset.demoMode;
    const box = document.getElementById("demo-subtitle-box");
    const cueVi = document.getElementById("demo-cue-vi");
    const cueEn = document.getElementById("demo-cue-en");
    if (!box || !cueVi || !cueEn) return;

    box.className = `demo-subtitle-display mode-${mode}`;
    if (mode === "bilingual") {
      cueVi.hidden = false;
      cueEn.hidden = false;
    } else if (mode === "vi") {
      cueVi.hidden = false;
      cueEn.hidden = true;
    } else if (mode === "original") {
      cueVi.hidden = true;
      cueEn.hidden = false;
    }
  });
});

document.getElementById("demo-play-audio-btn")?.addEventListener("click", async () => {
  const btn = document.getElementById("demo-play-audio-btn");
  btn.disabled = true;
  const audio = new Audio("/api/v1/voices/preview.mp3?voice=vi-VN-HoaiMyNeural");
  audio.onended = () => { btn.disabled = false; };
  audio.onerror = () => { btn.disabled = false; showToast("Không thể tải giọng Edge TTS. Hãy thử lại.", "error"); };
  try { await audio.play(); } catch { audio.onerror(); }
});

/* -----------------------------------------------------------------------------
   SETTINGS 5-TAB SWITCHER
   ----------------------------------------------------------------------------- */
document.querySelectorAll(".settings-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".settings-tab-btn").forEach((b) => {
      b.classList.remove("is-active");
      b.setAttribute("aria-selected", "false");
    });
    btn.classList.add("is-active");
    btn.setAttribute("aria-selected", "true");

    const targetTab = btn.dataset.settingsTab;
    document.querySelectorAll(".settings-tab-panel").forEach((panel) => {
      panel.hidden = panel.id !== targetTab;
    });
  });
});

/* -----------------------------------------------------------------------------
   KEYBOARD SHORTCUTS & MODAL
   ----------------------------------------------------------------------------- */
const shortcutsModal = document.getElementById("shortcuts-modal");
document.getElementById("shortcuts-modal-btn")?.addEventListener("click", () => {
  shortcutsModal.hidden = false;
});
document.getElementById("close-shortcuts-modal-btn")?.addEventListener("click", () => {
  shortcutsModal.hidden = true;
});
shortcutsModal?.addEventListener("click", (e) => {
  if (e.target === shortcutsModal) shortcutsModal.hidden = true;
});

/* =============================================================================
   VIETSUB FLOW V6 — INTERACTIVE ENGINE IMPLEMENTATION
   ============================================================================= */

// 1. SUBTITLE VIEW MODE & CINEMA MODE
function normalizeSubtitleViewMode(mode) {
  if (mode === "off" || mode === "hidden") return "hidden";
  if (mode === "original" || mode === "source") return "source";
  if (mode === "vietnamese" || mode === "vi") return "vi";
  return "bilingual";
}

function renderSubtitleOverlay(cueIndex = state.activeCueIndex) {
  const overlay = elements["subtitle-overlay"];
  const translated = elements["subtitle-vi"];
  const original = elements["subtitle-original"];
  if (!overlay || !translated || !original) return;

  const mode = normalizeSubtitleViewMode(state.subtitleViewMode);
  const cue = cueIndex >= 0 ? state.cues[cueIndex] : null;
  const translatedText = cue?.translated_text || "";
  const originalText = cue?.original_text || "";
  if (translated.textContent !== translatedText) translated.textContent = translatedText;
  if (original.textContent !== originalText) original.textContent = originalText;

  overlay.hidden = mode === "hidden";
  overlay.style.opacity = cue && (translatedText || originalText) && mode !== "hidden" ? "1" : "0";
  translated.hidden = mode === "source";
  original.hidden = mode === "vi";
}

function applySubtitleViewMode(mode) {
  state.subtitleViewMode = mode;
  try { localStorage.setItem("vietsub_view_mode", mode); } catch {}
  if (elements["select-subtitle-view-mode"]) {
    elements["select-subtitle-view-mode"].value = mode;
  }
  renderSubtitleOverlay();
  const normalizedMode = normalizeSubtitleViewMode(mode);
  document.querySelectorAll(".cue-original-text, .cue-original").forEach((node) => {
    node.hidden = normalizedMode === "vi";
  });
}

function toggleCinemaMode(force) {
  state.isCinemaMode = typeof force === "boolean" ? force : !state.isCinemaMode;
  document.body.classList.toggle("cinema-mode", state.isCinemaMode);
  if (elements["btn-cinema-mode"]) {
    elements["btn-cinema-mode"].classList.toggle("is-active", state.isCinemaMode);
    elements["btn-cinema-mode"].innerHTML = state.isCinemaMode
      ? `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M8 3v3a2 2 0 0 1-2 2H3m18 0h-3a2 2 0 0 1-2-2V3m0 18v-3a2 2 0 0 1 2-2h3M3 16h3a2 2 0 0 1 2 2v3"/></svg><span>Thoát Cinema</span>`
      : `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg><span>Cinema</span>`;
  }
  if (state.isCinemaMode) {
    window.requestAnimationFrame(() => {
      document.querySelector(".video-frame-container")?.scrollIntoView({ block: "center", behavior: "smooth" });
      syncSubtitle();
    });
  }
  showToast(state.isCinemaMode ? "Đã bật chế độ Cinema (Tập trung)" : "Đã thoát chế độ Cinema", "info");
}

function setPlaybackSpeed(rate) {
  const speed = Number(rate) || 1.0;
  state.playbackSpeed = speed;
  if (!elements["html5-player"].hidden) {
    elements["html5-player"].playbackRate = speed;
  }
  if (state.playerReady && state.player?.setPlaybackRate) {
    state.player.setPlaybackRate(speed);
  }
  if (elements["select-playback-speed"]) {
    elements["select-playback-speed"].value = String(speed);
  }
  showToast(`Tốc độ phát: ${speed}x`, "info");
}

// 2. SENTENCE REPLAY & A-B LOOP
function replayCue(cue) {
  if (!cue) {
    if (state.activeCueIndex >= 0 && state.cues[state.activeCueIndex]) {
      cue = state.cues[state.activeCueIndex];
    } else {
      showToast("Chưa có câu nào được chọn để nghe lại", "info");
      return;
    }
  }
  seekToTime(cue.start);
  showToast(`Đang nghe lại: "${(cue.translated_text || cue.original_text || "").slice(0, 30)}..."`, "info");
}

function setLoopA() {
  const time = getPlaybackTime();
  if (time === null) return;
  state.loopA = time;
  updateLoopUI();
  showToast(`Điểm lặp A: ${toClock(time)}`, "info");
}

function setLoopB() {
  const time = getPlaybackTime();
  if (time === null) return;
  if (state.loopA !== null && time <= state.loopA) {
    showToast("Điểm B phải sau điểm A", "warning");
    return;
  }
  state.loopB = time;
  updateLoopUI();
  showToast(`Điểm lặp B: ${toClock(time)}`, "info");
}

function toggleLoop() {
  if (state.loopA === null || state.loopB === null) {
    showToast("Vui lòng đặt cả điểm A và B trước khi bật lặp", "info");
    return;
  }
  state.isLooping = !state.isLooping;
  updateLoopUI();
  showToast(state.isLooping ? `Đang lặp: ${toClock(state.loopA)} → ${toClock(state.loopB)}` : "Đã tắt lặp đoạn", "info");
}

function clearLoop() {
  state.loopA = null;
  state.loopB = null;
  state.isLooping = false;
  updateLoopUI();
  showToast("Đã xóa khoảng lặp A-B", "info");
}

function updateLoopUI() {
  const badge = elements["ab-loop-badge"];
  const toggleBtn = elements["btn-loop-toggle"];
  if (badge) {
    if (state.loopA !== null || state.loopB !== null) {
      badge.hidden = false;
      badge.textContent = `A: ${state.loopA !== null ? toClock(state.loopA) : "--:--"} | B: ${state.loopB !== null ? toClock(state.loopB) : "--:--"}`;
      badge.classList.toggle("is-looping", state.isLooping);
    } else {
      badge.hidden = true;
    }
  }
  if (toggleBtn) {
    toggleBtn.classList.toggle("is-active", state.isLooping);
    toggleBtn.textContent = state.isLooping ? "Dừng Loop" : "Lặp A-B";
  }
}

// 3. RESUME PLAYBACK POSITION
function checkResumePlaybackPosition(jobId) {
  const banner = elements["resume-playback-banner"];
  if (!banner || !jobId) return;
  const savedPos = parseFloat(localStorage.getItem(`vietsub_pos_${jobId}`) || "0");
  if (savedPos > 4) {
    state._savedResumePosition = savedPos;
    if (elements["resume-playback-time"]) {
      elements["resume-playback-time"].textContent = toClock(savedPos);
    }
    banner.hidden = false;
  } else {
    banner.hidden = true;
  }
}

function resumePlaybackPosition() {
  const pos = state._savedResumePosition;
  if (Number.isFinite(pos) && pos > 0) {
    seekToTime(pos);
    showToast(`Đã tiếp tục xem từ ${toClock(pos)}`, "success");
  }
  dismissResumePlayback();
}

function dismissResumePlayback() {
  const banner = elements["resume-playback-banner"];
  if (banner) banner.hidden = true;
  if (state.currentJob?.id) {
    localStorage.removeItem(`vietsub_pos_${state.currentJob.id}`);
  }
  state._savedResumePosition = null;
}

// 4. VISUAL SUBTITLE TIMELINE
function renderVisualTimeline(cues) {
  const track = elements["timeline-track"];
  const ruler = elements["timeline-ruler"];
  if (!track || !ruler) return;

  track.querySelectorAll(".timeline-cue-block").forEach((b) => b.remove());
  ruler.replaceChildren();

  if (!cues || !cues.length) return;

  const lastCue = cues[cues.length - 1];
  const maxTime = Math.max(lastCue.start + lastCue.duration, 30);
  state.timelineDuration = maxTime;

  // Ruler marks
  const step = maxTime > 300 ? 30 : 10;
  for (let t = 0; t <= maxTime; t += step) {
    const mark = document.createElement("span");
    mark.className = "ruler-mark";
    mark.style.left = `${(t / maxTime) * 100}%`;
    mark.textContent = toClock(t);
    ruler.appendChild(mark);
  }

  // Cue blocks
  const fragment = document.createDocumentFragment();
  cues.forEach((cue) => {
    const block = document.createElement("div");
    block.className = "timeline-cue-block";
    block.tabIndex = 0;
    block.setAttribute("role", "button");
    block.setAttribute("aria-label", `Cue ${cue.cue_index + 1}, ${toClock(cue.start)}`);
    block.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); seekToTime(cue.start); }
    });
    block.dataset.cueIndex = cue.cue_index;
    const leftPct = (cue.start / maxTime) * 100;
    const widthPct = Math.max(0.4, (cue.duration / maxTime) * 100);
    block.style.left = `${leftPct}%`;
    block.style.width = `${widthPct}%`;

    const label = document.createElement("span");
    label.className = "cue-block-label";
    label.textContent = `#${cue.cue_index + 1} ${cue.translated_text || cue.original_text || ""}`;
    block.appendChild(label);

    // Left Handle
    const leftHandle = document.createElement("div");
    leftHandle.className = "cue-resize-handle left";
    leftHandle.title = "Kéo để chỉnh mốc bắt đầu";
    setupTimelineDragHandle(leftHandle, cue, "start", maxTime);
    block.appendChild(leftHandle);

    // Right Handle
    const rightHandle = document.createElement("div");
    rightHandle.className = "cue-resize-handle right";
    rightHandle.title = "Kéo để chỉnh mốc kết thúc";
    setupTimelineDragHandle(rightHandle, cue, "end", maxTime);
    block.appendChild(rightHandle);

    block.addEventListener("click", (e) => {
      if (e.target.closest(".cue-resize-handle")) return;
      seekToTime(cue.start);
    });

    fragment.appendChild(block);
  });
  track.appendChild(fragment);
}

function setupTimelineDragHandle(handle, cue, edge, totalDuration) {
  handle.addEventListener("mousedown", (e) => {
    e.stopPropagation();
    e.preventDefault();
    const track = elements["timeline-track"];
    if (!track) return;
    const jobId = state.currentJob?.id;
    if (!jobId) return;
    const trackRect = track.getBoundingClientRect();
    const startX = e.clientX;
    const origStart = cue.start;
    const origDuration = cue.duration;
    let newStart = origStart;
    let newDuration = origDuration;

    function onMouseMove(moveEvent) {
      const deltaX = moveEvent.clientX - startX;
      const deltaTime = (deltaX / trackRect.width) * totalDuration;
      if (edge === "start") {
        newStart = Math.max(0, Math.min(origStart + deltaTime, origStart + origDuration - 0.2));
        newDuration = (origStart + origDuration) - newStart;
      } else {
        newDuration = Math.max(0.2, origDuration + deltaTime);
      }
      const block = handle.parentElement;
      if (block) {
        block.style.left = `${(newStart / totalDuration) * 100}%`;
        block.style.width = `${(newDuration / totalDuration) * 100}%`;
      }
    }

    async function onMouseUp() {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
      if (state.currentJob?.id !== jobId) return;
      if (Math.abs(newStart - origStart) > 0.05 || Math.abs(newDuration - origDuration) > 0.05) {
        cue.start = Number(newStart.toFixed(2));
        cue.duration = Number(newDuration.toFixed(2));

        try {
          await fetchJson(`/api/v1/jobs/${jobId}/cues/${cue.cue_index}/timing`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ start: cue.start, duration: cue.duration }),
          });
          if (state.currentJob?.id !== jobId) return;
          pushUndoAction({
            type: "timing",
            cue_index: cue.cue_index,
            prevStart: origStart,
            prevDuration: origDuration,
            newStart: cue.start,
            newDuration: cue.duration,
          });
          showToast(`Đã cập nhật timing câu #${cue.cue_index + 1}: ${toClock(cue.start)} (+${cue.duration.toFixed(1)}s)`, "success");
        } catch {
          cue.start = origStart;
          cue.duration = origDuration;
          if (state.currentJob?.id !== jobId) return;
          renderVisualTimeline(state.cues);
          showToast("Không thể lưu timing mới", "error");
        }
      }
    }

    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
  });
}

function updateTimelinePlayhead(currentTime) {
  const playhead = elements["timeline-playhead"];
  const display = elements["timeline-time-display"];
  const duration = state.timelineDuration || 60;
  if (playhead) {
    const pct = Math.min(100, Math.max(0, (currentTime / duration) * 100));
    playhead.style.left = `${pct}%`;
  }
  if (display) {
    display.textContent = toClock(currentTime);
  }
}

// 5. WORD-LEVEL KARAOKE & CONTEXT POPOVER
function updateWordKaraoke(cueIndex, currentTime) {
  const cue = state.cues[cueIndex];
  if (!cue?.words?.length) return;
  const activeRow = document.querySelector(`.cue-item-card[data-cue-index="${cueIndex}"]`);
  if (!activeRow) return;

  activeRow.querySelectorAll(".word-token").forEach((token) => {
    const start = parseFloat(token.dataset.start);
    const end = parseFloat(token.dataset.end);
    const isSpoken = currentTime >= start && currentTime <= end + 0.15;
    token.classList.toggle("is-spoken", isSpoken);
  });
}

function showWordPopover(word, cue, targetElement) {
  const popover = elements["word-context-popover"];
  if (!popover || !word) return;

  state.activeWordContext = { word, cue };
  elements["popover-word-text"].textContent = `“${word}”`;
  elements["popover-meaning-text"].textContent = cue.translated_text
    ? `Ngữ cảnh trong câu: "${cue.translated_text}"`
    : `Từ gốc trong video: [${toClock(cue.start)}]`;

  const rect = targetElement.getBoundingClientRect();
  popover.style.top = `${rect.bottom + window.scrollY + 6}px`;
  popover.style.left = `${Math.min(window.innerWidth - 300, Math.max(10, rect.left + window.scrollX - 50))}px`;
  popover.hidden = false;
}

function hideWordPopover() {
  const popover = elements["word-context-popover"];
  if (popover) popover.hidden = true;
  state.activeWordContext = null;
}

// 6. BOOKMARKS & SAVED PHRASES CRUD
async function loadBookmarks(jobId) {
  if (!jobId) return;
  try {
    const data = await fetchJson(`/api/v1/jobs/${jobId}/bookmarks`);
    state.bookmarks = data.bookmarks || [];
    renderBookmarksList();
  } catch {}
}

function renderBookmarksList() {
  const list = elements["bookmark-list"];
  const badge = elements["bookmark-count-badge"];
  if (!list) return;
  list.replaceChildren();

  if (badge) badge.textContent = state.bookmarks.length;

  if (!state.bookmarks.length) {
    list.innerHTML = `<div class="empty-state-box" style="padding:16px;">
      <p style="color:var(--text-muted);font-size:0.85rem;margin:0;">Chưa có dấu trang nào. Bấm "+ Dấu trang" để lưu mốc video thú vị.</p>
    </div>`;
    return;
  }

  const fragment = document.createDocumentFragment();
  state.bookmarks.forEach((bmk) => {
    const card = document.createElement("div");
    card.className = "saved-item-card";
    card.innerHTML = `
      <div style="min-width:0;flex:1;">
        <div style="display:flex;align-items:center;gap:6px;">
          <strong style="color:var(--primary);font-size:0.85rem;">[${toClock(bmk.timestamp)}]</strong>
          <span style="font-weight:600;font-size:0.88rem;color:var(--text-primary);">${escapeHtml(bmk.label || "Dấu trang")}</span>
        </div>
        ${bmk.note ? `<p style="margin:4px 0 0;font-size:0.8rem;color:var(--text-muted);">${escapeHtml(bmk.note)}</p>` : ""}
      </div>
      <div style="display:flex;gap:4px;">
        <button class="btn btn-secondary btn-xs btn-seek-bmk" type="button" title="Tua tới mốc này">
          <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"/></svg>
        </button>
        <button class="btn btn-secondary btn-xs btn-del-bmk" type="button" title="Xóa">
          <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/></svg>
        </button>
      </div>
    `;
    card.querySelector(".btn-seek-bmk")?.addEventListener("click", () => seekToTime(bmk.timestamp));
    card.querySelector(".btn-del-bmk")?.addEventListener("click", async () => {
      try {
        await fetchJson(`/api/v1/jobs/${bmk.job_id}/bookmarks/${bmk.id}`, { method: "DELETE" });
        state.bookmarks = state.bookmarks.filter((b) => b.id !== bmk.id);
        renderBookmarksList();
        showToast("Đã xóa dấu trang", "info");
      } catch { showToast("Không thể xóa dấu trang", "error"); }
    });
    fragment.appendChild(card);
  });
  list.appendChild(fragment);
}

async function addBookmarkForCue(cue) {
  if (!state.currentJob?.id) return;
  const label = prompt("Nhãn dấu trang:", cue.translated_text ? cue.translated_text.slice(0, 40) : `Đoạn ${toClock(cue.start)}`);
  if (label === null) return;
  try {
    const res = await fetchJson(`/api/v1/jobs/${state.currentJob.id}/bookmarks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        timestamp: cue.start,
        label: label.trim() || `Đoạn ${toClock(cue.start)}`,
        note: cue.original_text,
      }),
    });
    state.bookmarks.unshift(res.bookmark);
    renderBookmarksList();
    showToast(`Đã thêm dấu trang tại ${toClock(cue.start)}`, "success");
  } catch { showToast("Không thể thêm dấu trang", "error"); }
}

async function loadSavedPhrases() {
  try {
    const data = await fetchJson("/api/v1/saved-phrases");
    state.savedPhrases = data.phrases || [];
    renderSavedPhrasesList();
  } catch {}
}

function renderSavedPhrasesList() {
  const list = elements["saved-phrase-list"];
  if (!list) return;
  list.replaceChildren();

  if (!state.savedPhrases.length) {
    list.innerHTML = `<div class="empty-state-box" style="padding:16px;">
      <p style="color:var(--text-muted);font-size:0.85rem;margin:0;">Chưa có câu nào được lưu. Bạn có thể lưu câu hoặc cụm từ khi xem video.</p>
    </div>`;
    return;
  }

  const fragment = document.createDocumentFragment();
  state.savedPhrases.forEach((phrase) => {
    const card = document.createElement("div");
    card.className = "saved-item-card";
    card.innerHTML = `
      <div style="min-width:0;flex:1;">
        <strong style="color:var(--text-primary);font-size:0.88rem;display:block;">${escapeHtml(phrase.source_text)}</strong>
        <p style="color:var(--text-secondary);font-size:0.82rem;margin:3px 0 0;">→ ${escapeHtml(phrase.translated_text || "(chưa dịch)")}</p>
        ${phrase.timestamp !== null ? `<span style="font-size:0.75rem;color:var(--text-muted);">[${toClock(phrase.timestamp)}]</span>` : ""}
      </div>
      <div style="display:flex;gap:4px;">
        ${phrase.timestamp !== null ? `<button class="btn btn-secondary btn-xs btn-seek-phrase" type="button" title="Tua tới câu này"><svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><polygon points="5 3 19 12 5 21 5 3"/></svg></button>` : ""}
        <button class="btn btn-secondary btn-xs btn-del-phrase" type="button" title="Xóa"><svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/></svg></button>
      </div>
    `;
    card.querySelector(".btn-seek-phrase")?.addEventListener("click", () => seekToTime(phrase.timestamp));
    card.querySelector(".btn-del-phrase")?.addEventListener("click", async () => {
      try {
        await fetchJson(`/api/v1/saved-phrases/${phrase.id}`, { method: "DELETE" });
        state.savedPhrases = state.savedPhrases.filter((p) => p.id !== phrase.id);
        renderSavedPhrasesList();
        showToast("Đã xóa câu khỏi danh sách", "info");
      } catch { showToast("Không thể xóa câu", "error"); }
    });
    fragment.appendChild(card);
  });
  list.appendChild(fragment);
}

function exportSavedPhrases(format) {
  if (!state.savedPhrases.length) {
    showToast("Không có câu đã lưu để xuất", "info");
    return;
  }
  let content = "";
  let mimeType = "text/plain";
  let filename = `saved_phrases_${Date.now()}.txt`;
  if (format === "json") {
    content = JSON.stringify(state.savedPhrases, null, 2);
    mimeType = "application/json";
    filename = `saved_phrases_${Date.now()}.json`;
  } else {
    content = state.savedPhrases.map((p, idx) => `${idx + 1}. [${toClock(p.timestamp || 0)}] ${p.source_text}\n   → ${p.translated_text || ""}\n`).join("\n");
  }
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
  showToast(`Đã xuất danh sách câu (${format.toUpperCase()})`, "success");
}

// 7. SUBTITLE EDITOR V4 (INLINE EDIT, UNDO/REDO, SPLIT, MERGE, RETRANSLATE)
function startInlineCueEdit(cue, row) {
  const jobId = state.currentJob?.id;
  if (!jobId) return;
  const transSpan = row.querySelector(".cue-translated-text");
  if (!transSpan || row.querySelector(".inline-cue-editor")) return;

  const originalContent = cue.translated_text || "";
  transSpan.hidden = true;

  const form = document.createElement("form");
  form.className = "inline-cue-editor";
  form.innerHTML = `
    <textarea class="inline-edit-textarea" rows="2" aria-label="Subtitle translation"></textarea>
    <div class="inline-edit-actions">
      <span style="font-size:0.75rem;color:var(--text-muted);">Ctrl + Enter để Lưu · Esc để Hủy</span>
      <div style="display:flex;gap:6px;">
        <button type="button" class="btn btn-secondary btn-xs btn-cancel-edit">Hủy</button>
        <button type="submit" class="btn btn-primary btn-xs btn-save-edit">Lưu</button>
      </div>
    </div>
  `;

  const textarea = form.querySelector("textarea");
  textarea.value = originalContent;
  form.querySelector(".btn-cancel-edit").addEventListener("click", () => {
    form.remove();
    transSpan.hidden = false;
  });

  textarea.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      form.remove();
      transSpan.hidden = false;
    } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      form.requestSubmit();
    }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const newText = textarea.value.trim();
    if (!newText || newText === originalContent) {
      form.remove();
      transSpan.hidden = false;
      return;
    }

    try {
      await fetchJson(`/api/v1/jobs/${jobId}/cues/${cue.cue_index}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ translated_text: newText, locked: true }),
      });
      if (state.currentJob?.id !== jobId) return;
      pushUndoAction({
        type: "edit",
        cue_index: cue.cue_index,
        prevText: originalContent,
        newText,
      });
      cue.translated_text = newText;
      cue.manual_translation = true;
      transSpan.textContent = newText;
      transSpan.classList.add("is-manual");
      form.remove();
      transSpan.hidden = false;
      showToast("Đã lưu bản sửa phụ đề", "success");
    } catch (err) {
      showToast(err.message || "Không thể lưu bản sửa", "error");
    }
  });

  transSpan.parentElement.insertBefore(form, transSpan.nextSibling);
  textarea.focus();
  textarea.setSelectionRange(textarea.value.length, textarea.value.length);
}

function pushUndoAction(action) {
  state.undoStack.push(action);
  if (state.undoStack.length > 100) state.undoStack.shift();
  state.redoStack = [];
  updateUndoRedoUI();
}

let editorHistoryBusy = false;
async function applyHistoryAction(redo) {
  const stack = redo ? state.redoStack : state.undoStack;
  if (editorHistoryBusy || !stack.length || !state.currentJob?.id) return;
  const action = stack[stack.length - 1];
  const jobId = state.currentJob.id;
  editorHistoryBusy = true;
  updateUndoRedoUI();
  try {
    const timing = action.type === "timing";
    const body = timing
      ? { start: redo ? action.newStart : action.prevStart, duration: redo ? action.newDuration : action.prevDuration }
      : { translated_text: redo ? action.newText : action.prevText, locked: true };
    await fetchJson(`/api/v1/jobs/${jobId}/cues/${action.cue_index}${timing ? "/timing" : ""}`, {
      method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (state.currentJob?.id !== jobId) return;
    stack.pop();
    (redo ? state.undoStack : state.redoStack).push(action);
    await refreshCues(jobId);
    showToast(redo ? "Đã làm lại" : "Đã hoàn tác", "success");
  } catch (error) {
    showToast(error.message || "Không thể lưu. Lịch sử chỉnh sửa vẫn được giữ.", "error");
  } finally {
    editorHistoryBusy = false;
    updateUndoRedoUI();
  }
}
async function undoLastAction() { await applyHistoryAction(false); }
async function redoLastAction() { await applyHistoryAction(true); }

function updateUndoRedoUI() {
  if (elements["btn-undo-edit"]) {
    elements["btn-undo-edit"].disabled = editorHistoryBusy || !state.undoStack.length;
    elements["btn-undo-edit"].title = state.undoStack.length ? `Hoàn tác (${state.undoStack.length}) - Ctrl+Z` : "Hoàn tác (Ctrl+Z)";
  }
  if (elements["btn-redo-edit"]) {
    elements["btn-redo-edit"].disabled = editorHistoryBusy || !state.redoStack.length;
    elements["btn-redo-edit"].title = state.redoStack.length ? `Làm lại (${state.redoStack.length}) - Ctrl+Y` : "Làm lại (Ctrl+Y)";
  }
}

async function splitCueDialog(cue) {
  if (!state.currentJob?.id) return;
  const midTime = Number((cue.start + cue.duration / 2).toFixed(2));
  const splitInput = prompt(`Tách câu #${cue.cue_index + 1} tại mốc giây (${cue.start}s → ${cue.start + cue.duration}s):`, String(midTime));
  if (splitInput === null) return;
  const splitTime = parseFloat(splitInput);
  if (isNaN(splitTime) || splitTime <= cue.start || splitTime >= cue.start + cue.duration) {
    showToast("Mốc thời gian tách không hợp lệ", "error");
    return;
  }
  try {
    await fetchJson(`/api/v1/jobs/${state.currentJob.id}/cues/${cue.cue_index}/split`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ split_time: splitTime }),
    });
    state.undoStack = []; state.redoStack = []; updateUndoRedoUI();
    await refreshCues(state.currentJob.id);
    showToast(`Đã tách câu thành công tại ${splitTime}s`, "success");
  } catch (err) {
    showToast(err.message || "Không thể tách câu", "error");
  }
}

async function mergeCueDialog(cue) {
  if (!state.currentJob?.id) return;
  if (!confirm(`Bạn có chắc muốn gộp câu #${cue.cue_index + 1} với câu tiếp theo?`)) return;
  try {
    await fetchJson(`/api/v1/jobs/${state.currentJob.id}/cues/${cue.cue_index}/merge`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
    state.undoStack = []; state.redoStack = []; updateUndoRedoUI();
    await refreshCues(state.currentJob.id);
    showToast(`Đã gộp câu #${cue.cue_index + 1} với câu tiếp theo`, "success");
  } catch (err) {
    showToast(err.message || "Không thể gộp câu", "error");
  }
}

async function openTranslationCompare(cue) {
  if (!state.currentJob?.id) return;
  const jobId = state.currentJob.id;
  const modal = elements["modal-translation-compare"];
  if (!modal) return;

  elements["compare-modal-cue-tag"].textContent = `Câu #${cue.cue_index + 1} [${toClock(cue.start)}]`;
  elements["compare-source-text"].textContent = cue.original_text;
  elements["compare-current-text"].textContent = cue.translated_text || "(chưa có)";
  elements["compare-suggested-text"].textContent = "Đang kết nối AI dịch lại...";
  modal.hidden = false;

  state._pendingCompareCue = cue;
  state._newSuggestedTranslation = null;
  try {
    const res = await fetchJson(`/api/v1/jobs/${jobId}/cues/${cue.cue_index}/retranslate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: "auto" }),
    });
    if (state.currentJob?.id !== jobId || state._pendingCompareCue !== cue) return;
    state._newSuggestedTranslation = res.suggested_translation;
    elements["compare-suggested-text"].textContent = res.suggested_translation;
  } catch (err) {
    if (state.currentJob?.id !== jobId || state._pendingCompareCue !== cue) return;
    elements["compare-suggested-text"].textContent = `Không thể dịch lại: ${err.message}`;
  }
}

// 8. COMMAND PALETTE
const COMMAND_ITEMS = [
  { id: "cinema", label: "Bật / Thoát chế độ Cinema (Tập trung)", icon: "🖥️", action: () => toggleCinemaMode() },
  { id: "view-bilingual", label: "Chế độ xem: Song ngữ", icon: "🌐", action: () => applySubtitleViewMode("bilingual") },
  { id: "view-vi", label: "Chế độ xem: Chỉ tiếng Việt", icon: "🇻🇳", action: () => applySubtitleViewMode("vi") },
  { id: "view-source", label: "Chế độ xem: Chỉ ngôn ngữ gốc", icon: "🔤", action: () => applySubtitleViewMode("source") },
  { id: "view-hidden", label: "Ẩn hoàn toàn phụ đề", icon: "👁️‍🗨️", action: () => applySubtitleViewMode("hidden") },
  { id: "loop-toggle", label: "Bật / Tắt lặp đoạn A-B", icon: "🔁", action: () => toggleLoop() },
  { id: "replay-cue", label: "Nghe lại câu hiện tại", icon: "🔄", action: () => replayCue() },
  { id: "add-bookmark", label: "Thêm dấu trang tại vị trí phát", icon: "🔖", action: () => elements["btn-add-bookmark"]?.click() },
  { id: "subtab-style", label: "Mở Style Studio kiểu chữ phụ đề", icon: "🎨", action: () => document.querySelector('.subtab-btn[data-target="subtab-style"]')?.click() },
  { id: "subtab-saved", label: "Xem danh sách Dấu trang & Câu đã lưu", icon: "⭐", action: () => document.getElementById("subtab-saved-btn")?.click() },
  { id: "goto-history", label: "Chuyển tới Lịch sử phiên dịch", icon: "📁", action: () => switchView("view-history") },
  { id: "goto-realtime", label: "Chuyển tới Dịch livestream trực tiếp", icon: "🎙️", action: () => switchView("view-realtime") },
];

function openCommandPalette() {
  const modal = elements["command-palette-modal"];
  const input = elements["command-palette-input"];
  if (!modal || !input) return;
  modal.hidden = false;
  input.value = "";
  renderCommandList(COMMAND_ITEMS);
  input.focus();
}

function closeCommandPalette() {
  const modal = elements["command-palette-modal"];
  if (modal) modal.hidden = true;
}

function renderCommandList(items) {
  const list = elements["command-palette-list"];
  if (!list) return;
  list.replaceChildren();

  if (!items.length) {
    list.innerHTML = `<div style="padding:16px;text-align:center;color:var(--text-muted);font-size:0.85rem;">Không tìm thấy lệnh phù hợp</div>`;
    return;
  }

  items.forEach((item, idx) => {
    const row = document.createElement("div");
    row.className = `command-item${idx === 0 ? " is-selected" : ""}`;
    row.innerHTML = `<span style="font-size:1.1rem;">${item.icon}</span><span style="flex:1;">${item.label}</span>`;
    row.addEventListener("click", () => {
      closeCommandPalette();
      item.action();
    });
    list.appendChild(row);
  });
}

// 9. EVENT LISTENERS WIRING FOR V6 CONTROLS
elements["btn-cinema-mode"]?.addEventListener("click", () => toggleCinemaMode());
elements["select-subtitle-view-mode"]?.addEventListener("change", (e) => applySubtitleViewMode(e.target.value));
elements["select-playback-speed"]?.addEventListener("change", (e) => setPlaybackSpeed(e.target.value));

elements["btn-replay-cue"]?.addEventListener("click", () => replayCue());
elements["btn-loop-set-a"]?.addEventListener("click", setLoopA);
elements["btn-loop-set-b"]?.addEventListener("click", setLoopB);
elements["btn-loop-toggle"]?.addEventListener("click", toggleLoop);
elements["btn-loop-clear"]?.addEventListener("click", clearLoop);

elements["btn-add-bookmark"]?.addEventListener("click", () => {
  const t = getPlaybackTime() || 0;
  const activeCue = state.activeCueIndex >= 0 ? state.cues[state.activeCueIndex] : { start: t, translated_text: "", original_text: "" };
  addBookmarkForCue(activeCue);
});

elements["btn-resume-playback"]?.addEventListener("click", resumePlaybackPosition);
elements["btn-dismiss-resume"]?.addEventListener("click", dismissResumePlayback);

// Timeline controls
elements["btn-timeline-zoom-in"]?.addEventListener("click", () => {
  state.timelineZoom = Math.min(3, Number((state.timelineZoom + 0.25).toFixed(2)));
  if (elements["timeline-zoom-level"]) elements["timeline-zoom-level"].textContent = `${state.timelineZoom.toFixed(1)}x`;
  if (elements["timeline-track"]) elements["timeline-track"].style.transform = `scaleX(${state.timelineZoom})`;
});

elements["btn-timeline-zoom-out"]?.addEventListener("click", () => {
  state.timelineZoom = Math.max(0.5, Number((state.timelineZoom - 0.25).toFixed(2)));
  if (elements["timeline-zoom-level"]) elements["timeline-zoom-level"].textContent = `${state.timelineZoom.toFixed(1)}x`;
  if (elements["timeline-track"]) elements["timeline-track"].style.transform = `scaleX(${state.timelineZoom})`;
});

elements["btn-toggle-timeline"]?.addEventListener("click", () => {
  const body = document.querySelector(".timeline-body");
  if (body) {
    body.hidden = !body.hidden;
    elements["btn-toggle-timeline"].textContent = body.hidden ? "Mở Timeline" : "Thu gọn";
  }
});

// Popover controls
elements["popover-close-btn"]?.addEventListener("click", hideWordPopover);
elements["popover-copy-btn"]?.addEventListener("click", () => {
  if (state.activeWordContext?.word) {
    navigator.clipboard.writeText(state.activeWordContext.word);
    showToast("Đã sao chép từ", "success");
    hideWordPopover();
  }
});

elements["popover-save-phrase-btn"]?.addEventListener("click", async () => {
  const ctx = state.activeWordContext;
  if (!ctx?.word) return;
  try {
    const res = await fetchJson("/api/v1/saved-phrases", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        job_id: state.currentJob?.id || null,
        source_text: ctx.word,
        translated_text: ctx.cue?.translated_text || null,
        timestamp: ctx.cue?.start || null,
        note: ctx.cue ? `Từ câu: "${ctx.cue.original_text}"` : null,
      }),
    });
    state.savedPhrases.unshift(res.phrase);
    renderSavedPhrasesList();
    showToast(`Đã lưu cụm từ "${ctx.word}"`, "success");
    hideWordPopover();
  } catch (err) {
    showToast("Không thể lưu cụm từ", "error");
  }
});

// Saved phrases export
elements["btn-export-phrases-json"]?.addEventListener("click", () => exportSavedPhrases("json"));
elements["btn-export-phrases-txt"]?.addEventListener("click", () => exportSavedPhrases("txt"));

// Undo / Redo
elements["btn-undo-edit"]?.addEventListener("click", undoLastAction);
elements["btn-redo-edit"]?.addEventListener("click", redoLastAction);

// Translation compare modal
elements["btn-close-compare-modal"]?.addEventListener("click", () => {
  elements["modal-translation-compare"].hidden = true;
});
elements["btn-keep-current-translation"]?.addEventListener("click", () => {
  elements["modal-translation-compare"].hidden = true;
});
elements["btn-accept-new-translation"]?.addEventListener("click", async () => {
  const cue = state._pendingCompareCue;
  const newText = state._newSuggestedTranslation;
  if (!cue || !newText || !state.currentJob?.id) return;
  const jobId = state.currentJob.id;

  try {
    await fetchJson(`/api/v1/jobs/${jobId}/cues/${cue.cue_index}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ translated_text: newText, locked: true }),
    });
    if (state.currentJob?.id !== jobId) return;
    pushUndoAction({
      type: "edit",
      cue_index: cue.cue_index,
      prevText: cue.translated_text,
      newText,
    });
    cue.translated_text = newText;
    cue.manual_translation = true;
    await refreshCues(jobId);
    elements["modal-translation-compare"].hidden = true;
    showToast("Đã áp dụng bản dịch mới", "success");
  } catch (err) {
    showToast(err.message || "Không thể cập nhật bản dịch mới", "error");
  }
});

// Command palette listeners
elements["command-palette-input"]?.addEventListener("input", (e) => {
  const q = e.target.value.trim().toLowerCase();
  const filtered = COMMAND_ITEMS.filter((item) => item.label.toLowerCase().includes(q));
  renderCommandList(filtered);
});

elements["command-palette-modal"]?.addEventListener("click", (e) => {
  if (e.target === elements["command-palette-modal"]) closeCommandPalette();
});

// Global Keydown Handler
window.addEventListener("keydown", (e) => {
  const isInput = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) || document.activeElement?.isContentEditable;

  // Escape closes any open modal/popover
  if (e.key === "Escape") {
    if (!shortcutsModal.hidden) shortcutsModal.hidden = true;
    if (elements["modal-translation-compare"] && !elements["modal-translation-compare"].hidden) {
      elements["modal-translation-compare"].hidden = true;
    }
    if (elements["command-palette-modal"] && !elements["command-palette-modal"].hidden) {
      closeCommandPalette();
    }
    hideWordPopover();
    return;
  }

  // Ctrl/Cmd + K: Command Palette
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    openCommandPalette();
    return;
  }

  // Ctrl/Cmd + Z: Undo
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z") {
    if (!isInput) {
      e.preventDefault();
      void undoLastAction();
      return;
    }
  }

  // Ctrl/Cmd + Y or Ctrl/Cmd + Shift + Z: Redo
  if (((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") || ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "z")) {
    if (!isInput) {
      e.preventDefault();
      void redoLastAction();
      return;
    }
  }

  // Ctrl/Cmd + B: Toggle Sidebar
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
    e.preventDefault();
    toggleSidebar();
    return;
  }

  if (isInput) return;

  if (e.key === "?" && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    shortcutsModal.hidden = !shortcutsModal.hidden;
    return;
  }

  if (e.code === "Space") {
    e.preventDefault();
    if (state.playerReady && state.player?.getPlayerState) {
      const pState = state.player.getPlayerState();
      if (pState === 1) state.player.pauseVideo();
      else state.player.playVideo();
    } else if (!elements["html5-player"].hidden) {
      if (elements["html5-player"].paused) elements["html5-player"].play();
      else elements["html5-player"].pause();
    }
  } else if (e.key === "ArrowLeft") {
    e.preventDefault();
    const cur = getPlaybackTime();
    if (cur !== null) {
      seekToTime(Math.max(0, cur - 5));
    }
  } else if (e.key === "ArrowRight") {
    e.preventDefault();
    const cur = getPlaybackTime();
    if (cur !== null) {
      seekToTime(cur + 5);
    }
  } else if (e.key.toLowerCase() === "r" && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    replayCue();
  } else if (e.key.toLowerCase() === "l" && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    toggleLoop();
  } else if (e.key.toLowerCase() === "c" && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    toggleCinemaMode();
  } else if ((e.ctrlKey || e.metaKey) && e.key === "f") {
    e.preventDefault();
    elements["search-transcript"]?.focus();
    elements["search-transcript"]?.select();
  }
});

window.addEventListener("beforeunload", () => {
  if (state.realtime.active) stopRealtime();
  closeUpdates();
});

/* -----------------------------------------------------------------------------
   INITIALIZATION
   ----------------------------------------------------------------------------- */
(async function initialize() {
  // 1. Restore Theme (Default Light)
  const savedTheme = localStorage.getItem(THEME_KEY) || "light";
  applyTheme(savedTheme);

  // 1b. Restore Sidebar Collapsed State (Desktop only)
  const savedCollapsed = localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true";
  if (window.innerWidth >= 1024 && savedCollapsed) {
    setSidebarCollapsed(true);
  }

  // 2. Restore Form, Settings & Platform Detection
  ensureLanguageOptions();
  restoreSettings();
  restoreFormDraft();
  updateProviderAvailability();
  detectUrlPlatform();

  // 2b. Restore V6 Preferences
  applySubtitleViewMode(state.subtitleViewMode);
  void loadSavedPhrases();

  // 3. Routing from hash if present
  const hash = window.location.hash.replace("#", "");
  if (hash && VIEW_TITLES[`view-${hash}`]) {
    switchView(`view-${hash}`, false);
  }

  // 4. Check Health & Capabilities
  try {
    const health = await fetchJson("/api/v1/health");
    showCapabilities(health.capabilities || {});
    const laraOption = elements["translation-provider"].querySelector('option[value="lara"]');
    if (laraOption && !health.lara_configured) {
      laraOption.disabled = true;
      laraOption.textContent = "Lara · cần access key runtime";
    }
  } catch {
    // Health metadata is helpful but must not block the existing translation flow.
  }

  // 5. Load History & Restore Active Job
  const jobs = await loadHistory();
  const activeJob = localStorage.getItem("vietsub-active-job") || jobs?.[0]?.id;
  if (activeJob) {
    let restoredJob = null;
    try {
      restoredJob = await selectJob(activeJob, false);
    } catch {
      localStorage.removeItem("vietsub-active-job");
    }
    if (restoredJob) await resumeAfterServerRestart(restoredJob);
  }
})();
