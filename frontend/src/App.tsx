import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { api, setCsrf } from "./lib/api.ts";
import { LoginPage } from "./pages/LoginPage.tsx";
import { ProjectsPage } from "./pages/ProjectsPage.tsx";
import { ComparePage, WorkspacePage } from "./pages/WorkspacePage.tsx";

export default function App() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);

  useEffect(() => {
    api<{ username: string; csrf_token: string }>("/api/auth/me")
      .then((me) => {
        setCsrf(me.csrf_token);
        setAuthed(true);
      })
      .catch(() => setAuthed(false))
      .finally(() => setReady(true));
  }, []);

  if (!ready) return <div className="stage muted">正在连接这台机器上的 StoryWall…</div>;

  return (
    <Routes>
      <Route path="/login" element={authed ? <Navigate to="/" replace /> : <LoginPage onSuccess={() => setAuthed(true)} />} />
      <Route path="/" element={authed ? <ProjectsPage /> : <Navigate to="/login" replace />} />
      <Route path="/p/:projectId" element={authed ? <WorkspacePage /> : <Navigate to="/login" replace />} />
      <Route path="/p/:projectId/compare" element={authed ? <ComparePage /> : <Navigate to="/login" replace />} />
    </Routes>
  );
}
