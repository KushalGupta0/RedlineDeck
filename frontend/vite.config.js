import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "path";

const BACKEND_TARGET = "http://127.0.0.1:8765";
const SLOW_PROXY_MS = 500;

function formatTime() {
  const d = new Date();
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  const ms = String(d.getMilliseconds()).padStart(3, "0");
  return `${hh}:${mm}:${ss}.${ms}`;
}

function telemetryDevPlugin() {
  return {
    name: "rld-telemetry-dev-logger",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use("/__telemetry", (req, res, next) => {
        if (req.method !== "POST") {
          next();
          return;
        }
        let body = "";
        req.on("data", (chunk) => {
          body += chunk;
          if (body.length > 512_000) req.destroy();
        });
        req.on("end", () => {
          try {
            const parsed = JSON.parse(body || "{}");
            const entries = Array.isArray(parsed.entries) ? parsed.entries : [];
            for (const e of entries) {
              const lvl = String(e.level || "info").toUpperCase();
              const cat = String(e.category || "runtime").toUpperCase();
              const dur = typeof e.durationMs === "number" ? ` (${e.durationMs.toFixed(1)}ms)` : "";
              const tag = `[${formatTime()}][CLIENT][${lvl}][${cat}]`;
              if (lvl === "ERROR") {
                console.error(`\x1b[31m${tag}\x1b[0m ${e.message}${dur}`);
              } else if (lvl === "WARN") {
                console.warn(`\x1b[33m${tag}\x1b[0m ${e.message}${dur}`);
              } else {
                console.log(`\x1b[36m${tag}\x1b[0m ${e.message}${dur}`);
              }
            }
          } catch {
            // Ignore malformed telemetry payloads
          }
          res.statusCode = 204;
          res.end();
        });
      });
    },
  };
}

let lastOfflineNoticeAt = 0;

export default defineConfig({
  plugins: [react(), telemetryDevPlugin()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: BACKEND_TARGET,
        changeOrigin: true,
        configure(proxy) {
          proxy.on("proxyReq", (_proxyReq, req) => {
            req._rldStart = performance.now();
          });
          proxy.on("proxyRes", (proxyRes, req) => {
            const start = typeof req._rldStart === "number" ? req._rldStart : null;
            const totalMs = start != null ? performance.now() - start : null;
            const srvMs = proxyRes.headers["x-response-time-ms"];
            const status = proxyRes.statusCode || 0;
            const durText =
              totalMs != null
                ? ` (${totalMs.toFixed(1)}ms${srvMs ? `, srv ${srvMs}ms` : ""})`
                : "";
            const prefix = `[${formatTime()}][PROXY] ${req.method} ${req.url} -> ${status}${durText}`;
            if (status >= 500) {
              console.error(`\x1b[31m${prefix}\x1b[0m`);
            } else if (status >= 400 || (totalMs != null && totalMs >= SLOW_PROXY_MS)) {
              console.warn(`\x1b[33m${prefix}${totalMs >= SLOW_PROXY_MS ? " [SLOW]" : ""}\x1b[0m`);
            } else {
              console.log(`\x1b[32m${prefix}\x1b[0m`);
            }
          });
          proxy.on("error", (err, req, res) => {
            const code = err?.code || "PROXY_ERROR";
            const now = Date.now();
            if (code === "ECONNREFUSED") {
              if (now - lastOfflineNoticeAt > 5000) {
                lastOfflineNoticeAt = now;
                console.warn(
                  `\x1b[33m[${formatTime()}][PROXY OFFLINE]\x1b[0m Backend unreachable at ${BACKEND_TARGET} (${code}). Start it with: \x1b[1muv run yt-web\x1b[0m`
                );
              }
            } else {
              console.error(
                `\x1b[31m[${formatTime()}][PROXY ERROR]\x1b[0m ${req?.method || "REQ"} ${req?.url || ""} -> ${code}: ${err?.message || err}`
              );
            }
            if (res && !res.headersSent && typeof res.writeHead === "function") {
              res.writeHead(503, { "Content-Type": "application/json" });
              res.end(
                JSON.stringify({
                  detail: {
                    code: "BACKEND_OFFLINE",
                    message:
                      code === "ECONNREFUSED"
                        ? `Backend offline at ${BACKEND_TARGET}. Start it with: uv run yt-web`
                        : `Proxy error (${code}): ${err?.message || "Unknown"}`,
                  },
                })
              );
            }
          });
        },
      },
    },
  },
  build: {
    outDir: path.resolve(__dirname, "../src/yt_downloader/web/dist"),
    emptyOutDir: true,
  },
});