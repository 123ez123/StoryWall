import { api } from "./api.ts";
import { ApiError } from "./types.ts";

type Command = { label: string; undo: () => Promise<void>; redo: () => Promise<void> };
const undoStack: Command[] = [];
const redoStack: Command[] = [];

export function undoDepth() {
  return undoStack.length;
}

export function pushCommand(command: Command) {
  undoStack.push(command);
  if (undoStack.length > 100) undoStack.shift();
  redoStack.length = 0;
}

export async function undoLast() {
  const command = undoStack.pop();
  if (!command) return false;
  try {
    await command.undo();
    redoStack.push(command);
    return true;
  } catch (error) {
    undoStack.push(command);
    throw error;
  }
}

export async function redoLast() {
  const command = redoStack.pop();
  if (!command) return false;
  try {
    await command.redo();
    undoStack.push(command);
    return true;
  } catch (error) {
    redoStack.push(command);
    throw error;
  }
}

async function send(path: string, method: string, body: unknown) {
  try {
    return await api<Record<string, unknown>>(path, { method, body: JSON.stringify(body) });
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) {
      throw new ApiError(409, "revision_conflict", "这一步没有写入。内容已经在别处更新，不会用旧操作覆盖。");
    }
    throw error;
  }
}

export function rememberFields(cardId: string, revisionAfter: number, before: Record<string, unknown>, after: Record<string, unknown>) {
  let undoRevision = revisionAfter;
  let redoRevision = revisionAfter;
  pushCommand({
    label: "文字",
    undo: async () => {
      const updated = await send(`/api/cards/${cardId}`, "PATCH", { revision: undoRevision, fields: before });
      redoRevision = Number(updated.revision);
    },
    redo: async () => {
      const updated = await send(`/api/cards/${cardId}`, "PATCH", { revision: redoRevision, fields: after });
      undoRevision = Number(updated.revision);
    },
  });
}

export function rememberHide(cardId: string, revisionAfter: number, hidden: boolean) {
  let undoRevision = revisionAfter;
  let redoRevision = revisionAfter;
  pushCommand({
    label: "隐藏",
    undo: async () => {
      const updated = await send(`/api/cards/${cardId}/${hidden ? "unhide" : "hide"}`, "POST", { revision: undoRevision });
      redoRevision = Number(updated.revision);
    },
    redo: async () => {
      const updated = await send(`/api/cards/${cardId}/${hidden ? "hide" : "unhide"}`, "POST", { revision: redoRevision });
      undoRevision = Number(updated.revision);
    },
  });
}

export function rememberTrash(cardId: string, revisionAfter: number, orderRevisionAfter: number) {
  let cardRevision = revisionAfter;
  let orderRevision = orderRevisionAfter;
  pushCommand({
    label: "回收站",
    undo: async () => {
      const updated = await send(`/api/cards/${cardId}/restore`, "POST", { order_revision: orderRevision });
      cardRevision = Number(updated.revision);
      orderRevision = Number(updated.order_revision);
    },
    redo: async () => {
      const updated = await send(`/api/cards/${cardId}/trash`, "POST", { revision: cardRevision, order_revision: orderRevision });
      cardRevision = Number(updated.revision);
      orderRevision = Number(updated.order_revision);
    },
  });
}

export function rememberCopy(newCardId: string, revisionAfter: number, orderRevisionAfter: number) {
  let cardRevision = revisionAfter;
  let orderRevision = orderRevisionAfter;
  pushCommand({
    label: "复制",
    undo: async () => {
      const updated = await send(`/api/cards/${newCardId}/trash`, "POST", { revision: cardRevision, order_revision: orderRevision });
      cardRevision = Number(updated.revision);
      orderRevision = Number(updated.order_revision);
    },
    redo: async () => {
      const updated = await send(`/api/cards/${newCardId}/restore`, "POST", { order_revision: orderRevision });
      cardRevision = Number(updated.revision);
      orderRevision = Number(updated.order_revision);
    },
  });
}

export function rememberReorder(versionId: string, cardId: string, previousAfter: string | null, nextAfter: string | null, orderRevisionAfter: number) {
  let undoOrder = orderRevisionAfter;
  let redoOrder = orderRevisionAfter;
  pushCommand({
    label: "顺序",
    undo: async () => {
      const updated = await send(`/api/versions/${versionId}/reorder`, "POST", { card_id: cardId, after_card_id: previousAfter, order_revision: undoOrder });
      redoOrder = Number(updated.order_revision);
    },
    redo: async () => {
      const updated = await send(`/api/versions/${versionId}/reorder`, "POST", { card_id: cardId, after_card_id: nextAfter, order_revision: redoOrder });
      undoOrder = Number(updated.order_revision);
    },
  });
}

export function rememberTranscript(cardId: string, transcriptId: string, before: string, after: string, revisionAfter: number) {
  let revision = revisionAfter;
  pushCommand({
    label: "转写",
    undo: async () => {
      const updated = await send(`/api/cards/${cardId}/transcripts/${transcriptId}`, "PUT", { revision, text: before });
      revision = Number(updated.revision);
    },
    redo: async () => {
      const updated = await send(`/api/cards/${cardId}/transcripts/${transcriptId}`, "PUT", { revision, text: after });
      revision = Number(updated.revision);
    },
  });
}

