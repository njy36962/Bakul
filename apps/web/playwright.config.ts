import { defineConfig, devices } from '@playwright/test';

const ci = process.env.CI === 'true';

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  workers: 1,
  retries: ci ? 1 : 0,
  reporter: [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: 'http://127.0.0.1:4174',
    channel: ci ? 'chromium' : 'chrome',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'desktop', use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } } }],
  webServer: [
    { command: 'node tests/mock-api.mts', url: 'http://127.0.0.1:18181/health', reuseExistingServer: false },
    {
      command: ci ? 'node build/index.js' : 'pnpm exec vite --host 127.0.0.1 --port 4174 --strictPort',
      url: 'http://127.0.0.1:4174/items/1', reuseExistingServer: false,
      env: {
        BAKUL_BIJAK_API_ORIGIN: 'http://127.0.0.1:18181',
        ORIGIN: 'http://127.0.0.1:4174',
        HOST: '127.0.0.1',
        PORT: '4174',
      },
    },
  ],
});
