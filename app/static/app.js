(() => {
  "use strict";

  const MAGIC = "TCF1";
  const FRAME_VIDEO = 1;
  const FRAME_CURSOR = 2;

  const canvas = document.getElementById("screenCanvas");
  const ctx = canvas.getContext("2d", { alpha: false });
  const stage = document.getElementById("stage");
  const fxLayer = document.getElementById("fxLayer");

  const authOverlay = document.getElementById("authOverlay");
  const hostTitle = document.getElementById("hostTitle");
  const pinForm = document.getElementById("pinForm");
  const pinInput = document.getElementById("pinInput");
  const authError = document.getElementById("authError");

  const statusDot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");
  const resetZoomBtn = document.getElementById("resetZoomBtn");

  const dock = document.getElementById("dock");
  const restoreDockBtn = document.getElementById("restoreDockBtn");
  const modeBtn = document.getElementById("modeBtn");
  const rClickBtn = document.getElementById("rClickBtn");
  const dblClickBtn = document.getElementById("dblClickBtn");
  const kbBtn = document.getElementById("kbBtn");
  const settingsBtn = document.getElementById("settingsBtn");
  const fsBtn = document.getElementById("fsBtn");
  const hideDockBtn = document.getElementById("hideDockBtn");

  const kbDrawer = document.getElementById("kbDrawer");
  const kbInput = document.getElementById("kbInput");
  const kbSendBtn = document.getElementById("kbSendBtn");

  const settingsSheet = document.getElementById("settingsSheet");
  const closeSheetBtn = document.getElementById("closeSheetBtn");
  const monitorButtons = document.getElementById("monitorButtons");
  const qualityButtons = document.getElementById("qualityButtons");

  const state = {
    ws: null,
    authenticated: false,
    requirePin: true,
    pin: new URLSearchParams(location.search).get("pin") || "",
    mode: "direct", // "direct" | "trackpad"
    armedAction: null, // null | "right" | "double"
    bitmap: null,
    srcWidth: 1920,
    srcHeight: 1080,
    cursorU: 0.5,
    cursorV: 0.5,
    cursorVisible: false,
    zoom: 1,
    panX: 0,
    panY: 0,
    monitors: [],
    currentMonitor: 1,
    preset: "balanced",
    fpsCount: 0,
    fpsDisplay: 0,
    latencyMs: null,
    needDraw: false,
    reconnectDelay: 800,
    desktopMessage: "",
  };

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function resizeCanvas() {
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    const w = Math.max(1, Math.floor(window.innerWidth * dpr));
    const h = Math.max(1, Math.floor(window.innerHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
      scheduleDraw();
    }
  }

  function getDisplayRectCss() {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const sw = Math.max(1, state.srcWidth);
    const sh = Math.max(1, state.srcHeight);
    const scaleBase = Math.min(vw / sw, vh / sh);
    const baseW = sw * scaleBase;
    const baseH = sh * scaleBase;
    const drawW = baseW * state.zoom;
    const drawH = baseH * state.zoom;

    const maxPanX = Math.max(0, (drawW - vw) / 2);
    const maxPanY = Math.max(0, (drawH - vh) / 2);
    state.panX = clamp(state.panX, -maxPanX, maxPanX);
    state.panY = clamp(state.panY, -maxPanY, maxPanY);

    const drawX = (vw - drawW) / 2 + state.panX;
    const drawY = (vh - drawH) / 2 + state.panY;
    return { x: drawX, y: drawY, w: drawW, h: drawH };
  }

  function screenToNorm(clientX, clientY) {
    const rect = getDisplayRectCss();
    const u = clamp((clientX - rect.x) / Math.max(1, rect.w), 0, 1);
    const v = clamp((clientY - rect.y) / Math.max(1, rect.h), 0, 1);
    return { u, v };
  }

  function spawnRipple(clientX, clientY, kind = "left") {
    const el = document.createElement("div");
    el.className = "touch-ripple" + (kind === "right" ? " right" : kind === "double" ? " double" : "");
    el.style.left = `${clientX}px`;
    el.style.top = `${clientY}px`;
    fxLayer.appendChild(el);
    setTimeout(() => el.remove(), 400);
  }

  function drawCursor(px, py, dpr) {
    ctx.save();
    ctx.translate(px, py);
    const s = 1.15 * dpr;
    ctx.scale(s, s);
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(0, 16);
    ctx.lineTo(4.2, 12.2);
    ctx.lineTo(7.4, 18.6);
    ctx.lineTo(9.8, 17.4);
    ctx.lineTo(6.6, 11.1);
    ctx.lineTo(12.2, 11.1);
    ctx.closePath();
    ctx.fillStyle = "#ffffff";
    ctx.strokeStyle = "#020617";
    ctx.lineWidth = 1.6;
    ctx.fill();
    ctx.stroke();
    ctx.restore();
  }

  function scheduleDraw() {
    if (state.needDraw) return;
    state.needDraw = true;
    requestAnimationFrame(() => {
      state.needDraw = false;
      renderFrame();
    });
  }

  function renderFrame() {
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    ctx.fillStyle = "#02040a";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    const rect = getDisplayRectCss();
    const dx = rect.x * dpr;
    const dy = rect.y * dpr;
    const dw = rect.w * dpr;
    const dh = rect.h * dpr;

    if (state.bitmap) {
      ctx.drawImage(state.bitmap, dx, dy, dw, dh);
    } else {
      ctx.fillStyle = "#94a3b8";
      ctx.font = `${Math.round(15 * dpr)}px sans-serif`;
      ctx.textAlign = "center";
      ctx.fillText(
        state.desktopMessage || "Waiting for laptop screen…",
        canvas.width / 2,
        canvas.height / 2
      );
    }

    if (state.cursorVisible || state.mode === "trackpad") {
      const cx = dx + state.cursorU * dw;
      const cy = dy + state.cursorV * dh;
      drawCursor(cx, cy, dpr);
    }
  }

  function updateStatusHud() {
    resetZoomBtn.classList.toggle("hidden", state.zoom <= 1.04);
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) {
      statusDot.className = "dot err";
      statusText.textContent = "Reconnecting…";
      return;
    }
    if (!state.authenticated) {
      statusDot.className = "dot";
      statusText.textContent = "PIN required";
      return;
    }
    if (state.desktopMessage) {
      statusDot.className = "dot";
      statusText.textContent = state.desktopMessage;
      return;
    }
    statusDot.className = "dot live";
    const lat = state.latencyMs !== null ? ` · ${state.latencyMs} ms` : "";
    const modeTag = state.mode === "trackpad" ? "Pad" : "Touch";
    statusText.textContent = `${modeTag} · ${state.fpsDisplay} FPS${lat}`;
  }

  function sendJson(obj) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(obj));
    }
  }

  function sendAck(seq) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(new Uint8Array([0x41, (seq >> 8) & 0xff, seq & 0xff]));
    }
  }

  async function handleBinaryFrame(buf) {
    if (buf.byteLength < 20) return;
    const view = new DataView(buf);
    const magic =
      String.fromCharCode(view.getUint8(0)) +
      String.fromCharCode(view.getUint8(1)) +
      String.fromCharCode(view.getUint8(2)) +
      String.fromCharCode(view.getUint8(3));
    if (magic !== MAGIC) return;

    const msgType = view.getUint8(4);
    const flags = view.getUint8(5);
    const seq = view.getUint16(6, false);
    const monIdx = view.getUint16(8, false);
    const srcW = view.getUint16(10, false);
    const srcH = view.getUint16(12, false);
    const cx = view.getUint16(14, false);
    const cy = view.getUint16(16, false);

    state.cursorVisible = (flags & 1) !== 0;
    state.cursorU = cx / 65535;
    state.cursorV = cy / 65535;
    state.srcWidth = Math.max(1, srcW);
    state.srcHeight = Math.max(1, srcH);
    state.currentMonitor = monIdx;

    if (msgType === FRAME_CURSOR) {
      scheduleDraw();
      return;
    }

    if (msgType === FRAME_VIDEO && buf.byteLength > 20) {
      const jpegBlob = new Blob([buf.slice(20)], { type: "image/jpeg" });
      try {
        const bmp = await createImageBitmap(jpegBlob);
        if (state.bitmap) state.bitmap.close();
        state.bitmap = bmp;
        state.fpsCount += 1;
        state.desktopMessage = "";
        sendAck(seq);
        scheduleDraw();
      } catch (_err) {
        sendAck(seq);
      }
    }
  }

  function renderMonitorOptions() {
    monitorButtons.innerHTML = "";
    for (const mon of state.monitors) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "seg-btn" + (mon.index === state.currentMonitor ? " active" : "");
      btn.textContent = mon.index === 0 ? "All Screens" : `Display ${mon.index}`;
      btn.addEventListener("click", () => {
        sendJson({ t: "set_monitor", monitor: mon.index });
        state.currentMonitor = mon.index;
        renderMonitorOptions();
      });
      monitorButtons.appendChild(btn);
    }
  }

  function syncQualityButtons() {
    for (const btn of qualityButtons.querySelectorAll(".seg-btn")) {
      btn.classList.toggle("active", btn.dataset.preset === state.preset);
    }
  }

  function connectWs() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const qs = state.pin ? `?pin=${encodeURIComponent(state.pin)}` : "";
    const ws = new WebSocket(`${proto}//${location.host}/ws${qs}`);
    ws.binaryType = "arraybuffer";
    state.ws = ws;
    updateStatusHud();

    ws.onopen = () => {
      state.reconnectDelay = 800;
      if (state.pin) {
        sendJson({ t: "auth", pin: state.pin });
      } else if (state.requirePin) {
        authOverlay.classList.remove("hidden");
        pinInput.focus();
      }
      updateStatusHud();
    };

    ws.onmessage = (ev) => {
      if (ev.data instanceof ArrayBuffer) {
        handleBinaryFrame(ev.data);
        return;
      }
      let msg = null;
      try {
        msg = JSON.parse(ev.data);
      } catch (_e) {
        return;
      }
      if (!msg || !msg.t) return;

      if (msg.t === "auth_ok") {
        state.authenticated = true;
        authError.textContent = "";
        authOverlay.classList.add("hidden");
        state.monitors = msg.monitors || [];
        state.currentMonitor = msg.monitor ?? 1;
        state.preset = msg.preset || "balanced";
        if (msg.computer) hostTitle.textContent = `Connect to ${msg.computer}`;
        renderMonitorOptions();
        syncQualityButtons();
        updateStatusHud();
      } else if (msg.t === "auth_err") {
        state.authenticated = false;
        authError.textContent = msg.error || "Invalid PIN";
        authOverlay.classList.remove("hidden");
        pinInput.focus();
        updateStatusHud();
      } else if (msg.t === "pong" && typeof msg.ts === "number") {
        state.latencyMs = Math.max(1, Math.round(performance.now() - msg.ts));
        updateStatusHud();
      } else if (msg.t === "monitor_changed") {
        state.currentMonitor = msg.monitor;
        renderMonitorOptions();
      } else if (msg.t === "quality_changed") {
        state.preset = msg.preset || state.preset;
        syncQualityButtons();
      } else if (msg.t === "status") {
        state.desktopMessage = msg.state === "ok" ? "" : (msg.message || "");
        scheduleDraw();
        updateStatusHud();
      }
    };

    ws.onclose = () => {
      state.authenticated = false;
      updateStatusHud();
      const delay = state.reconnectDelay;
      state.reconnectDelay = Math.min(5000, Math.round(state.reconnectDelay * 1.4));
      setTimeout(connectWs, delay);
    };
  }

  // Periodic FPS & RTT ping
  setInterval(() => {
    state.fpsDisplay = state.fpsCount;
    state.fpsCount = 0;
    if (state.ws && state.ws.readyState === WebSocket.OPEN && state.authenticated) {
      sendJson({ t: "ping", ts: performance.now() });
    }
    updateStatusHud();
  }, 1000);

  // Auth form
  pinForm.addEventListener("submit", (e) => {
    e.preventDefault();
    state.pin = pinInput.value.trim();
    authError.textContent = "";
    sendJson({ t: "auth", pin: state.pin });
  });

  // Fetch initial info so we know whether PIN is required
  fetch("/api/info")
    .then((r) => r.json())
    .then((info) => {
      state.requirePin = Boolean(info.require_pin);
      if (info.computer_name) hostTitle.textContent = `Connect to ${info.computer_name}`;
      if (state.requirePin && !state.pin) {
        authOverlay.classList.remove("hidden");
      }
    })
    .catch(() => {})
    .finally(() => {
      resizeCanvas();
      connectWs();
    });

  // =========================================================================
  // Touch Gesture Engine (Direct Touch + Precision Trackpad + Multi-Touch)
  // =========================================================================
  const gesture = {
    activeCount: 0,
    startX: 0,
    startY: 0,
    startU: 0,
    startV: 0,
    lastX: 0,
    lastY: 0,
    startTime: 0,
    dragging: false,
    handled: false,
    longPressTimer: null,
    lastTapTime: 0,
    lastTapX: 0,
    lastTapY: 0,
    lastTapU: 0,
    lastTapV: 0,
    lastMoveSentAt: 0,
    // 2-finger state
    pinchDist0: 0,
    zoom0: 1,
    panX0: 0,
    panY0: 0,
    midX0: 0,
    midY0: 0,
    lastMidX: 0,
    lastMidY: 0,
    twoFingerStartTime: 0,
    twoFingerMoved: false,
    isPinching: false,
  };

  function clearLongPress() {
    if (gesture.longPressTimer !== null) {
      clearTimeout(gesture.longPressTimer);
      gesture.longPressTimer = null;
    }
  }

  function disarmModifiers() {
    state.armedAction = null;
    rClickBtn.classList.remove("right-armed");
    dblClickBtn.classList.remove("active");
  }

  function triggerTapAction(clientX, clientY, u, v) {
    if (state.armedAction === "right") {
      disarmModifiers();
      if (state.mode === "direct") {
        sendJson({ t: "click", button: "right", count: 1, u, v });
      } else {
        sendJson({ t: "click", button: "right", count: 1 });
      }
      spawnRipple(clientX, clientY, "right");
      navigator.vibrate?.(20);
      return;
    }

    if (state.armedAction === "double") {
      disarmModifiers();
      if (state.mode === "direct") {
        sendJson({ t: "click", button: "left", count: 2, u, v });
      } else {
        sendJson({ t: "click", button: "left", count: 2 });
      }
      spawnRipple(clientX, clientY, "double");
      navigator.vibrate?.(15);
      return;
    }

    const now = performance.now();
    const isDouble =
      now - gesture.lastTapTime <= 320 &&
      Math.hypot(clientX - gesture.lastTapX, clientY - gesture.lastTapY) <= 32;

    if (isDouble) {
      // Lock second click onto Tap 1's exact pixel so slight finger drift triggers Windows double-click
      if (state.mode === "direct") {
        sendJson({
          t: "click",
          button: "left",
          count: 1,
          u: gesture.lastTapU,
          v: gesture.lastTapV,
        });
      } else {
        sendJson({ t: "click", button: "left", count: 1 });
      }
      spawnRipple(clientX, clientY, "double");
      gesture.lastTapTime = 0;
    } else {
      if (state.mode === "direct") {
        sendJson({ t: "click", button: "left", count: 1, u, v });
      } else {
        sendJson({ t: "click", button: "left", count: 1 });
      }
      spawnRipple(clientX, clientY, "left");
      gesture.lastTapTime = now;
      gesture.lastTapX = clientX;
      gesture.lastTapY = clientY;
      gesture.lastTapU = u;
      gesture.lastTapV = v;
    }
  }

  stage.addEventListener(
    "touchstart",
    (e) => {
      if (!state.authenticated) return;
      e.preventDefault();
      const touches = e.touches;
      gesture.activeCount = touches.length;

      if (touches.length === 1) {
        const t = touches[0];
        const { u, v } = screenToNorm(t.clientX, t.clientY);
        gesture.startX = t.clientX;
        gesture.startY = t.clientY;
        gesture.lastX = t.clientX;
        gesture.lastY = t.clientY;
        gesture.startU = u;
        gesture.startV = v;
        gesture.startTime = performance.now();
        gesture.dragging = false;
        gesture.handled = false;

        clearLongPress();
        gesture.longPressTimer = setTimeout(() => {
          if (gesture.activeCount === 1 && !gesture.dragging && !gesture.handled) {
            gesture.handled = true;
            disarmModifiers();
            if (state.mode === "direct") {
              sendJson({ t: "click", button: "right", count: 1, u: gesture.startU, v: gesture.startV });
            } else {
              sendJson({ t: "click", button: "right", count: 1 });
            }
            spawnRipple(gesture.startX, gesture.startY, "right");
            navigator.vibrate?.(25);
          }
        }, 420);
      } else if (touches.length === 2) {
        clearLongPress();
        if (gesture.dragging && state.mode === "direct") {
          sendJson({ t: "up", button: "left", u: gesture.startU, v: gesture.startV });
        }
        gesture.dragging = false;
        gesture.handled = true;

        const t0 = touches[0];
        const t1 = touches[1];
        gesture.pinchDist0 = Math.max(10, Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY));
        gesture.zoom0 = state.zoom;
        gesture.panX0 = state.panX;
        gesture.panY0 = state.panY;
        gesture.midX0 = (t0.clientX + t1.clientX) / 2;
        gesture.midY0 = (t0.clientY + t1.clientY) / 2;
        gesture.lastMidX = gesture.midX0;
        gesture.lastMidY = gesture.midY0;
        gesture.twoFingerStartTime = performance.now();
        gesture.twoFingerMoved = false;
        gesture.isPinching = false;
      }
    },
    { passive: false }
  );

  stage.addEventListener(
    "touchmove",
    (e) => {
      if (!state.authenticated) return;
      e.preventDefault();
      const touches = e.touches;

      if (touches.length === 1 && !gesture.handled) {
        const t = touches[0];
        const moved = Math.hypot(t.clientX - gesture.startX, t.clientY - gesture.startY);
        const now = performance.now();

        if (!gesture.dragging && moved > 10) {
          clearLongPress();
          gesture.dragging = true;
          if (state.mode === "direct") {
            sendJson({ t: "down", button: "left", u: gesture.startU, v: gesture.startV });
          }
        }

        if (gesture.dragging) {
          if (state.mode === "direct") {
            if (now - gesture.lastMoveSentAt >= 16) {
              const { u, v } = screenToNorm(t.clientX, t.clientY);
              sendJson({ t: "move", u, v });
              gesture.lastMoveSentAt = now;
            }
          } else {
            const dx = t.clientX - gesture.lastX;
            const dy = t.clientY - gesture.lastY;
            const speed = Math.hypot(dx, dy);
            const gain = 1.35 + Math.min(1.6, speed * 0.045);
            sendJson({ t: "move_rel", dx: dx * gain, dy: dy * gain });
          }
        }
        gesture.lastX = t.clientX;
        gesture.lastY = t.clientY;
      } else if (touches.length === 2) {
        const t0 = touches[0];
        const t1 = touches[1];
        const dist = Math.hypot(t1.clientX - t0.clientX, t1.clientY - t0.clientY);
        const midX = (t0.clientX + t1.clientX) / 2;
        const midY = (t0.clientY + t1.clientY) / 2;

        const distDelta = Math.abs(dist - gesture.pinchDist0);
        const midMove = Math.hypot(midX - gesture.midX0, midY - gesture.midY0);
        if (distDelta > 14 || midMove > 12) {
          gesture.twoFingerMoved = true;
        }
        if (distDelta > 20 || state.zoom > 1.05) {
          gesture.isPinching = true;
        }

        if (gesture.isPinching) {
          const nextZoom = clamp(gesture.zoom0 * (dist / gesture.pinchDist0), 1, 5);
          state.zoom = nextZoom < 1.04 ? 1 : nextZoom;
          if (state.zoom === 1) {
            state.panX = 0;
            state.panY = 0;
          } else {
            state.panX = gesture.panX0 + (midX - gesture.midX0);
            state.panY = gesture.panY0 + (midY - gesture.midY0);
          }
          scheduleDraw();
          updateStatusHud();
        } else if (gesture.twoFingerMoved) {
          const stepY = midY - gesture.lastMidY;
          const stepX = midX - gesture.lastMidX;
          if (Math.abs(stepY) >= 2 || Math.abs(stepX) >= 2) {
            const norm = screenToNorm(gesture.midX0, gesture.midY0);
            const payload = {
              t: "scroll",
              dy: Math.round(stepY * 4.0),
              dx: Math.round(-stepX * 4.0),
            };
            if (state.mode === "direct") {
              payload.u = norm.u;
              payload.v = norm.v;
            }
            sendJson(payload);
          }
        }
        gesture.lastMidX = midX;
        gesture.lastMidY = midY;
      }
    },
    { passive: false }
  );

  stage.addEventListener(
    "touchend",
    (e) => {
      if (!state.authenticated) return;
      e.preventDefault();
      clearLongPress();

      if (gesture.activeCount === 2 && e.touches.length < 2) {
        const elapsed = performance.now() - gesture.twoFingerStartTime;
        if (!gesture.twoFingerMoved && elapsed < 320) {
          const { u, v } = screenToNorm(gesture.midX0, gesture.midY0);
          if (state.mode === "direct") {
            sendJson({ t: "click", button: "right", count: 1, u, v });
          } else {
            sendJson({ t: "click", button: "right", count: 1 });
          }
          spawnRipple(gesture.midX0, gesture.midY0, "right");
          navigator.vibrate?.(20);
        }
        gesture.activeCount = e.touches.length;
        return;
      }

      if (e.touches.length === 0) {
        if (gesture.dragging) {
          if (state.mode === "direct") {
            const { u, v } = screenToNorm(gesture.lastX, gesture.lastY);
            sendJson({ t: "up", button: "left", u, v });
          }
        } else if (!gesture.handled && gesture.activeCount === 1) {
          triggerTapAction(gesture.startX, gesture.startY, gesture.startU, gesture.startV);
        }
        gesture.dragging = false;
        gesture.activeCount = 0;
      }
    },
    { passive: false }
  );

  stage.addEventListener("touchcancel", () => {
    clearLongPress();
    if (gesture.dragging && state.mode === "direct") {
      sendJson({ t: "up", button: "left" });
    }
    gesture.dragging = false;
    gesture.activeCount = 0;
  });

  // Desktop browser fallback (mouse click / drag / wheel when testing on PC)
  let mouseDown = false;
  stage.addEventListener("mousedown", (e) => {
    if (!state.authenticated || e.sourceCapabilities?.firesTouchEvents) return;
    mouseDown = true;
    const { u, v } = screenToNorm(e.clientX, e.clientY);
    const btn = e.button === 2 ? "right" : e.button === 1 ? "middle" : "left";
    sendJson({ t: "down", button: btn, u, v });
    spawnRipple(e.clientX, e.clientY, btn === "right" ? "right" : "left");
  });
  stage.addEventListener("mousemove", (e) => {
    if (!mouseDown || !state.authenticated) return;
    const { u, v } = screenToNorm(e.clientX, e.clientY);
    sendJson({ t: "move", u, v });
  });
  window.addEventListener("mouseup", (e) => {
    if (!mouseDown) return;
    mouseDown = false;
    const { u, v } = screenToNorm(e.clientX, e.clientY);
    const btn = e.button === 2 ? "right" : e.button === 1 ? "middle" : "left";
    sendJson({ t: "up", button: btn, u, v });
  });
  stage.addEventListener("contextmenu", (e) => e.preventDefault());
  stage.addEventListener(
    "wheel",
    (e) => {
      if (!state.authenticated) return;
      e.preventDefault();
      const { u, v } = screenToNorm(e.clientX, e.clientY);
      sendJson({ t: "scroll", dy: Math.round(-e.deltaY), dx: Math.round(e.deltaX), u, v });
    },
    { passive: false }
  );

  // =========================================================================
  // Dock, Keyboard & Settings Controls
  // =========================================================================
  resetZoomBtn.addEventListener("click", () => {
    state.zoom = 1;
    state.panX = 0;
    state.panY = 0;
    scheduleDraw();
    updateStatusHud();
  });

  modeBtn.addEventListener("click", () => {
    state.mode = state.mode === "direct" ? "trackpad" : "direct";
    modeBtn.textContent = state.mode === "direct" ? "👆 Direct Touch" : "🖱 Trackpad";
    disarmModifiers();
    scheduleDraw();
    updateStatusHud();
  });

  rClickBtn.addEventListener("click", () => {
    if (state.mode === "trackpad") {
      sendJson({ t: "click", button: "right", count: 1 });
      navigator.vibrate?.(20);
      return;
    }
    const next = state.armedAction === "right" ? null : "right";
    disarmModifiers();
    state.armedAction = next;
    rClickBtn.classList.toggle("right-armed", next === "right");
  });

  dblClickBtn.addEventListener("click", () => {
    if (state.mode === "trackpad") {
      sendJson({ t: "click", button: "left", count: 2 });
      navigator.vibrate?.(15);
      return;
    }
    const next = state.armedAction === "double" ? null : "double";
    disarmModifiers();
    state.armedAction = next;
    dblClickBtn.classList.toggle("active", next === "double");
  });

  kbBtn.addEventListener("click", () => {
    settingsSheet.classList.add("hidden");
    const open = kbDrawer.classList.toggle("hidden") === false;
    kbBtn.classList.toggle("active", open);
    if (open) {
      kbInput.focus();
    } else {
      kbInput.blur();
    }
  });

  settingsBtn.addEventListener("click", () => {
    kbDrawer.classList.add("hidden");
    kbBtn.classList.remove("active");
    settingsSheet.classList.toggle("hidden");
  });

  closeSheetBtn.addEventListener("click", () => {
    settingsSheet.classList.add("hidden");
  });

  for (const btn of qualityButtons.querySelectorAll(".seg-btn")) {
    btn.addEventListener("click", () => {
      const preset = btn.dataset.preset;
      state.preset = preset;
      syncQualityButtons();
      sendJson({ t: "set_quality", preset });
    });
  }

  fsBtn.addEventListener("click", async () => {
    try {
      if (!document.fullscreenElement) {
        await document.documentElement.requestFullscreen();
      } else {
        await document.exitFullscreen();
      }
    } catch (_e) {}
  });

  hideDockBtn.addEventListener("click", () => {
    dock.classList.add("hidden");
    kbDrawer.classList.add("hidden");
    settingsSheet.classList.add("hidden");
    kbBtn.classList.remove("active");
    restoreDockBtn.classList.remove("hidden");
  });

  restoreDockBtn.addEventListener("click", () => {
    restoreDockBtn.classList.add("hidden");
    dock.classList.remove("hidden");
  });

  // Live Keyboard Input streaming
  let lastKbValue = "";
  let composing = false;

  kbInput.addEventListener("compositionstart", () => {
    composing = true;
  });

  kbInput.addEventListener("compositionend", () => {
    composing = false;
    if (kbInput.value) {
      sendJson({ t: "text", text: kbInput.value });
      kbInput.value = "";
      lastKbValue = "";
    }
  });

  kbInput.addEventListener("input", () => {
    if (composing) return;
    const val = kbInput.value;
    if (val.length > lastKbValue.length && val.startsWith(lastKbValue)) {
      const delta = val.slice(lastKbValue.length);
      sendJson({ t: "text", text: delta });
      lastKbValue = val;
    } else if (val.length < lastKbValue.length && lastKbValue.startsWith(val)) {
      const removed = lastKbValue.length - val.length;
      for (let i = 0; i < removed; i++) {
        sendJson({ t: "key", key: "BACKSPACE" });
      }
      lastKbValue = val;
    } else if (val.length > 0) {
      sendJson({ t: "text", text: val });
      kbInput.value = "";
      lastKbValue = "";
    }
    if (kbInput.value.length > 32) {
      kbInput.value = "";
      lastKbValue = "";
    }
  });

  kbInput.addEventListener("keydown", (e) => {
    if (e.key === "Backspace" && kbInput.value === "") {
      e.preventDefault();
      sendJson({ t: "key", key: "BACKSPACE" });
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (kbInput.value && composing) {
        sendJson({ t: "text", text: kbInput.value });
      }
      kbInput.value = "";
      lastKbValue = "";
      sendJson({ t: "key", key: "ENTER" });
    }
  });

  kbSendBtn.addEventListener("click", () => {
    if (kbInput.value) {
      sendJson({ t: "text", text: kbInput.value });
      kbInput.value = "";
      lastKbValue = "";
    }
    sendJson({ t: "key", key: "ENTER" });
  });

  for (const chip of document.querySelectorAll(".key-chip")) {
    chip.addEventListener("click", () => {
      if (chip.dataset.key) {
        sendJson({ t: "key", key: chip.dataset.key });
      } else if (chip.dataset.hotkey) {
        sendJson({ t: "hotkey", keys: chip.dataset.hotkey.split(",") });
      }
    });
  }

  window.addEventListener("resize", resizeCanvas);
  window.addEventListener("orientationchange", () => setTimeout(resizeCanvas, 120));
})();
