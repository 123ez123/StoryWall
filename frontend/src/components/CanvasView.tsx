import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from "react";
import {
  Background,
  Controls,
  MiniMap,
  NodeResizeControl,
  ReactFlow,
  ViewportPortal,
  SelectionMode,
  useNodesState,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api } from "../lib/api.ts";
import { rememberBatch, rememberBatchOp, rememberCopy, rememberGroup, rememberHide, rememberLayout, rememberReorder, rememberTrash } from "../lib/undo.ts";
import { snapBox, type Guide } from "../lib/snap.ts";
import type { Bundle, Card } from "../lib/types.ts";
import { ApiError } from "../lib/types.ts";

type Box = { id: string; x: number; y: number; w: number; h: number };
type ResizeBox = { x: number; y: number; width: number; height: number };
type CanvasActions = {
  locked: boolean;
  resize: (id: string, box: ResizeBox) => void;
  open: (id: string) => void;
  hide: (id: string) => void;
  trash: (id: string) => void;
};
type StoryData = { card: Card; dark: boolean; actions: { current: CanvasActions } };
type StoryNode = Node<StoryData, "story">;

const emotionTones: Record<string, string> = {
  anger: "#df8c80", sadness: "#83b5dc", joy: "#dec17b",
  tension: "#be9adb", calm: "#86c4ab", doubt: "#c6b38a",
};
function emotionTone(card: Card) { return emotionTones[card.emotion_key] || "var(--line)"; }

