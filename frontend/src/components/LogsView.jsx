import { useMemo, useState, useSyncExternalStore } from "react";
import {
  Activity,
  Copy,
  Download,
  RefreshCw,
  Server,
  Trash2,
  Zap,
} from "lucide-react";
import { api } from "../api";
import {
  clearLogs,
  exportLogsPayload,
  formatLocalTime,
  getLogsSnapshot,
  subscribeLogs,
} from "../logger";

const LEVELS = ["all", "error", "warn", "info", "debug"];
const CATEGORIES = ["all", "network", "render", "perf", "runtime", "sse", "lifecycle", "ui"];

export default function LogsView({ onNotify }) {
  const snap = useSyncExternalStore(subscribeLogs, getLogsSnapshot, getLogsSnapshot);
  const [source, setSource] = useState("client"); // client | backend
  const [levelFilter, setLevelFilter] = useState("all");
  const [catFilter, setCatFilter] = useState("all");
  const [slowOnly, setSlowOnly] = useState(false);
  const [query, setQuery] = useState("");
  const [expandedId, setExpandedId] = useState(null);
  const [backendLogs, setBackendLogs] = useState([]);
  const [backendLoading, setBackendLoading] = useState(false);
  const [backendError, setBackendError] = useState(null);
  const [probing, setProbing] = useState(false);

  const filteredClient = useMemo(() => {
    const q = query.trim().toLowerCase();
    return snap.entries.filter((e) => {
      if (levelFilter !== "all" && e.level !== levelFilter) return false;
      if (catFilter !== "all" && e.category !== catFilter) return false;
      if (slowOnly && !e.slow && (e.durationMs == null || e.durationMs < 50)) return false;
      if (q) {
        const hay = `${e.category} ${e.level} ${e.message} ${e.requestId || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [snap.entries, levelFilter, catFilter, slowOnly, query]);

  const filteredBackend = useMemo(() => {
    const q = query.trim().toLowerCase();
    return backendLogs.filter((e) => {
      if (levelFilter !== "all" && e.level !== levelFilter) return false;
      if (slowOnly && !e.slow) return false;
      if (q) {
        const hay = `${e.method} ${e.path} ${e.status} ${e.request_id || ""} ${e.error || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [backendLogs, levelFilter, slowOnly, query]);

  const loadBackendLogs = async () => {
    setBackendLoading(true);
    setBackendError(null);
    try {
      const res = await api.logs(200);
      setBackendLogs(res.logs || []);
    } catch (err) {
      setBackendError(err.message);
      onNotify?.(`Backend logs unavailable: ${err.message}`);
    } finally {
      setBackendLoading(false);
    }
  };

  const handleProbeLatency = async () => {
    setProbing(true);
    try {
      await api.health();
      onNotify?.("Health latency probe recorded.", true);
    } catch (err) {
      onNotify?.(`Probe failed: ${err.message}`);
    } finally {
      setProbing(false);
    }
  };

  const handleCopy = () => {
    const payload =
      source === "client"
        ? exportLogsPayload()
        : { exportedAt: new Date().toISOString(), backendLogs };
    navigator.clipboard
      ?.writeText(JSON.stringify(payload, null, 2))
      .then(() => onNotify?.("Logs copied to clipboard.", true))
      .catch(() => onNotify?.("Clipboard copy failed."));
  };

  const handleDownload = () => {
    const payload =
      source === "client"
        ? exportLogsPayload()
        : { exportedAt: new Date().toISOString(), backendLogs };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `redlinedeck-${source}-logs-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
    onNotify?.("Downloaded telemetry JSON.", true);
  };

  const bs = snap.backendStatus;
  const ps = snap.perfStats;

  return (
    <section className="view-enter">
      {bs.state === "offline" && (
        <div className="alert-banner">
          <strong>BACKEND OFFLINE (127.0.0.1:8765):</strong> {bs.lastError} — Start the FastAPI
          server with <code>uv run yt-web</code> (or run both dev servers together) so API calls
          and SSE streams connect.
        </div>
      )}

      <div className="panel">
        <div className="panel-head">
          <span className="badge-tag badge-red">05 // TELEMETRY</span>
          <h2>LATENCY, RENDER &amp; RUNTIME LOGGER</h2>
          <div style={{ marginLeft: "auto", display: "flex", flexWrap: "wrap", gap: 8 }}>
            <button
              type="button"
              className="btn btn-dark btn-sm"
              onClick={handleProbeLatency}
              disabled={probing}
            >
              <Zap size={13} /> {probing ? "PROBING..." : "PROBE LATENCY"}
            </button>
            <button type="button" className="btn btn-dark btn-sm" onClick={handleCopy}>
              <Copy size={13} /> COPY JSON
            </button>
            <button type="button" className="btn btn-dark btn-sm" onClick={handleDownload}>
              <Download size={13} /> EXPORT
            </button>
            {source === "client" && (
              <button
                type="button"
                className="btn btn-dark btn-sm"
                onClick={() => {
                  clearLogs();
                  onNotify?.("Client logs cleared.", true);
                }}
              >
                <Trash2 size={13} /> CLEAR
              </button>
            )}
          </div>
        </div>

        <div className="kpi-grid">
          <div className="kpi-card">
            <span className="kpi-label">BACKEND</span>
            <span
              className={`kpi-value ${
                bs.state === "online"
                  ? "kpi-lime"
                  : bs.state === "offline"
                    ? "kpi-red"
                    : "kpi-amber"
              }`}
            >
              {bs.state.toUpperCase()}
            </span>
            <span className="kpi-sub">
              {bs.lastLatencyMs != null
                ? `${bs.lastLatencyMs}ms (${bs.lastServerMs ?? "?"} srv / ${bs.lastOverheadMs ?? "?"} net)`
                : "No probe yet"}
            </span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">ERRORS / WARNS</span>
            <span className={`kpi-value ${snap.errorCount > 0 ? "kpi-red" : "kpi-lime"}`}>
              {snap.errorCount} / {snap.warnCount}
            </span>
            <span className="kpi-sub">{snap.totalCount} total events</span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">API LATENCY</span>
            <span className="kpi-value">
              {ps.apiAvgMs != null ? `${ps.apiAvgMs}ms` : "—"}
            </span>
            <span className="kpi-sub">
              max {ps.apiMaxMs || 0}ms • {ps.apiCount} calls ({ps.apiErrors} err)
            </span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">RENDER / JANK</span>
            <span className={`kpi-value ${ps.slowRenders > 0 ? "kpi-amber" : ""}`}>
              {ps.renderMaxMs || 0}ms
            </span>
            <span className="kpi-sub">
              {ps.slowRenders} slow (&gt;16ms) • {ps.renderCount} profiled
            </span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">MAIN THREAD</span>
            <span className={`kpi-value ${ps.longTasks > 0 ? "kpi-amber" : "kpi-lime"}`}>
              {ps.longTasks} tasks
            </span>
            <span className="kpi-sub">
              max {ps.maxLongTaskMs || 0}ms • lag {ps.eventLoopLagMaxMs || 0}ms
            </span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">VITALS (FCP/LCP)</span>
            <span className="kpi-value">
              {ps.fcpMs != null ? `${Math.round(ps.fcpMs)}ms` : "—"}
            </span>
            <span className="kpi-sub">
              LCP {ps.lcpMs != null ? `${Math.round(ps.lcpMs)}ms` : "—"} • CLS{" "}
              {ps.clsScore.toFixed(3)}
            </span>
          </div>
        </div>

        <div className="log-toolbar">
          <div className="source-switch">
            <button
              type="button"
              className={`mode-btn ${source === "client" ? "active" : ""}`}
              onClick={() => setSource("client")}
            >
              <Activity size={13} /> CLIENT ({snap.totalCount})
            </button>
            <button
              type="button"
              className={`mode-btn ${source === "backend" ? "active" : ""}`}
              onClick={() => {
                setSource("backend");
                loadBackendLogs();
              }}
            >
              <Server size={13} /> BACKEND ({backendLogs.length})
            </button>
            {source === "backend" && (
              <button
                type="button"
                className="btn btn-dark btn-sm"
                onClick={loadBackendLogs}
                disabled={backendLoading}
              >
                <RefreshCw size={12} /> {backendLoading ? "LOADING..." : "REFRESH"}
              </button>
            )}
          </div>

          <div className="filter-row">
            {LEVELS.map((lvl) => (
              <button
                key={lvl}
                type="button"
                className={`pill-filter ${levelFilter === lvl ? "active" : ""}`}
                onClick={() => setLevelFilter(lvl)}
              >
                {lvl.toUpperCase()}
              </button>
            ))}

            <button
              type="button"
              className={`pill-filter ${slowOnly ? "active pill-warn" : ""}`}
              onClick={() => setSlowOnly((v) => !v)}
            >
              SLOW ONLY
            </button>

            <input
              type="text"
              className="log-search"
              placeholder="Filter path, error, request ID..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>

          {source === "client" && (
            <div className="filter-row">
              {CATEGORIES.map((cat) => (
                <button
                  key={cat}
                  type="button"
                  className={`pill-filter ${catFilter === cat ? "active" : ""}`}
                  onClick={() => setCatFilter(cat)}
                >
                  {cat.toUpperCase()}
                </button>
              ))}
            </div>
          )}
        </div>

        {source === "backend" && backendError && (
          <div className="diagnosis-box" style={{ marginBottom: 14 }}>
            <h4>BACKEND /api/logs UNREACHABLE</h4>
            <p>{backendError}</p>
          </div>
        )}

        <div className="telemetry-table-wrap">
          {source === "client" ? (
            filteredClient.length === 0 ? (
              <div className="log-empty">No matching client log events.</div>
            ) : (
              filteredClient.map((entry) => {
                const isOpen = expandedId === entry.id;
                return (
                  <div
                    key={entry.id}
                    className={`telemetry-row lvl-${entry.level} ${entry.slow ? "is-slow" : ""}`}
                  >
                    <button
                      type="button"
                      className="telemetry-summary"
                      onClick={() => setExpandedId(isOpen ? null : entry.id)}
                    >
                      <span className="t-time">{formatLocalTime(entry.ts)}</span>
                      <span className={`badge-tag t-lvl lvl-badge-${entry.level}`}>
                        {entry.level.toUpperCase()}
                      </span>
                      <span className="t-cat">{entry.category.toUpperCase()}</span>
                      <span className="t-msg">{entry.message}</span>
                      <span className={`t-dur ${entry.slow ? "dur-slow" : ""}`}>
                        {entry.durationMs != null ? `${entry.durationMs.toFixed(1)}ms` : ""}
                      </span>
                    </button>
                    {isOpen && (
                      <pre className="telemetry-detail">
                        {JSON.stringify(
                          {
                            id: entry.id,
                            timestamp: entry.ts,
                            relativeMs: entry.relMs,
                            level: entry.level,
                            category: entry.category,
                            requestId: entry.requestId,
                            status: entry.status,
                            durationMs: entry.durationMs,
                            serverMs: entry.serverMs,
                            overheadMs: entry.overheadMs,
                            slow: entry.slow,
                            data: entry.data,
                          },
                          null,
                          2
                        )}
                      </pre>
                    )}
                  </div>
                );
              })
            )
          ) : filteredBackend.length === 0 ? (
            <div className="log-empty">
              {backendLoading ? "Fetching backend logs..." : "No matching backend request logs."}
            </div>
          ) : (
            filteredBackend.map((entry, idx) => {
              const rowKey = `${entry.request_id}-${idx}`;
              const isOpen = expandedId === rowKey;
              return (
                <div
                  key={rowKey}
                  className={`telemetry-row lvl-${entry.level} ${entry.slow ? "is-slow" : ""}`}
                >
                  <button
                    type="button"
                    className="telemetry-summary"
                    onClick={() => setExpandedId(isOpen ? null : rowKey)}
                  >
                    <span className="t-time">{formatLocalTime(entry.timestamp)}</span>
                    <span className={`badge-tag t-lvl lvl-badge-${entry.level}`}>
                      {String(entry.level || "info").toUpperCase()}
                    </span>
                    <span className="t-cat">{entry.method}</span>
                    <span className="t-msg">
                      {entry.path} → {entry.status} [{entry.request_id}]
                      {entry.error ? ` — ${entry.error}` : ""}
                    </span>
                    <span className={`t-dur ${entry.slow ? "dur-slow" : ""}`}>
                      {entry.duration_ms != null ? `${Number(entry.duration_ms).toFixed(1)}ms` : ""}
                    </span>
                  </button>
                  {isOpen && (
                    <pre className="telemetry-detail">{JSON.stringify(entry, null, 2)}</pre>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </section>
  );
}
