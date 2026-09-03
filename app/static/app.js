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
  realtime: {
    socket: null, active: false, manuallyPaused: false, recorder: null, stream: null,
    audioContext: null, analyser: null, levelTimer: null, captureTimer: null,
    reconnectTimer: null, reconnectAttempt: 0, rms: 0, ttsQueue: [], ttsPlaying: false,
    sourceMode: "browser", sourceUrl: null, positionTimer: null,
  },
  historyMode: "active",
};

const FORM_DRAFT_KEY = "vietsub-form-draft";

const elements = Object.fromEntries(
  [
    "translation-form", "live-translation-form", "flow-offline", "flow-live", "video-url", "live-video-url", "source-language", "target-language",
    "translation-provider", "auto-transcribe", "submit-button", "message",
    "live-source-language", "live-latency", "live-translation-provider", "live-tts", "live-submit-button",
    "player-placeholder", "player-placeholder-title", "player-placeholder-hint",
    "source-link", "youtube-player", "html5-player", "dubbing-audio-player", "realtime-tts-player", "subtitle-overlay",
    "subtitle-original", "subtitle-vi",
    "video-meta", "cue-count", "transcript-list", "search-transcript",
    "download-srt", "download-vtt", "export-mp4", "show-original", "font-size",
    "font-size-value", "background-opacity", "background-opacity-value",
    "job-progress", "job-status", "progress-title", "progress-description",
    "progress-percent", "progress-bar", "progress-step", "progress-segments",
    "progress-eta", "progress-updated", "job-error", "cancel-job", "retry-job",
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
  ].map((id) => [id, document.getElementById(id)]),
);

window.onYouTubeIframeAPIReady = () => {
  if (state.pendingVideoId) createPlayer(state.pendingVideoId);
};

elements["video-url"].addEventListener("input", () => {
  updateProviderAvailability();
  saveFormDraft();
});
for (const id of [
  "source-language", "target-language", "translation-provider", "auto-transcribe",
  "dubbing-voice", "dubbing-rate", "dubbing-voice-volume", "dubbing-original-volume",
  "dubbing-preserve-background", "dubbing-include-subtitles", "dubbing-mode",
]) {
  elements[id].addEventListener("change", saveFormDraft);
  elements[id].addEventListener("input", saveFormDraft);
}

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
        auto_transcribe: elements["auto-transcribe"].checked,
      }),
    });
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
    const updated = await fetchJson(`/api/v1/jobs/${job.id}/export`, { method: "POST" });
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
    // Request again even when a legacy background file exists. The backend
    // signature version makes this a one-time safe rebuild using cached TTS.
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
  // In the local "âm nền + Việt" file the bed and voice have already been
  // mixed together, so this changes the complete local soundtrack. In the
  // live YouTube path it changes only the original video track.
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
  // The local player is also used for previews. Only pause the detached TTS
  // track when it is the active synchronized source.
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

elements["search-transcript"].addEventListener("input", filterTranscript);

