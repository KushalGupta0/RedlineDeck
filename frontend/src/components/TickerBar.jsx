export default function TickerBar({ health, settings }) {
  const tc = health?.toolchain || {};
  const ytdlp = `YT-DLP: ${tc.ytdlp_version || "PROBING..."}`;
  const runtime = tc.js_runtime_name
    ? `${tc.js_runtime_name.toUpperCase()} EJS: ACTIVE`
    : "JS RUNTIME: MISSING";
  const ffmpeg = `FFMPEG: ${tc.ffmpeg_path ? "READY" : "MISSING"}`;
  const auth = `AUTH: ${(settings?.auth_mode || "none").toUpperCase()}`;
  const guard = `429 GUARD: ${settings?.use_rate_limit_protection ? "ON" : "OFF"}`;

  const segment = (
    <>
      <span>YT-BRUTAL // MULTI-VIEW DECK</span>
      <span>■</span>
      <span>{ytdlp}</span>
      <span>■</span>
      <span>{runtime}</span>
      <span>■</span>
      <span>{ffmpeg}</span>
      <span>■</span>
      <span>{auth}</span>
      <span>■</span>
      <span>{guard}</span>
      <span>■</span>
    </>
  );

  return (
    <div className="ticker-bar" role="status" aria-label="Toolchain telemetry">
      <div className="ticker-track">
        {segment}
        {segment}
      </div>
    </div>
  );
}
