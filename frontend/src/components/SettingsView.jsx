import { useEffect, useState } from "react";
import { CheckCircle2, Save, Upload } from "lucide-react";

export default function SettingsView({ health, settings, onSave, onUploadCookies }) {
  const [draft, setDraft] = useState(settings || {});

  useEffect(() => {
    if (settings) setDraft(settings);
  }, [settings]);

  const tc = health?.toolchain || {};

  return (
    <section className="two-col view-enter" style={{ alignItems: "start" }}>
      {/* Left Column: Toolchain Health & Cookies Upload */}
      <div className="panel panel-white-shadow">
        <div className="panel-head">
          <span className="badge-tag badge-white">SYSTEM // TOOLCHAIN</span>
          <h2>INSTALLED ENGINE STATUS</h2>
        </div>

        <div className="form-stack">
          <div className="stream-row">
            <span>
              <strong>YT-DLP</strong>
              <br />
              <small>{tc.ytdlp_path || "Not found"}</small>
            </span>
            <span className={`badge-tag ${tc.ytdlp_version ? "badge-lime" : "badge-red"}`}>
              {tc.ytdlp_version || "MISSING"}
            </span>
          </div>

          <div className="stream-row">
            <span>
              <strong>JS RUNTIME ({(tc.js_runtime_name || "NONE").toUpperCase()})</strong>
              <br />
              <small>{tc.js_runtime_path || "Not found"}</small>
            </span>
            <span className={`badge-tag ${tc.js_runtime_path ? "badge-lime" : "badge-red"}`}>
              {tc.js_runtime_path ? "EJS READY" : "MISSING"}
            </span>
          </div>

          <div className="stream-row">
            <span>
              <strong>FFMPEG &amp; FFPROBE</strong>
              <br />
              <small>{tc.ffmpeg_path || "Not found"}</small>
            </span>
            <span className={`badge-tag ${tc.ffmpeg_path ? "badge-lime" : "badge-red"}`}>
              {tc.ffmpeg_path ? "READY" : "MISSING"}
            </span>
          </div>

          <div className="diagnosis-box" style={{ background: "#141418", borderColor: "#ffd600" }}>
            <h4>WINDOWS CHROME DPAPI NOTE (YT-DLP #10927)</h4>
            <p>
              Chrome/Edge on Windows block external cookie decryption. Export <code>cookies.txt</code> via a
              browser extension and upload it below, or use <strong>Firefox</strong>.
            </p>
            <label className="btn btn-red btn-sm" style={{ cursor: "pointer" }}>
              <Upload size={14} /> UPLOAD COOKIES.TXT
              <input
                type="file"
                accept=".txt"
                hidden
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file) onUploadCookies(file);
                }}
              />
            </label>
          </div>
        </div>
      </div>

      {/* Right Column: Persistent Configuration */}
      <div className="panel">
        <div className="panel-head">
          <span className="badge-tag badge-red">AUTH &amp; DEFAULTS</span>
          <h2>CONFIGURATION</h2>
        </div>

        <form
          className="form-stack"
          onSubmit={(e) => {
            e.preventDefault();
            onSave(draft);
          }}
        >
          <div className="field-group">
            <label>DEFAULT DOWNLOAD PATH</label>
            <input
              type="text"
              value={draft.default_download_path || ""}
              onChange={(e) => setDraft({ ...draft, default_download_path: e.target.value })}
            />
          </div>

          <div className="two-col">
            <div className="field-group">
              <label>DEFAULT VIDEO CONTAINER</label>
              <select
                value={draft.default_video_format || "mkv"}
                onChange={(e) => setDraft({ ...draft, default_video_format: e.target.value })}
              >
                <option value="mkv">mkv</option>
                <option value="mp4">mp4</option>
                <option value="webm">webm</option>
                <option value="avi">avi</option>
              </select>
            </div>

            <div className="field-group">
              <label>DEFAULT AUDIO FORMAT</label>
              <select
                value={draft.default_audio_format || "mp3"}
                onChange={(e) => setDraft({ ...draft, default_audio_format: e.target.value })}
              >
                <option value="mp3">mp3</option>
                <option value="opus">opus</option>
                <option value="m4a">m4a</option>
                <option value="flac">flac</option>
                <option value="wav">wav</option>
              </select>
            </div>
          </div>

          <div className="two-col">
            <div className="field-group">
              <label>AUTHENTICATION MODE</label>
              <select
                value={draft.auth_mode || "none"}
                onChange={(e) => setDraft({ ...draft, auth_mode: e.target.value })}
              >
                <option value="none">None (Anonymous)</option>
                <option value="cookies_file">cookies.txt File (Recommended)</option>
                <option value="browser">Browser Cookies (Firefox)</option>
              </select>
            </div>

            <div className="field-group">
              <label>BROWSER NAME (IF BROWSER MODE)</label>
              <input
                type="text"
                placeholder="firefox"
                value={draft.cookies_browser || ""}
                onChange={(e) => setDraft({ ...draft, cookies_browser: e.target.value })}
              />
            </div>
          </div>

          <div className="field-group">
            <label>COOKIES.TXT PATH</label>
            <input
              type="text"
              value={draft.cookies_file || ""}
              onChange={(e) => setDraft({ ...draft, cookies_file: e.target.value })}
            />
          </div>

          <div className="two-col">
            <div className="field-group">
              <label>SUBTITLE LANGUAGES</label>
              <input
                type="text"
                value={draft.subtitle_langs || "en"}
                onChange={(e) => setDraft({ ...draft, subtitle_langs: e.target.value })}
              />
            </div>

            <div className="field-group">
              <label>YOUTUBE PLAYER CLIENT</label>
              <input
                type="text"
                placeholder="auto or default,-tv"
                value={draft.youtube_player_client || "auto"}
                onChange={(e) => setDraft({ ...draft, youtube_player_client: e.target.value })}
              />
            </div>
          </div>

          <div className="switch-row">
            <label className="check-box">
              <input
                type="checkbox"
                checked={Boolean(draft.use_rate_limit_protection)}
                onChange={(e) => setDraft({ ...draft, use_rate_limit_protection: e.target.checked })}
              />
              <span>HTTP 429 GUARD</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={Boolean(draft.use_remote_ejs)}
                onChange={(e) => setDraft({ ...draft, use_remote_ejs: e.target.checked })}
              />
              <span>REMOTE EJS GITHUB</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={Boolean(draft.embed_subtitles)}
                onChange={(e) => setDraft({ ...draft, embed_subtitles: e.target.checked })}
              />
              <span>DEFAULT SUBS (MANUAL)</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={Boolean(draft.include_auto_subtitles)}
                onChange={(e) => setDraft({ ...draft, include_auto_subtitles: e.target.checked })}
              />
              <span>INCLUDE AUTO-CAPTIONS</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={Boolean(draft.embed_thumbnails)}
                onChange={(e) => setDraft({ ...draft, embed_thumbnails: e.target.checked })}
              />
              <span>DEFAULT THUMB</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={Boolean(draft.use_sponsorblock)}
                onChange={(e) => setDraft({ ...draft, use_sponsorblock: e.target.checked })}
              />
              <span>SPONSORBLOCK</span>
            </label>
          </div>

          <button type="submit" className="btn btn-red">
            <Save size={16} /> SAVE SETTINGS <CheckCircle2 size={16} />
          </button>
        </form>
      </div>
    </section>
  );
}
