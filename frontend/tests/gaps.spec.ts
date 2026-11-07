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

async function bundleOf(page: Page, projectId: string) {
  return (await call(page, "GET", `/api/projects/${projectId}/bundle`)).json();
}

test.beforeEach(({}, testInfo) => {
  test.skip(testInfo.project.name !== "chromium", "画布缺口只在 Chromium 上断言");
});

test("copy undo removes only the new card and redo brings that same card back", async ({ page }) => {
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "复制一场" })).json();
  const bundle = await bundleOf(page, created.project_id);
  const source = bundle.cards[0];
  await call(page, "PATCH", `/api/cards/${source.id}`, { revision: source.revision, fields: { title: "原句" } });
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("copy-card").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).length).toBe(2);
  const copied = await bundleOf(page, created.project_id);
  const clone = copied.cards.find((card: { id: string; deleted_at: string | null }) => card.id !== source.id && !card.deleted_at);
  expect(copied.cards.find((card: { id: string }) => card.id === source.id).title).toBe("原句");
  expect(clone.title).toBe("原句");
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string }) => card.id)).toEqual([source.id]);
  await page.getByTestId("redo").click();
  await expect.poll(async () => {
    const cards = (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at);
    return cards.some((card: { id: string }) => card.id === clone.id) && cards.some((card: { id: string }) => card.id === source.id);
  }).toBeTruthy();
});

test("dragging near another card snaps to its edge and can be undone", async ({ page }) => {
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "吸附参考线" })).json();
  let bundle = await bundleOf(page, created.project_id);
  const versionId = bundle.versions[0].id;
  const first = bundle.cards[0];
  await call(page, "PATCH", `/api/cards/${first.id}`, { revision: first.revision, fields: { title: "基准" } });
  bundle = await bundleOf(page, created.project_id);
  const second = await (await call(page, "POST", `/api/versions/${versionId}/cards`, { after_card_id: first.id, order_revision: bundle.versions[0].order_revision })).json();
  await call(page, "PATCH", `/api/cards/${second.id}`, { revision: second.revision, fields: { title: "被吸过去" } });
  bundle = await bundleOf(page, created.project_id);
  await call(page, "POST", `/api/versions/${versionId}/layout`, {
    layout_revision: bundle.versions[0].layout_revision,
    items: [
      { id: first.id, x: 80, y: 80, w: 280, h: 188 },
      { id: second.id, x: 140, y: 90, w: 280, h: 188 },
    ],
  });
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  const indexes = (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string; index: number }) => [card.id, card.index]);
  const anchor = page.locator(".react-flow__node", { hasText: "基准" });
  const moving = page.locator(".react-flow__node", { hasText: "被吸过去" });
  const anchorBox = await anchor.boundingBox();
  const movingBox = await moving.boundingBox();
  expect(anchorBox && movingBox).toBeTruthy();
  const placed = await bundleOf(page, created.project_id);
  const anchorLayout = placed.cards.find((card: { id: string }) => card.id === first.id).layout;
  const movingLayout = placed.cards.find((card: { id: string }) => card.id === second.id).layout;
  const screenGap = movingBox!.x - anchorBox!.x;
  await page.mouse.move(movingBox!.x + 40, movingBox!.y + 40);
  await page.mouse.down();
  await page.mouse.move(movingBox!.x + 40 - (screenGap - 4), movingBox!.y + 36, { steps: 10 });
  await expect(page.locator(".align-guide.vertical")).toBeVisible();
  await page.mouse.up();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.find((card: { id: string }) => card.id === second.id).layout.x).toBe(anchorLayout.x);
  const snapped = await bundleOf(page, created.project_id);
  expect(snapped.cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string; index: number }) => [card.id, card.index])).toEqual(indexes);
  expect(snapped.cards.find((card: { id: string }) => card.id === first.id).layout.x).toBe(anchorLayout.x);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.find((card: { id: string }) => card.id === second.id).layout.x).toBe(movingLayout.x);
});

