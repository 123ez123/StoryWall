import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CanvasView } from "../components/CanvasView.tsx";
import { CaptureView, recorder } from "../components/CaptureView.tsx";
import { api } from "../lib/api.ts";
import { HOTKEY_CONFLICTS, decideKey, defaultHotkey, isBlockedHotkey, type KeyContext } from "../lib/keys.ts";
import { clipByteSize, deleteClipLocal, listClips } from "../lib/idb.ts";
import { pendingSummary, resumeCompleteClips, uploadClip } from "../lib/recorder.ts";
import { redoLast, rememberNote, undoLast } from "../lib/undo.ts";
import type { Bundle, Card } from "../lib/types.ts";
import { ApiError } from "../lib/types.ts";

export function WorkspacePage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [error, setError] = useState("");
  const [versionId, setVersionId] = useState("");
  const [cardId, setCardId] = useState("");
  const [mode, setMode] = useState<"capture" | "canvas">("capture");
  const [showHidden, setShowHidden] = useState(true);
  const [renumber, setRenumber] = useState(false);
  const [panel, setPanel] = useState<"" | "settings" | "lexicon" | "trash" | "about" | "queue">("");
  const [pendingCount, setPendingCount] = useState(0);
  const [hotkey, setHotkey] = useState<"Alt" | "F8" | "Space">(defaultHotkey());
  const [remote, setRemote] = useState("");
  const [conflict, setConflict] = useState<{ cardId: string; server: Card; fields: Record<string, unknown> } | null>(null);
  const [recovery, setRecovery] = useState<{ clipId: string; chunks: number; bytes: number }[]>([]);
  const [undoNote, setUndoNote] = useState("");
  const knownNotes = useRef<Set<string> | null>(null);

  const absorb = useCallback((data: Bundle) => {
    if (knownNotes.current === null) {
      knownNotes.current = new Set(data.cards.flatMap((card) => card.notes.map((note) => note.id)));
    } else {
      for (const card of data.cards) {
        for (const note of card.notes) {
          if (knownNotes.current.has(note.id)) continue;
          knownNotes.current.add(note.id);
          if (note.source === "voice") rememberNote(card.id, note.id, note.text, note.source, card.revision);
        }
      }
    }
    setBundle(data);
    setVersionId((current) => current || data.versions[0]?.id || "");
    setCardId((current) => {
      const version = current ? data.cards.find((card) => card.id === current)?.version_id : data.versions[0]?.id;
      const cards = data.cards.filter((card) => card.version_id === (version || data.versions[0]?.id) && !card.deleted_at);
      if (current && cards.some((card) => card.id === current)) return current;
      return cards[0]?.id || "";
    });
  }, []);

  const reload = useCallback(async () => {
    const data = await api<Bundle>(`/api/projects/${projectId}/bundle`);
    absorb(data);
    const summary = await pendingSummary().catch(() => ({ pending: [], interrupted: [] }));
    setPendingCount(summary.pending.length);
  }, [absorb, projectId]);

  useEffect(() => {
    reload().catch((err: unknown) => setError(err instanceof ApiError ? err.message : "无法打开项目"));
    navigator.storage?.persist?.().catch(() => undefined);
    void resumeCompleteClips();
    void listClips().then(async (clips) => {
      const broken = clips.filter((clip) => !clip.complete);
      const stats = await Promise.all(broken.map(async (clip) => ({ clipId: clip.clipId, ...(await clipByteSize(clip.clipId)) })));
      setRecovery(stats.filter((item) => item.chunks > 0 || item.bytes > 0));
    });
  }, [reload]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!bundle || conflict) return;
      api<Bundle>(`/api/projects/${projectId}/bundle`).then((data) => {
        const previous = bundle.jobs.map((job) => `${job.id}:${job.status}`).join("|") + bundle.project.revision;
        const next = data.jobs.map((job) => `${job.id}:${job.status}`).join("|") + data.project.revision;
        if (previous === next) return;
        const active = document.activeElement;
        const typing = active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement;
        if (typing) {
          setRemote("有新的结果，但你正在写字，所以先不刷新。离开文字框后再看，草稿不会被清掉。");
          return;
        }
        absorb(data);
      }).catch(() => undefined);
    }, 1500);
    const onFocus = () => {
      api<{ project_revision: number }>(`/api/projects/${projectId}/changes`).then((change) => {
        if (bundle && change.project_revision !== bundle.project.revision) setRemote("项目有更新。");
      }).catch(() => undefined);
    };
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [absorb, bundle, conflict, projectId]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const inField = !!target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable);
      const context: KeyContext = {
        composing: event.isComposing || event.keyCode === 229,
        repeat: event.repeat,
        recording: recorder.phase === "recording" || recorder.phase === "finalizing",
        inField,
        captureMode: mode === "capture",
        hotkey,
        key: event.key,
        code: event.code,
        altKey: event.altKey,
        ctrlKey: event.ctrlKey,
        metaKey: event.metaKey,
        shiftKey: event.shiftKey,
        type: event.type as "keydown" | "keyup",
      };
      if (context.composing) return;
      const undoKey = (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z" && event.type === "keydown" && !event.repeat;
      if (undoKey) {
        if (context.inField) return;
        event.preventDefault();
        void (event.shiftKey ? redoLast() : undoLast())
          .then(() => reload())
          .catch((err: unknown) => setUndoNote(err instanceof ApiError ? err.message : "撤销没有写入"));
        return;
      }
      const action = decideKey(context);
      if (action === "ignore" || action === "newline") return;
      event.preventDefault();
      if (action === "record-down") {
        const card = bundle?.cards.find((item) => item.id === cardId);
        if (card) void recorder.start({ cardId: card.id, versionId, revision: card.revision, mode: "append" });
      } else if (action === "record-up") void recorder.finish("normal");
      else if (action === "cancel") void recorder.finish("cancel");
      else if (action === "block-advance") setError("请先松开结束录音");
      else if (action === "advance") document.querySelector<HTMLButtonElement>("[data-testid=advance]")?.click();
    }
    window.addEventListener("keydown", onKey);
    window.addEventListener("keyup", onKey);
    const blur = () => { if (recorder.phase === "recording") void recorder.finish("blur"); };
    const hidden = () => { if (document.visibilityState === "hidden" && recorder.phase === "recording") void recorder.finish("hidden"); };
    window.addEventListener("blur", blur);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("keyup", onKey);
      window.removeEventListener("blur", blur);
      document.removeEventListener("visibilitychange", hidden);
    };
  }, [bundle, cardId, hotkey, mode, reload, versionId]);

  if (error && !bundle) return <div className="stage">{error} <Link to="/">返回项目</Link></div>;
  if (!bundle) return <div className="stage">正在打开项目…</div>;
  const version = bundle.versions.find((item) => item.id === versionId) || bundle.versions[0];
  const jobs = bundle.jobs.filter((job) => job.status === "queued" || job.status === "running" || job.status === "needs_decision" || job.status === "failed");

  return (
    <div className="app-shell">
      <header className="topbar">
        <Link to="/" className="row" style={{ textDecoration: "none" }}><span className="mark" /><span className="word">StoryWall</span></Link>
        <strong data-testid="project-name">{bundle.project.name}</strong>
        <select className="quiet" aria-label="结构版本" data-testid="version-select" value={version.id} onChange={(event) => { setVersionId(event.target.value); setCardId(""); }}>
          {bundle.versions.map((item) => <option key={item.id} value={item.id}>{item.name}{item.locked ? " · 锁定" : ""}</option>)}
        </select>
        <div className="seg" role="group" aria-label="工作模式">
          <button type="button" aria-pressed={mode === "capture"} onClick={() => setMode("capture")}>录入</button>
          <button type="button" aria-pressed={mode === "canvas"} data-testid="mode-canvas" onClick={() => setMode("canvas")}>全景</button>
        </div>
        <button className="quiet" type="button" data-testid="copy-version" onClick={() => {
          const name = `${String.fromCharCode(65 + bundle.versions.length)} 版`;
          void api(`/api/projects/${projectId}/versions`, { method: "POST", body: JSON.stringify({ source_version_id: version.id, name }) }).then(reload);
        }}>复制版本</button>
        <button className="quiet" type="button" data-testid="undo" onClick={() => void undoLast().then(() => reload()).catch((err: unknown) => setUndoNote(err instanceof ApiError ? err.message : "撤销没有写入"))}>撤销</button>
        <button className="quiet" type="button" data-testid="redo" onClick={() => void redoLast().then(() => reload()).catch((err: unknown) => setUndoNote(err instanceof ApiError ? err.message : "重做没有写入"))}>重做</button>
        <span className="muted"><i className="save-dot" /> 已保存</span>
        <span className="spacer" />
        <button className="quiet" type="button" onClick={() => setPanel("queue")}>队列 {jobs.length}{pendingCount ? ` · 待上传 ${pendingCount}` : ""}</button>
        <button className="quiet" type="button" onClick={() => setShowHidden((value) => !value)}>{showHidden ? "隐藏场可见" : "隐藏场不显示"}</button>
        <button className="quiet" type="button" onClick={() => setRenumber((value) => !value)}>{renumber ? "按可见场编号" : "保留原序号"}</button>
        <button className="quiet" type="button" onClick={() => setPanel("trash")}>回收站</button>
        <Link className="quiet" style={{ textDecoration: "none" }} to={`/p/${projectId}/compare`}>比较</Link>
        <button className="quiet" type="button" onClick={() => setPanel("lexicon")}>词典</button>
        <button className="quiet" type="button" onClick={() => setPanel("settings")}>设置</button>
        <button className="quiet" type="button" onClick={() => setPanel("about")}>关于</button>
        <button className="quiet" type="button" onClick={() => { document.documentElement.classList.toggle("dark"); localStorage.setItem("storywall.theme", document.documentElement.classList.contains("dark") ? "dark" : "light"); }}>亮/暗</button>
      </header>
      {remote ? <div className="banner">{remote} <button className="quiet" type="button" onClick={() => { setRemote(""); void reload(); }}>刷新</button></div> : null}
      {undoNote ? <div className="banner" data-testid="undo-note">{undoNote}</div> : null}
      {error ? <div className="banner">{error}</div> : null}
      {recovery.map((item) => (
        <div className="banner" key={item.clipId} data-testid="recovery-banner">
          录音意外中断，已恢复到约 {item.chunks} 个分片、{item.bytes} 字节，末尾可能缺失。分片间隔不是丢失时长的上限，不能当成完整恢复。
          <button className="quiet" type="button" onClick={() => void uploadClip(item.clipId).then(reload)}>上传这段</button>
          <button className="quiet" type="button" onClick={() => void deleteClipLocal(item.clipId).then(() => setRecovery((rows) => rows.filter((row) => row.clipId !== item.clipId)))}>删除这段</button>
        </div>
      ))}
      {mode === "capture" ? (
        <CaptureView bundle={bundle} versionId={version.id} cardId={cardId} onSelect={setCardId} reload={reload} showHidden={showHidden} renumber={renumber} onConflict={setConflict} />
      ) : (
        <CanvasView bundle={bundle} versionId={version.id} reload={reload} showHidden={showHidden} onOpen={(id) => { setCardId(id); setMode("capture"); }} />
      )}
      {panel ? <Panel kind={panel} bundle={bundle} versionId={version.id} hotkey={hotkey} onHotkey={setHotkey} reload={reload} close={() => setPanel("")} navigate={navigate} /> : null}
      {conflict ? (
        <div className="dialog-back" data-testid="conflict-dialog">
          <div className="dialog" role="dialog">
            <strong>这一张卡已经有另一份更新</strong>
            <p>你的草稿还在，没有被盖掉。选一个写法，或自己合并。</p>
            <p>当前服务器：{conflict.server.title || "（空标题）"} / {conflict.server.logline || "（空简介）"}</p>
            <p>你刚写的：{String(conflict.fields.title ?? conflict.fields.logline ?? "")}</p>
            <div className="row">
              <button className="primary" type="button" data-testid="keep-mine" onClick={() => void api(`/api/cards/${conflict.cardId}`, { method: "PATCH", body: JSON.stringify({ revision: conflict.server.revision, fields: conflict.fields }) }).then(() => { setConflict(null); return reload(); })}>保留我的</button>
              <button className="quiet" type="button" data-testid="keep-server" onClick={() => { setConflict(null); void reload(); }}>保留当前</button>
              <button className="quiet" type="button" onClick={() => setConflict(null)}>先留着草稿</button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function Panel({ kind, bundle, versionId, hotkey, onHotkey, reload, close, navigate }: {
  kind: "settings" | "lexicon" | "trash" | "about" | "queue";
  bundle: Bundle;
  versionId: string;
  hotkey: "Alt" | "F8" | "Space";
  onHotkey: (value: "Alt" | "F8" | "Space") => void;
  reload: () => Promise<void>;
  close: () => void;
  navigate: (path: string) => void;
}) {
  return (
    <div className="dialog-back" onMouseDown={close}>
      <div className="dialog" onMouseDown={(event) => event.stopPropagation()} role="dialog">
        <div className="row"><strong>{kind === "settings" ? "设置" : kind === "lexicon" ? "情绪词典" : kind === "trash" ? "回收站" : kind === "queue" ? "转写队列" : "关于"}</strong><span className="spacer" /><button className="quiet" type="button" onClick={close}>关闭</button></div>
        {kind === "settings" ? <Settings hotkey={hotkey} onHotkey={onHotkey} bundle={bundle} versionId={versionId} reload={reload} /> : null}
        {kind === "lexicon" ? <Lexicon bundle={bundle} versionId={versionId} reload={reload} /> : null}
        {kind === "trash" ? <Trash bundle={bundle} reload={reload} /> : null}
        {kind === "queue" ? <Queue bundle={bundle} reload={reload} /> : null}
        {kind === "about" ? <About /> : null}
        <div className="row">
          <button className="quiet" type="button" onClick={() => navigate("/")}>项目列表</button>
          <button className="quiet" type="button" onClick={() => { close(); document.querySelector<HTMLButtonElement>("[data-open-about]")?.click(); }}> </button>
        </div>
      </div>
    </div>
  );
}

function Settings({ hotkey, onHotkey, bundle, versionId, reload }: { hotkey: "Alt" | "F8" | "Space"; onHotkey: (value: "Alt" | "F8" | "Space") => void; bundle: Bundle; versionId: string; reload: () => Promise<void> }) {
  const [notice, setNotice] = useState("按住想用的键 2 秒再松开，用来确认浏览器真的收到了按下和松开。");
  const [downAt, setDownAt] = useState(0);
  const version = bundle.versions.find((item) => item.id === versionId)!;
  return (
    <div>
      <p>当前录音键：{hotkey === "Alt" ? "Option / Alt" : hotkey === "F8" ? "F8" : "空格（仅录入模式，且不在文字框里）"}。录音按钮始终可用。</p>
      <div
        className="card-face"
        style={{ padding: 16 }}
        tabIndex={0}
        onKeyDown={(event) => {
          if (isBlockedHotkey(event.code, event.ctrlKey, event.metaKey)) {
            setNotice("这个组合键是浏览器自己的快捷键，不能用来录音。");
            return;
          }
          setDownAt(performance.now());
        }}
        onKeyUp={(event) => {
          const held = performance.now() - downAt;
          if (held < 2000) {
            setNotice("按住的时间不够 2 秒，还不能记成已验证。");
            return;
          }
          const next = event.key === "F8" ? "F8" : event.code === "Space" ? "Space" : event.key === "Alt" ? "Alt" : null;
          if (!next) {
            setNotice("松开时没有得到可用按键。请换一个键，或继续用录音按钮。");
            return;
          }
          const mac = /Mac/.test(navigator.platform);
          localStorage.setItem(mac ? "storywall.hotkey.mac" : "storywall.hotkey.win", next);
          onHotkey(next);
          setNotice("这台浏览器上已记下这个键。换一台电脑或换浏览器需要重新确认。");
        }}
      >
        在此按住 2 秒以校验快捷键
      </div>
      <p>{notice}</p>
      <ul>{HOTKEY_CONFLICTS.map((item) => <li key={item}>{item}</li>)}</ul>
      <div className="row">
        <button className="quiet" type="button" onClick={() => void api(`/api/versions/${versionId}`, { method: "PATCH", body: JSON.stringify({ locked: !version.locked }) }).then(reload)}>{version.locked ? "解锁此版本" : "锁定此版本"}</button>
        <button className="quiet" type="button" onClick={() => {
          const name = window.prompt("新版本名称", "B 版");
          if (!name) return;
          void api(`/api/projects/${bundle.project.id}/versions`, { method: "POST", body: JSON.stringify({ source_version_id: versionId, name }) }).then(reload);
        }}>复制为新版本</button>
        <button className="quiet" type="button" onClick={() => {
          const note = window.prompt("快照备注", "手动快照") || "";
          void api(`/api/versions/${versionId}/snapshots`, { method: "POST", body: JSON.stringify({ note }) }).then(reload);
        }}>保存快照</button>
        <a className="quiet" href={`/api/projects/${bundle.project.id}/export?version_id=${versionId}&kind=md`}>导出 Markdown</a>
        <a className="quiet" href={`/api/projects/${bundle.project.id}/export?version_id=${versionId}&kind=csv`}>导出 CSV</a>
        <button className="quiet" type="button" onClick={() => void api("/api/backups", { method: "POST", body: JSON.stringify({ kind: "manual", note: "界面手动备份" }) }).then(() => setNotice("备份已写入备份目录。"))}>立即备份</button>
        <a className="quiet" href={`/api/projects/${bundle.project.id}/export?version_id=${versionId}&kind=json`}>导出 JSON</a>
        <label className="quiet">导入项目
          <input data-testid="import-file" type="file" accept="application/json,application/zip,.json,.zip" hidden onChange={(event) => {
            const file = event.target.files?.[0];
            if (!file) return;
            const body = new FormData();
            body.set("file", file);
            void api<{ project_id: string }>("/api/import", { method: "POST", body }).then((created) => {
              window.location.href = `/p/${created.project_id}`;
            });
          }} />
        </label>
      </div>
      <SnapshotList projectId={bundle.project.id} reload={reload} />
    </div>
  );
}

function SnapshotList({ projectId, reload }: { projectId: string; reload: () => Promise<void> }) {
  const [rows, setRows] = useState<{ id: string; name: string; kind: string; note: string }[]>([]);
  useEffect(() => {
    void api<{ snapshots: { id: string; name: string; kind: string; note: string }[] }>(`/api/projects/${projectId}/snapshots`).then((data) => setRows(data.snapshots.slice(0, 8)));
  }, [projectId]);
  if (!rows.length) return <p className="muted">还没有快照。保存后会出现在这里，恢复会新建一个版本，不覆盖当前版本。</p>;
  return (
    <div>
      {rows.map((row) => (
        <div className="row" key={row.id}>
          <span>{row.name} · {row.kind === "manual" ? "手动" : "自动"} {row.note}</span>
          <button className="quiet" type="button" onClick={() => void api(`/api/snapshots/${row.id}/restore`, { method: "POST", body: JSON.stringify({}) }).then(reload)}>恢复为新版本</button>
        </div>
      ))}
    </div>
  );
}

function Lexicon({ bundle, versionId, reload }: { bundle: Bundle; versionId: string; reload: () => Promise<void> }) {
  const [text, setText] = useState(JSON.stringify({ emotions: bundle.lexicon.emotions, negations: bundle.lexicon.negations }, null, 2));
  const [preview, setPreview] = useState("");
  return (
    <div>
      <p className="muted">关键词匹配不是故事理解。保存词典只影响之后的新建议，已有卡片要你确认后才重算。人工锁定的卡片会跳过。</p>
      <textarea className="area" style={{ minHeight: 220 }} aria-label="词典 JSON" value={text} onChange={(event) => setText(event.target.value)} />
      <div className="row">
        <button className="primary" type="button" onClick={() => {
          const parsed = JSON.parse(text) as { emotions: Bundle["lexicon"]["emotions"]; negations: string[] };
          void api("/api/lexicon", { method: "PUT", body: JSON.stringify(parsed) }).then(reload);
        }}>保存为新词典版本</button>
        <button className="quiet" type="button" onClick={() => void api("/api/lexicon/reset", { method: "POST" }).then(reload)}>恢复默认</button>
        <button className="quiet" type="button" onClick={() => void api<{ will_change: number; skipped_locked: number }>(`/api/versions/${versionId}/emotion/preview`, { method: "POST" }).then((result) => setPreview(`将改变 ${result.will_change} 张卡，跳过锁定 ${result.skipped_locked} 张`))}>预览重新建议</button>
        <button className="quiet" type="button" onClick={() => {
          if (!window.confirm(preview || "确认按当前词典重新建议？人工锁定的卡片不会变。")) return;
          void api(`/api/versions/${versionId}/emotion/apply`, { method: "POST" }).then(reload);
        }}>按新词典重新建议</button>
      </div>
      {preview ? <p>{preview}</p> : null}
    </div>
  );
}

function Trash({ bundle, reload }: { bundle: Bundle; reload: () => Promise<void> }) {
  const trashed = bundle.cards.filter((card) => card.deleted_at);
  return (
    <div>
      {trashed.length === 0 ? <p>回收站是空的。删除的卡片会留在这里，不会自动清空。</p> : null}
      {trashed.map((card) => {
        const version = bundle.versions.find((item) => item.id === card.version_id)!;
        return (
          <div className="row" key={card.id}>
            <span>{version.name} · {card.title || "未命名"}</span>
            <button className="quiet" type="button" onClick={() => void api(`/api/cards/${card.id}/restore`, { method: "POST", body: JSON.stringify({ order_revision: version.order_revision }) }).then(reload)}>恢复</button>
            <button className="danger" type="button" onClick={() => {
              if (!window.confirm("永久删除这张卡片？若其他版本或快照仍使用其中的录音，文件会保留。")) return;
              void api(`/api/cards/${card.id}/purge`, { method: "POST", body: JSON.stringify({ confirm: true }) }).then(reload);
            }}>永久删除</button>
          </div>
        );
      })}
    </div>
  );
}

function Queue({ bundle, reload }: { bundle: Bundle; reload: () => Promise<void> }) {
  return (
    <div>
      <p className="muted">上一场还在识别时可以继续录下一场。结果写回录音开始时绑定的那张卡片。</p>
      {bundle.jobs.length === 0 ? <p>没有转写任务。</p> : null}
      {bundle.jobs.map((job) => (
        <div className="row" key={job.id}>
          <span>{labelStatus(job.status)} · {job.mode}</span>
          {job.error_message ? <span className="muted">{job.error_message}</span> : null}
          {job.status === "failed" ? <button className="quiet" type="button" onClick={() => void api(`/api/jobs/${job.id}/retry`, { method: "POST" }).then(() => api("/api/jobs/pump", { method: "POST" })).then(reload)}>重试</button> : null}
          {job.status === "needs_decision" ? (
            <>
              <span>有新的识别结果。{job.result_text}</span>
              <button className="quiet" type="button" disabled={bundle.versions.some(version => version.id === job.version_id && version.locked)} onClick={() => void api(`/api/jobs/${job.id}/decide`, { method: "POST", body: JSON.stringify({ action: "append" }) }).then(reload)}>{job.mode === "note" ? "写入备注" : "追加"}</button>
              <button className="quiet" type="button" disabled={bundle.versions.some(version => version.id === job.version_id && version.locked)} onClick={() => void api(`/api/jobs/${job.id}/decide`, { method: "POST", body: JSON.stringify({ action: "replace" }) }).then(reload)}>替换</button>
            </>
          ) : null}
        </div>
      ))}
      <button className="quiet" type="button" onClick={() => void pendingSummary().then(async (summary) => {
        for (const clip of summary.pending.filter((item) => item.complete)) await uploadClip(clip.clipId);
        await reload();
      })}>重试待上传录音</button>
    </div>
  );
}

function About() {
  return (
    <div>
      <p>StoryWall 不替剪辑师判断结构好坏，只把场次、情绪建议和版本差异摆开。</p>
      <p>语音引擎指定为 sherpa-onnx 的 SenseVoice int8（2024-07-17）。模型名保留为 SenseVoice。出处：SenseVoice / FunASR / 阿里巴巴集团。</p>
      <p>FunASR 模型协议 2.1 允许在遵守协议时使用，2.2 要求署名并保留模型名。第 3 条写「仅作为参考和学习使用」，和第 2.1 条放在一起，商业使用范围仍有歧义。正式用于付费影视项目或对外分发前，需要另作授权确认。本程序不宣称商用授权已经成立。</p>
      <p>安装器可以展示协议并记下你读过。这是本程序自己的阅读记录，不是协议规定的下载门槛，也不是商业授权证明。权重不随程序分发。识别失败不会改用云端服务。付费制作和对外分发仍未获权利人最终确认。</p>
      <p>撤销只在本次浏览器会话内，最多靠快照和备份回到更早的状态。达芬奇时间线字段已预留，v1 不控制时间线。</p>
    </div>
  );
}

function labelStatus(status: string) {
  const map: Record<string, string> = { queued: "排队中", running: "识别中", done: "完成", failed: "失败，可重试", needs_decision: "待你决定", discarded: "已放弃" };
  return map[status] || status;
}

export function ComparePage() {
  const { projectId = "" } = useParams();
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [rows, setRows] = useState<{ scene_key: string; index_left: number | null; index_right: number | null; different: boolean; moved: boolean; content_changed: boolean; fields: Record<string, { left: unknown; right: unknown; different: boolean }> }[]>([]);

  useEffect(() => {
    api<Bundle>(`/api/projects/${projectId}/bundle`).then((data) => {
      setBundle(data);
      setLeft(data.versions[0]?.id || "");
      setRight(data.versions[1]?.id || data.versions[0]?.id || "");
    }).catch(() => undefined);
  }, [projectId]);

  useEffect(() => {
    if (!left || !right) return;
    api<{ rows: typeof rows }>(`/api/versions/compare?left=${left}&right=${right}`).then((data) => setRows(data.rows)).catch(() => undefined);
  }, [left, right]);

  if (!bundle) return <div className="stage">正在准备比较…</div>;
  return (
    <div className="app-shell">
      <header className="topbar">
        <Link to={`/p/${projectId}`}>返回工作台</Link>
        <strong>按场次对照，不按序号硬对齐</strong>
        <select className="quiet" aria-label="左侧版本" value={left} onChange={(event) => setLeft(event.target.value)}>{bundle.versions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
        <select className="quiet" aria-label="右侧版本" value={right} onChange={(event) => setRight(event.target.value)}>{bundle.versions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select>
      </header>
      <main className="stage">
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead><tr><th>场</th><th>左</th><th>右</th><th>差异</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.scene_key} style={{ background: row.different ? "var(--accent-soft)" : "transparent" }}>
                <td>{row.index_left ?? "—"} / {row.index_right ?? "—"}</td>
                <td>{String(row.fields.title?.left ?? "不在此版")}</td>
                <td>{String(row.fields.title?.right ?? "不在此版")}</td>
                <td>{row.moved ? (row.content_changed ? "移动 · 内容变化" : "移动") : row.different ? "不同" : "相同"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </main>
    </div>
  );
}
