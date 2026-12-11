import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:5173',
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE },
  },
  webServer: [
    {
      command: '.venv/bin/python -m tests.serve_planning_fixture',
      cwd: '../backend',
      url: 'http://127.0.0.1:8766/api/health',
    },
    {
      command: 'npm run dev -- --mode synthetic --host 127.0.0.1 --strictPort',
      env: { TUTLE_API_URL: 'http://127.0.0.1:8766' },
      url: 'http://127.0.0.1:5173',
    },
  ],
})
