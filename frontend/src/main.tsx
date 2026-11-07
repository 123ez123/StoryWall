import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App.tsx";
import { decideKey } from "./lib/keys.ts";
import "./index.css";

if (import.meta.env.DEV) {
  Object.assign(window, { __storywallDecide: decideKey });
}

const saved = localStorage.getItem("storywall.theme");
if (saved === "dark" || (!saved && matchMedia("(prefers-color-scheme: dark)").matches)) {
  document.documentElement.classList.add("dark");
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </StrictMode>,
);
