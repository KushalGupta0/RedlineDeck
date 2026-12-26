import { useSyncExternalStore } from "react";
import { Activity, Compass, Layers, Play, ShieldAlert, Terminal } from "lucide-react";
import { getLogsSnapshot, subscribeLogs } from "../logger";

function LogsNavPill() {
  const errorCount = useSyncExternalStore(
    subscribeLogs,
    () => getLogsSnapshot().errorCount,
    () => 0
  );
  const totalCount = useSyncExternalStore(
    subscribeLogs,
    () => getLogsSnapshot().totalCount,
    () => 0
  );
  return (
    <span className={`count-pill ${errorCount > 0 ? "pill-err" : ""}`}>
      {errorCount > 0 ? `${errorCount} ERR` : totalCount}
    </span>
  );
}

export default function TopNav({
  activeView,
  onNavigate,
  hasInspected,
  jobsCount,
  runningCount,
  dpapiRisk,
}) {
  return (
    <header className="top-nav view-enter">
      <div className="brand-lockup">
        <div className="play-badge" aria-hidden="true">
          <Play size={22} fill="currentColor" />
        </div>
        <div>
          <p className="eyebrow">LOCAL MEDIA EXTRACTION DECK</p>
          <h1 className="brand-title">
            YT<span className="red-slash">//</span>BRUTAL
          </h1>
        </div>
      </div>

      <nav className="nav-tabs" aria-label="Primary views">
        <button
          type="button"
          className={`nav-tab ${activeView === "extract" ? "active" : ""}`}
          onClick={() => onNavigate("extract")}
        >
          <Compass size={15} />
          EXTRACT
        </button>

        <button
          type="button"
          className={`nav-tab ${activeView === "inspector" ? "active" : ""}`}
          disabled={!hasInspected}
          onClick={() => onNavigate("inspector")}
          title={hasInspected ? "Open inspected stream details" : "Inspect a URL first"}
        >
          <Layers size={15} />
          INSPECTOR
          {hasInspected && <span className="count-pill">READY</span>}
        </button>

        <button
          type="button"
          className={`nav-tab ${activeView === "queue" ? "active" : ""}`}
          onClick={() => onNavigate("queue")}
        >
          <Activity size={15} />
          QUEUE
          <span className="count-pill">
            {runningCount > 0 ? `${runningCount} LIVE` : jobsCount}
          </span>
        </button>

        <button
          type="button"
          className={`nav-tab ${activeView === "settings" ? "active" : ""}`}
          onClick={() => onNavigate("settings")}
        >
          <ShieldAlert size={15} />
          AUTH &amp; SYSTEM
          {dpapiRisk && <span className="warn-dot" title="Windows Chrome DPAPI warning" />}
        </button>

        <button
          type="button"
          className={`nav-tab ${activeView === "logs" ? "active" : ""}`}
          onClick={() => onNavigate("logs")}
        >
          <Terminal size={15} />
          LOGS
          <LogsNavPill />
        </button>
      </nav>
    </header>
  );
}
