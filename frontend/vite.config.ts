import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 47283,
    proxy: {
      "/api": process.env.VITE_API_PROXY || "http://127.0.0.1:47231",
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 47283,
  },
});
