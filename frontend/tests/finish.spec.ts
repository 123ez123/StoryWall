import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";

const password = fs.readFileSync("/tmp/storywall-e2e-secret", "utf8").trim();
const tokens = new WeakMap<Page, string>();

function originFor(page: Page) {
  const base = String(test.info().project.use.baseURL || "http://127.0.0.1:47283");
  return new URL(page.url().startsWith("http") ? page.url() : base).origin;
}

async function call(page: Page, method: string, path: string, data?: unknown) {
  const headers: Record<string, string> = { origin: originFor(page) };
  const token = tokens.get(page);
  if (token && method !== "GET") headers["x-csrf-token"] = token;
  return page.request.fetch(path, { method, data, headers });
}

async function login(page: Page) {
  const response = await call(page, "POST", "/api/auth/login", { username: "editor", password });
  expect(response.ok()).toBeTruthy();
  tokens.set(page, (await response.json()).csrf_token);
  await page.goto("/");
}

async function setTitle(page: Page, value: string) {
  await page.getByTestId("title").click();
  await page.getByTestId("title").fill(value);
  const saved = page.waitForResponse((response) => response.url().includes("/api/cards/") && response.request().method() === "PATCH" && response.ok());
  await page.getByTestId("logline").click();
  await saved;
  await expect(page.getByTestId("title")).toHaveValue(value);
}

test.beforeEach(({}, testInfo) => {
  test.skip(testInfo.project.name !== "chromium", "收尾断言只在 Chromium 上跑，避免把假麦项目算进布局测试");
});

test("note, batch, and group undo then redo", async ({ page }) => {
  await login(page);
  await page.getByLabel("电影名称").fill("撤销补齐");
  await page.getByRole("button", { name: "新建项目" }).click();
  await setTitle(page, "第一场");
  await page.getByTestId("advance").click();
  await expect(page.locator(".rail button")).toHaveCount(2);
  await page.getByTestId("note-input").fill("剪辑先留着这场");
  await page.getByTestId("add-note").click();
  await expect(page.getByTestId("notes")).toContainText("剪辑先留着这场");
  await page.getByTestId("undo").click();
  await expect(page.getByTestId("notes")).not.toContainText("剪辑先留着这场");
  await page.getByTestId("redo").click();
  await expect(page.getByTestId("notes")).toContainText("剪辑先留着这场");
  const projectForNote = page.url().split("/p/")[1];
  const noted = await (await call(page, "GET", `/api/projects/${projectForNote}/bundle`)).json();
  const notedCard = noted.cards.find((card: { notes: { text: string }[] }) => card.notes.some((note) => note.text === "剪辑先留着这场"));
  const voice = await call(page, "POST", `/api/cards/${notedCard.id}/notes`, { revision: notedCard.revision, text: "口播先剪掉", source: "voice" });
  expect(voice.ok()).toBeTruthy();
  await expect(page.getByTestId("notes")).toContainText("口播先剪掉");
  await page.getByTestId("undo").click();
  await expect(page.getByTestId("notes")).not.toContainText("口播先剪掉");
  await page.getByTestId("redo").click();
  await expect(page.getByTestId("notes")).toContainText("口播先剪掉");

  await page.getByTestId("mode-canvas").click();
  const nodes = page.locator(".react-flow__node");
  await expect(nodes).toHaveCount(2);
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await expect(page.locator(".react-flow__node.selected")).toHaveCount(2);
  await page.getByTestId("batch-status").selectOption("confirmed");
  await expect.poll(async () => {
    const bundle = await (await call(page, "GET", `/api/projects/${page.url().split("/p/")[1]}/bundle`)).json();
    return bundle.cards.filter((card: { status: string; deleted_at: string | null }) => !card.deleted_at && card.status === "confirmed").length;
  }).toBe(2);
  await page.getByTestId("undo").click();
  await expect.poll(async () => {
    const bundle = await (await call(page, "GET", `/api/projects/${page.url().split("/p/")[1]}/bundle`)).json();
    return bundle.cards.filter((card: { status: string; deleted_at: string | null }) => !card.deleted_at && card.status === "confirmed").length;
  }).toBe(0);
  await page.getByTestId("redo").click();
  await expect.poll(async () => {
    const bundle = await (await call(page, "GET", `/api/projects/${page.url().split("/p/")[1]}/bundle`)).json();
    return bundle.cards.filter((card: { status: string; deleted_at: string | null }) => !card.deleted_at && card.status === "confirmed").length;
  }).toBe(2);

  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await expect(page.locator(".react-flow__node.selected")).toHaveCount(2);
  await page.getByTestId("group-selected").click();
  const projectId = page.url().split("/p/")[1];
  await expect.poll(async () => (await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json()).groups.length).toBeGreaterThan(0);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json()).groups.length).toBe(0);
  await page.getByTestId("redo").click();
  await expect.poll(async () => (await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json()).groups.length).toBeGreaterThan(0);
});

