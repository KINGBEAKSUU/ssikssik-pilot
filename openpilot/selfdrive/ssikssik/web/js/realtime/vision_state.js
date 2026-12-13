(function () {
  const SSIKSSIK_VISION_PHASE = Object.freeze({
    UNAVAILABLE: "unavailable",
    INACTIVE: "inactive",
    STARTING: "starting",
    RTC_CONNECTING: "rtc-connecting",
    TRACK_WAITING: "track-waiting",
    FIRST_FRAME_WAITING: "first-frame-waiting",
    READY: "ready",
    RECOVERING: "recovering",
    BUSY: "busy",
    FAILED: "failed",
  });
  const SSIKSSIK_VISION_PHASE_SET = new Set(Object.values(SSIKSSIK_VISION_PHASE));
  // Control state = the 5 states code actually reasons about. Display phases
  // above are kept purely as display labels (they drive the status/detail
  // text); each phase maps onto exactly one control state. Consumers should
  // branch on controlState (live / connecting / reconnecting / blocked / idle), not on a
  // specific phase value.
  const SSIKSSIK_VISION_CONTROL = Object.freeze({
    IDLE: "idle",
    CONNECTING: "connecting",
    LIVE: "live",
    RECONNECTING: "reconnecting",
    BLOCKED: "blocked",
  });
  const PHASE_TO_CONTROL = Object.freeze({
    [SSIKSSIK_VISION_PHASE.UNAVAILABLE]: SSIKSSIK_VISION_CONTROL.IDLE,
    [SSIKSSIK_VISION_PHASE.INACTIVE]: SSIKSSIK_VISION_CONTROL.IDLE,
    [SSIKSSIK_VISION_PHASE.FAILED]: SSIKSSIK_VISION_CONTROL.IDLE,
    [SSIKSSIK_VISION_PHASE.STARTING]: SSIKSSIK_VISION_CONTROL.CONNECTING,
    [SSIKSSIK_VISION_PHASE.RTC_CONNECTING]: SSIKSSIK_VISION_CONTROL.CONNECTING,
    [SSIKSSIK_VISION_PHASE.TRACK_WAITING]: SSIKSSIK_VISION_CONTROL.CONNECTING,
    [SSIKSSIK_VISION_PHASE.FIRST_FRAME_WAITING]: SSIKSSIK_VISION_CONTROL.CONNECTING,
    [SSIKSSIK_VISION_PHASE.READY]: SSIKSSIK_VISION_CONTROL.LIVE,
    [SSIKSSIK_VISION_PHASE.RECOVERING]: SSIKSSIK_VISION_CONTROL.RECONNECTING,
    [SSIKSSIK_VISION_PHASE.BUSY]: SSIKSSIK_VISION_CONTROL.BLOCKED,
  });
  function controlStateForPhase(phase) {
    return PHASE_TO_CONTROL[phase] || SSIKSSIK_VISION_CONTROL.IDLE;
  }
  const SSIKSSIK_VISION_STATE = {
    active: false,
    available: false,
    phase: SSIKSSIK_VISION_PHASE.UNAVAILABLE,
    controlState: SSIKSSIK_VISION_CONTROL.IDLE,
    statusText: "",
    detailText: "",
    disabledMessage: getUIText("vision_unavailable_hint", "Enable ssikssik Vision in settings."),
    reason: "init",
    updatedAtMs: Date.now(),
    rtc: {
      state: "idle",
      pcLabel: "none",
      trackSeen: false,
      liveTrack: false,
      pending: false,
    },
    raw: {
      hud: "idle",
      overlay: "idle",
    },
    ownership: {
      blocked: false,
      code: "",
    },
    environment: {
      carrotVisionEnabled: null,
      clusterHud: null,
      isOffroad: null,
      isOnroad: null,
      testActive: false,
      testStatus: "stopped",
      testError: "",
    },
  };

  function isSsikssikVisionActive() {
    return Boolean(SSIKSSIK_VISION_STATE.active);
  }

  function getSsikssikVisionControlState() {
    return SSIKSSIK_VISION_STATE.controlState || SSIKSSIK_VISION_CONTROL.IDLE;
  }

  function isSsikssikVisionLive() {
    return getSsikssikVisionControlState() === SSIKSSIK_VISION_CONTROL.LIVE;
  }

  function syncLegacySsikssikVisionFlags() {
    window.SSIKSSIK_VISION_ACTIVE = Boolean(SSIKSSIK_VISION_STATE.active);
    window.SSIKSSIK_VISION_AVAILABLE = Boolean(SSIKSSIK_VISION_STATE.available);
    window.SSIKSSIK_VISION_DISABLED_MESSAGE = SSIKSSIK_VISION_STATE.disabledMessage || "";
  }

  function getSsikssikVisionPhaseStatusText(phase) {
    const environment = SSIKSSIK_VISION_STATE.environment || {};
    if (environment.testStatus === "error" && environment.testError) {
      return getUIText("vision_test_failed_title", "Camera check stopped");
    }
    if (SSIKSSIK_VISION_STATE.active && environment.isOffroad === true && !environment.testActive) {
      if (environment.testStatus === "starting") {
        return getUIText("vision_test_starting_title", "Preparing camera check");
      }
      return getUIText("vision_parked_title", "Vehicle is parked");
    }
    switch (phase) {
      case SSIKSSIK_VISION_PHASE.UNAVAILABLE:
        return SSIKSSIK_VISION_STATE.disabledMessage || getUIText("vision_unavailable_hint", "Enable ssikssik Vision in settings.");
      case SSIKSSIK_VISION_PHASE.INACTIVE:
        return getUIText("start_vision_hint", "Tap the start button to enable drive vision.");
      case SSIKSSIK_VISION_PHASE.STARTING:
      case SSIKSSIK_VISION_PHASE.RTC_CONNECTING:
        return getUIText("connecting", "Connecting...");
      case SSIKSSIK_VISION_PHASE.TRACK_WAITING:
        return getUIText("connected_waiting_track", "Connected, waiting track...");
      case SSIKSSIK_VISION_PHASE.FIRST_FRAME_WAITING:
        return getUIText("waiting_road_stream", "Waiting road camera stream...");
      case SSIKSSIK_VISION_PHASE.READY:
        return getUIText("connected", "Connected");
      case SSIKSSIK_VISION_PHASE.RECOVERING:
        return getUIText("reconnecting", "Reconnecting...");
      case SSIKSSIK_VISION_PHASE.BUSY:
        return getUIText("vision_stream_busy", "ssikssik Vision is active on another device.");
      case SSIKSSIK_VISION_PHASE.FAILED:
        return getUIText("carrot_vision_enabled_check_failed", "Could not check the ssikssik Vision setting.");
      default:
        return "";
    }
  }

  function getSsikssikVisionPhaseDetailText(phase) {
    const environment = SSIKSSIK_VISION_STATE.environment || {};
    if (environment.testStatus === "error" && environment.testError) {
      return getUIText("vision_test_failed_detail", "Check the camera test log and try again.");
    }
    if (SSIKSSIK_VISION_STATE.active && environment.isOffroad === true && !environment.testActive) {
      if (environment.testStatus === "starting") {
        return getUIText("vision_step_starting", "Preparing the device camera.");
      }
      return getUIText("vision_parked_detail", "The camera will connect automatically when driving starts.");
    }
    switch (phase) {
      case SSIKSSIK_VISION_PHASE.UNAVAILABLE:
        return getUIText("vision_step_unavailable", "Enable ssikssik Vision in settings.");
      case SSIKSSIK_VISION_PHASE.INACTIVE:
        return getUIText("vision_step_inactive", "Ready to start.");
      case SSIKSSIK_VISION_PHASE.STARTING:
        return getUIText("vision_step_starting", "Preparing camera and overlay streams.");
      case SSIKSSIK_VISION_PHASE.RTC_CONNECTING:
        return getUIText("vision_step_rtc_connecting", "Opening road camera WebRTC stream.");
      case SSIKSSIK_VISION_PHASE.TRACK_WAITING:
        return getUIText("vision_step_track_waiting", "Stream connected. Waiting for video track.");
      case SSIKSSIK_VISION_PHASE.FIRST_FRAME_WAITING:
        return getUIText("vision_step_first_frame", "Video track received. Waiting for first frame.");
      case SSIKSSIK_VISION_PHASE.READY:
        return getUIText("vision_step_ready", "Camera and overlay are live.");
      case SSIKSSIK_VISION_PHASE.RECOVERING:
        return getUIText("vision_step_recovering", "Refreshing the stream connection.");
      case SSIKSSIK_VISION_PHASE.BUSY:
        return "";
      case SSIKSSIK_VISION_PHASE.FAILED:
        return getUIText("vision_step_failed", "Connection check failed. Retrying when available.");
      default:
        return "";
    }
  }

  function publishSsikssikVisionState(detail = {}) {
    syncLegacySsikssikVisionFlags();
    window.SsikssikVisionState = SSIKSSIK_VISION_STATE;
    window.dispatchEvent(new CustomEvent("carrot:visionstatechange", {
      detail: {
        state: SSIKSSIK_VISION_STATE,
        ...detail,
      },
    }));
  }

  function setSsikssikVisionState(patch = {}, detail = {}) {
    const next = { ...patch };
    if (next.rtc == null) delete next.rtc;
    if (next.raw == null) delete next.raw;
    if (next.ownership == null) delete next.ownership;
    if (next.environment == null) delete next.environment;
    if (next.rtc && typeof next.rtc === "object") {
      Object.assign(SSIKSSIK_VISION_STATE.rtc, next.rtc);
      delete next.rtc;
    }
    if (next.raw && typeof next.raw === "object") {
      Object.assign(SSIKSSIK_VISION_STATE.raw, next.raw);
      delete next.raw;
    }
    if (next.ownership && typeof next.ownership === "object") {
      Object.assign(SSIKSSIK_VISION_STATE.ownership, next.ownership);
      delete next.ownership;
    }
    if (next.environment && typeof next.environment === "object") {
      Object.assign(SSIKSSIK_VISION_STATE.environment, next.environment);
      delete next.environment;
    }
    Object.assign(SSIKSSIK_VISION_STATE, next);
    SSIKSSIK_VISION_STATE.active = Boolean(SSIKSSIK_VISION_STATE.active);
    SSIKSSIK_VISION_STATE.available = Boolean(SSIKSSIK_VISION_STATE.available);
    SSIKSSIK_VISION_STATE.updatedAtMs = Date.now();
    if (detail.silent) {
      syncLegacySsikssikVisionFlags();
      window.SsikssikVisionState = SSIKSSIK_VISION_STATE;
      return;
    }
    publishSsikssikVisionState(detail);
  }

  function setRtcStatus(statusText) {
    if (typeof window.rtcStatusSet === "function") {
      window.rtcStatusSet(statusText);
    }
  }

  function requestVisionRender(detail = {}) {
    if (typeof window.requestSsikssikVisionRender === "function") {
      window.requestSsikssikVisionRender(detail);
    }
  }

  function emitVisionChange(active) {
    if (typeof window.emitSsikssikVisionChange === "function") {
      window.emitSsikssikVisionChange(active);
    } else {
      window.dispatchEvent(new CustomEvent("carrot:visionchange", { detail: { active: Boolean(active) } }));
    }
  }

  function setSsikssikVisionPhase(phase, detail = {}) {
    const nextPhase = SSIKSSIK_VISION_PHASE_SET.has(phase) ? phase : SSIKSSIK_VISION_PHASE.FAILED;
    const statusText = Object.prototype.hasOwnProperty.call(detail, "statusText")
      ? String(detail.statusText || "")
      : getSsikssikVisionPhaseStatusText(nextPhase);
    const detailText = Object.prototype.hasOwnProperty.call(detail, "detailText")
      ? String(detail.detailText || "")
      : getSsikssikVisionPhaseDetailText(nextPhase);
    const nextReason = detail.reason || nextPhase;
    if (
      SSIKSSIK_VISION_STATE.phase === nextPhase &&
      SSIKSSIK_VISION_STATE.statusText === statusText &&
      SSIKSSIK_VISION_STATE.detailText === detailText &&
      SSIKSSIK_VISION_STATE.reason === nextReason &&
      detail.rtc == null &&
      detail.raw == null
    ) {
      if (detail.updateRtcStatus !== false && statusText) setRtcStatus(statusText);
      return;
    }
    setSsikssikVisionState({
      phase: nextPhase,
      controlState: controlStateForPhase(nextPhase),
      statusText,
      detailText,
      reason: nextReason,
      rtc: detail.rtc || undefined,
      raw: detail.raw || undefined,
    }, { phase: nextPhase, reason: nextReason, silent: detail.silent });
    if (detail.updateRtcStatus !== false && statusText) setRtcStatus(statusText);
    if (detail.render !== false) requestVisionRender({ phase: nextPhase });
  }

  function setSsikssikVisionAvailable(available, detail = {}) {
    const nextAvailable = Boolean(available);
    const wasActive = SSIKSSIK_VISION_STATE.active;
    const disabledMessage = nextAvailable ? "" : (detail.disabledMessage || getUIText("vision_unavailable_hint", "Enable ssikssik Vision in settings."));
    const nextPhase = detail.phase || (nextAvailable
      ? (SSIKSSIK_VISION_STATE.active ? SSIKSSIK_VISION_STATE.phase : SSIKSSIK_VISION_PHASE.INACTIVE)
      : SSIKSSIK_VISION_PHASE.UNAVAILABLE);
    setSsikssikVisionState({
      available: nextAvailable,
      active: nextAvailable ? SSIKSSIK_VISION_STATE.active : false,
      disabledMessage,
    }, { reason: detail.reason || "availability" });
    setSsikssikVisionPhase(nextPhase, {
      reason: detail.reason || "availability",
      statusText: detail.statusText,
      detailText: detail.detailText,
      updateRtcStatus: detail.updateRtcStatus,
      render: detail.render,
    });
    if (wasActive && !SSIKSSIK_VISION_STATE.active) emitVisionChange(false);
  }

  function setSsikssikVisionActive(active, detail = {}) {
    const nextActive = Boolean(active);
    const nextPhase = detail.phase || (nextActive
      ? SSIKSSIK_VISION_PHASE.STARTING
      : (SSIKSSIK_VISION_STATE.available ? SSIKSSIK_VISION_PHASE.INACTIVE : SSIKSSIK_VISION_PHASE.UNAVAILABLE));
    const changed = SSIKSSIK_VISION_STATE.active !== nextActive;
    setSsikssikVisionState({
      active: nextActive,
    }, { reason: detail.reason || "active" });
    setSsikssikVisionPhase(nextPhase, {
      reason: detail.reason || "active",
      statusText: detail.statusText,
      detailText: detail.detailText,
      updateRtcStatus: detail.updateRtcStatus,
      render: detail.render,
    });
    if (changed) emitVisionChange(nextActive);
  }

  function relocalizeSsikssikVisionState() {
    const phase = SSIKSSIK_VISION_STATE.phase || SSIKSSIK_VISION_PHASE.UNAVAILABLE;
    const disabledMessage = SSIKSSIK_VISION_STATE.available
      ? ""
      : getUIText("vision_unavailable_hint", "Enable ssikssik Vision in settings.");
    if (disabledMessage) SSIKSSIK_VISION_STATE.disabledMessage = disabledMessage;
    setSsikssikVisionState({
      statusText: getSsikssikVisionPhaseStatusText(phase),
      detailText: getSsikssikVisionPhaseDetailText(phase),
      disabledMessage: SSIKSSIK_VISION_STATE.disabledMessage,
    }, { reason: "language" });
    if (SSIKSSIK_VISION_STATE.statusText) setRtcStatus(SSIKSSIK_VISION_STATE.statusText);
    requestVisionRender({ phase });
  }

  window.SsikssikVisionPhase = SSIKSSIK_VISION_PHASE;
  window.SsikssikVisionControl = SSIKSSIK_VISION_CONTROL;
  window.getSsikssikVisionControlState = getSsikssikVisionControlState;
  window.isSsikssikVisionLive = isSsikssikVisionLive;
  window.SsikssikVisionState = SSIKSSIK_VISION_STATE;
  window.SsikssikVisionSetPhase = setSsikssikVisionPhase;
  window.SsikssikVisionSetState = setSsikssikVisionState;
  window.SsikssikVisionSetAvailable = setSsikssikVisionAvailable;
  window.SsikssikVisionSetActive = setSsikssikVisionActive;
  window.SsikssikVisionRelocalize = relocalizeSsikssikVisionState;
  window.isSsikssikVisionActive = isSsikssikVisionActive;

  syncLegacySsikssikVisionFlags();
  window.addEventListener("carrot:languagechange", relocalizeSsikssikVisionState);
})();
