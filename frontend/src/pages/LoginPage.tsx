import { useState, type FormEvent } from "react";
import { api, setCsrf } from "../lib/api.ts";
import { ApiError } from "../lib/types.ts";

export function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api<{ csrf_token: string }>("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      setCsrf(result.csrf_token);
      onSuccess();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登录失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stage" style={{ minHeight: "100%", display: "grid", placeItems: "center" }}>
      <form className="card-face" style={{ width: "min(440px, 100%)", padding: 28, display: "grid", gap: 14 }} onSubmit={submit}>
        <div className="row">
          <span className="mark" />
          <strong>StoryWall</strong>
        </div>
        <h1 style={{ margin: 0, fontSize: 28, fontWeight: 620 }}>故事卡片工作台</h1>
        <p className="muted" style={{ margin: 0, lineHeight: 1.6 }}>
          给剪辑师看清一场接一场的结构。账户在运行服务的那台电脑上初始化，密码不会写进程序。
        </p>
        <label>
          用户名
          <input className="field" style={{ background: "var(--bg)", marginTop: 6 }} value={username} onChange={(event) => setUsername(event.target.value)} autoComplete="username" />
        </label>
        <label>
          密码
          <input className="field" style={{ background: "var(--bg)", marginTop: 6 }} type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" />
        </label>
        {error ? <div className="banner" style={{ margin: 0 }}>{error}</div> : null}
        <button className="primary" type="submit" disabled={busy}>{busy ? "正在核对…" : "进入工作台"}</button>
      </form>
    </div>
  );
}
