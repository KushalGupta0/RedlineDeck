import { ArrowRight, Search, Zap } from "lucide-react";

const MODES = [
  { id: "single", label: "SINGLE VIDEO" },
  { id: "playlist", label: "PLAYLIST" },
  { id: "audio", label: "AUDIO ONLY" },
  { id: "section", label: "CLIP RANGE" },
  { id: "batch", label: "BATCH" },
  { id: "resume", label: "RESUME" },
];

export default function ExtractView({
  form,
  onChange,
  onInspect,
  onQuickStart,
  inspecting,
}) {
  const isBatch = form.mode === "batch";
  const isSection = form.mode === "section";
  const isAudio = form.mode === "audio";

  return (
    <section className="extract-shell view-enter">
      <div className="panel">
        <div className="panel-head">
          <span className="badge-tag badge-red">01 // INPUT DECK</span>
          <h2>DROP LINK &amp; INSPECT OR FIRE IMMEDIATELY</h2>
        </div>

        <div className="mode-grid" role="tablist" aria-label="Extraction mode">
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              className={`mode-btn ${form.mode === m.id ? "active" : ""}`}
              onClick={() => onChange({ mode: m.id })}
            >
              {m.label}
            </button>
          ))}
        </div>

        <form
          className="form-stack"
          onSubmit={(e) => {
            e.preventDefault();
            if (isBatch || form.mode === "resume" || isSection) {
              onQuickStart();
            } else {
              onInspect();
            }
          }}
        >
          {!isBatch ? (
            <div className="field-group">
              <label htmlFor="extract-url">YOUTUBE URL OR VIDEO ID</label>
              <input
                id="extract-url"
                type="text"
                placeholder="https://www.youtube.com/watch?v=..."
                value={form.url}
                onChange={(e) => onChange({ url: e.target.value })}
                autoComplete="off"
              />
            </div>
          ) : (
            <div className="field-group">
              <label htmlFor="extract-batch">BATCH URLS (ONE PER LINE)</label>
              <textarea
                id="extract-batch"
                rows={5}
                placeholder={"https://www.youtube.com/watch?v=...\nhttps://youtu.be/..."}
                value={form.batchText}
                onChange={(e) => onChange({ batchText: e.target.value })}
              />
            </div>
          )}

          {isSection && (
            <div className="two-col">
              <div className="field-group">
                <label htmlFor="sec-start">START TIMESTAMP</label>
                <input
                  id="sec-start"
                  type="text"
                  placeholder="00:01:15 or 75"
                  value={form.sectionStart}
                  onChange={(e) => onChange({ sectionStart: e.target.value })}
                />
              </div>
              <div className="field-group">
                <label htmlFor="sec-end">END TIMESTAMP</label>
                <input
                  id="sec-end"
                  type="text"
                  placeholder="00:02:30 or inf"
                  value={form.sectionEnd}
                  onChange={(e) => onChange({ sectionEnd: e.target.value })}
                />
              </div>
              <label className="check-box" style={{ gridColumn: "1 / -1" }}>
                <input
                  type="checkbox"
                  checked={form.forceKeyframes}
                  onChange={(e) => onChange({ forceKeyframes: e.target.checked })}
                />
                <span>FORCE KEYFRAMES AT CUTS (FRAME-ACCURATE, SLOWER)</span>
              </label>
            </div>
          )}

          <div className="two-col">
            <div className="field-group">
              <label htmlFor="extract-out">OUTPUT FOLDER</label>
              <input
                id="extract-out"
                type="text"
                value={form.outputDir}
                onChange={(e) => onChange({ outputDir: e.target.value })}
              />
            </div>

            {isAudio ? (
              <div className="field-group">
                <label htmlFor="extract-audio-fmt">AUDIO FORMAT</label>
                <select
                  id="extract-audio-fmt"
                  value={form.audioFormat}
                  onChange={(e) => onChange({ audioFormat: e.target.value })}
                >
                  <option value="mp3">MP3 (UNIVERSAL)</option>
                  <option value="opus">OPUS (HIGH EFFICIENCY)</option>
                  <option value="m4a">M4A (APPLE / AAC)</option>
                  <option value="flac">FLAC (LOSSLESS)</option>
                  <option value="wav">WAV (UNCOMPRESSED)</option>
                </select>
              </div>
            ) : (
              <div className="field-group">
                <label htmlFor="extract-video-fmt">DEFAULT CONTAINER</label>
                <select
                  id="extract-video-fmt"
                  value={form.videoFormat}
                  onChange={(e) => onChange({ videoFormat: e.target.value })}
                >
                  <option value="mkv">MKV (BEST AV1/VP9+OPUS)</option>
                  <option value="mp4">MP4 (H.264/AAC COMPAT)</option>
                  <option value="webm">WEBM</option>
                  <option value="avi">AVI</option>
                </select>
              </div>
            )}
          </div>

          <div className="switch-row">
            <label className="check-box">
              <input
                type="checkbox"
                checked={form.embedSubtitles}
                onChange={(e) => onChange({ embedSubtitles: e.target.checked })}
              />
              <span>EMBED SUBTITLES</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={form.embedThumbnails}
                onChange={(e) => onChange({ embedThumbnails: e.target.checked })}
              />
              <span>EMBED THUMBNAIL</span>
            </label>
            <label className="check-box">
              <input
                type="checkbox"
                checked={form.useSponsorblock}
                onChange={(e) => onChange({ useSponsorblock: e.target.checked })}
              />
              <span>SPONSORBLOCK MARK</span>
            </label>
          </div>

          <div className="action-split">
            {!isBatch && (
              <button
                type="button"
                className="btn btn-red"
                disabled={inspecting || !form.url.trim()}
                onClick={onInspect}
              >
                <Search size={17} />
                {inspecting ? "SCANNING STREAMS..." : "INSPECT QUALITY & SIZE"}
                <ArrowRight size={17} />
              </button>
            )}

            <button
              type="button"
              className={`btn ${isBatch ? "btn-red" : "btn-lime"}`}
              style={isBatch ? { gridColumn: "1 / -1" } : undefined}
              onClick={onQuickStart}
            >
              <Zap size={17} />
              QUICK DOWNLOAD (BEST)
            </button>
          </div>
        </form>
      </div>
    </section>
  );
}
