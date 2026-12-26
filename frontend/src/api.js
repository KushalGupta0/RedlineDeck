async function request(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const message =
      typeof data.detail === "string"
        ? data.detail
        : data.detail?.message || `HTTP ${res.status}`;
    const err = new Error(message);
    err.detail = data.detail;
    throw err;
  }
  return data;
}

export const api = {
  health: () => request("/api/health"),
  settings: () => request("/api/settings"),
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
  listJobs: () => request("/api/jobs"),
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
};
