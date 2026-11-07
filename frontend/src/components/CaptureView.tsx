import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api.ts";
import { rememberCopy, rememberFields, rememberHide, rememberNote, rememberNoteRemoved, rememberReorder, rememberTranscript, rememberTrash } from "../lib/undo.ts";
import { SceneRecorder, type RecordMode } from "../lib/recorder.ts";
import type { Bundle, Card } from "../lib/types.ts";
import { ApiError } from "../lib/types.ts";

const recorder = new SceneRecorder();

export function CaptureView({
  bundle,
  versionId,
  cardId,
  onSelect,
  reload,
  showHidden,
  renumber,
  onConflict,
}: {
  bundle: Bundle;
  versionId: string;
  cardId: string;
  onSelect: (id: string) => void;
  reload: () => Promise<void>;
  showHidden: boolean;
  renumber: boolean;
  onConflict: (info: { cardId: string; server: Card; fields: Record<string, unknown> }) => void;
}) {
  const version = bundle.versions.find((item) => item.id === versionId)!;
  const cards = useMemo(() => {
    const rows = bundle.cards.filter((card) => card.version_id === versionId && !card.deleted_at);
    return rows.sort((a, b) => (a.index || 0) - (b.index || 0));
  }, [bundle.cards, versionId]);
  const card = cards.find((item) => item.id === cardId) || cards[0];
  const [phase, setPhase] = useState(recorder.phase);
  const [message, setMessage] = useState(recorder.message);
  const [seconds, setSeconds] = useState(0);
  const [level, setLevel] = useState(0);
  const [mode, setMode] = useState<RecordMode>("append");
  const [hold, setHold] = useState(localStorage.getItem("storywall.recordGesture") === "hold");
  const pointerHeld = useRef(false);
  const [hint, setHint] = useState("");

  useEffect(() => {
    return recorder.subscribe(() => {
      setPhase(recorder.phase);
      setMessage(recorder.message);
      setSeconds(recorder.seconds);
      setLevel(recorder.level);
    });
  }, []);

  if (!card) return <div className="stage">这个版本里没有卡片。</div>;
  const visibleIndex = renumber ? cards.filter((item) => !item.hidden).findIndex((item) => item.id === card.id) + 1 : card.index;

  async function save(fields: Record<string, unknown>, revision = card.revision) {
    const before: Record<string, unknown> = {};
    const record = card as unknown as Record<string, unknown>;
    for (const key of Object.keys(fields)) before[key] = record[key];
    const changed = Object.keys(fields).some((key) => JSON.stringify(before[key]) !== JSON.stringify(fields[key]));
    if (!changed) return;
    try {
      const updated = await api<Card>(`/api/cards/${card.id}`, { method: "PATCH", body: JSON.stringify({ revision, fields }) });
      rememberFields(card.id, updated.revision, before, fields);
      await reload();
    } catch (error) {
      if (error instanceof ApiError && error.status === 409 && error.current) {
        onConflict({ cardId: card.id, server: error.current, fields });
        setHint("这里的文字还留着，没有覆盖另一边的内容。");
        return;
      }
      setHint(error instanceof ApiError ? error.message : "保存失败");
    }
  }

  async function advance() {
    if (recorder.phase === "recording") {
      setHint("请先松开结束录音");
      return;
    }
    const fresh = bundle.versions.find((item) => item.id === versionId)!;
    try {
      const next = await api<Card>(`/api/versions/${versionId}/advance`, {
        method: "POST",
        body: JSON.stringify({ from_card_id: card.id, order_revision: fresh.order_revision }),
      });
      await reload();
      onSelect(next.id);
      setHint("");
    } catch (error) {
      setHint(error instanceof ApiError ? error.message : "无法进入下一场");
    }
  }

  async function hideCard() {
    const updated = await api<Card>(`/api/cards/${card.id}/hide`, { method: "POST", body: JSON.stringify({ revision: card.revision }) });
    rememberHide(card.id, updated.revision, true);
    await reload();
  }

  async function trashCard() {
    const updated = await api<Card & { order_revision: number }>(`/api/cards/${card.id}/trash`, {
      method: "POST",
      body: JSON.stringify({ revision: card.revision, order_revision: version.order_revision }),
    });
    rememberTrash(card.id, updated.revision, updated.order_revision);
    await reload();
  }

  async function moveUp() {
    const index = cards.findIndex((item) => item.id === card.id);
    if (index <= 0) return;
    const previousAfter = cards[index - 1]?.id ?? null;
    const nextAfter = index === 1 ? null : cards[index - 2]?.id ?? null;
    const updated = await api<{ order_revision: number }>(`/api/versions/${versionId}/reorder`, {
      method: "POST",
      body: JSON.stringify({ card_id: card.id, after_card_id: nextAfter, order_revision: version.order_revision }),
    });
    rememberReorder(versionId, card.id, previousAfter, nextAfter, updated.order_revision);
    await reload();
  }

  async function begin() {
    if (bundle.disk.block) {
      setHint("磁盘剩余空间低于 2GB，已禁止开始新录音。");
      return;
    }
    await recorder.start({ cardId: card.id, versionId, revision: card.revision, mode });
  }

  return (
    <div className="capture">
      <aside className="rail" aria-label="场次">
        {cards.filter((item) => showHidden || !item.hidden).map((item) => (
          <button key={item.id} className={item.hidden ? "scene hidden-card" : "scene"} aria-current={item.id === card.id} onClick={() => onSelect(item.id)}>
            <b>{renumber && !item.hidden ? cards.filter((row) => !row.hidden && (row.index || 0) <= (item.index || 0)).length : item.index}</b>
            <span>
              {item.title || "未命名场次"}
              <div className="muted" style={{ fontSize: 12 }} data-testid={item.hidden ? "hidden-flag" : undefined}>{item.hidden ? "已隐藏 · " : ""}{item.emotion_name}</div>
            </span>
          </button>
        ))}
      </aside>
      <section className="stage">
        <div className="editor">
          {bundle.disk.warn ? <div className="banner" style={{ margin: 0 }}>剩余磁盘空间低于 5GB。低于 2GB 时将不能开始新录音。</div> : null}
          {!bundle.model.ready ? <div className="banner" style={{ margin: 0 }}>本地 SenseVoice 模型尚未安装。录音仍会保存；识别会停在「模型未安装」，不会改用云端语音。</div> : null}
          {hint ? <div className="banner" style={{ margin: 0 }}>{hint}</div> : null}
          <div className="capture-scene-heading"><span className="muted">第 {visibleIndex || "—"} 场</span>          <input className="field capture-title" aria-label="场次名称" data-testid="title" defaultValue={card.title} key={`title-${card.id}-${card.revision}`} placeholder="场次名称" onBlur={(event) => void save({ title: event.target.value })} />
          </div>
          <div className={`card-face record-box ${phase === "recording" ? "live" : ""}`} data-testid="record-panel">
            <button
              className="danger"
              type="button"
              data-testid="record-button"
              disabled={(!hold && phase === "preparing") || phase === "finalizing"}
              onPointerDown={(event) => {
                if (!hold) return;
                event.currentTarget.setPointerCapture(event.pointerId);
                pointerHeld.current = true;
                // 首次授权麦克风可能比松手晚，授权结束后再次检查是否仍按住。
                void begin().then(() => { if (!pointerHeld.current && recorder.phase === "recording") void recorder.finish("normal"); });
              }}
              onPointerUp={() => { pointerHeld.current = false; if (hold && recorder.phase === "recording") void recorder.finish("normal"); }}
              onPointerCancel={() => { pointerHeld.current = false; if (hold && recorder.phase === "recording") void recorder.finish("cancel"); }}
              onClick={() => { if (!hold) void (recorder.phase === "recording" ? recorder.finish("normal") : begin()); }}
            >
              {phase === "preparing" ? "正在打开麦克风…" : phase === "recording" ? (hold ? "松开结束" : "结束录音") : hold ? "按住说话" : "开始录音"}
            </button>
            <div>
              <strong>{phase === "recording" ? "录音中" : message || "准备录音"}</strong>
              <div className="muted">{formatTime(seconds)} · {hold ? "按住按钮说话，松开结束" : "点击开始，再点击结束"} · Esc 取消</div>
              <div className="meter" aria-hidden="true">{Array.from({ length: 12 }, (_, index) => <i key={index} style={{ height: `${Math.max(4, level * 28 * ((index % 4) + 1) / 4)}px` }} />)}</div>
            </div>
          </div>
          <details className="capture-disclosure recording-options">
            <summary>录音选项 <span>{mode === "note" ? "语音备注" : mode === "replace" ? "重新录制" : "追加转写"}</span></summary>
            <div className="row disclosure-content">
            <select className="quiet" aria-label="录音模式" value={mode} onChange={(event) => setMode(event.target.value as RecordMode)}>
              <option value="append">追加转写</option>
              <option value="replace">重新录制</option>
              <option value="note">语音备注</option>
            </select>
            <button className="quiet" type="button" onClick={() => { localStorage.setItem("storywall.recordGesture", hold ? "toggle" : "hold"); setHold(!hold); }}>{hold ? "改为点击录音" : "改为按住录音"}</button>
            </div>
          </details>
          <div className="card-face">
            <div className="row" style={{ padding: "12px 14px 0" }}>
              <strong>本场转写</strong>
              <span className="muted">点击文字即可改正错字。</span>
            </div>
            {card.transcripts.filter((row) => !row.historical).length === 0 ? <p className="muted" style={{ padding: "0 14px 12px" }}>这一场还没有转写。</p> : null}
            {card.transcripts.filter((row) => !row.historical).map((row) => (
              <div className="transcript" key={row.id}>
                <textarea className="area" aria-label="原始转写" defaultValue={row.text} key={row.id + row.text} onBlur={(event) => {
                  if (event.target.value !== row.text) {
                    const before = row.text;
                    const after = event.target.value;
                    void api<Card>(`/api/cards/${card.id}/transcripts/${row.id}`, { method: "PUT", body: JSON.stringify({ revision: card.revision, text: after }) }).then((updated) => {
                      rememberTranscript(card.id, row.id, before, after, updated.revision);
                      return reload();
                    });
                  }
                }} />
                <div className="muted">{row.manually_edited ? "已人工修订" : "自动转写"}{row.stitch_warning ? " · 分段拼接，请核对" : ""}</div>
              </div>
            ))}
            {card.transcripts.some((row) => row.historical) ? <div className="muted" style={{ padding: 12 }}>历史片段 {card.transcripts.filter((row) => row.historical).length} 条仍保留，没有删除。</div> : null}
          </div>
          <div className="capture-next">            <button className="primary" type="button" data-testid="advance" onClick={() => void advance()}>完成本场，下一场</button>
          </div>
          <details className="capture-disclosure">
            <summary>卡片摘要与颜色 <span>{card.emotion_name}</span></summary>
            <div className="disclosure-content">
          <label>
            一句话简介 {card.logline_source === "auto" ? <span className="chip">自动截取</span> : <span className="chip">人工</span>}
            <textarea className="area" aria-label="一句话简介" data-testid="logline" defaultValue={card.logline} key={`log-${card.id}-${card.revision}`} onBlur={(event) => void save({ logline: event.target.value })} />
          </label>
          <div className="row">
            <label>情绪
              <select className="quiet" aria-label="情绪" value={card.emotion_key} onChange={(event) => void save({ emotion_key: event.target.value })}>
                <option value="">中性</option>
                {bundle.lexicon.emotions.map((emotion) => <option key={emotion.key} value={emotion.key}>{emotion.name}</option>)}
              </select>
            </label>
            <span className="chip" style={{ background: document.documentElement.classList.contains("dark") ? card.emotion_color_dark : card.emotion_color_light }}>{card.emotion_name}</span>
            {card.emotion_ambiguous ? <span className="chip">多候选·待确认</span> : null}
            <span className="chip">{card.emotion_locked ? "人工锁定" : "自动建议"}</span>
            {card.emotion_locked ? <button className="quiet" type="button" onClick={() => void api(`/api/cards/${card.id}/emotion/unlock`, { method: "POST", body: JSON.stringify({ revision: card.revision }) }).then(reload)}>恢复为自动建议</button> : null}
            <label>戏剧功能
              <select className="quiet" aria-label="戏剧功能" value={card.dramatic_function} onChange={(event) => void save({ dramatic_function: event.target.value })}>
                {Object.entries(bundle.labels.functions).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            <label>重要度
              <select className="quiet" aria-label="重要度" value={card.importance} onChange={(event) => void save({ importance: Number(event.target.value) })}>
                {[1, 2, 3, 4, 5].map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
            </label>
            <label>状态
              <select className="quiet" aria-label="状态" value={card.status} onChange={(event) => void save({ status: event.target.value })}>
                {Object.entries(bundle.labels.statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
          </div>
          <label>人物，用顿号或逗号分隔
            <input className="field card-face" aria-label="人物" defaultValue={card.characters.join("、")} key={card.id + card.characters.join()} list="characters" onBlur={(event) => void save({ characters: event.target.value.split(/[、,，]/).map((item) => item.trim()).filter(Boolean) })} />
            <datalist id="characters">{bundle.characters.map((person) => <option key={person.id} value={person.name} />)}</datalist>
          </label>
            </div>
          </details>
          <details className="capture-disclosure">
            <summary>剪辑备注 <span>{card.notes.length ? card.notes.length + " 条" : "添加你的想法"}</span></summary>
            <div className="disclosure-content"><NoteBox card={card} reload={reload} /></div>
          </details>
          <details className="capture-disclosure">
            <summary>更多场次操作</summary>
            <div className="row disclosure-content">
            <input className="field" style={{ maxWidth: 120 }} aria-label="剧本场号" defaultValue={card.script_no} key={card.id + card.script_no} placeholder="场号 12A" onBlur={(event) => void save({ script_no: event.target.value })} />
            <button className="quiet" type="button" data-testid="move-up" onClick={() => void moveUp()}>上移一场</button>
            <button className="quiet" type="button" data-testid="hide-card" onClick={() => void hideCard()}>隐藏这场</button>
            <button className="quiet" type="button" data-testid="copy-card" onClick={() => void api<Card & { order_revision: number }>(`/api/cards/${card.id}/copy`, { method: "POST", body: JSON.stringify({ order_revision: version.order_revision }) }).then(async (created) => {
              rememberCopy(created.id, created.revision, created.order_revision);
              await reload();
            })}>复制到后面</button>
            <button className="quiet" type="button" onClick={() => void trashCard()}>放入回收站</button>
            </div>
          </details>
        </div>
      </section>
    </div>
  );
}

function NoteBox({ card, reload }: { card: Card; reload: () => Promise<void> }) {
  const [text, setText] = useState("");
  return (
    <div className="card-face" style={{ padding: 14 }} data-testid="notes">
      <strong>剪辑备注</strong>
      {card.notes.map((note) => (
        <p key={note.id}>
          {note.text} <span className="muted">{note.source === "voice" ? "语音" : "打字"}</span>
          <button className="quiet" type="button" onClick={() => void api<{ card_revision: number }>(`/api/notes/${note.id}?revision=${card.revision}`, { method: "DELETE" }).then(async (updated) => {
            rememberNoteRemoved(card.id, note.id, note.text, note.source, updated.card_revision);
            await reload();
          })}>删除备注</button>
        </p>
      ))}
      <div className="row">
        <input className="field" aria-label="新的剪辑备注" data-testid="note-input" value={text} onChange={(event) => setText(event.target.value)} placeholder="写一条剪辑决定，或用上方「语音备注」口述" />
        <button className="quiet" type="button" data-testid="add-note" onClick={() => {
          if (!text.trim()) return;
          const body = text;
          void api<{ id: string; card_revision: number }>(`/api/cards/${card.id}/notes`, { method: "POST", body: JSON.stringify({ revision: card.revision, text: body, source: "typed" }) }).then(async (created) => {
            rememberNote(card.id, created.id, body, "typed", created.card_revision);
            setText("");
            await reload();
          });
        }}>添加备注</button>
      </div>
    </div>
  );
}

export function formatTime(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(whole / 60)).padStart(2, "0")}:${String(whole % 60).padStart(2, "0")}`;
}

export { recorder };