test("drag saves coordinates, refresh keeps them, undo and redo, order unchanged", async ({ page }) => {
  await login(page);
  await page.getByLabel("电影名称").fill("布局坐标");
  await page.getByRole("button", { name: "新建项目" }).click();
  await setTitle(page, "开场");
  await page.getByTestId("advance").click();
  await page.getByTestId("mode-canvas").click();
  const projectId = page.url().split("/p/")[1];
  const before = await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
  const first = before.cards.find((card: { title: string }) => card.title === "开场");
  const indexesBefore = before.cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string; index: number }) => [card.id, card.index]);
  const node = page.locator(".react-flow__node").first();
  const box = await node.boundingBox();
  expect(box).toBeTruthy();
  await page.mouse.move(box!.x + 40, box!.y + 30);
  await page.mouse.down();
  await page.mouse.move(box!.x + 220, box!.y + 120, { steps: 12 });
  await page.mouse.up();
  await expect.poll(async () => {
    const bundle = await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
    const card = bundle.cards.find((item: { id: string }) => item.id === first.id);
    return Math.abs(card.layout.x - first.layout.x) > 20;
  }).toBeTruthy();
  const moved = await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
  const movedCard = moved.cards.find((item: { id: string }) => item.id === first.id);
  const indexesMoved = moved.cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string; index: number }) => [card.id, card.index]);
  expect(indexesMoved).toEqual(indexesBefore);
  await page.getByTestId("undo").click();
  await expect.poll(async () => {
    const bundle = await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
    return bundle.cards.find((item: { id: string }) => item.id === first.id).layout.x;
  }).toBe(first.layout.x);
  await page.getByTestId("redo").click();
  await expect.poll(async () => {
    const bundle = await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
    return bundle.cards.find((item: { id: string }) => item.id === first.id).layout.x;
  }).toBe(movedCard.layout.x);
  await page.reload();
  await page.getByTestId("mode-canvas").click();
  const reloaded = await (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
  const reloadedCard = reloaded.cards.find((item: { id: string }) => item.id === first.id);
  expect(reloadedCard.layout.x).toBe(movedCard.layout.x);
  expect(reloadedCard.layout.y).toBe(movedCard.layout.y);
  expect(reloadedCard.layout.w).toBe(movedCard.layout.w);
  expect(reloadedCard.layout.h).toBe(movedCard.layout.h);
});

test("undo refuses to overwrite a newer edit from another context", async ({ browser }) => {
  const firstContext = await browser.newContext();
  const secondContext = await browser.newContext();
  const first = await firstContext.newPage();
  const second = await secondContext.newPage();
  await login(first);
  await login(second);
  await first.getByLabel("电影名称").fill("撤销冲突");
  await first.getByRole("button", { name: "新建项目" }).click();
  await setTitle(first, "甲先保存");
  await expect(first.getByTestId("title")).toBeVisible();
  const url = first.url();
  await second.goto(url);
  await expect(second.getByTestId("title")).toHaveValue("甲先保存");
  await setTitle(second, "乙后写入");
  await first.getByTestId("undo").click();
  await expect(first.getByTestId("undo-note")).toContainText("没有写入");
  const bundle = await (await call(second, "GET", `/api/projects/${url.split("/p/")[1]}/bundle`)).json();
  expect(bundle.cards[0].title).toBe("乙后写入");
  await firstContext.close();
  await secondContext.close();
});

