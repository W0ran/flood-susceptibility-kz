import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const environment = loadEnv(mode, process.cwd(), "");
  const target = environment.WEB_API_PROXY_TARGET || "http://127.0.0.1:8000";
  const parsed = new URL(target);
  if (
    !["http:", "https:"].includes(parsed.protocol) ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error("Use a credential-free HTTP API proxy target");
  }
  const proxy = { "/api": { target }, "/tiles": { target } };
  return {
    plugins: [react()],
    server: { host: "127.0.0.1", strictPort: true, proxy },
    preview: { host: "127.0.0.1", strictPort: true, proxy },
    build: { sourcemap: false },
  };
});
