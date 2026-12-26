import { useMemo, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Copy,
  Download,
  FileText,
  Film,
  Headphones,
  ListVideo,
  Subtitles,
} from "lucide-react";
import { api } from "../api";

function formatBytesClient(bytes, exact = true) {
  if (!bytes || bytes <= 0) return "Size unknown";
  const prefix = exact ? "" : "~";
  const units = ["B", "KB", "MB", "GB"];
  let val = Number(bytes);
  for (const u of units) {
    if (val < 1024 || u === "GB") {
      return u === "B" || u === "KB" ? `${prefix}${Math.round(val)} ${u}` : `${prefix}${val.toFixed(1)} ${u}`;
    }
    val /= 1024;
  }
  return `${prefix}${bytes} B`;
}

function downloadTextFile(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function slugifyName(text) {
  return (text || "metadata")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 48) || "metadata";
}

export default function InspectorView({
  media,
  form,
  onBack,
  onLaunch,
  onNotify,
}) {
  const [tab, setTab] = useState("recommended");
  const presets = useMemo(() => media.recommended_presets || [], [media.recommended_presets]);
  const videoStreams = media.video_streams || [];
  const audioStreams = useMemo(() => media.audio_streams || [], [media.audio_streams]);
  const manualSubs = media.subtitles_catalog?.manual || [];
  const autoSubs = media.subtitles_catalog?.auto || [];

  const [selectedPresetId, setSelectedPresetId] = useState(() => presets[0]?.id || "");
  const [customVideoId, setCustomVideoId] = useState(() => videoStreams[0]?.format_id || "");
  const [customAudioId, setCustomAudioId] = useState(() => audioStreams[0]?.format_id || "");
  const [audioTarget, setAudioTarget] = useState(() => form.audioFormat || "mp3");
  const [selectedSubs, setSelectedSubs] = useState(() => {
    const manualEn = manualSubs.find((s) => s.code === "en" || s.code.startsWith("en"));
    return manualEn ? [manualEn.code] : [];
  });
  const [selectedPlaylistIdx, setSelectedPlaylistIdx] = useState(() =>
    (media.entries || []).map((e) => e.index)
  );
  const [metaDeep, setMetaDeep] = useState(true);
  const [metaThumbs, setMetaThumbs] = useState(Boolean(media.is_playlist));
  const [metaEmbedB64, setMetaEmbedB64] = useState(false);
  const [metaLoading, setMetaLoading] = useState(false);
  const [metaResult, setMetaResult] = useState(null);
  const [metaError, setMetaError] = useState("");

  const activePreset = useMemo(
    () => presets.find((p) => p.id === selectedPresetId) || presets[0],
    [presets, selectedPresetId]
  );

  const customVideo = videoStreams.find((v) => v.format_id === customVideoId);
  const customAudio = audioStreams.find((a) => a.format_id === customAudioId);

  const selectionSummary = useMemo(() => {
    if (tab === "audio") {
      return {
        mode: "audio",
        label: `Audio Only (${audioTarget.toUpperCase()})`,
        formatCode: null,
        container: audioTarget,
        sizeText: audioStreams[0]?.size_text || "Best Audio",
      };
    }
    if (tab === "custom" && customVideo) {
      const needAudio = !customVideo.has_audio && customAudio;
      const code = needAudio ? `${customVideo.format_id}+${customAudio.format_id}` : customVideo.format_id;
      const combinedBytes =
        customVideo.size_bytes && needAudio && customAudio.size_bytes
          ? customVideo.size_bytes + customAudio.size_bytes
          : customVideo.size_bytes;
      const container =
        customVideo.vcodec_label === "H.264" && (!needAudio || customAudio.acodec_label === "AAC")
          ? "mp4"
          : "mkv";
      return {
        mode: media.is_playlist ? "playlist" : "single",
        label: `${customVideo.resolution} ${customVideo.vcodec_label}${needAudio ? ` + ${customAudio.acodec_label}` : ""}`,
        formatCode: code,
        container,
        sizeText: formatBytesClient(combinedBytes, customVideo.size_exact && (!needAudio || customAudio.size_exact)),
      };
    }
    if (activePreset) {
      return {
        mode: activePreset.mode === "audio" ? "audio" : media.is_playlist ? "playlist" : "single",
        label: activePreset.title,
        formatCode: activePreset.mode === "audio" ? null : activePreset.format_code,
        container: activePreset.container,
        sizeText: activePreset.size_text,
      };
    }
    return {
      mode: media.is_playlist ? "playlist" : "single",
      label: "Automatic Best Quality",
      formatCode: null,
      container: form.videoFormat || "mkv",
      sizeText: "Auto",
    };
  }, [tab, audioTarget, customVideo, customAudio, activePreset, media.is_playlist, audioStreams, form.videoFormat]);

  const toggleSub = (code) => {
    setSelectedSubs((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  };

  const togglePlaylistItem = (idx) => {
    setSelectedPlaylistIdx((prev) =>
      prev.includes(idx) ? prev.filter((i) => i !== idx) : [...prev, idx].sort((a, b) => a - b)
    );
  };

  const handleExtractMetadata = async (saveToDisk = false) => {
    setMetaLoading(true);
    setMetaError("");
    let playlistItems = null;
    if (
      media.is_playlist &&
      media.entries?.length &&
      selectedPlaylistIdx.length > 0 &&
      selectedPlaylistIdx.length < media.entries.length
    ) {
      playlistItems = selectedPlaylistIdx.join(",");
    }
    try {
      const result = await api.metadata({
        url: media.webpage_url,
        deep: metaDeep,
        include_thumbnails: metaThumbs || saveToDisk,
        embed_thumbnails_base64: metaEmbedB64,
        save_to_disk: saveToDisk,
        export_formats: ["json", "markdown", "csv", "text"],
        output_dir: form.outputDir || null,
        playlist_items: playlistItems,
      });
      setMetaResult(result);
      if (onNotify) {
        onNotify(
          saveToDisk
            ? `Saved ${result.exported_files?.length || 0} metadata file(s) to disk.`
            : "Full metadata & playlist details extracted.",
          true
        );
      }
    } catch (err) {
      setMetaError(err.message);
      if (onNotify) onNotify(`Metadata error: ${err.message}`);
    } finally {
      setMetaLoading(false);
    }
  };

  const handleCopy = async (text, label) => {
    try {
      await navigator.clipboard.writeText(text);
      if (onNotify) onNotify(`Copied ${label} to clipboard.`, true);
    } catch {
      if (onNotify) onNotify(`Clipboard copy failed for ${label}.`);
    }
  };

  const handleLaunch = () => {
    let playlistItems = null;
    if (media.is_playlist && media.entries?.length) {
      if (selectedPlaylistIdx.length === 0) return;
      if (selectedPlaylistIdx.length < media.entries.length) {
        playlistItems = selectedPlaylistIdx.join(",");
      }
    }
    const autoCodes = new Set(autoSubs.map((s) => s.code));
    const hasAutoSelected = selectedSubs.some((c) => autoCodes.has(c));
    onLaunch({
      mode: selectionSummary.mode,
      url: media.webpage_url,
      title: media.title,
      customFormat: selectionSummary.formatCode,
      videoFormat: selectionSummary.mode === "audio" ? form.videoFormat : selectionSummary.container,
      audioFormat: selectionSummary.mode === "audio" ? selectionSummary.container : form.audioFormat,
      subtitleLangs: selectedSubs.length ? selectedSubs.join(",") : "en",
      embedSubtitles: selectedSubs.length > 0 && form.embedSubtitles,
      includeAutoSubtitles: hasAutoSelected,
      playlistItems,
    });
  };

  return (
    <section className="inspector-grid view-enter">
      {/* Left Pane: Media Summary & Playlist Picker */}
      <aside className="panel panel-white-shadow">
        <div className="panel-head" style={{ marginBottom: 14 }}>
          <button type="button" className="btn btn-dark btn-sm" onClick={onBack}>
            <ArrowLeft size={14} /> BACK
          </button>
          <span className="badge-tag badge-amber">
            {media.is_playlist ? `PLAYLIST · ${media.entry_count} VIDEOS` : "SINGLE VIDEO"}
          </span>
        </div>

        {media.thumbnail && (
          <div className="thumb-frame">
            <img src={media.thumbnail} alt={media.title} />
            <span className="duration-overlay">{media.duration_text}</span>
          </div>
        )}

        <h2 className="media-title">{media.title}</h2>
        <div className="meta-stats">
          <span className="badge-tag badge-dark">{media.uploader}</span>
          {media.view_count_text && <span className="badge-tag badge-dark">{media.view_count_text}</span>}
          {media.upload_date_text && <span className="badge-tag badge-dark">{media.upload_date_text}</span>}
        </div>

        {media.is_playlist && media.entries?.length > 0 && (
          <div className="playlist-box">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="badge-tag badge-white">
                <ListVideo size={13} /> {selectedPlaylistIdx.length}/{media.entries.length} SELECTED
              </span>
              <div style={{ display: "flex", gap: 6 }}>
                <button
                  type="button"
                  className="btn btn-dark btn-sm"
                  onClick={() => setSelectedPlaylistIdx(media.entries.map((e) => e.index))}
                >
                  ALL
                </button>
                <button
                  type="button"
                  className="btn btn-dark btn-sm"
                  onClick={() => setSelectedPlaylistIdx([])}
                >
                  NONE
                </button>
              </div>
            </div>

            <div className="playlist-items">
              {media.entries.map((item) => {
                const checked = selectedPlaylistIdx.includes(item.index);
                return (
                  <label key={item.index} className={`playlist-item ${checked ? "checked" : ""}`}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => togglePlaylistItem(item.index)}
                    />
                    <span>
                      <strong>#{item.index}</strong> {item.title}
                    </span>
                    <span className="pl-dur">{item.duration_text}</span>
                  </label>
                );
              })}
            </div>
          </div>
        )}
      </aside>

      {/* Right Pane: Human-Friendly Quality, Custom Streams, Audio, Subtitles */}
      <div className="panel">
        <div className="panel-head">
          <span className="badge-tag badge-red">02 // INSPECTOR</span>
          <h2>CHOOSE QUALITY &amp; STREAMS</h2>
        </div>

        <div className="sub-tabs">
          <button
            type="button"
            className={`nav-tab ${tab === "recommended" ? "active" : ""}`}
            onClick={() => setTab("recommended")}
          >
            <Check size={14} /> RECOMMENDED ({presets.length})
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "custom" ? "active" : ""}`}
            onClick={() => setTab("custom")}
          >
            <Film size={14} /> CUSTOM STREAMS
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "audio" ? "active" : ""}`}
            onClick={() => setTab("audio")}
          >
            <Headphones size={14} /> AUDIO ONLY
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "subtitles" ? "active" : ""}`}
            onClick={() => setTab("subtitles")}
          >
            <Subtitles size={14} /> SUBTITLES ({selectedSubs.length})
          </button>
          <button
            type="button"
            className={`nav-tab ${tab === "details" ? "active" : ""}`}
            onClick={() => setTab("details")}
          >
            <FileText size={14} /> AI / DETAILS
          </button>
        </div>

        {tab === "recommended" && (
          <div className="preset-grid">
            {presets.map((p, idx) => (
              <button
                key={p.id}
                type="button"
                style={{ "--i": idx }}
                className={`preset-card stagger-card ${selectedPresetId === p.id ? "selected" : ""}`}
                onClick={() => setSelectedPresetId(p.id)}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                  <span className={`badge-tag ${p.mode === "audio" ? "badge-amber" : "badge-red"}`}>
                    {p.badge}
                  </span>
                  <span className="badge-tag badge-dark">{p.container.toUpperCase()}</span>
                </div>
                <div className="preset-title">{p.title}</div>
                <div className="preset-meta">
                  {p.video_codec !== "None" ? `${p.video_codec} + ${p.audio_codec}` : `${p.audio_codec} Audio`}
                  {p.hdr ? " · HDR" : ""}
                </div>
                <div className="preset-size">
                  {p.size_text}
                  {p.size_exact ? " (Exact)" : ""}
                </div>
              </button>
            ))}
            {presets.length === 0 && (
              <p className="job-sub">Playlist summary mode — click Launch to download all selected videos in {form.videoFormat.toUpperCase()}.</p>
            )}
          </div>
        )}

        {tab === "custom" && (
          <div className="two-col">
            <div>
              <p className="eyebrow" style={{ marginBottom: 8 }}>VIDEO STREAMS ({videoStreams.length})</p>
              <div className="stream-table">
                {videoStreams.map((v) => (
                  <button
                    key={v.format_id}
                    type="button"
                    className={`stream-row ${customVideoId === v.format_id ? "selected" : ""}`}
                    onClick={() => setCustomVideoId(v.format_id)}
                  >
                    <span>
                      <strong>{v.resolution}</strong> {v.fps ? `${v.fps}fps` : ""} · {v.vcodec_label} ({v.format_id})
                    </span>
                    <span>{v.size_text}</span>
                  </button>
                ))}
              </div>
            </div>

            <div>
              <p className="eyebrow" style={{ marginBottom: 8 }}>AUDIO STREAMS ({audioStreams.length})</p>
              <div className="stream-table">
                {audioStreams.map((a) => (
                  <button
                    key={a.format_id}
                    type="button"
                    className={`stream-row ${customAudioId === a.format_id ? "selected" : ""}`}
                    onClick={() => setCustomAudioId(a.format_id)}
                  >
                    <span>
                      <strong>{a.acodec_label}</strong> {a.abr_text} · {a.language} ({a.format_id})
                    </span>
                    <span>{a.size_text}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}

        {tab === "audio" && (
          <div className="preset-grid">
            {[
              { ext: "mp3", desc: "Universal playback on any phone, car, or player" },
              { ext: "opus", desc: "Highest quality per megabyte (native YouTube)" },
              { ext: "m4a", desc: "Apple / iTunes AAC compatibility" },
              { ext: "flac", desc: "Uncompressed lossless container" },
              { ext: "wav", desc: "Raw PCM studio editing" },
            ].map((item, idx) => (
              <button
                key={item.ext}
                type="button"
                style={{ "--i": idx }}
                className={`preset-card stagger-card ${audioTarget === item.ext ? "selected" : ""}`}
                onClick={() => setAudioTarget(item.ext)}
              >
                <span className="badge-tag badge-amber">AUDIO FORMAT</span>
                <div className="preset-title">{item.ext.toUpperCase()}</div>
                <div className="preset-meta">{item.desc}</div>
              </button>
            ))}
          </div>
        )}

        {tab === "subtitles" && (
          <div className="form-stack">
            <div>
              <p className="eyebrow" style={{ marginBottom: 8 }}>MANUAL SUBTITLES ({manualSubs.length})</p>
              <div className="switch-row">
                {manualSubs.length === 0 && <span className="job-sub">No manual subtitle tracks listed.</span>}
                {manualSubs.map((s) => (
                  <label key={s.code} className="check-box">
                    <input
                      type="checkbox"
                      checked={selectedSubs.includes(s.code)}
                      onChange={() => toggleSub(s.code)}
                    />
                    <span>{s.name} ({s.code})</span>
                  </label>
                ))}
              </div>
            </div>

            <div>
              <p className="eyebrow" style={{ marginBottom: 8 }}>AUTO-GENERATED CAPTIONS ({autoSubs.length})</p>
              <div className="switch-row">
                {autoSubs.map((s) => (
                  <label key={s.code} className="check-box">
                    <input
                      type="checkbox"
                      checked={selectedSubs.includes(s.code)}
                      onChange={() => toggleSub(s.code)}
                    />
                    <span>{s.name} ({s.code})</span>
                  </label>
                ))}
              </div>
            </div>
          </div>
        )}

        {tab === "details" && (
          <div className="form-stack">
            <div className="switch-row">
              <label className="check-box">
                <input
                  type="checkbox"
                  checked={metaDeep}
                  onChange={(e) => setMetaDeep(e.target.checked)}
                />
                <span>FULL DESCRIPTIONS &amp; TAGS</span>
              </label>
              <label className="check-box">
                <input
                  type="checkbox"
                  checked={metaThumbs}
                  onChange={(e) => setMetaThumbs(e.target.checked)}
                />
                <span>ATTACH THUMBNAILS</span>
              </label>
              <label className="check-box">
                <input
                  type="checkbox"
                  checked={metaEmbedB64}
                  onChange={(e) => setMetaEmbedB64(e.target.checked)}
                />
                <span>EMBED BASE64 (AI)</span>
              </label>
            </div>

            <div className="recovery-actions">
              <button
                type="button"
                className="btn btn-red btn-sm"
                disabled={metaLoading}
                onClick={() => handleExtractMetadata(false)}
              >
                <FileText size={14} />
                {metaLoading ? "EXTRACTING..." : "EXTRACT FULL DETAILS"}
              </button>
              <button
                type="button"
                className="btn btn-dark btn-sm"
                disabled={metaLoading}
                onClick={() => handleExtractMetadata(true)}
              >
                <Download size={14} /> SAVE ALL + THUMBNAILS
              </button>
            </div>

            {metaError && <div className="alert-banner">{metaError}</div>}

            {metaResult && (
              <div className="form-stack">
                <div className="recovery-actions">
                  <button
                    type="button"
                    className="btn btn-lime btn-sm"
                    onClick={() => handleCopy(metaResult.markdown, "AI Markdown")}
                  >
                    <Copy size={13} /> COPY AI MARKDOWN
                  </button>
                  <button
                    type="button"
                    className="btn btn-dark btn-sm"
                    onClick={() =>
                      handleCopy(JSON.stringify(metaResult.metadata, null, 2), "JSON")
                    }
                  >
                    <Copy size={13} /> COPY JSON
                  </button>
                  <button
                    type="button"
                    className="btn btn-dark btn-sm"
                    onClick={() =>
                      downloadTextFile(
                        `${slugifyName(media.title)}.metadata.md`,
                        metaResult.markdown,
                        "text/markdown"
                      )
                    }
                  >
                    <Download size={13} /> .MD
                  </button>
                  <button
                    type="button"
                    className="btn btn-dark btn-sm"
                    onClick={() =>
                      downloadTextFile(
                        `${slugifyName(media.title)}.metadata.json`,
                        JSON.stringify(metaResult.metadata, null, 2),
                        "application/json"
                      )
                    }
                  >
                    <Download size={13} /> .JSON
                  </button>
                  <button
                    type="button"
                    className="btn btn-dark btn-sm"
                    onClick={() =>
                      downloadTextFile(
                        `${slugifyName(media.title)}.metadata.csv`,
                        metaResult.csv,
                        "text/csv"
                      )
                    }
                  >
                    <Download size={13} /> .CSV
                  </button>
                </div>

                {metaResult.metadata.kind === "playlist" && metaResult.metadata.summary && (
                  <div className="diagnosis-box" style={{ background: "#141418", borderColor: "#b8ff00" }}>
                    <h4>PLAYLIST LENGTH CALCULATOR</h4>
                    <p>
                      Total: <strong>{metaResult.metadata.summary.total_duration_text}</strong> (
                      {metaResult.metadata.summary.total_duration_hms}) · Avg:{" "}
                      <strong>{metaResult.metadata.summary.average_duration_text}</strong> · Videos:{" "}
                      {metaResult.metadata.summary.available_videos}/
                      {metaResult.metadata.summary.total_videos}
                    </p>
                    <div className="meta-stats" style={{ marginBottom: 0 }}>
                      {Object.entries(metaResult.metadata.summary.duration_at_speed || {}).map(
                        ([spd, info]) => (
                          <span key={spd} className="badge-tag badge-dark">
                            {spd}: {info.hms}
                          </span>
                        )
                      )}
                    </div>
                  </div>
                )}

                {metaResult.metadata.kind === "playlist" &&
                  (metaResult.metadata.videos || []).length > 0 && (
                    <div className="stream-table">
                      {metaResult.metadata.videos.slice(0, 25).map((v) => (
                        <div key={v.index} className="stream-row" style={{ alignItems: "flex-start" }}>
                          <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                            {(v.thumbnail_data_uri || v.thumbnail_url) && (
                              <img
                                src={v.thumbnail_data_uri || v.thumbnail_url}
                                alt={v.title}
                                style={{ width: 64, height: 36, objectFit: "cover", border: "1px solid #fff" }}
                              />
                            )}
                            <span>
                              <strong>#{v.index} {v.title}</strong>
                              <br />
                              <small>{v.channel}</small>
                            </span>
                          </div>
                          <span>{v.duration_hms || "N/A"}</span>
                        </div>
                      ))}
                    </div>
                  )}

                <div className="log-box">{metaResult.markdown}</div>
              </div>
            )}
          </div>
        )}

        {/* Sticky Bottom Extraction Bar */}
        <div className="sticky-launch-bar">
          <div>
            <div className="eyebrow">READY TO EXTRACT</div>
            <strong>{selectionSummary.label}</strong>{" "}
            <span className="badge-tag badge-lime">{selectionSummary.sizeText}</span>{" "}
            <span className="badge-tag badge-dark">{selectionSummary.container.toUpperCase()}</span>
          </div>

          <button
            type="button"
            className="btn btn-red"
            disabled={media.is_playlist && selectedPlaylistIdx.length === 0}
            onClick={handleLaunch}
          >
            START EXTRACTION <ArrowRight size={17} />
          </button>
        </div>
      </div>
    </section>
  );
}