test("character filter shows only the tagged scenes", async ({ page }) => {
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "人物线" })).json();
  let bundle = await bundleOf(page, created.project_id);
  const versionId = bundle.versions[0].id;
  const first = bundle.cards[0];
  await call(page, "PATCH", `/api/cards/${first.id}`, { revision: first.revision, fields: { title: "林剪这场", characters: ["林剪"] } });
  bundle = await bundleOf(page, created.project_id);
  const second = await (await call(page, "POST", `/api/versions/${versionId}/cards`, { after_card_id: first.id, order_revision: bundle.versions[0].order_revision })).json();
  await call(page, "PATCH", `/api/cards/${second.id}`, { revision: second.revision, fields: { title: "没有这个人" } });
  bundle = await bundleOf(page, created.project_id);
  const third = await (await call(page, "POST", `/api/versions/${versionId}/cards`, { after_card_id: second.id, order_revision: bundle.versions[0].order_revision })).json();
  await call(page, "PATCH", `/api/cards/${third.id}`, { revision: third.revision, fields: { title: "林剪再来", characters: ["林剪", "录音师"] } });
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  await expect(page.locator(".react-flow__node")).toHaveCount(3);
  await expect(page.getByTestId("canvas-count")).toHaveText("显示 3 / 共 3");
  await page.getByTestId("character-filter").selectOption("林剪");
  await expect(page.locator(".react-flow__node")).toHaveCount(2);
  await expect(page.getByTestId("canvas-count")).toHaveText("显示 2 / 共 3");
  const visible = (await page.locator(".react-flow__node").allTextContents()).join("\n");
  expect(visible).toContain("林剪这场");
  expect(visible).toContain("林剪再来");
  expect(visible).not.toContain("没有这个人");
  const fresh = await bundleOf(page, created.project_id);
  expect(fresh.cards.filter((card: { deleted_at: string | null }) => !card.deleted_at)).toHaveLength(3);
});

test("resize keeps width after refresh and undo restores it without changing order", async ({ page }) => {
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "卡片尺寸" })).json();
  let bundle = await bundleOf(page, created.project_id);
  const card = bundle.cards[0];
  await call(page, "PATCH", `/api/cards/${card.id}`, { revision: card.revision, fields: { title: "可拉伸" } });
  bundle = await bundleOf(page, created.project_id);
  const second = await (await call(page, "POST", `/api/versions/${bundle.versions[0].id}/cards`, { after_card_id: card.id, order_revision: bundle.versions[0].order_revision })).json();
  await call(page, "PATCH", `/api/cards/${second.id}`, { revision: second.revision, fields: { title: "顺序不变" } });
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  const before = await bundleOf(page, created.project_id);
  const target = before.cards.find((item: { id: string }) => item.id === card.id);
  const indexes = before.cards.filter((item: { deleted_at: string | null }) => !item.deleted_at).map((item: { id: string; index: number }) => [item.id, item.index]);
  const node = page.locator(".react-flow__node").first();
  await node.click();
  const handle = node.locator(".story-resize");
  await expect(handle).toBeVisible();
  const box = await handle.boundingBox();
  expect(box).toBeTruthy();
  await page.mouse.move(box!.x + box!.width / 2, box!.y + box!.height / 2);
  await page.mouse.down();
  await page.mouse.move(box!.x + 120, box!.y + 70, { steps: 8 });
  await page.mouse.up();
  await expect.poll(async () => {
    const current = await bundleOf(page, created.project_id);
    return current.cards.find((item: { id: string }) => item.id === card.id).layout.w;
  }).toBeGreaterThan(target.layout.w + 20);
  const grown = await bundleOf(page, created.project_id);
  const grownCard = grown.cards.find((item: { id: string }) => item.id === card.id);
  expect(grown.cards.filter((item: { deleted_at: string | null }) => !item.deleted_at).map((item: { id: string; index: number }) => [item.id, item.index])).toEqual(indexes);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.find((item: { id: string }) => item.id === card.id).layout.w).toBe(target.layout.w);
  await page.getByTestId("redo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.find((item: { id: string }) => item.id === card.id).layout.w).toBe(grownCard.layout.w);
  await page.reload();
  await page.getByTestId("mode-canvas").click();
  const reloaded = await bundleOf(page, created.project_id);
  const reloadedCard = reloaded.cards.find((item: { id: string }) => item.id === card.id);
  expect(reloadedCard.layout.w).toBe(grownCard.layout.w);
  expect(reloadedCard.layout.h).toBe(grownCard.layout.h);
});