elements["show-original"].addEventListener("change", () => {
  localStorage.setItem("vietsub-show-original", String(elements["show-original"].checked));
  elements["subtitle-original"].hidden = !elements["show-original"].checked;
  document.querySelectorAll(".cue-original").forEach((node) => {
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

async function selectJob(jobId, scrollToProgress = false) {
  const selection = ++state.selectionVersion;
  const selectedJobId = String(jobId);
  closeUpdates();
  localStorage.setItem("vietsub-active-job", selectedJobId);
  const job = await fetchJson(`/api/v1/jobs/${selectedJobId}`);
  // At this point no new job has been assigned yet, so only the selection
  // version can tell whether this response belongs to the latest click.
  if (state.selectionVersion !== selection) return null;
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
  elements["retry-job"].hidden = !["FAILED", "PAUSED", "CANCELLED"].includes(job.status);

  const hasError = Boolean(job.error_message) && job.status !== "COMPLETED";
  elements["job-error"].hidden = !hasError;
  if (hasError) {
    elements["job-error"].textContent = `${job.error_message}${job.error_code ? ` · Mã: ${job.error_code}` : ""}`;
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
  elements["dubbing-play-background"].textContent = dubbing.mode === "background_only" && renderDone
    ? "Phát âm nền + Việt"
    : (renderActive ? "Đang chuẩn bị âm nền…" : "Phát âm nền + Việt");
  if (done && dubbing.mode === "background_only" && !renderDone) {
    elements["dubbing-status"].textContent = renderActive
      ? "Đang chuẩn bị âm nền không lời"
      : "Cần tạo lại âm nền";
  }
  if (done) {
    elements["dubbing-voice"].value = dubbing.voice;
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
    // Jobs created before the audio-control fix stored 0.15, which makes the
    // source nearly inaudible. Treat that legacy default as the new 60% level.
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
    // Check pause first. Previously a transient null currentTime meant this
    // watchdog returned early and Vietnamese speech could continue after the
    // video had stopped.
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
    state.realtime.reconnectAttempt = 0;
    const serverSource = state.realtime.sourceMode === "server";
    sendRealtime({
      type: "init", source_language: serverSource ? elements["live-source-language"].value : elements["realtime-source-language"].value,
      target_language: "vi", translation_provider: serverSource ? elements["live-translation-provider"].value : elements["translation-provider"].value,
      latency_mode: serverSource ? elements["live-latency"].value : elements["realtime-latency"].value,
      enable_tts: serverSource ? elements["live-tts"].checked : elements["realtime-tts"].checked,
      context_segments: elements["realtime-context"].checked ? 8 : 1,
      capture_mode: serverSource ? "server-source" : "browser",
      video_url: serverSource ? state.realtime.sourceUrl : undefined,
    });
  };
  socket.onmessage = (event) => handleRealtimeMessage(JSON.parse(event.data));
  socket.onerror = () => setRealtimeStatus("Đang kết nối lại…");
  socket.onclose = () => {
    if (!state.realtime.active) return;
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
    setRealtimeStatus("Đang nghe…");
    syncRealtimeWithPlayer();
  } else if (message.type === "partial") {
    setRealtimeStatus("Đang nhận dạng…");
  } else if (message.type === "status") {
    setRealtimeStatus(message.detail || "Đang nghe…");
  } else if (message.type === "final") {
    setRealtimeStatus("Đang dịch trực tiếp");
    displayRealtimeSubtitle(message);
    if (message.tts_url) {
      state.realtime.ttsQueue.push(message.tts_url);
      void playNextRealtimeTts();
    }
  } else if (message.type === "reset") {
    elements["subtitle-original"].textContent = "";
    elements["subtitle-vi"].textContent = "";
    elements["subtitle-overlay"].style.opacity = "0";
  } else if (message.type === "error") {
    if (message.code === "live_source_ended") {
      elements["video-url"].value = state.realtime.sourceUrl || elements["video-url"].value;
      setTranslationFlow("offline");
      showMessage("Livestream này đã kết thúc nên đã chuyển về luồng Dịch video có sẵn. Bấm “Dịch video” để tạo phụ đề, lịch sử và file tải xuống.", "success");
      stopRealtime();
      return;
    }
    setRealtimeStatus("Cần thử lại", message.message || "Không thể xử lý audio trực tiếp.");
  }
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
    sendRealtime({ type: "audio", chunk_id: crypto.randomUUID(), audio, start, end, duration: Math.max(.1, end - start), rms: state.realtime.rms });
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
  realtime.levelTimer = realtime.reconnectTimer = realtime.positionTimer = null;
  realtime.stream?.getTracks().forEach((track) => track.stop());
  realtime.stream = null;
  realtime.audioContext?.close?.();
  realtime.audioContext = realtime.analyser = null;
  if (realtime.socket?.readyState === WebSocket.OPEN) realtime.socket.send(JSON.stringify({ type: "stop" }));
  realtime.socket?.close();
  realtime.socket = null;
  realtime.sourceMode = "browser";
  realtime.sourceUrl = null;
  elements["realtime-hint"].textContent = "Nghe audio từ video HTML5 đang phát; phụ đề xuất hiện từng câu mà không chờ video kết thúc.";
  realtime.ttsQueue = []; realtime.ttsPlaying = false;
  const tts = elements["realtime-tts-player"]; tts.pause(); tts.removeAttribute("src");
  setRealtimeStatus("Đã dừng");
  renderRealtimeControls();
}

function progressDescription(job) {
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
    elements["cue-count"].textContent = `${state.cues.length} đoạn`;
  } catch (error) {
    if (isActiveSelection(jobId, selection)) {
      console.warn("Không thể cập nhật phụ đề", error);
    }
  }
}

function filterTranscript() {
  const query = elements["search-transcript"].value.trim().toLocaleLowerCase("vi");
  state.filteredCues = query
    ? state.cues.filter((cue) => `${cue.original_text} ${cue.translated_text}`.toLocaleLowerCase("vi").includes(query))
    : state.cues;
  renderTranscript(state.filteredCues);
}

function renderTranscript(cues) {
  elements["transcript-list"].replaceChildren();
  if (!cues.length) {
    const empty = document.createElement("div");
    empty.className = "empty-transcript";
    const badge = document.createElement("span");
    badge.textContent = "VI";
    const text = document.createElement("p");
    text.textContent = state.cues.length ? "Không tìm thấy nội dung phù hợp." : "Phụ đề sẽ xuất hiện dần ở đây.";
    empty.append(badge, text);
    elements["transcript-list"].append(empty);
    return;
  }
  const fragment = document.createDocumentFragment();
  cues.forEach((cue) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "cue-row";
    row.dataset.cueIndex = cue.cue_index;
    row.addEventListener("click", () => {
      if (state.playerReady) {
        state.player.seekTo(cue.start, true);
        state.player.playVideo();
      } else if (!elements["html5-player"].hidden) {
        elements["html5-player"].currentTime = cue.start;
        elements["html5-player"].play();
      }
    });
    const time = document.createElement("span");
    time.className = "cue-time";
    time.textContent = toClock(cue.start);
    const content = document.createElement("span");
    const translated = document.createElement("span");
    translated.className = `cue-translation${cue.translated_text ? "" : " pending"}`;
    translated.textContent = cue.translated_text || "Đang xử lý…";
    const original = document.createElement("span");
    original.className = "cue-original";
    original.textContent = cue.original_text;
    original.hidden = !elements["show-original"].checked;
    content.append(translated, original);
    row.append(time, content);
    fragment.append(row);
  });
  elements["transcript-list"].append(fragment);
}

async function loadHistory() {
  try {
    const payload = await fetchJson(`/api/v1/jobs?limit=50&deleted=${state.historyMode === "deleted"}`);
    renderHistory(payload.jobs);
    return payload.jobs;
  } catch (error) {
    elements["history-list"].textContent = `Không tải được lịch sử: ${error.message}`;
  }
}

function renderHistory(jobs) {
  elements["history-list"].replaceChildren();
  if (!jobs.length) {
    const empty = document.createElement("div");
    empty.className = "history-empty";
    empty.textContent = state.historyMode === "deleted"
      ? "Thùng rác đang trống."
      : "Chưa có phiên dịch nào.";
    elements["history-list"].append(empty);
    return;
  }
  const fragment = document.createDocumentFragment();
  jobs.forEach((job) => {
    const card = document.createElement("article");
    card.className = "history-card";
    if (state.currentJob?.id === job.id) card.classList.add("current");
    const visual = document.createElement("div");
    visual.className = "history-visual";
    visual.textContent = platformShort(job.source_platform);
    const body = document.createElement("div");
    const top = document.createElement("div");
    top.className = "history-card-top";
    const title = document.createElement("strong");
    title.textContent = job.title || `Video ${job.video_id}`;
    const badge = document.createElement("span");
    badge.className = "history-status";
    badge.dataset.status = job.status;
    badge.textContent = STATUS_LABELS[job.status] || job.status;
    top.append(title, badge);
    const meta = document.createElement("p");
    meta.textContent = `${job.source_language_name || job.source_language_requested} → ${languageLabel(job.target_language)} · ${job.completed_segments}/${job.total_segments} đoạn · ${formatDate(job.updated_at)}`;
    const miniTrack = document.createElement("span");
    miniTrack.className = "history-progress";
    const miniBar = document.createElement("i");
    miniBar.style.width = `${Math.round(job.progress || 0)}%`;
    miniTrack.append(miniBar);
    body.append(top, meta, miniTrack);
    const actions = document.createElement("div");
    actions.className = "history-card-actions";
    if (state.historyMode === "deleted") {
      const restore = document.createElement("button");
      restore.type = "button";
      restore.className = "history-open";
      restore.dataset.jobId = job.id;
      restore.dataset.jobAction = "restore";
      restore.textContent = "Khôi phục";
      actions.append(restore);
    } else {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "history-open";
      open.dataset.jobId = job.id;
      open.textContent = ["PAUSED", "FAILED", "CANCELLED"].includes(job.status) ? "Mở & tiếp tục" : "Mở phiên";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "history-delete";
      remove.dataset.jobId = job.id;
      remove.dataset.jobAction = "delete";
      remove.textContent = "Xóa";
      actions.append(open, remove);
    }
    card.append(visual, body, actions);
    fragment.append(card);
  });
  elements["history-list"].append(fragment);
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
  elements["player-placeholder-hint"].textContent = "Dán liên kết ở phía trên để bắt đầu";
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
    // The iframe reports PLAYING slightly after the user's click. Rebase the
    // external Vietnamese track at that moment, not before the video starts.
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

function syncSubtitle() {
  if (!state.cues.length) return;
  const currentTime = getPlaybackTime();
  if (currentTime === null) return;
  const cueIndex = findActiveCue(currentTime);
  if (cueIndex === state.activeCueIndex) return;
  state.activeCueIndex = cueIndex;
  if (cueIndex < 0) {
    elements["subtitle-original"].textContent = "";
    elements["subtitle-vi"].textContent = "";
    elements["subtitle-overlay"].style.opacity = "0";
  } else {
    const cue = state.cues[cueIndex];
    elements["subtitle-original"].textContent = cue.original_text;
    elements["subtitle-vi"].textContent = cue.translated_text;
    elements["subtitle-overlay"].style.opacity = cue.translated_text ? "1" : "0";
  }
  document.querySelectorAll(".cue-row.active").forEach((row) => row.classList.remove("active"));
  const activeRow = document.querySelector(`.cue-row[data-cue-index="${cueIndex}"]`);
  if (activeRow) {
    activeRow.classList.add("active");
    activeRow.scrollIntoView({ block: "nearest", behavior: "smooth" });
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

function showMessage(text, type = "error") {
  elements.message.hidden = false;
  elements.message.className = `message ${type === "success" ? "success" : ""}`;
  elements.message.textContent = text;
}

function providerLabel(provider) {
  return { auto: "Tự động", lara: "Lara", youtube: "YouTube", google: "Google", iflytek: "iFlytek", original: "Bản gốc" }[provider] || provider || "Đang chọn";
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
  return { vi: "Tiếng Việt", en: "Tiếng Anh", zh: "Tiếng Trung" }[language] || language;
}

function formatEta(seconds, status) {
  if (status === "COMPLETED") return "Đã xong";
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
    if (typeof draft.autoTranscribe === "boolean") elements["auto-transcribe"].checked = draft.autoTranscribe;
    setSavedSelect("dubbing-voice", draft.dubbingVoice);
    setSavedSelect("dubbing-rate", draft.dubbingRate);
    setSavedSelect("dubbing-mode", draft.dubbingMode);
    for (const [id, value] of [["dubbing-voice-volume", draft.dubbingVoiceVolume], ["dubbing-original-volume", draft.dubbingOriginalVolume]]) {
      if (value !== undefined) elements[id].value = value;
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
  if (typeof job.auto_transcribe === "boolean") elements["auto-transcribe"].checked = job.auto_transcribe;
  updateProviderAvailability();
  saveFormDraft();
}

function restoreSettings() {
  const fontSize = localStorage.getItem("vietsub-font-size") || "32";
  const opacity = localStorage.getItem("vietsub-opacity") || "72";
  const showOriginal = localStorage.getItem("vietsub-show-original") !== "false";
  elements["font-size"].value = fontSize;
  elements["font-size-value"].value = `${fontSize}px`;
  document.documentElement.style.setProperty("--subtitle-size", `${fontSize}px`);
  elements["background-opacity"].value = opacity;
  elements["background-opacity-value"].value = `${opacity}%`;
  document.documentElement.style.setProperty("--subtitle-opacity", Number(opacity) / 100);
  elements["show-original"].checked = showOriginal;
}

window.addEventListener("beforeunload", () => {
  if (state.realtime.active) stopRealtime();
  closeUpdates();
});

(async function initialize() {
  restoreSettings();
  restoreFormDraft();
  updateProviderAvailability();
  try {
    const health = await fetchJson("/api/v1/health");
    const laraOption = elements["translation-provider"].querySelector('option[value="lara"]');
    if (laraOption && !health.lara_configured) {
      laraOption.disabled = true;
      laraOption.textContent = "Lara · cần access key runtime";
    }
  } catch {
    // Health metadata is helpful but must not block the existing translation flow.
  }
  const jobs = await loadHistory();
  const activeJob = localStorage.getItem("vietsub-active-job") || jobs?.[0]?.id;
  if (activeJob) {
    let restoredJob = null;
    try { restoredJob = await selectJob(activeJob, false); }
    catch { localStorage.removeItem("vietsub-active-job"); }
    if (restoredJob) await resumeAfterServerRestart(restoredJob);
  }
})();
