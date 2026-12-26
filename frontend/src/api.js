import { recordApiResult } from "./logger";

async function request(url, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const startedAt = typeof performance !== "undefined" ? performance.now() : Date.now();
  let res;
  try {
    res = await fetch(url, options);
  } catch (networkErr) {
    const durationMs =
      (typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt;
    const isAbort = networkErr?.name === "AbortError";
    const message = networkErr?.message || "Network request failed";
    recordApiResult({
      method,
      url,
      status: null,
      durationMs,
      error: isAbort ? null : message,
      offline: !isAbort,
      aborted: isAbort,
    });
    const err = new Error(message);
    err.aborted = isAbort;
    err.offline = !isAbort;
    throw err;
  }

  const durationMs =
    (typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt;
  const serverHeader = res.headers.get("X-Response-Time-Ms");
  const serverMs = serverHeader != null && serverHeader !== "" ? Number(serverHeader) : null;
  const overheadMs =
    serverMs != null && Number.isFinite(serverMs)
      ? Math.max(0, durationMs - serverMs)
      : null;
  const requestId = res.headers.get("X-Request-ID") || null;

  const rawText = await res.text().catch(() => "");
  const sizeBytes = rawText ? rawText.length : 0;
  let data = {};
  if (rawText) {
    try {
      data = JSON.parse(rawText);
    } catch {
      data = {};
    }
  }

  const isBackendOffline =
    res.status === 503 && data?.detail?.code === "BACKEND_OFFLINE";

  if (!res.ok) {
    const message =
      typeof data.detail === "string"
        ? data.detail
        : data.detail?.message || `HTTP ${res.status}`;
    recordApiResult({
      method,
      url,
      status: res.status,
      durationMs,
      serverMs: Number.isFinite(serverMs) ? serverMs : null,
      overheadMs,
      requestId,
      sizeBytes,
      error: message,
      offline: isBackendOffline || res.status === 502 || res.status === 504,
    });
    const err = new Error(message);
    err.detail = data.detail;
    err.status = res.status;
    err.requestId = requestId;
    err.offline = isBackendOffline;
    throw err;
  }

  recordApiResult({
    method,
    url,
    status: res.status,
    durationMs,
    serverMs: Number.isFinite(serverMs) ? serverMs : null,
    overheadMs,
    requestId,
    sizeBytes,
  });
  return data;
}

export const api = {
  health: (options = {}) => request("/api/health", options),
  settings: (options = {}) => request("/api/settings", options),
  patchSettings: (patch) =>
    request("/api/settings", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }),
  uploadCookies: (file) => {
    const form = new FormData();
    form.append("file", file);
    return request("/api/cookies/upload", { method: "POST", body: form });
  },
  inspect: (url) =>
    request("/api/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    }),
  metadata: (payload) =>
    request("/api/metadata", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listJobs: (options = {}) => request("/api/jobs", options),
  createJob: (payload) =>
    request("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  cancelJob: (id) => request(`/api/jobs/${id}/cancel`, { method: "POST" }),
  retryJob: (id, strategy, cookiesFile = null) =>
    request(`/api/jobs/${id}/retry`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ strategy, cookies_file: cookiesFile }),
    }),
  logs: (limit = 200) => request(`/api/logs?limit=${encodeURIComponent(limit)}`),
};
