import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 建置產物直接落到 FastAPI 的 static/ —— 容器裡由同一個服務送出去,不需要另一台前端伺服器。
// 開發時 /api 轉發到本機的 uvicorn,前後端分開跑但同源,省掉 CORS 的麻煩。
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../api/static", emptyOutDir: true, chunkSizeWarningLimit: 6000 },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        // SSE 不能被緩衝,不然畫面會一次全跳出來
        configure: (proxy) => {
          proxy.on("proxyRes", (res) => { res.headers["cache-control"] = "no-cache"; });
        },
      },
    },
  },
});
