export type LocalClip = {
  clipId: string;
  cardId: string;
  versionId: string;
  revision: number;
  mode: "append" | "replace" | "note";
  mime: string;
  createdAt: number;
  complete: boolean;
  interrupted: boolean;
  confirmed: boolean;
};

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("storywall", 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains("chunks")) db.createObjectStore("chunks", { keyPath: ["clipId", "seq"] });
      if (!db.objectStoreNames.contains("clips")) db.createObjectStore("clips", { keyPath: "clipId" });
      if (!db.objectStoreNames.contains("outbox")) db.createObjectStore("outbox", { keyPath: "id" });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

function txDone(tx: IDBTransaction) {
  return new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
}

export async function putChunk(clipId: string, seq: number, blob: Blob) {
  const db = await openDb();
  const tx = db.transaction("chunks", "readwrite");
  tx.objectStore("chunks").put({ clipId, seq, blob });
  await txDone(tx);
  db.close();
}

export async function putClip(clip: LocalClip) {
  const db = await openDb();
  const tx = db.transaction("clips", "readwrite");
  tx.objectStore("clips").put(clip);
  await txDone(tx);
  db.close();
}

export async function readChunks(clipId: string) {
  const db = await openDb();
  const tx = db.transaction("chunks", "readonly");
  const request = tx.objectStore("chunks").getAll();
  const rows = await new Promise<{ clipId: string; seq: number; blob: Blob }[]>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result as { clipId: string; seq: number; blob: Blob }[]);
    request.onerror = () => reject(request.error);
  });
  db.close();
  return rows.filter((row) => row.clipId === clipId).sort((a, b) => a.seq - b.seq);
}

export async function listClips() {
  const db = await openDb();
  const tx = db.transaction("clips", "readonly");
  const request = tx.objectStore("clips").getAll();
  const rows = await new Promise<LocalClip[]>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result as LocalClip[]);
    request.onerror = () => reject(request.error);
  });
  db.close();
  return rows;
}

export async function deleteClipLocal(clipId: string) {
  const db = await openDb();
  const tx = db.transaction(["clips", "chunks"], "readwrite");
  tx.objectStore("clips").delete(clipId);
  const index = tx.objectStore("chunks").getAll();
  const rows = await new Promise<{ clipId: string; seq: number }[]>((resolve, reject) => {
    index.onsuccess = () => resolve(index.result as { clipId: string; seq: number }[]);
    index.onerror = () => reject(index.error);
  });
  for (const row of rows) {
    if (row.clipId === clipId) tx.objectStore("chunks").delete([clipId, row.seq]);
  }
  await txDone(tx);
  db.close();
}

export async function sha256Blob(blob: Blob) {
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

export async function queueOutbox(item: { id: string; path: string; method: string; body: unknown }) {
  const db = await openDb();
  const tx = db.transaction("outbox", "readwrite");
  tx.objectStore("outbox").put(item);
  await txDone(tx);
  db.close();
}

export async function readOutbox() {
  const db = await openDb();
  const request = db.transaction("outbox", "readonly").objectStore("outbox").getAll();
  const rows = await new Promise<{ id: string; path: string; method: string; body: unknown }[]>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  db.close();
  return rows;
}

export async function dropOutbox(id: string) {
  const db = await openDb();
  const tx = db.transaction("outbox", "readwrite");
  tx.objectStore("outbox").delete(id);
  await txDone(tx);
  db.close();
}

export async function clipByteSize(clipId: string) {
  const parts = await readChunks(clipId);
  return { chunks: parts.length, bytes: parts.reduce((sum, part) => sum + (part.blob?.size || 0), 0) };
}
