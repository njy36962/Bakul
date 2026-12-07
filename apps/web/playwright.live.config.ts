import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests/live', workers: 1, retries: 0, reporter: 'list',
  use: {
    baseURL: process.env.BAKUL_BIJAK_LIVE_PREVIEW_URL ?? process.env.BAKUL_LIVE_PREVIEW_URL ?? 'http://127.0.0.1:5173',
    channel: 'chrome', viewport: { width: 1440, height: 1000 },
    screenshot: 'only-on-failure', trace: 'retain-on-failure',
  },
});
