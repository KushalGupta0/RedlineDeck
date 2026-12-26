const MAX_ENTRIES = 500;
const SLOW_API_MS = 500;
const CRITICAL_API_MS = 1500;
const SLOW_RENDER_MS = 16;
const CRITICAL_RENDER_MS = 50;
const LONG_TASK_MS = 50;
const EVENT_LOOP_LAG_WARN_MS = 100;
const EVENT_LOOP_INTERVAL_MS = 1000;
const SLOW_RESOURCE_MS = 600;
const SLOW_INTERACTION_MS = 100;

const isDev = Boolean(import.meta.env?.DEV);

const LEVEL_RANK = {
  debug: 10,
  info: 20,
  warn: 30,
  error: 40,
};

let seq = 0;
let entries = [];
let listeners = new Set();
let installed = false;
let cleanupFns = [];
let beaconQueue = [];
let beaconTimer = null;
let backendStatus = {
  state: "unknown", // unknown | online | offline | degraded
  lastCheckedAt: null,
  lastLatencyMs: null,
  lastServerMs: null,
  lastOverheadMs: null,
  lastError: null,
};

let perfStats = {
  apiCount: 0,
  apiTotalMs: 0,
  apiMaxMs: 0,
  apiErrors: 0,
  renderCount: 0,
  renderMaxMs: 0,
  slowRenders: 0,
  longTasks: 0,
  maxLongTaskMs: 0,
  eventLoopLagMaxMs: 0,
  clsScore: 0,
  lcpMs: null,
  fcpMs: null,
  ttfbMs: null,
  domInteractiveMs: null,
  loadCompleteMs: null,
};

let snapshotCache = buildSnapshot();

function buildSnapshot() {
  let errorCount = 0;
  let warnCount = 0;
  for (let i = 0; i < entries.length; i += 1) {
    if (entries[i].level === "error") errorCount += 1;
    else if (entries[i].level === "warn") warnCount += 1;
  }
  return {
    entries,
    errorCount,
    warnCount,
    totalCount: entries.length,
    backendStatus: { ...backendStatus },
    perfStats: {
      ...perfStats,
      apiAvgMs: perfStats.apiCount ? round2(perfStats.apiTotalMs / perfStats.apiCount) : null,
    },
    thresholds: {
      slowApiMs: SLOW_API_MS,
      criticalApiMs: CRITICAL_API_MS,
      slowRenderMs: SLOW_RENDER_MS,
      criticalRenderMs: CRITICAL_RENDER_MS,
      longTaskMs: LONG_TASK_MS,
      eventLoopLagWarnMs: EVENT_LOOP_LAG_WARN_MS,
    },
  };
}

function round2(n) {
  if (typeof n !== "number" || !Number.isFinite(n)) return null;
  return Math.round(n * 100) / 100;
}

let emitScheduled = false;

function emit() {
  snapshotCache = buildSnapshot();
  if (emitScheduled) return;
  emitScheduled = true;
  queueMicrotask(() => {
    emitScheduled = false;
    listeners.forEach((fn) => {
      try {
        fn();
      } catch {
        // Never break logger subscribers
      }
    });
  });
}

export function formatLocalTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 23);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  const ms = String(d.getMilliseconds()).padStart(3, "0");
  return `${hh}:${mm}:${ss}.${ms}`;
}

function safeSerialize(value, depth = 0) {
  if (value == null) return value;
  if (typeof value === "string") {
    return value.length > 2000 ? `${value.slice(0, 2000)}…` : value;
  }
  if (typeof value === "number" || typeof value === "boolean") return value;
  if (value instanceof Error) {
    return {
      name: value.name,
      message: value.message,
      stack: typeof value.stack === "string" ? value.stack.slice(0, 3000) : undefined,
      detail: value.detail ? safeSerialize(value.detail, depth + 1) : undefined,
    };
  }
  if (depth >= 3) return "[truncated]";
  if (Array.isArray(value)) return value.slice(0, 25).map((v) => safeSerialize(v, depth + 1));
  if (typeof value === "object") {
    const out = {};
    const keys = Object.keys(value).slice(0, 30);
    for (const k of keys) {
      if (/cookie|token|secret|password|authorization/i.test(k)) {
        out[k] = "[redacted]";
      } else {
        out[k] = safeSerialize(value[k], depth + 1);
      }
    }
    return out;
  }
  return String(value);
}

