import { defineConfig, devices } from "@playwright/test";

const fakeWav = process.env.STORYWALL_FAKE_WAV || "/tmp/storywall-fake.wav";

export default defineConfig({
  testDir: "./tests",
  timeout: 120000,
  expect: { timeout: 20000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: process.env.STORYWALL_BASE_URL || "http://127.0.0.1:47283",
    locale: "zh-CN",
    viewport: { width: 1440, height: 900 },
    trace: "off",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "firefox", use: { ...devices["Desktop Firefox"] } },
    { name: "webkit-approximate", use: { ...devices["Desktop Safari"] } },
    {
      name: "chromium-simulated-mic",
      use: {
        ...devices["Desktop Chrome"],
        baseURL: process.env.STORYWALL_FIXTURE_URL || "http://127.0.0.1:47293",
        launchOptions: {
          args: [
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            `--use-file-for-fake-audio-capture=${fakeWav}`,
          ],
        },
      },
    },
  ],
});