function tiltCard(event: ReactPointerEvent<HTMLElement>) {
  if (event.pointerType === "touch" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const card = event.currentTarget;
  if (card.classList.contains("lifted")) return;
  const box = card.getBoundingClientRect();
  // 以卡片中心为原点，限制在小角度内，避免文字大幅变形。
  const x = Math.max(-1, Math.min(1, (event.clientX - box.left) / box.width * 2 - 1));
  const y = Math.max(-1, Math.min(1, (event.clientY - box.top) / box.height * 2 - 1));
  card.style.setProperty("--tilt-x", `${-y * 3}deg`);
  card.style.setProperty("--tilt-y", `${x * 3}deg`);
}
function resetTilt(event: ReactPointerEvent<HTMLElement>) {
  event.currentTarget.style.removeProperty("--tilt-x");
  event.currentTarget.style.removeProperty("--tilt-y");
}

function StoryCardNode({ data, selected }: NodeProps<StoryNode>) {
  const card = data.card;
  const color = emotionTone(card);
  return (
    <div onPointerMove={tiltCard} onPointerLeave={resetTilt} className={selected ? "story-node selected" : "story-node"} style={{ "--emotion-tone": color, borderTopColor: color, opacity: card.hidden ? 0.55 : 1 } as CSSProperties}>
      {data.actions.current.locked || !selected ? null : (
        <NodeResizeControl
          position="bottom-right"
          className="story-resize"
          minWidth={160}
          minHeight={110}
          maxWidth={720}
          maxHeight={560}
          onResizeEnd={(_event, params) => data.actions.current.resize(card.id, params)}
        />
      )}
      <div className="row" style={{ justifyContent: "space-between" }}>
        <b>{card.index ?? "—"}</b>
        <span className="chip emotion-label"><i style={{ background: color }} />{card.emotion_name}</span>
      </div>
      <strong>{card.title || "未命名场次"}</strong>
      <div className="muted" style={{ fontSize: 12, overflow: "hidden" }}>{card.logline || "还没有简介"}</div>
      {card.characters.length ? <div className="muted" style={{ fontSize: 12 }}>{card.characters.join("、")}</div> : null}
      <div className="row">
        <span className="chip">{({normal:"普通场次",setup:"信息铺垫",conflict:"冲突",turn:"重大转折",climax:"情绪高潮",transition:"过渡",ending:"结局收束"} as Record<string,string>)[card.dramatic_function] || card.dramatic_function}</span>
        {card.hidden ? <span className="chip">已隐藏</span> : null}
        {card.emotion_ambiguous ? <span className="chip">多候选</span> : null}
      </div>
      {selected ? (
        <div className="node-tools nodrag nopan">
          <button type="button" data-testid="node-open" onPointerDown={(event) => event.stopPropagation()} onClick={() => data.actions.current.open(card.id)}>打开</button>
          <button type="button" data-testid="node-hide" onPointerDown={(event) => event.stopPropagation()} onClick={() => data.actions.current.hide(card.id)}>{card.hidden ? "取消隐藏" : "隐藏"}</button>
          <button type="button" data-testid="node-trash" onPointerDown={(event) => event.stopPropagation()} onClick={() => data.actions.current.trash(card.id)}>回收站</button>
        </div>
      ) : null}
    </div>
  );
}

const nodeTypes = { story: StoryCardNode };

export function CanvasView({ bundle, versionId, reload, showHidden, onOpen }: { bundle: Bundle; versionId: string; reload: () => Promise<void>; showHidden: boolean; onOpen: (id: string) => void }) {
  const version = bundle.versions.find((item) => item.id === versionId)!;
  const dark = document.documentElement.classList.contains("dark");
  const cards = useMemo(
    () => bundle.cards.filter((card) => card.version_id === versionId && !card.deleted_at && (showHidden || !card.hidden)).sort((a, b) => (a.index || 0) - (b.index || 0)),
    [bundle.cards, showHidden, versionId],
  );
  const actions = useRef<CanvasActions>({
    locked: version.locked,
    resize: () => undefined,
    open: onOpen,
    hide: () => undefined,
    trash: () => undefined,
  });
  const initial = useMemo<StoryNode[]>(() => cards.map((card) => ({
    id: card.id,
    type: "story",
    position: { x: card.layout.x, y: card.layout.y },
    data: { card, dark, actions },
    width: card.layout.w,
    height: card.layout.h,
    style: { width: card.layout.w, height: card.layout.h },
    draggable: !version.locked,
  })), [actions, cards, dark, version.locked]);
  const [nodes, setNodes, onNodesChange] = useNodesState(initial);
  const [view, setView] = useState<"order" | "free">("order");
  const [sortSelection, setSortSelection] = useState("");
  const [draggedId, setDraggedId] = useState("");
  const [dropSpot, setDropSpot] = useState<{ id: string; after: boolean } | null>(null);
  const [sorting, setSorting] = useState(false);
  const dragged = useRef("");
  const [query, setQuery] = useState("");
  const [emotion, setEmotion] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [person, setPerson] = useState("");
  const [hint, setHint] = useState("");
  const [menu, setMenu] = useState<{ x: number; y: number; cardId: string } | null>(null);
  const [batchNames, setBatchNames] = useState("");
  const [guides, setGuides] = useState<Guide[]>([]);
  const dragStart = useRef<Box[]>([]);

  useEffect(() => setNodes(initial), [initial, setNodes]);
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("scroll", close, true);
    return () => window.removeEventListener("scroll", close, true);
  }, [menu]);

  const shown = nodes.filter((node) => {
    const card = node.data.card;
    const text = `${card.title} ${card.logline} ${card.characters.join(" ")}`;
    const matchesPerson = !person || card.characters.includes(person);
    return matchesPerson && (!query || text.includes(query)) && (!emotion || card.emotion_key === emotion) && (!statusFilter || card.status === statusFilter);
  });
  const selected = nodes.filter((node) => node.selected);
  const selectedCards = selected.map((node) => node.data.card);

  function boxOf(node: Node) {
    return {
      id: node.id,
      x: node.position.x,
      y: node.position.y,
      w: Number(node.style?.width || node.measured?.width || node.width || 280),
      h: Number(node.style?.height || node.measured?.height || node.height || 188),
    };
  }

  function fail(error: unknown) {
    setHint(error instanceof ApiError ? error.message : "这一步没有写入");
  }

  async function savePositions(source: Node[], prior?: Box[]) {
    const items = source.map(boxOf);
    const updated = await api<{ layout_revision: number }>(`/api/versions/${versionId}/layout`, {
      method: "POST",
      body: JSON.stringify({ layout_revision: version.layout_revision, items }),
    });
    if (prior && prior.length) rememberLayout(versionId, updated.layout_revision, prior, items);
    await reload();
  }

  actions.current = {
    locked: version.locked,
    open: onOpen,
    resize: (id, box) => {
      const card = cards.find((item) => item.id === id);
      const node = nodes.find((item) => item.id === id);
      if (!card || !node || version.locked) return;
      const prior = [{ id, x: card.layout.x, y: card.layout.y, w: card.layout.w, h: card.layout.h }];
      const next = [{ ...node, position: { x: box.x, y: box.y }, style: { width: box.width, height: box.height }, width: box.width, height: box.height }];
      void savePositions(next, prior).catch(fail);
    },
    hide: (id) => {
      const card = cards.find((item) => item.id === id);
      if (!card || version.locked) return;
      const hidden = !card.hidden;
      void api<Card>(`/api/cards/${id}/${hidden ? "hide" : "unhide"}`, { method: "POST", body: JSON.stringify({ revision: card.revision }) })
        .then(async (updated) => {
          rememberHide(id, updated.revision, hidden);
          await reload();
        })
        .catch(fail);
    },
    trash: (id) => {
      const card = cards.find((item) => item.id === id);
      if (!card || version.locked) return;
      void api<Card & { order_revision: number }>(`/api/cards/${id}/trash`, {
        method: "POST",
        body: JSON.stringify({ revision: card.revision, order_revision: version.order_revision }),
      }).then(async (updated) => {
        rememberTrash(id, updated.revision, updated.order_revision);
        await reload();
      }).catch(fail);
    },
  };

  function arrange() {
    const next = cards.map((card, index) => {
      const column = index % 5;
      const row = Math.floor(index / 5);
      return { id: card.id, position: { x: 48 + column * 320, y: 48 + row * 230 }, data: { card, dark, actions }, type: "story" as const, style: { width: card.layout.w, height: card.layout.h } };
    });
    setNodes(next);
    void savePositions(next, cards.map((card) => ({ id: card.id, x: card.layout.x, y: card.layout.y, w: card.layout.w, h: card.layout.h }))).catch(fail);
  }

  function align(edge: "left" | "top") {
    if (selected.length < 2 || version.locked) return;
    const anchor = edge === "left" ? Math.min(...selected.map((node) => node.position.x)) : Math.min(...selected.map((node) => node.position.y));
    const next = nodes.map((node) => node.selected ? { ...node, position: edge === "left" ? { ...node.position, x: anchor } : { ...node.position, y: anchor } } : node);
    setNodes(next);
    const prior = selected.map((node) => {
      const card = cards.find((item) => item.id === node.id);
      return { id: node.id, x: card?.layout.x ?? node.position.x, y: card?.layout.y ?? node.position.y, w: Number(node.style?.width || 280), h: Number(node.style?.height || 188) };
    });
    void savePositions(next.filter((node) => node.selected), prior).catch(fail);
  }

  async function groupSelected() {
    if (!selected.length || version.locked) return;
    const minX = Math.min(...selected.map((node) => node.position.x)) - 24;
    const minY = Math.min(...selected.map((node) => node.position.y)) - 36;
    const maxX = Math.max(...selected.map((node) => node.position.x + Number(node.style?.width || 280))) + 24;
    const maxY = Math.max(...selected.map((node) => node.position.y + Number(node.style?.height || 180))) + 24;
    const group = await api<{ id: string; name: string; x: number; y: number; w: number; h: number }>(`/api/versions/${versionId}/groups`, {
      method: "POST",
      body: JSON.stringify({ name: "一组场次", x: minX, y: minY, w: maxX - minX, h: maxY - minY, layout_revision: version.layout_revision }),
    });
    const fresh = await api<Bundle>(`/api/projects/${bundle.project.id}/bundle`);
    const revision = fresh.versions.find((item) => item.id === versionId)!.layout_revision;
    const items = selected.map((node) => ({
      id: node.id,
      x: node.position.x,
      y: node.position.y,
      w: Number(node.style?.width || 280),
      h: Number(node.style?.height || 180),
      group_id: group.id,
    }));
    const assigned = await api<{ layout_revision: number }>(`/api/versions/${versionId}/layout`, {
      method: "POST",
      body: JSON.stringify({ layout_revision: revision, items }),
    });
    rememberGroup(versionId, group, assigned.layout_revision, items);
    await reload();
  }

  async function batchFields(fields: Record<string, unknown>, beforeOf: (card: Card) => Record<string, unknown>) {
    if (selectedCards.length < 2 || version.locked) return;
    const response = await api<{ order_revision: number; cards: { id: string; revision: number }[] }>(`/api/versions/${versionId}/batch`, {
      method: "POST",
      body: JSON.stringify({
        order_revision: version.order_revision,
        op: "set_fields",
        cards: selectedCards.map((card) => ({ id: card.id, revision: card.revision })),
        fields,
      }),
    });
    const revisions = new Map(response.cards.map((row) => [row.id, row.revision]));
    rememberBatch(versionId, response.order_revision, selectedCards.map((card) => ({
      id: card.id,
      revision: revisions.get(card.id) ?? card.revision,
      before: beforeOf(card),
      after: fields,
    })));
    setHint("");
    await reload();
  }

  async function batchPresence(op: "hide" | "trash") {
    if (selectedCards.length < 2 || version.locked) return;
    const response = await api<{ order_revision: number; cards: { id: string; revision: number }[] }>(`/api/versions/${versionId}/batch`, {
      method: "POST",
      body: JSON.stringify({
        order_revision: version.order_revision,
        op,
        cards: selectedCards.map((card) => ({ id: card.id, revision: card.revision })),
      }),
    });
    const revisions = new Map(response.cards.map((row) => [row.id, row.revision]));
    rememberBatchOp(versionId, response.order_revision, selectedCards.map((card) => ({
      id: card.id,
      revision: revisions.get(card.id) ?? card.revision,
    })), op);
    setHint("");
    await reload();
  }

  function nudgeSelected() {
    if (selected.length < 2 || version.locked) return;
    const prior = selected.map((node) => {
      const card = cards.find((item) => item.id === node.id);
      return { id: node.id, x: card?.layout.x ?? node.position.x, y: card?.layout.y ?? node.position.y, w: card?.layout.w ?? boxOf(node).w, h: card?.layout.h ?? boxOf(node).h };
    });
    const moved = selected.map((node) => ({ ...node, position: { x: node.position.x + 48, y: node.position.y } }));
    void savePositions(moved, prior).then(() => setHint("")).catch(fail);
  }

  function snapDragging(active: Node, dragging: Node[]) {
    const others = nodes.filter((node) => !dragging.some((item) => item.id === node.id)).map(boxOf);
    const snapped = snapBox(boxOf(active), others);
    const dx = snapped.x - active.position.x;
    const dy = snapped.y - active.position.y;
    return {
      guides: snapped.guides,
      nodes: dragging.map((node) => ({ ...node, position: { x: node.position.x + dx, y: node.position.y + dy } })),
    };
  }

  async function copyCard(id: string) {
    if (version.locked) return;
    const created = await api<Card & { order_revision: number }>(`/api/cards/${id}/copy`, { method: "POST", body: JSON.stringify({ order_revision: version.order_revision }) });
    rememberCopy(created.id, created.revision, created.order_revision);
    await reload();
  }

  async function reorder(movingId: string, anchorId: string, after: boolean) {
    if (version.locked || sorting || movingId === anchorId) return;
    // 固定场次身份，按完整版本顺序插入。筛选时也能保留其他场次的相对位置。
    const all = bundle.cards.filter(card => card.version_id === versionId && !card.deleted_at)
      .sort((a, b) => (a.index || 0) - (b.index || 0));
    const oldIndex = all.findIndex(card => card.id === movingId);
    if (oldIndex < 0) return;
    const previousAfter = all[oldIndex - 1]?.id || null;
    const remaining = all.filter(card => card.id !== movingId);
    const targetIndex = remaining.findIndex(card => card.id === anchorId);
    if (targetIndex < 0) return;
    const insertionIndex = targetIndex + Number(after);
    const nextAfter = remaining[insertionIndex - 1]?.id || null;
    if (nextAfter === previousAfter) return;
    setSorting(true);
    try {
      const updated = await api<{ order_revision: number }>(`/api/versions/${versionId}/reorder`, {
        method: "POST",
        body: JSON.stringify({ card_id: movingId, after_card_id: nextAfter, order_revision: version.order_revision }),
      });
      rememberReorder(versionId, movingId, previousAfter, nextAfter, updated.order_revision);
      await reload();
      setSortSelection(movingId);
      setHint("场序已保存，可以撤销");
    } catch (error) { fail(error); }
    finally { setSorting(false); }
  }

  const menuCard = cards.find((card) => card.id === menu?.cardId);
  const active = cards.filter((card) => !card.hidden);
  return (
    <div className="canvas-page" onClick={() => setMenu(null)}>
      <div className="canvas-toolbar">
        <div className="seg" aria-label="全景模式">
          <button type="button" aria-pressed={view === "order"} onClick={() => setView("order")}>拖排场序</button>
          <button type="button" aria-pressed={view === "free"} onClick={() => setView("free")}>自由画布</button>
        </div>
        {view === "free" ? <><button className="quiet" type="button" onClick={arrange}>按叙事顺序排列</button>
        <button className="quiet" type="button" onClick={() => align("left")}>左对齐</button>
        <button className="quiet" type="button" onClick={() => align("top")}>顶对齐</button>
        <button className="quiet" type="button" data-testid="group-selected" onClick={() => void groupSelected().catch(fail)}>分组</button></> : null}
        <select className="quiet" aria-label="按状态筛选" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
          <option value="">全部状态</option>
          {Object.entries(bundle.labels.statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
        <select className="quiet" aria-label="按情绪筛选" value={emotion} onChange={(event) => setEmotion(event.target.value)}>
          <option value="">全部情绪</option>
          {bundle.lexicon.emotions.map((item) => <option key={item.key} value={item.key}>{item.name}</option>)}
        </select>
        <select className="quiet" aria-label="按人物筛选" data-testid="character-filter" value={person} onChange={(event) => setPerson(event.target.value)}>
          <option value="">全部人物</option>
          {bundle.characters.map((item) => <option key={item.id} value={item.name}>{item.name}</option>)}
        </select>
        <span className="muted" data-testid="canvas-count">显示 {shown.length} / 共 {cards.length}</span>
        <input className="field card-face" style={{ maxWidth: 180 }} placeholder="搜索场次" aria-label="搜索场次" value={query} onChange={(event) => setQuery(event.target.value)} />
        <div className="ribbon" style={{ width: 220 }} title="情绪色带只帮助观察，不评价结构好坏">
          {active.map((card) => <span key={card.id} style={{ flex: 1, background: emotionTone(card) }} />)}
        </div>
      </div>
      {selectedCards.length >= 2 ? (
        <div className="batch-bar" data-testid="batch-bar" onClick={(event) => event.stopPropagation()}>
          <span>已选 {selectedCards.length} 张</span>
          <select className="quiet" data-testid="batch-status" aria-label="批量改状态" defaultValue="" onChange={(event) => { if (event.target.value) void batchFields({ status: event.target.value }, (card) => ({ status: card.status })).catch(fail); event.target.value = ""; }}>
            <option value="">批量改状态</option>
            {Object.entries(bundle.labels.statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <select className="quiet" data-testid="batch-emotion" aria-label="批量改情绪" defaultValue="" onChange={(event) => { if (event.target.value) void batchFields({ emotion_key: event.target.value === "neutral" ? "" : event.target.value }, (card) => ({ emotion_key: card.emotion_key })).catch(fail); event.target.value = ""; }}>
            <option value="">批量改情绪</option>
            <option value="neutral">中性</option>
            {bundle.lexicon.emotions.map((item) => <option key={item.key} value={item.key}>{item.name}</option>)}
          </select>
          <select className="quiet" data-testid="batch-function" aria-label="批量改戏剧功能" defaultValue="" onChange={(event) => { if (event.target.value) void batchFields({ dramatic_function: event.target.value }, (card) => ({ dramatic_function: card.dramatic_function })).catch(fail); event.target.value = ""; }}>
            <option value="">批量改戏剧功能</option>
            {Object.entries(bundle.labels.functions).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <input className="field" style={{ maxWidth: 160 }} data-testid="batch-characters" aria-label="批量人物" placeholder="人物用顿号分隔" value={batchNames} onChange={(event) => setBatchNames(event.target.value)} />
          <button className="quiet" type="button" data-testid="batch-apply-characters" onClick={() => {
            const names = batchNames.split(/[、,，]/).map((item) => item.trim()).filter(Boolean);
            void batchFields({ characters: names }, (card) => ({ characters: [...card.characters] })).catch(fail);
          }}>人物应用到选中</button>
          <button className="quiet" type="button" data-testid="batch-hide" onClick={() => void batchPresence("hide").catch(fail)}>批量隐藏</button>
          <button className="quiet" type="button" data-testid="batch-trash" onClick={() => void batchPresence("trash").catch(fail)}>批量放进回收站</button>
          <button className="quiet" type="button" data-testid="batch-nudge" onClick={nudgeSelected}>选中右移</button>
        </div>
      ) : null}
      {hint ? <div className="banner" data-testid="canvas-hint">{hint}</div> : null}
      {view === "order" ? <div className="order-workspace">
        <div className="order-caption"><span>抓住卡片拖到另一场前后，松手保存场序</span><span>{version.locked ? "版本已锁定" : sorting ? "正在保存…" : shown.length + " 场"}</span></div>
        <div className="order-grid" aria-label="叙事顺序">
          {shown.map(node => {
            const card = node.data.card;
            const tone = emotionTone(card);
            const destination = dropSpot?.id === card.id ? (dropSpot.after ? " drop-after" : " drop-before") : "";
            return <article key={card.id} role="button" tabIndex={0}
              onPointerMove={tiltCard} onPointerLeave={resetTilt}
              aria-label={`第${card.index}场 ${card.title}`}
              aria-selected={sortSelection === card.id}
              data-testid="order-card" data-card-id={card.id}
              className={"order-card" + destination + (draggedId === card.id ? " lifted" : "")}
              style={{ "--emotion-tone": tone, borderTopColor: tone, opacity: card.hidden ? 0.55 : undefined } as CSSProperties}
              draggable={!version.locked && !sorting}
              onClick={() => setSortSelection(card.id)}
              onDoubleClick={() => onOpen(card.id)}
              onKeyDown={event => { if (event.key === "Enter") onOpen(card.id); }}
              onDragStart={event => {
                dragged.current = card.id; setDraggedId(card.id); setHint("");
                event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", card.id);
              }}
              onDragOver={event => {
                if (!dragged.current || dragged.current === card.id) return;
                event.preventDefault(); event.dataTransfer.dropEffect = "move";
                const box = event.currentTarget.getBoundingClientRect();
                setDropSpot({ id: card.id, after: event.clientX > box.left + box.width / 2 });
              }}
              onDragLeave={event => { if (!event.currentTarget.contains(event.relatedTarget as HTMLElement)) setDropSpot(null); }}
              onDrop={event => {
                event.preventDefault();
                const movingId = dragged.current;
                const box = event.currentTarget.getBoundingClientRect();
                const after = event.clientX > box.left + box.width / 2;
                dragged.current = ""; setDraggedId(""); setDropSpot(null);
                void reorder(movingId, card.id, after);
              }}
              onDragEnd={() => { dragged.current = ""; setDraggedId(""); setDropSpot(null); }}
            >
              <div className="order-meta"><span>场 {card.script_no || card.index}</span><span className="drag-grip" title="拖动调整场序">⠿</span></div>
              <strong>{card.title || "未命名场次"}</strong>
              <p>{card.logline || "尚未填写简介"}</p>
              <div className="order-footer"><span className="emotion-label"><i style={{ background: tone }} />{card.emotion_name}</span>
                <button type="button" draggable={false} onClick={event => { event.stopPropagation(); onOpen(card.id); }}>打开 ↗</button>
              </div>
              {dropSpot?.id === card.id ? <span className="drop-label">{dropSpot.after ? "插在本场之后" : "插在本场之前"}</span> : null}
            </article>;
          })}
        </div>
        {shown.length === 0 ? <p className="muted">当前筛选下没有场次。</p> : null}
      </div> : <div className="canvas-wrap">
      <ReactFlow
        style={{ width: "100%", height: "100%" }}
        nodes={shown}
        edges={[]}
        nodeTypes={nodeTypes}
        onNodesChange={onNodesChange}
        selectionOnDrag
        multiSelectionKeyCode={["Meta", "Control", "Shift"]}
        panOnDrag={[1, 2]}
        panOnScroll
        selectionMode={SelectionMode.Partial}
        minZoom={0.15}
        maxZoom={2}
        onNodeDragStart={(_event, _node, dragging) => {
          dragStart.current = dragging.map(boxOf);
          setGuides([]);
        }}
        onNodeDrag={(_event, node, dragging) => {
          setGuides(snapDragging(node, dragging).guides);
        }}
        onNodeDragStop={(_event, node, dragging) => {
          const next = snapDragging(node, dragging);
          setGuides([]);
          void savePositions(next.nodes, dragStart.current).catch(fail);
        }}
        onNodeDoubleClick={(_event, node) => onOpen(node.id)}
        onNodeContextMenu={(event, node) => {
          event.preventDefault();
          setNodes((current) => {
            if (current.some((item) => item.id === node.id && item.selected)) return current;
            return current.map((item) => ({ ...item, selected: item.id === node.id }));
          });
          setMenu({ x: Math.min(event.clientX, window.innerWidth - 200), y: Math.min(event.clientY, window.innerHeight - 220), cardId: node.id });
        }}
        onPaneClick={() => setMenu(null)}
        fitView
        proOptions={{ hideAttribution: true }}
      >
        <ViewportPortal>
          {guides.map((guide) => guide.orientation === "vertical" ? (
            <div key={`v-${guide.position}`} data-testid="align-guide" className="align-guide vertical" style={{ left: guide.position, top: guide.start, height: Math.max(1, guide.end - guide.start) }} />
          ) : (
            <div key={`h-${guide.position}`} data-testid="align-guide" className="align-guide horizontal" style={{ top: guide.position, left: guide.start, width: Math.max(1, guide.end - guide.start) }} />
          ))}
        </ViewportPortal>
        <Background />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable style={{ background: "var(--card)" }} />
      </ReactFlow>
      {menu && menuCard ? (
        <div className="context-menu" data-testid="card-menu" style={{ left: menu.x, top: menu.y }} role="menu" onClick={(event) => event.stopPropagation()} onContextMenu={(event) => event.preventDefault()}>
          <button type="button" data-testid="menu-open" onClick={() => { onOpen(menuCard.id); setMenu(null); }}>打开这场</button>
          <button type="button" data-testid="menu-hide" onClick={() => { actions.current.hide(menuCard.id); setMenu(null); }}> {menuCard.hidden ? "取消隐藏" : "隐藏这场"}</button>
          <button type="button" data-testid="menu-trash" onClick={() => { actions.current.trash(menuCard.id); setMenu(null); }}>放入回收站</button>
          <button type="button" data-testid="menu-copy" onClick={() => { void copyCard(menuCard.id).catch(fail); setMenu(null); }}>复制到后面</button>
          {selectedCards.length >= 2 ? <button type="button" data-testid="menu-batch-hide" onClick={() => { void batchPresence("hide").catch(fail); setMenu(null); }}>隐藏选中的 {selectedCards.length} 张</button> : null}
          {selectedCards.length >= 2 ? <button type="button" data-testid="menu-batch-nudge" onClick={() => { nudgeSelected(); setMenu(null); }}>选中一起右移</button> : null}
        </div>
      ) : null}
      <StreakNote cards={active} />
      </div>}
    </div>
  );
}

function StreakNote({ cards }: { cards: Card[] }) {
  let run = 1;
  let longest = 1;
  let name = "";
  for (let index = 1; index < cards.length; index += 1) {
    if (cards[index].emotion_key && cards[index].emotion_key === cards[index - 1].emotion_key) {
      run += 1;
      if (run > longest) {
        longest = run;
        name = cards[index].emotion_name;
      }
    } else run = 1;
  }
  if (longest < 4) return null;
  return <div className="banner" style={{ position: "absolute", bottom: 12, left: 16 }}>观察：连续 {longest} 场同为「{name}」。这只是提示，不代表节奏好坏。</div>;
}