function flushDevBeacon() {
  beaconTimer = null;
  if (!isDev || beaconQueue.length === 0) return;
  const batch = beaconQueue.splice(0, 40);
  try {
    const payload = JSON.stringify({ entries: batch });
    if (typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
      const ok = navigator.sendBeacon(
        "/__telemetry",
        new Blob([payload], { type: "application/json" })
      );
      if (ok) return;
    }
    originalFetch("/__telemetry", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: payload,
      keepalive: true,
    }).catch(() => {});
  } catch {
    // Dev beacon must never cause cascading errors
  }
}

function queueDevBeacon(entry) {
  if (!isDev) return;
  // Forward warnings, errors, slow timings, and lifecycle milestones to Vite terminal
  const interesting =
    LEVEL_RANK[entry.level] >= LEVEL_RANK.warn ||
    entry.category === "network" ||
    entry.category === "lifecycle" ||
    entry.category === "sse";
  if (!interesting) return;
  beaconQueue.push(entry);
  if (beaconQueue.length > 100) {
    beaconQueue = beaconQueue.slice(-100);
  }
  if (!beaconTimer) {
    beaconTimer = window.setTimeout(flushDevBeacon, 250);
  }
}

const originalConsole = {
  log: console.log.bind(console),
  info: console.info.bind(console),
  warn: console.warn.bind(console),
  error: console.error.bind(console),
  debug: console.debug.bind(console),
};
const originalFetch = typeof window !== "undefined" ? window.fetch.bind(window) : null;

let insideConsoleHook = false;

function printToConsole(entry) {
  if (insideConsoleHook) return;
  insideConsoleHook = true;
  try {
    const dur = entry.durationMs != null ? ` (${entry.durationMs.toFixed(1)}ms)` : "";
    const tag = `[RLD][${entry.category.toUpperCase()}]`;
    const line = `${tag} ${entry.message}${dur}`;
    if (entry.level === "error") {
      originalConsole.error(line, entry.data || "");
    } else if (entry.level === "warn") {
      originalConsole.warn(line, entry.data || "");
    } else if (isDev && entry.level === "info") {
      originalConsole.info(line, entry.data || "");
    } else if (isDev && entry.level === "debug") {
      originalConsole.debug(line, entry.data || "");
    }
  } finally {
    insideConsoleHook = false;
  }
}

export function logEvent({
  level = "info",
  category = "runtime",
  message,
  durationMs = null,
  serverMs = null,
  overheadMs = null,
  status = null,
  requestId = null,
  slow = false,
  data = null,
  skipConsole = false,
}) {
  seq += 1;
  const entry = {
    id: `log-${seq}`,
    seq,
    ts: new Date().toISOString(),
    relMs: round2(typeof performance !== "undefined" ? performance.now() : 0),
    level: LEVEL_RANK[level] ? level : "info",
    category,
    message: String(message || ""),
    durationMs: round2(durationMs),
    serverMs: round2(serverMs),
    overheadMs: round2(overheadMs),
    status,
    requestId,
    slow: Boolean(slow),
    data: data != null ? safeSerialize(data) : null,
  };

  entries = [entry, ...entries];
  if (entries.length > MAX_ENTRIES) {
    entries = entries.slice(0, MAX_ENTRIES);
  }
  emit();

  if (!skipConsole) printToConsole(entry);
  queueDevBeacon(entry);
  return entry;
}

export function recordApiResult({
  method,
  url,
  status,
  durationMs,
  serverMs = null,
  overheadMs = null,
  requestId = null,
  sizeBytes = null,
  error = null,
  offline = false,
  aborted = false,
}) {
  if (aborted) {
    logEvent({
      level: "debug",
      category: "network",
      message: `${method} ${url} aborted`,
      durationMs,
      data: { method, url, aborted: true },
    });
    return;
  }

  perfStats.apiCount += 1;
  if (typeof durationMs === "number" && Number.isFinite(durationMs)) {
    perfStats.apiTotalMs += durationMs;
    if (durationMs > perfStats.apiMaxMs) perfStats.apiMaxMs = round2(durationMs);
  }

  const isError = Boolean(error) || (typeof status === "number" && status >= 400);
  if (isError) perfStats.apiErrors += 1;

  const isHealth = url === "/api/health";
  if (isHealth || offline) {
    if (offline) {
      backendStatus = {
        state: "offline",
        lastCheckedAt: new Date().toISOString(),
        lastLatencyMs: round2(durationMs),
        lastServerMs: null,
        lastOverheadMs: null,
        lastError: error || "Backend unreachable on http://127.0.0.1:8765",
      };
    } else if (!isError) {
      backendStatus = {
        state: durationMs >= CRITICAL_API_MS ? "degraded" : "online",
        lastCheckedAt: new Date().toISOString(),
        lastLatencyMs: round2(durationMs),
        lastServerMs: round2(serverMs),
        lastOverheadMs: round2(overheadMs),
        lastError: null,
      };
    }
  }

  const slow = typeof durationMs === "number" && durationMs >= SLOW_API_MS;
  const level = isError
    ? "error"
    : durationMs >= CRITICAL_API_MS || slow
      ? "warn"
      : "info";

  const statusText = status != null ? String(status) : offline ? "OFFLINE" : "ERR";
  const serverPart = serverMs != null ? ` [srv ${serverMs.toFixed(1)}ms / net ${(overheadMs ?? 0).toFixed(1)}ms]` : "";
  const errPart = error ? ` — ${error}` : "";

  logEvent({
    level,
    category: "network",
    message: `${method} ${url} -> ${statusText}${serverPart}${errPart}`,
    durationMs,
    serverMs,
    overheadMs,
    status,
    requestId,
    slow,
    data: {
      method,
      url,
      status,
      requestId,
      sizeBytes,
      serverMs: round2(serverMs),
      overheadMs: round2(overheadMs),
      offline,
      error: error || undefined,
    },
  });
}

