// The smoke test: the built app with the test-only sign-in stub (`--mode e2e`), and an API
// that exists only inside the test (e2e/smoke.spec.ts). No Clerk, backend or model is needed.
import { defineConfig, devices } from '@playwright/test'

const APP_URL = 'http://127.0.0.1:4183'
// A name that never resolves: a request the test did not catch cannot reach a real server.
export const API_URL = 'http://api.invalid'

export default defineConfig({
  testDir: './e2e',
  forbidOnly: !!process.env.CI,
  reporter: 'list',
  use: { baseURL: APP_URL, trace: 'retain-on-failure' },
  // Wide enough for the three-column workspace (80rem and up).
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 900 } },
    },
  ],
  webServer: {
    command:
      'npx vite build --mode e2e --outDir dist-e2e && ' +
      'npx vite preview --mode e2e --host 127.0.0.1 --port 4183 --strictPort',
    url: APP_URL,
    // Always a fresh build: a server left running could be serving older code.
    reuseExistingServer: false,
    // Wins over any .env file, so a local setting cannot point the test at a real API.
    env: { VITE_API_URL: API_URL },
  },
})
