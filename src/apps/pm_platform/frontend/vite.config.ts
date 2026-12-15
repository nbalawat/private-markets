import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";

// VITE_SNAPSHOT=1: the read-only snapshot build (relative asset paths, served as static files; see tools/snapshot/)
export default defineConfig({
  base: process.env.VITE_SNAPSHOT === "1" ? "./" : "/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://localhost:8000", changeOrigin: true } },
  },
  build: {
    outDir: process.env.VITE_SNAPSHOT === "1" ? "dist-snapshot" : "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
          charts: ["recharts"],
          query: ["@tanstack/react-query", "cmdk"],
        },
      },
    },
  },
});