export function recordRenderProfile(id, phase, actualDuration, baseDuration) {
  perfStats.renderCount += 1;
  const actual = round2(actualDuration) ?? 0;
  if (actual > perfStats.renderMaxMs) perfStats.renderMaxMs = actual;

  const isCritical = actual >= CRITICAL_RENDER_MS;
  const isSlow = actual >= SLOW_RENDER_MS;
  if (isSlow) perfStats.slowRenders += 1;

  // Log all slow/critical renders, plus mount phases so startup cost is visible
  if (!isSlow && phase !== "mount") return;

  logEvent({
    level: isCritical ? "error" : isSlow ? "warn" : "debug",
    category: "render",
    message: `<${id}> ${phase} render${isCritical ? " [JANK]" : isSlow ? " [SLOW]" : ""}`,
    durationMs: actual,
    slow: isSlow,
    data: {
      id,
      phase,
      actualDurationMs: actual,
      baseDurationMs: round2(baseDuration),
    },
  });
}

export function recordSseEvent(jobId, state, detail = null, durationMs = null, level = "info") {
  logEvent({
    level,
    category: "sse",
    message: `SSE job=${jobId} ${state}`,
    durationMs,
    slow: durationMs != null && durationMs >= SLOW_API_MS,
    data: detail,
  });
}

export function recordUiAction(action, data = null) {
  logEvent({
    level: "debug",
    category: "ui",
    message: action,
    data,
  });
}

export function clearLogs() {
  entries = [];
  perfStats = {
    ...perfStats,
    apiCount: 0,
    apiTotalMs: 0,
    apiMaxMs: 0,
    apiErrors: 0,
    renderCount: 0,
    renderMaxMs: 0,
    slowRenders: 0,
    longTasks: 0,
    maxLongTaskMs: 0,
    eventLoopLagMaxMs: 0,
  };
  emit();
}