export function rememberNoteRemoved(cardId: string, noteId: string, text: string, source: string, cardRevisionAfter: number) {
  let id = noteId;
  let revision = cardRevisionAfter;
  pushCommand({
    label: "删除备注",
    undo: async () => {
      const updated = await send(`/api/cards/${cardId}/notes`, "POST", { revision, text, source });
      id = String(updated.id);
      revision = Number(updated.card_revision);
    },
    redo: async () => {
      const updated = await send(`/api/notes/${id}?revision=${revision}`, "DELETE", {});
      revision = Number(updated.card_revision);
    },
  });
}

export function rememberNote(cardId: string, noteId: string, text: string, source: string, cardRevisionAfter: number) {
  let id = noteId;
  let revision = cardRevisionAfter;
  pushCommand({
    label: source === "voice" ? "语音备注" : "备注",
    undo: async () => {
      const updated = await send(`/api/notes/${id}?revision=${revision}`, "DELETE", {});
      revision = Number(updated.card_revision);
    },
    redo: async () => {
      const updated = await send(`/api/cards/${cardId}/notes`, "POST", { revision, text, source });
      id = String(updated.id);
      revision = Number(updated.card_revision);
    },
  });
}

export function rememberBatch(versionId: string, orderRevisionAfter: number, rows: { id: string; revision: number; before: Record<string, unknown>; after: Record<string, unknown> }[]) {
  let orderRevision = orderRevisionAfter;
  let current = rows.map((row) => ({ ...row }));
  pushCommand({
    label: "批量",
    undo: async () => {
      const updated = await send(`/api/versions/${versionId}/batch`, "POST", {
        order_revision: orderRevision,
        op: "set_each",
        cards: current.map((row) => ({ id: row.id, revision: row.revision, fields: row.before })),
      });
      orderRevision = Number(updated.order_revision);
      const next = new Map((updated.cards as { id: string; revision: number }[]).map((row) => [row.id, row.revision]));
      current = current.map((row) => ({ ...row, revision: next.get(row.id) ?? row.revision }));
    },
    redo: async () => {
      const updated = await send(`/api/versions/${versionId}/batch`, "POST", {
        order_revision: orderRevision,
        op: "set_each",
        cards: current.map((row) => ({ id: row.id, revision: row.revision, fields: row.after })),
      });
      orderRevision = Number(updated.order_revision);
      const next = new Map((updated.cards as { id: string; revision: number }[]).map((row) => [row.id, row.revision]));
      current = current.map((row) => ({ ...row, revision: next.get(row.id) ?? row.revision }));
    },
  });
}

export function rememberGroup(
  versionId: string,
  group: { id: string; name: string; x: number; y: number; w: number; h: number },
  layoutRevisionAfter: number,
  items: { id: string; x: number; y: number; w: number; h: number }[],
) {
  let groupId = group.id;
  let layoutRevision = layoutRevisionAfter;
  pushCommand({
    label: "分组",
    undo: async () => {
      const updated = await send(`/api/groups/${groupId}?layout_revision=${layoutRevision}`, "DELETE", {});
      layoutRevision = Number(updated.layout_revision);
    },
    redo: async () => {
      const created = await send(`/api/versions/${versionId}/groups`, "POST", {
        name: group.name, x: group.x, y: group.y, w: group.w, h: group.h, layout_revision: layoutRevision,
      });
      groupId = String(created.id);
      const assigned = await send(`/api/versions/${versionId}/layout`, "POST", {
        layout_revision: Number(created.layout_revision),
        items: items.map((item) => ({ ...item, group_id: groupId })),
      });
      layoutRevision = Number(assigned.layout_revision);
    },
  });
}

export function rememberBatchOp(versionId: string, orderRevisionAfter: number, rows: { id: string; revision: number }[], op: "hide" | "trash") {
  let orderRevision = orderRevisionAfter;
  let current = rows.map((row) => ({ ...row }));
  const undoOp = op === "hide" ? "unhide" : "restore";
  pushCommand({
    label: op === "hide" ? "批量隐藏" : "批量回收站",
    undo: async () => {
      const updated = await send(`/api/versions/${versionId}/batch`, "POST", {
        order_revision: orderRevision,
        op: undoOp,
        cards: current.map((row) => ({ id: row.id, revision: row.revision })),
      });
      orderRevision = Number(updated.order_revision);
      const next = new Map((updated.cards as { id: string; revision: number }[]).map((row) => [row.id, row.revision]));
      current = current.map((row) => ({ ...row, revision: next.get(row.id) ?? row.revision }));
    },
    redo: async () => {
      const updated = await send(`/api/versions/${versionId}/batch`, "POST", {
        order_revision: orderRevision,
        op,
        cards: current.map((row) => ({ id: row.id, revision: row.revision })),
      });
      orderRevision = Number(updated.order_revision);
      const next = new Map((updated.cards as { id: string; revision: number }[]).map((row) => [row.id, row.revision]));
      current = current.map((row) => ({ ...row, revision: next.get(row.id) ?? row.revision }));
    },
  });
}

export function rememberLayout(versionId: string, layoutRevisionAfter: number, before: { id: string; x: number; y: number; w: number; h: number }[], after: { id: string; x: number; y: number; w: number; h: number }[]) {
  let undoRevision = layoutRevisionAfter;
  let redoRevision = layoutRevisionAfter;
  pushCommand({
    label: "布局",
    undo: async () => {
      const updated = await send(`/api/versions/${versionId}/layout`, "POST", { layout_revision: undoRevision, items: before });
      redoRevision = Number(updated.layout_revision);
    },
    redo: async () => {
      const updated = await send(`/api/versions/${versionId}/layout`, "POST", { layout_revision: redoRevision, items: after });
      undoRevision = Number(updated.layout_revision);
    },
  });
}
