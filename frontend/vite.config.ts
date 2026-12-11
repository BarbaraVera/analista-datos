import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// En desarrollo, /api se redirige al backend: no hace falta CORS.
// API_PROXY_TARGET permite usar otro puerto si el 8000 está ocupado.
const apiTarget = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: apiTarget, changeOrigin: true } },
  },
  // Vega (~850 kB) va en un bloque aparte que solo se carga cuando hay un gráfico.
  build: { chunkSizeWarningLimit: 900 },
  test: { environment: "jsdom" },
});
