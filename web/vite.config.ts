import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 开发时把 /api 转发到本机的 `grader serve`；生产构建由 FastAPI 同源托管。
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": process.env.GRADER_API ?? "http://127.0.0.1:8765" },
  },
  build: { chunkSizeWarningLimit: 900 },
});
