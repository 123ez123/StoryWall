import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";

const password = fs.readFileSync("/tmp/storywall-e2e-secret", "utf8").trim();
const shots = "/opt/cursor/artifacts";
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

async function setTitle(page: Page, value: string) {
  await page.getByTestId("title").click();
  await page.getByTestId("title").fill(value);
  const saved = page.waitForResponse((response) => response.url().includes("/api/cards/") && response.request().method() === "PATCH" && response.ok());
  await page.getByTestId("logline").click();
  await saved;
  await expect(page.getByTestId("title")).toHaveValue(value);
}

async function login(page: Page) {
  const response = await call(page, "POST", "/api/auth/login", { username: "editor", password });
  expect(response.ok()).toBeTruthy();
  tokens.set(page, (await response.json()).csrf_token);
  await page.goto("/");
}

test("main workflow: edit, undo, hide, version difference", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name === "chromium-simulated-mic");
  await login(page);
  const decided = await page.evaluate(() => {
    const decide = (window as unknown as { __storywallDecide?: (event: object) => string }).__storywallDecide;
    if (!decide) return "missing";
    const base = { repeat: false, recording: false, inField: true, captureMode: true, hotkey: "F8", code: "Enter", altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, type: "keydown" };
    return {
      composing: decide({ ...base, composing: true, key: "Enter" }),
      fieldEnter: decide({ ...base, composing: false, key: "Enter" }),
      command: decide({ ...base, composing: false, key: "Enter", ctrlKey: true }),
    };
  });
  expect(decided).toEqual({ composing: "ignore", fieldEnter: "newline", command: "advance" });

  await page.getByLabel("电影名称").fill(`合成试片 ${testInfo.project.name}`);
  await page.getByRole("button", { name: "新建项目" }).click();
  await setTitle(page, "甲版原句");
  await setTitle(page, "暂时改成乙");
  await page.getByTestId("undo").click();
  await expect(page.getByTestId("title")).toHaveValue("甲版原句");
  if (testInfo.project.name === "chromium") await page.screenshot({ path: `${shots}/capture-readable.png` });

  await page.getByTestId("advance").click();
  await expect(page.locator(".rail button")).toHaveCount(2);
  await page.getByTestId("hide-card").click();
  await expect(page.getByTestId("hidden-flag")).toBeVisible();
  if (testInfo.project.name === "chromium") await page.screenshot({ path: `${shots}/hide-result.png` });

  await page.getByTestId("copy-version").click();
  await expect(page.getByTestId("version-select")).toContainText("B 版");
  await page.getByTestId("version-select").selectOption({ label: "B 版" });
  await expect(page.getByTestId("title")).toBeVisible();
  await setTitle(page, "乙版改过");
  await page.getByRole("link", { name: "比较" }).click();
  await expect(page.getByText("不同").first()).toBeVisible();
  await expect(page.getByText("乙版改过").first()).toBeVisible();
  await expect(page.getByText("甲版原句").first()).toBeVisible();
  if (testInfo.project.name === "chromium") await page.screenshot({ path: `${shots}/version-diff.png` });
});

test("two contexts keep the local draft on conflict", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "chromium");
  const firstContext = await browser.newContext();
  const secondContext = await browser.newContext();
  const first = await firstContext.newPage();
  const second = await secondContext.newPage();
  await login(first);
  await login(second);
  await first.getByLabel("电影名称").fill("并发编辑");
  await first.getByRole("button", { name: "新建项目" }).click();
  await expect(first.getByTestId("title")).toBeVisible();
  const url = first.url();
  await second.goto(url);
  await expect(second.getByTestId("title")).toBeVisible();
  await setTitle(first, "服务器这句");
  await second.getByTestId("title").click();
  await second.getByTestId("title").fill("本地草稿");
  await second.getByTestId("logline").click();
  await expect(second.getByTestId("conflict-dialog")).toBeVisible();
  await expect(second.getByTestId("conflict-dialog")).toContainText("服务器这句");
  await expect(second.getByTestId("conflict-dialog")).toContainText("本地草稿");
  await second.getByRole("button", { name: "先留着草稿" }).click();
  await expect(second.getByTestId("title")).toHaveValue("本地草稿");
  const projectId = url.split("/p/")[1];
  const bundle = await (await call(first, "GET", `/api/projects/${projectId}/bundle`)).json();
  expect(bundle.cards[0].title).toBe("服务器这句");
  await firstContext.close();
  await secondContext.close();
});

test("100 card interaction frame sample", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "chromium");
  await login(page);
  const created = await (await call(page, "POST", "/api/projects", { name: "百张卡" })).json();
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
    await call(page, "PATCH", `/api/cards/${current}`, { revision: card.revision, fields: { title: `合成场 ${index}` } });
  }
  await page.goto(`/p/${created.project_id}`);
  await page.getByTestId("mode-canvas").click();
  await expect(page.locator(".react-flow__node").first()).toBeVisible();
  await page.evaluate(() => {
    const target = window as unknown as { __samples: number[]; __raf: number };
    target.__samples = [];
    let last = performance.now();
    const step = (now: number) => {
      target.__samples.push(now - last);
      last = now;
      target.__raf = requestAnimationFrame(step);
    };
    target.__raf = requestAnimationFrame(step);
  });
  const node = page.locator(".react-flow__node").first();
  const box = await node.boundingBox();
  expect(box).toBeTruthy();
  await page.mouse.move(box!.x + 20, box!.y + 24);
  await page.mouse.down();
  for (let step = 0; step < 24; step += 1) {
    await page.mouse.move(box!.x + 20 + step * 12, box!.y + 24 + (step % 4) * 6);
  }
  await page.mouse.up();
  await page.mouse.wheel(0, -400);
  await page.mouse.wheel(0, 400);
  await page.getByLabel("按情绪筛选").selectOption({ index: 0 });
  const raw = await page.evaluate(() => {
    const target = window as unknown as { __samples: number[]; __raf: number };
    cancelAnimationFrame(target.__raf);
    return target.__samples;
  });
  const fps = raw.slice(1).map((ms) => 1000 / Math.max(ms, 0.1)).sort((a, b) => a - b);
  const summary = {
    method: "requestAnimationFrame deltas while Playwright dragged a card, wheeled the zoom, and touched the emotion filter",
    samples: raw.length,
    median_fps: fps[Math.floor(fps.length / 2)] || 0,
    p5_fps: fps[Math.floor(fps.length * 0.05)] || 0,
    max_frame_ms: Math.max(...raw.slice(1), 0),
    raw_frame_ms: raw.slice(0, 200),
    viewport: "1440x900",
    machine: "Linux VM, 4 vCPU",
    target_median_fps: 50,
    target_p5_fps: 30,
    note: "Numeric comparison with the spec target is only for this method on this VM. It is not a Mac or Windows result.",
  };
  fs.mkdirSync("/tmp/storywall-logs", { recursive: true });
  fs.writeFileSync("/tmp/storywall-logs/canvas-100-interaction.json", JSON.stringify(summary, null, 2));
  expect(summary.samples).toBeGreaterThan(5);
});
