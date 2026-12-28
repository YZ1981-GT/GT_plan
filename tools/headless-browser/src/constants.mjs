export const SERVICE_NAME = 'gt-headless-browser'
export const VERSION = '0.1.0'

export const DEFAULTS = {
  viewport: { width: 1440, height: 900 },
  timeoutMs: 30_000,
  maxTimeoutMs: 300_000,
  maxWaitMs: 60_000,
  maxConcurrency: 4,
  maxQueue: 100,
  maxBodyBytes: 2 * 1024 * 1024,
  maxSteps: 100,
  maxScreenshotBytes: 20 * 1024 * 1024,
  cdpPort: 9222,
  httpPort: 3100,
  httpHost: '127.0.0.1',
}

export const ACTIONS = new Set([
  'goto',
  'wait',
  'waitForSelector',
  'click',
  'fill',
  'type',
  'press',
  'selectOption',
  'eval',
  'textContent',
  'content',
  'title',
  'screenshot',
  'pdf',
])

export const WAIT_UNTIL = new Set(['load', 'domcontentloaded', 'networkidle', 'commit'])