test("context menu hides a card and the hover tool opens it", async ({ page }) => {
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "右键菜单" })).json();
  const bundle = await bundleOf(page, created.project_id);
  await call(page, "PATCH", `/api/cards/${bundle.cards[0].id}`, { revision: bundle.cards[0].revision, fields: { title: "菜单这场" } });
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  const node = page.locator(".react-flow__node").first();
  await node.click({ button: "right" });
  await page.getByTestId("menu-hide").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards[0].hidden).toBe(true);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards[0].hidden).toBe(false);
  await node.click();
  await page.getByTestId("node-open").click();
  await expect(page.getByTestId("title")).toHaveValue("菜单这场");
});

test("batch edits emotion, people, layout and hide, then undo", async ({ page }) => {
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "批量界面" })).json();
  let bundle = await bundleOf(page, created.project_id);
  const versionId = bundle.versions[0].id;
  const first = bundle.cards[0];
  await call(page, "PATCH", `/api/cards/${first.id}`, { revision: first.revision, fields: { title: "第一张" } });
  bundle = await bundleOf(page, created.project_id);
  const second = await (await call(page, "POST", `/api/versions/${versionId}/cards`, { after_card_id: first.id, order_revision: bundle.versions[0].order_revision })).json();
  await call(page, "PATCH", `/api/cards/${second.id}`, { revision: second.revision, fields: { title: "第二张" } });
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  const nodes = page.locator(".react-flow__node");
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await expect(page.getByTestId("batch-bar")).toBeVisible();
  const indexes = (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string; index: number }) => [card.id, card.index]);
  await page.getByTestId("batch-emotion").selectOption("joy");
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { emotion_key: string; deleted_at: string | null }) => !card.deleted_at && card.emotion_key === "joy").length).toBe(2);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { emotion_key: string; deleted_at: string | null }) => !card.deleted_at && card.emotion_key === "joy").length).toBe(0);
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await page.getByTestId("batch-function").selectOption("turn");
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { dramatic_function: string; deleted_at: string | null }) => !card.deleted_at && card.dramatic_function === "turn").length).toBe(2);
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await page.getByTestId("batch-characters").fill("林剪");
  await page.getByTestId("batch-apply-characters").click();
  await expect.poll(async () => {
    const cards = (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at);
    return cards.every((card: { dramatic_function: string; characters: string[] }) => card.dramatic_function === "turn" && card.characters.includes("林剪"));
  }).toBeTruthy();
  const beforeMove = await bundleOf(page, created.project_id);
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await page.getByTestId("batch-nudge").click();
  await expect.poll(async () => {
    const current = await bundleOf(page, created.project_id);
    return current.cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).every((card: { id: string; layout: { x: number } }) => {
      const previous = beforeMove.cards.find((item: { id: string }) => item.id === card.id);
      return card.layout.x === previous.layout.x + 48;
    });
  }).toBeTruthy();
  const moved = await bundleOf(page, created.project_id);
  expect(moved.cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).map((card: { id: string; index: number }) => [card.id, card.index])).toEqual(indexes);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.find((card: { id: string }) => card.id === first.id).layout.x).toBe(beforeMove.cards.find((card: { id: string }) => card.id === first.id).layout.x);
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await page.getByTestId("batch-hide").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { hidden: boolean; deleted_at: string | null }) => !card.deleted_at && card.hidden).length).toBe(2);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { hidden: boolean; deleted_at: string | null }) => !card.deleted_at && card.hidden).length).toBe(0);
  await nodes.nth(0).click();
  await nodes.nth(1).click({ modifiers: ["Shift"] });
  await page.getByTestId("batch-trash").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => card.deleted_at).length).toBe(2);
  await page.getByTestId("undo").click();
  await expect.poll(async () => (await bundleOf(page, created.project_id)).cards.filter((card: { deleted_at: string | null }) => !card.deleted_at).length).toBe(2);
});
