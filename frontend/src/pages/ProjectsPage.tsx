import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api.ts";
import { ApiError } from "../lib/types.ts";

type Project = { id: string; name: string; description: string; updated_at: string; card_count: number; revision: number };

export function ProjectsPage() {
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState("");

  async function load() {
    const data = await api<{ projects: Project[] }>("/api/projects");
    setProjects(data.projects);
  }

  useEffect(() => {
    load().catch((err: unknown) => setError(err instanceof ApiError ? err.message : "无法读取项目"));
  }, []);

  async function create(event: FormEvent) {
    event.preventDefault();
    const created = await api<{ project_id: string }>("/api/projects", { method: "POST", body: JSON.stringify({ name }) });
    navigate(`/p/${created.project_id}`);
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <span className="mark" />
        <span className="word">StoryWall</span>
        <span className="muted">电影项目</span>
      </header>
      <main className="stage" style={{ maxWidth: 880 }}>
        <h1 style={{ fontWeight: 620, fontSize: 34, marginBottom: 8 }}>从一部片子开始</h1>
        <p className="muted">一场一场地口述，再在画布上看整部结构。这里没有仪表盘，也没有自动评分。</p>
        <form className="row" onSubmit={create} style={{ margin: "18px 0 28px" }}>
          <input className="field card-face" style={{ maxWidth: 360 }} placeholder="电影名称" value={name} onChange={(event) => setName(event.target.value)} aria-label="电影名称" />
          <button className="primary" type="submit">新建项目</button>
        </form>
        {error ? <div className="banner" style={{ margin: 0 }}>{error}</div> : null}
        {projects === null ? <p>正在读取项目…</p> : null}
        {projects?.length === 0 ? <div className="card-face" style={{ padding: 24 }}>还没有电影项目。新建一部片子，从第一场开始口述。</div> : null}
        <div style={{ display: "grid", gap: 12 }}>
          {projects?.map((project) => (
            <button key={project.id} className="card-face" style={{ textAlign: "left", padding: 18 }} onClick={() => navigate(`/p/${project.id}`)}>
              <strong>{project.name}</strong>
              <div className="muted">{project.description || "无简介"} · A 版可见卡片 {project.card_count}</div>
            </button>
          ))}
        </div>
      </main>
    </div>
  );
}
