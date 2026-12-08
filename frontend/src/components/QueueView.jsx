import { useState } from "react";
import { ChevronDown, ChevronUp, RotateCcw, Square, Terminal } from "lucide-react";

export default function QueueView({ jobs, dpapiRisk, onCancel, onRetry, onGoExtract }) {
  const [expandedLogs, setExpandedLogs] = useState({});

  const toggleLogs = (id) => {
    setExpandedLogs((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  return (
    <section className="view-enter">
      {dpapiRisk && (
        <div className="alert-banner">
          <strong>WINDOWS CHROME DPAPI WARNING:</strong> Chromium browser cookies fail with{" "}
          <code>Failed to decrypt with DPAPI</code>. Switch to <strong>cookies.txt</strong> or{" "}
          <strong>Firefox</strong> in <strong>AUTH &amp; SYSTEM</strong>.
        </div>
      )}

      <div className="panel panel-white-shadow">
        <div className="panel-head">
          <span className="badge-tag badge-white">03 // LIVE PIPELINE</span>
          <h2>DOWNLOAD QUEUE &amp; AUTO-RECOVERY</h2>
          <span className="badge-tag badge-dark" style={{ marginLeft: "auto" }}>
            {jobs.length} TOTAL
          </span>
        </div>

        {jobs.length === 0 ? (
          <div style={{ textAlign: "center", padding: "44px 16px" }}>
            <p className="brand-title" style={{ fontSize: "1.1rem", marginBottom: 8 }}>
              QUEUE EMPTY // NO ACTIVE TRANSFERS
            </p>
            <p className="job-sub" style={{ marginBottom: 18 }}>
              Inspect a YouTube link or trigger a quick download from Extract view.
            </p>
            <button type="button" className="btn btn-red" onClick={onGoExtract}>
              GO TO EXTRACT
            </button>
          </div>
        ) : (
          <div className="jobs-stack">
            {jobs.map((job, idx) => {
              const isLive = job.status === "running" || job.status === "queued";
              const logsOpen = Boolean(expandedLogs[job.id]);
              const badgeClass =
                job.status === "completed"
                  ? "badge-lime"
                  : job.status === "failed"
                    ? "badge-red"
                    : job.status === "running"
                      ? "badge-amber"
                      : "badge-white";

              return (
                <article
                  key={job.id}
                  style={{ "--i": idx }}
                  className={`job-card stagger-card status-${job.status}`}
                >
                  <div className="job-top">
                    <div>
                      <h3 className="job-title">{job.title || job.url}</h3>
                      <p className="job-sub">
                        {job.mode.toUpperCase()} • {job.output_dir}
                      </p>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      {job.status === "running" && (
                        <div className="eq-bars" aria-hidden="true">
                          <span />
                          <span />
                          <span />
                        </div>
                      )}
                      <span className={`badge-tag ${badgeClass}`}>{job.status.toUpperCase()}</span>
                      {isLive && (
                        <button
                          type="button"
                          className="btn btn-dark btn-sm"
                          onClick={() => onCancel(job.id)}
                        >
                          <Square size={12} /> STOP
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="progress-track">
                    <div
                      className="progress-fill"
                      style={{ width: `${Math.min(100, Math.max(0, job.percent || 0))}%` }}
                    />
                  </div>
                  <div className="progress-stats">
                    <span>
                      {(job.stage || "queued").toUpperCase()} • {(job.percent || 0).toFixed(1)}%
                    </span>
                    <span>
                      {[job.speed, job.eta ? `ETA ${job.eta}` : ""].filter(Boolean).join(" • ") ||
                        job.total ||
                        ""}
                    </span>
                  </div>

                  {job.status === "failed" && job.issue_details?.length > 0 && (
                    <div className="diagnosis-box">
                      <h4>⚠ {job.issue_details[0].title}</h4>
                      <p>{job.issue_details[0].message}</p>
                      <div className="recovery-actions">
                        <button
                          type="button"
                          className="btn btn-red btn-sm"
                          onClick={() => onRetry(job.id, "no_subtitles")}
                        >
                          <RotateCcw size={12} /> RETRY WITHOUT SUBTITLES
                        </button>
                        <button
                          type="button"
                          className="btn btn-dark btn-sm"
                          onClick={() => onRetry(job.id, "sleep_default_no_tv")}
                        >
                          RETRY (-T SLEEP + DEFAULT,-TV)
                        </button>
                        <button
                          type="button"
                          className="btn btn-dark btn-sm"
                          onClick={() => onRetry(job.id, "firefox")}
                        >
                          RETRY (FIREFOX COOKIES)
                        </button>
                        <button
                          type="button"
                          className="btn btn-dark btn-sm"
                          onClick={() => onRetry(job.id, "cookies_file")}
                        >
                          RETRY (SAVED COOKIES.TXT)
                        </button>
                        <button
                          type="button"
                          className="btn btn-dark btn-sm"
                          onClick={() => onRetry(job.id, "best_format")}
                        >
                          FALLBACK BV*+BA/B
                        </button>
                        <button
                          type="button"
                          className="btn btn-dark btn-sm"
                          onClick={() => onRetry(job.id, "remote_ejs")}
                        >
                          REMOTE EJS
                        </button>
                      </div>
                    </div>
                  )}

                  <div style={{ marginTop: 10 }}>
                    <button
                      type="button"
                      className="btn btn-dark btn-sm"
                      onClick={() => toggleLogs(job.id)}
                    >
                      <Terminal size={12} />
                      {logsOpen ? "HIDE TERMINAL LOGS" : `SHOW LOGS (${job.logs?.length || 0})`}
                      {logsOpen ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                    </button>

                    {logsOpen && (
                      <div className="log-box">{(job.logs || []).join("\n") || "Waiting for output..."}</div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
