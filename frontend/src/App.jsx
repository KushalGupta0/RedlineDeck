import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import ExtractView from "./components/ExtractView";
import InspectorView from "./components/InspectorView";
import QueueView from "./components/QueueView";
import SettingsView from "./components/SettingsView";
import TickerBar from "./components/TickerBar";
import TopNav from "./components/TopNav";

export default function App() {
  const [view, setView] = useState("extract");
  const [health, setHealth] = useState(null);
  const [settings, setSettings] = useState(null);
  const [inspectedMedia, setInspectedMedia] = useState(null);
  const [inspecting, setInspecting] = useState(false);
  const [jobs, setJobs] = useState([]);
  const [toasts, setToasts] = useState([]);
  const streamsRef = useRef(new Map());

  const [form, setForm] = useState({
    mode: "single",
    url: "",
    batchText: "",
    sectionStart: "",
    sectionEnd: "",
    forceKeyframes: false,
    outputDir: "",
    videoFormat: "mkv",
    audioFormat: "mp3",
    embedSubtitles: true,
    embedThumbnails: true,
    useSponsorblock: false,
  });

  const pushToast = useCallback((message, ok = false) => {
    const id = `${Date.now()}-${Math.random()}`;
    setToasts((prev) => [...prev, { id, message, ok }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4200);
  }, []);

  const upsertJob = (incoming) => {
    setJobs((prev) => {
      const idx = prev.findIndex((j) => j.id === incoming.id);
      if (idx === -1) return [incoming, ...prev];
      const copy = [...prev];
      copy[idx] = { ...copy[idx], ...incoming };
      return copy;
    });
  };

  const attachStream = useCallback((jobId) => {
    if (streamsRef.current.has(jobId)) return;
    const es = new EventSource(`/api/jobs/${jobId}/events`);
    streamsRef.current.set(jobId, es);

    es.onmessage = (evt) => {
      const payload = JSON.parse(evt.data);
      setJobs((prev) => {
        const existing = prev.find((j) => j.id === jobId) || { logs: [] };
        const merged = { ...existing, ...payload.job };
        if (payload.type === "log" && payload.line) {
          merged.logs = [...(existing.logs || []), payload.line].slice(-300);
        }
        const rest = prev.filter((j) => j.id !== jobId);
        return [merged, ...rest].sort((a, b) => b.created_at - a.created_at);
      });

      if (payload.type === "done" || ["completed", "failed", "cancelled"].includes(payload.job?.status)) {
        es.close();
        streamsRef.current.delete(jobId);
        if (payload.job?.status === "completed") {
          pushToast(`Completed: ${payload.job.title}`, true);
        }
      }
    };

    es.onerror = () => {
      es.close();
      streamsRef.current.delete(jobId);
    };
  }, [pushToast]);

  useEffect(() => {
    let mounted = true;
    const streams = streamsRef.current;
    Promise.all([api.health(), api.settings(), api.listJobs()])
      .then(([h, s, j]) => {
        if (!mounted) return;
        setHealth(h);
        setSettings(s);
        setForm((prev) => ({
          ...prev,
          outputDir: s.default_download_path || "",
          videoFormat: s.default_video_format || "mkv",
          audioFormat: s.default_audio_format || "mp3",
          embedSubtitles: Boolean(s.embed_subtitles),
          embedThumbnails: Boolean(s.embed_thumbnails),
          useSponsorblock: Boolean(s.use_sponsorblock),
        }));
        const loadedJobs = j.jobs || [];
        setJobs(loadedJobs);
        loadedJobs.forEach((job) => {
          if (job.status === "running" || job.status === "queued") attachStream(job.id);
        });
      })
      .catch((err) => pushToast(`Startup error: ${err.message}`));

    return () => {
      mounted = false;
      streams.forEach((es) => es.close());
    };
  }, [attachStream, pushToast]);

  const handleInspect = async () => {
    if (!form.url.trim()) {
      pushToast("Enter a YouTube URL first.");
      return;
    }
    setInspecting(true);
    try {
      const data = await api.inspect(form.url.trim());
      setInspectedMedia(data);
      setView("inspector");
      pushToast("Stream details ready.", true);
    } catch (err) {
      pushToast(`Inspect failed: ${err.message}`);
    } finally {
      setInspecting(false);
    }
  };

  const launchDownload = async (overrides = {}) => {
    const payload = {
      mode: overrides.mode || form.mode,
      url: overrides.url ?? form.url.trim(),
      title: overrides.title || null,
      output_dir: form.outputDir.trim() || null,
      video_format: overrides.videoFormat || form.videoFormat,
      audio_format: overrides.audioFormat || form.audioFormat,
      custom_format: overrides.customFormat || null,
      embed_subtitles: overrides.embedSubtitles ?? form.embedSubtitles,
      include_auto_subtitles: overrides.includeAutoSubtitles ?? settings?.include_auto_subtitles ?? false,
      embed_thumbnails: form.embedThumbnails,
      use_sponsorblock: form.useSponsorblock,
      subtitle_langs: overrides.subtitleLangs || settings?.subtitle_langs || "en",
      section_start: form.sectionStart.trim() || null,
      section_end: form.sectionEnd.trim() || null,
      force_keyframes: form.forceKeyframes,
      playlist_items: overrides.playlistItems || null,
      batch_urls: form.mode === "batch" ? form.batchText.split(/\r?\n/) : null,
    };
    try {
      const { job } = await api.createJob(payload);
      upsertJob(job);
      attachStream(job.id);
      setView("queue");
      pushToast("Extraction queued!", true);
    } catch (err) {
      pushToast(`Launch error: ${err.message}`);
    }
  };

  const handleCancel = async (jobId) => {
    try {
      const { job } = await api.cancelJob(jobId);
      upsertJob(job);
      pushToast("Job stopped.");
    } catch (err) {
      pushToast(`Stop failed: ${err.message}`);
    }
  };

  const handleRetry = async (jobId, strategy) => {
    try {
      const { job } = await api.retryJob(jobId, strategy);
      upsertJob(job);
      attachStream(job.id);
      pushToast(`Retrying with ${strategy}...`, true);
    } catch (err) {
      pushToast(`Retry failed: ${err.message}`);
    }
  };

  const handleSaveSettings = async (patch) => {
    try {
      const updated = await api.patchSettings(patch);
      setSettings(updated);
      const h = await api.health();
      setHealth(h);
      pushToast("Settings saved!", true);
    } catch (err) {
      pushToast(`Save failed: ${err.message}`);
    }
  };

  const handleUploadCookies = async (file) => {
    try {
      const data = await api.uploadCookies(file);
      setSettings(data.settings);
      const h = await api.health();
      setHealth(h);
      pushToast("cookies.txt uploaded & activated!", true);
    } catch (err) {
      pushToast(`Upload failed: ${err.message}`);
    }
  };

  const runningCount = jobs.filter((j) => j.status === "running" || j.status === "queued").length;

  return (
    <>
      <div className="bg-grid" aria-hidden="true" />
      <TickerBar health={health} settings={settings} />

      <div className="app-shell">
        <TopNav
          activeView={view}
          onNavigate={setView}
          hasInspected={Boolean(inspectedMedia)}
          jobsCount={jobs.length}
          runningCount={runningCount}
          dpapiRisk={Boolean(settings?.dpapi_risk)}
        />

        {view === "extract" && (
          <ExtractView
            form={form}
            onChange={(patch) => setForm((prev) => ({ ...prev, ...patch }))}
            onInspect={handleInspect}
            onQuickStart={() => launchDownload()}
            inspecting={inspecting}
          />
        )}

        {view === "inspector" && inspectedMedia && (
          <InspectorView
            key={inspectedMedia.id || inspectedMedia.webpage_url}
            media={inspectedMedia}
            form={form}
            onBack={() => setView("extract")}
            onLaunch={launchDownload}
            onNotify={pushToast}
          />
        )}

        {view === "queue" && (
          <QueueView
            jobs={jobs}
            dpapiRisk={Boolean(settings?.dpapi_risk)}
            onCancel={handleCancel}
            onRetry={handleRetry}
            onGoExtract={() => setView("extract")}
          />
        )}

        {view === "settings" && (
          <SettingsView
            key={JSON.stringify(settings || {})}
            health={health}
            settings={settings}
            onSave={handleSaveSettings}
            onUploadCookies={handleUploadCookies}
          />
        )}
      </div>

      <div className="toast-stack" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.ok ? "toast-ok" : ""}`}>
            {t.message}
          </div>
        ))}
      </div>
    </>
  );
}
