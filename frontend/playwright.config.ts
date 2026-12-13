import { defineConfig } from '@playwright/test'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'

const data = process.env.ASTROAGENT_BROWSER_DATA || mkdtempSync(path.join(tmpdir(), 'astroagent-browser-'))
const python = process.env.ASTROAGENT_PYTHON || 'python'
const frontPort = Number(process.env.ASTROAGENT_BROWSER_FRONT_PORT || 5173)
const apiPort = Number(process.env.ASTROAGENT_BROWSER_API_PORT || 8000)
const webOrigin = 'http://127.0.0.1:' + frontPort
const apiOrigin = 'http://127.0.0.1:' + apiPort
export default defineConfig({
  testDir: './tests/browser', workers: 1, fullyParallel: false, timeout: 60000,
  use: { baseURL: webOrigin, viewport: { width: 1440, height: 900 }, screenshot: 'only-on-failure', trace: 'retain-on-failure' },
  reporter: [['list'], ['json', { outputFile: process.env.ASTROAGENT_BROWSER_REPORT || 'test-results/report.json' }]],
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } }, ...(process.platform === 'win32' ? [{ name: 'edge', use: { browserName: 'chromium' as const, channel: 'msedge' } }] : [])],
  webServer: [
    ...(process.env.ASTROAGENT_BROWSER_EXTERNAL_FIXTURE === '1' ? [] : [{ command: `"${python}" -m uvicorn scripts.fixture_server:app --host 127.0.0.1 --port ${apiPort}`, cwd: '..', url: apiOrigin + '/health', reuseExistingServer: false, timeout: 45000, env: { ASTROAGENT_DATA_DIR: data, DEEPSEEK_API_KEY: '', ADS_API_TOKEN: '', ASTROAGENT_ALLOWED_ORIGINS: JSON.stringify([webOrigin, apiOrigin]) } }]),
    { command: 'node server.mjs', url: webOrigin, reuseExistingServer: false, timeout: 20000, env: { FRONTEND_PORT: String(frontPort), ASTROAGENT_API_TARGET: apiOrigin, ASTROAGENT_SITE_ORIGIN: webOrigin } },
  ],
})