export function subscribeLogs(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getLogsSnapshot() {
  return snapshotCache;
}

export function exportLogsPayload() {
  return {
    exportedAt: new Date().toISOString(),
    userAgent: typeof navigator !== "undefined" ? navigator.userAgent : "",
    url: typeof window !== "undefined" ? window.location.href : "",
    snapshot: {
      backendStatus: snapshotCache.backendStatus,
      perfStats: snapshotCache.perfStats,
      errorCount: snapshotCache.errorCount,
      warnCount: snapshotCache.warnCount,
      totalCount: snapshotCache.totalCount,
    },
    entries: snapshotCache.entries,
  };
}

function formatArgsToMessage(args) {
  return args
    .map((a) => {
      if (typeof a === "string") return a;
      if (a instanceof Error) return `${a.name}: ${a.message}`;
      try {
        return JSON.stringify(a);
      } catch {
        return String(a);
      }
    })
    .join(" ")
    .slice(0, 1200);
}

function installGlobalErrorHooks() {
  const onError = (event) => {
    // Resource load errors (img/script/link) do not carry event.error
    const target = event?.target;
    if (target && target !== window && (target.src || target.href)) {
      const resourceUrl = target.src || target.href;
      logEvent({
        level: "error",
        category: "runtime",
        message: `Resource failed to load: <${String(target.tagName || "el").toLowerCase()}> ${resourceUrl}`,
        data: { tag: target.tagName, url: resourceUrl },
      });
      return;
    }

    logEvent({
      level: "error",
      category: "runtime",
      message: event?.message || "Uncaught runtime error",
      data: {
        filename: event?.filename,
        lineno: event?.lineno,
        colno: event?.colno,
        error: event?.error,
      },
    });
  };

  const onUnhandledRejection = (event) => {
    const reason = event?.reason;
    const msg =
      reason instanceof Error
        ? `Unhandled promise rejection: ${reason.message}`
        : `Unhandled promise rejection: ${String(reason)}`;
    logEvent({
      level: "error",
      category: "runtime",
      message: msg,
      data: { reason },
    });
  };

  window.addEventListener("error", onError, true);
  window.addEventListener("unhandledrejection", onUnhandledRejection);

  // Capture React warnings / console.error calls without breaking original console output
  const wrappedError = (...args) => {
    originalConsole.error(...args);
    if (!insideConsoleHook) {
      insideConsoleHook = true;
      try {
        const msg = formatArgsToMessage(args);
        if (!msg.startsWith("[RLD]")) {
          logEvent({
            level: "error",
            category: "runtime",
            message: `console.error: ${msg}`,
            skipConsole: true,
          });
        }
      } finally {
        insideConsoleHook = false;
      }
    }
  };

  const wrappedWarn = (...args) => {
    originalConsole.warn(...args);
    if (!insideConsoleHook) {
      insideConsoleHook = true;
      try {
        const msg = formatArgsToMessage(args);
        if (!msg.startsWith("[RLD]")) {
          logEvent({
            level: "warn",
            category: "runtime",
            message: `console.warn: ${msg}`,
            skipConsole: true,
          });
        }
      } finally {
        insideConsoleHook = false;
      }
    }
  };

  console.error = wrappedError;
  console.warn = wrappedWarn;

  return () => {
    window.removeEventListener("error", onError, true);
    window.removeEventListener("unhandledrejection", onUnhandledRejection);
    console.error = originalConsole.error;
    console.warn = originalConsole.warn;
  };
}

function installPerformanceObservers() {
  if (typeof PerformanceObserver === "undefined") return () => {};
  const observers = [];
  const supported = Array.isArray(PerformanceObserver.supportedEntryTypes)
    ? PerformanceObserver.supportedEntryTypes
    : [];

  const observeType = (type, opts, handler) => {
    if (!supported.includes(type)) return;
    try {
      const obs = new PerformanceObserver((list) => handler(list.getEntries()));
      obs.observe({ type, buffered: true, ...opts });
      observers.push(obs);
    } catch {
      // Browser may reject unsupported observer options
    }
  };

  observeType("navigation", {}, (list) => {
    const nav = list[list.length - 1];
    if (!nav) return;
    const ttfb = round2(nav.responseStart - nav.requestStart);
    const domInteractive = round2(nav.domInteractive);
    const loadComplete = round2(nav.loadEventEnd || nav.duration);
    perfStats.ttfbMs = ttfb;
    perfStats.domInteractiveMs = domInteractive;
    perfStats.loadCompleteMs = loadComplete;
    emit();

    logEvent({
      level: loadComplete && loadComplete > 3000 ? "warn" : "info",
      category: "lifecycle",
      message: `Navigation timing: TTFB ${ttfb ?? "?"}ms • DOM ${domInteractive ?? "?"}ms • Load ${loadComplete ?? "?"}ms`,
      durationMs: loadComplete,
      slow: Boolean(loadComplete && loadComplete > 3000),
      data: {
        dnsMs: round2(nav.domainLookupEnd - nav.domainLookupStart),
        tcpMs: round2(nav.connectEnd - nav.connectStart),
        ttfbMs: ttfb,
        domInteractiveMs: domInteractive,
        loadCompleteMs: loadComplete,
        transferSize: nav.transferSize,
      },
    });
  });

  observeType("paint", {}, (list) => {
    for (const entry of list) {
      if (entry.name === "first-contentful-paint") {
        perfStats.fcpMs = round2(entry.startTime);
        emit();
        logEvent({
          level: entry.startTime > 1800 ? "warn" : "info",
          category: "perf",
          message: `First Contentful Paint (FCP): ${entry.startTime.toFixed(1)}ms`,
          durationMs: entry.startTime,
          slow: entry.startTime > 1800,
        });
      }
    }
  });

  observeType("largest-contentful-paint", {}, (list) => {
    const last = list[list.length - 1];
    if (!last) return;
    perfStats.lcpMs = round2(last.startTime);
    emit();
    if (last.startTime > 2500) {
      logEvent({
        level: "warn",
        category: "perf",
        message: `Slow Largest Contentful Paint (LCP): ${last.startTime.toFixed(1)}ms`,
        durationMs: last.startTime,
        slow: true,
      });
    }
  });

  observeType("layout-shift", {}, (list) => {
    for (const entry of list) {
      if (!entry.hadRecentInput && typeof entry.value === "number") {
        perfStats.clsScore = Math.round((perfStats.clsScore + entry.value) * 10000) / 10000;
        if (entry.value >= 0.05) {
          logEvent({
            level: "warn",
            category: "perf",
            message: `Layout shift detected (CLS +${entry.value.toFixed(3)}, total ${perfStats.clsScore.toFixed(3)})`,
            data: { value: entry.value, totalCls: perfStats.clsScore },
          });
        }
      }
    }
    emit();
  });

  observeType("longtask", {}, (list) => {
    for (const task of list) {
      if (task.duration < LONG_TASK_MS) continue;
      perfStats.longTasks += 1;
      if (task.duration > perfStats.maxLongTaskMs) {
        perfStats.maxLongTaskMs = round2(task.duration);
      }
      logEvent({
        level: task.duration >= 150 ? "error" : "warn",
        category: "perf",
        message: `Main thread long task blocked for ${task.duration.toFixed(1)}ms`,
        durationMs: task.duration,
        slow: true,
        data: { name: task.name, startTime: round2(task.startTime) },
      });
    }
  });

  observeType("event", { durationThreshold: SLOW_INTERACTION_MS }, (list) => {
    for (const evt of list) {
      if (evt.duration < SLOW_INTERACTION_MS) continue;
      logEvent({
        level: evt.duration >= 250 ? "error" : "warn",
        category: "perf",
        message: `Slow UI interaction "${evt.name}" took ${evt.duration.toFixed(1)}ms`,
        durationMs: evt.duration,
        slow: true,
        data: {
          eventType: evt.name,
          processingMs: round2(evt.processingEnd - evt.processingStart),
          inputDelayMs: round2(evt.processingStart - evt.startTime),
        },
      });
    }
  });

  observeType("resource", {}, (list) => {
    for (const res of list) {
      if (!res.name || res.name.includes("/__telemetry") || res.name.includes("/api/")) continue;
      const failed = res.transferSize === 0 && res.responseStatus >= 400;
      if (failed || res.duration >= SLOW_RESOURCE_MS) {
        logEvent({
          level: failed ? "error" : "warn",
          category: "network",
          message: `Resource ${failed ? "failed" : "slow"}: ${res.initiatorType} ${res.name.split("?")[0]}`,
          durationMs: res.duration,
          status: res.responseStatus || null,
          slow: res.duration >= SLOW_RESOURCE_MS,
          data: { initiatorType: res.initiatorType, transferSize: res.transferSize },
        });
      }
    }
  });

  return () => observers.forEach((obs) => obs.disconnect());
}

function installEventLoopMonitor() {
  let expected = performance.now() + EVENT_LOOP_INTERVAL_MS;
  let paused = typeof document !== "undefined" && document.hidden;

  const onVisibility = () => {
    paused = document.hidden;
    expected = performance.now() + EVENT_LOOP_INTERVAL_MS;
  };
  document.addEventListener("visibilitychange", onVisibility);

  const timer = window.setInterval(() => {
    if (paused) {
      expected = performance.now() + EVENT_LOOP_INTERVAL_MS;
      return;
    }
    const now = performance.now();
    const lag = now - expected;
    expected = now + EVENT_LOOP_INTERVAL_MS;
    if (lag > EVENT_LOOP_LAG_WARN_MS) {
      if (lag > perfStats.eventLoopLagMaxMs) {
        perfStats.eventLoopLagMaxMs = round2(lag);
      }
      logEvent({
        level: lag >= 400 ? "error" : "warn",
        category: "perf",
        message: `Event loop stall detected: +${lag.toFixed(1)}ms lag`,
        durationMs: lag,
        slow: true,
      });
    }
  }, EVENT_LOOP_INTERVAL_MS);

  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisibility);
  };
}

export function initLogger() {
  if (installed || typeof window === "undefined") return () => {};
  installed = true;

  cleanupFns = [
    installGlobalErrorHooks(),
    installPerformanceObservers(),
    installEventLoopMonitor(),
  ];

  logEvent({
    level: "info",
    category: "lifecycle",
    message: `Telemetry logger active (${isDev ? "DEV" : "PROD"} mode)`,
    data: {
      origin: window.location.origin,
      devBeacon: isDev,
      thresholds: {
        slowApiMs: SLOW_API_MS,
        slowRenderMs: SLOW_RENDER_MS,
        longTaskMs: LONG_TASK_MS,
        eventLoopLagWarnMs: EVENT_LOOP_LAG_WARN_MS,
      },
    },
  });

  return () => {
    cleanupFns.forEach((fn) => fn());
    cleanupFns = [];
    installed = false;
  };
}
