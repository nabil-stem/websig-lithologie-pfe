import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";

// Dev: the API runs on :8000 (uvicorn); in Docker, nginx proxies /api to the api service.
export default defineConfig(({ mode }) => ({
  // Only this boolean from the repository environment is exposed to the browser.
  define: { __DEV_INFO__: loadEnv(mode, fileURLToPath(new URL("..", import.meta.url)), "DEV").DEV === "true" },
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
  },
}));
