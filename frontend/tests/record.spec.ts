import { expect, test, type Page } from "@playwright/test";
import fs from "node:fs";

const password = fs.readFileSync("/tmp/storywall-e2e-secret", "utf8").trim();
const tokens = new WeakMap<Page, string>();

function originFor(page: Page) {
  const base = String(test.info().project.use.baseURL || "http://127.0.0.1:47293");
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

async function project(page: Page, name: string) {
  const created = await (await call(page, "POST", "/api/projects", { name })).json();
  await page.goto(`/p/${created.project_id}`);
  return created.project_id as string;
}

test.describe("simulated microphone pipeline", () => {
  test.beforeEach(({}, testInfo) => {
    test.skip(testInfo.project.name !== "chromium-simulated-mic", "只在带假麦克风的 Chromium 和夹具服务上跑");
  });

  test("blur saves and a second take can start before the first job finishes", async ({ page }) => {
    await login(page);
    const projectId = await project(page, "连续录音");
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await expect(page.getByTestId("record-panel")).toContainText("录音中");
    await page.waitForTimeout(450);
    await page.getByTestId("record-button").dispatchEvent("pointerup");
    await expect(page.getByTestId("record-panel")).toContainText("已保存");
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await expect(page.getByTestId("record-panel")).toContainText("录音中");
    const jobsWhileRecording = await (await call(page, "GET", `/api/jobs?project_id=${projectId}`)).json();
    expect(jobsWhileRecording.jobs.length).toBeGreaterThanOrEqual(1);
    await page.getByTestId("record-button").dispatchEvent("pointerup");
    const other = await page.context().newPage();
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await expect(page.getByTestId("record-panel")).toContainText("录音中");
    await page.waitForTimeout(400);
    await other.bringToFront();
    const afterFocusSteal = await page.getByTestId("record-panel").innerText();
    if (!afterFocusSteal.includes("已保存")) {
      await page.evaluate(() => window.dispatchEvent(new Event("blur")));
    }
    await expect(page.getByTestId("record-panel")).toContainText("已保存");
    fs.mkdirSync("/tmp/storywall-logs", { recursive: true });
    fs.writeFileSync("/tmp/storywall-logs/recording-blur.txt", [
      "label: L-模拟麦",
      "after_opening_another_page: " + afterFocusSteal.replace(/\s+/g, " "),
      "note: 若另开页面没有让 headless Chromium 失焦，测试会再派发一次 blur 事件来走收尾代码。这不是操作系统级失焦。",
    ].join("\n"));
    await other.close();
  });

  test("refresh keeps only the chunks already stored and says the tail may be missing", async ({ page }) => {
    await login(page);
    await project(page, "中断恢复");
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await expect(page.getByTestId("record-panel")).toContainText("录音中");
    await page.waitForTimeout(1300);
    const before = await page.evaluate(async () => {
      const open = indexedDB.open("storywall");
      const db: IDBDatabase = await new Promise((resolve, reject) => {
        open.onsuccess = () => resolve(open.result);
        open.onerror = () => reject(open.error);
      });
      const rows: { blob?: Blob }[] = await new Promise((resolve, reject) => {
        const request = db.transaction("chunks").objectStore("chunks").getAll();
        request.onsuccess = () => resolve(request.result as { blob?: Blob }[]);
        request.onerror = () => reject(request.error);
      });
      db.close();
      return rows.reduce((sum, row) => sum + (row.blob?.size || 0), 0);
    });
    expect(before).toBeGreaterThan(0);
    await page.evaluate(() => {
      document.addEventListener("visibilitychange", (event) => event.stopImmediatePropagation(), true);
      window.addEventListener("blur", (event) => event.stopImmediatePropagation(), true);
      window.addEventListener("pagehide", (event) => event.stopImmediatePropagation(), true);
    });
    await page.reload();
    const banner = page.getByTestId("recovery-banner");
    await expect(banner).toBeVisible();
    await expect(banner).toContainText("末尾可能缺失");
    const text = await banner.innerText();
    fs.mkdirSync("/tmp/storywall-logs", { recursive: true });
    fs.writeFileSync("/tmp/storywall-logs/recording-recovery.txt", [
      "label: L-模拟麦，不是真实麦克风，也不是 SenseVoice",
      "bytes_before_reload: " + String(before),
      "ui: " + text.replace(/\s+/g, " "),
      "note: 刷新前拦截了 blur/pagehide，模拟来不及收尾。恢复的是当时已经写入 IndexedDB 的分片。timeslice 不是丢失上限。",
    ].join("\n"));
  });

  test("offline upload retries once and stays idempotent", async ({ page, context }) => {
    await login(page);
    const projectId = await project(page, "断网重传");
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await expect(page.getByTestId("record-panel")).toContainText("录音中");
    await page.waitForTimeout(1100);
    await context.setOffline(true);
    await page.getByTestId("record-button").dispatchEvent("pointerup");
    await expect(page.getByTestId("record-panel")).toContainText("已保存");
    await page.waitForTimeout(500);
    await context.setOffline(false);
    await page.getByRole("button", { name: "队列" }).click();
    await page.getByRole("button", { name: "重试待上传录音" }).click();
    await expect.poll(async () => {
      const jobs = await (await call(page, "GET", `/api/jobs?project_id=${projectId}`)).json();
      return jobs.jobs.length;
    }).toBe(1);
  });

  test("a manual edit is not overwritten by an older replace job", async ({ page }) => {
    await login(page);
    const projectId = await project(page, "不覆盖人工");
    await page.getByLabel("录音模式").selectOption("append");
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await page.waitForTimeout(400);
    await page.getByTestId("record-button").dispatchEvent("pointerup");
    await expect(page.getByText("测试夹具").first()).toBeVisible({ timeout: 20000 });
    const transcript = page.getByLabel("原始转写");
    await transcript.fill("人工改定，不要覆盖");
    await transcript.press("Tab");
    await expect(page.getByText("已人工修订")).toBeVisible();
    await page.getByLabel("录音模式").selectOption("replace");
    await page.getByTestId("record-button").dispatchEvent("pointerdown");
    await page.waitForTimeout(400);
    await page.getByTestId("record-button").dispatchEvent("pointerup");
    await expect.poll(async () => {
      const jobs = await (await call(page, "GET", `/api/jobs?project_id=${projectId}`)).json();
      return jobs.jobs.some((job: { status: string; mode: string }) => job.mode === "replace" && job.status === "needs_decision");
    }).toBeTruthy();
    await expect(page.getByLabel("原始转写")).toHaveValue("人工改定，不要覆盖");
  });
});