test("thirty seconds of canvas interaction frames", async ({ page }) => {
  test.setTimeout(180000);
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "三十秒性能" })).json();
  let bundle = await (await call(page, "GET", `/api/projects/${created.project_id}/bundle`)).json();
  const versionId = bundle.versions[0].id;
  let current = bundle.cards[0].id;
  await call(page, "PATCH", `/api/cards/${current}`, { revision: bundle.cards[0].revision, fields: { title: "合成场 1" } });
  for (let index = 2; index <= 100; index += 1) {
    bundle = await (await call(page, "GET", `/api/projects/${created.project_id}/bundle`)).json();
    const response = await call(page, "POST", `/api/versions/${versionId}/cards`, {
      after_card_id: current,
      order_revision: bundle.versions[0].order_revision,
    });
    const card = await response.json();
    current = card.id;
    if (index % 10 === 0) await call(page, "PATCH", `/api/cards/${current}`, { revision: card.revision, fields: { title: `合成场 ${index}`, status: index % 20 === 0 ? "confirmed" : "draft" } });
  }
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  await expect(page.locator(".react-flow__node").first()).toBeVisible();
  await page.evaluate(() => {
    const target = window as unknown as { __samples: number[]; __raf: number; __long: { duration: number }[]; __t0: number };
    target.__samples = [];
    target.__long = [];
    target.__t0 = performance.now();
    let last = performance.now();
    try {
      const observer = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) target.__long.push({ duration: entry.duration });
      });
      observer.observe({ type: "longtask", buffered: true });
    } catch { /* longtask may be unavailable */ }
    const step = (now: number) => {
      target.__samples.push(now - last);
      last = now;
      target.__raf = requestAnimationFrame(step);
    };
    target.__raf = requestAnimationFrame(step);
  });
  const started = Date.now();
  let turn = 0;
  while (Date.now() - started < 32000) {
    const nodes = page.locator(".react-flow__node");
    const count = await nodes.count();
    if (count > 0) {
    const node = nodes.nth(turn % count);
    const box = await node.boundingBox({ timeout: 2000 }).catch(() => null);
    if (box) {
      await page.mouse.move(box.x + 16, box.y + 16);
      await page.mouse.down();
      await page.mouse.move(box.x + 90, box.y + 36, { steps: 5 });
      await page.mouse.up();
    }
    }
    await page.mouse.move(640, 480);
    await page.mouse.wheel(turn % 2 === 0 ? 180 : -180, turn % 2 === 0 ? -240 : 240);
    if (turn % 4 === 0) await page.getByLabel("按状态筛选").selectOption({ index: turn % 8 === 0 ? 1 : 0 });
    turn += 1;
  }
  const elapsed = Date.now() - started;
  const raw = await page.evaluate(() => {
    const target = window as unknown as { __samples: number[]; __raf: number; __long: { duration: number }[]; __t0: number };
    cancelAnimationFrame(target.__raf);
    return { samples: target.__samples, long: target.__long, span: performance.now() - target.__t0 };
  });
  const frames = raw.samples.slice(1).filter((ms) => ms > 0 && ms < 5000).sort((a, b) => a - b);
  const pick = (q: number) => frames[Math.min(frames.length - 1, Math.floor(frames.length * q))] ?? 0;
  const summary = {
    method: "Chromium on this Linux VM. rAF deltas collected during at least 30s of repeated card drags, wheel pan/zoom, and status filter changes. Not a Mac or Windows measurement.",
    wall_ms: elapsed,
    raf_span_ms: raw.span,
    sample_count: frames.length,
    p50_frame_ms: pick(0.5),
    p95_frame_ms: pick(0.95),
    max_frame_ms: frames[frames.length - 1] ?? 0,
    long_task_count: raw.long.length,
    long_task_max_ms: raw.long.reduce((max, item) => Math.max(max, item.duration), 0),
    turns: turn,
    raw_frame_ms: frames,
  };
  fs.mkdirSync("/tmp/storywall-logs", { recursive: true });
  fs.writeFileSync("/tmp/storywall-logs/canvas-30s.json", JSON.stringify(summary));
  expect(summary.wall_ms).toBeGreaterThanOrEqual(30000);
  expect(summary.sample_count).toBeGreaterThan(100);
});
