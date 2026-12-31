import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev: Vite on 5173 proxies /api to the backend on 8765. Production: the backend serves dist/.
export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5173, proxy: { "/api": "http://127.0.0.1:8765" } },
});
