# GT Headless Browser

基于 **Chromium + Playwright** 的无头浏览器项目：始终不显示浏览器窗口，提供 **CLI、HTTP API、CDP 端点** 三种用法，适合网页抓取、截图、PDF、登录/表单自动化，以及给 AI/后端服务做浏览器执行器。

> 这不是自研浏览器内核，而是完整 Chromium 无头模式，所以对 Vue、Element Plus、Univer、OnlyOffice 等复杂页面的兼容性和现有 Playwright E2E 一致。

## 目录

```
tools/headless-browser/
├─ src/
│  ├─ cli.mjs        命令行入口
│  ├─ server.mjs     HTTP API + CDP 服务
│  ├─ browser.mjs    浏览器启动、抓取、截图、PDF、自动化步骤
│  └─ constants.mjs  默认配置
├─ test/smoke.test.mjs
├─ examples/         自动化脚本示例
├─ start.bat         Windows 一键启动服务
└─ package.json
```

## 安装

需要 Node.js 20+。

```bash
cd tools/headless-browser
npm install
npx playwright-core install chromium
```

如果本机 Playwright 浏览器缓存里已经有 Chromium（例如跑过 GT_plan 前端 E2E），`npx playwright-core install chromium` 会直接复用，不会重复下载。

## 快速开始

### 1. CLI

```bash
# 抓取页面文本/HTML/链接
node src/cli.mjs fetch https://example.com --dump text --wait 500

# 抓取并截图
node src/cli.mjs fetch https://example.com --dump html --screenshot out/page.png

# 页面截图（整页）
node src/cli.mjs screenshot https://example.com out/page.png --full-page --width 1440 --height 900

# 导出 PDF
node src/cli.mjs pdf https://example.com out/page.pdf --format A4

# 执行自动化脚本
node src/cli.mjs run examples/automation.json
```

`fetch` 输出 JSON，可加 `--output out/result.json` 写入文件。  
支持 `--selector <css>` 额外提取匹配元素；`--proxy` 支持代理；`--allow-file` 允许 `file://`。

### 2. 启动 HTTP + CDP 服务

```bash
node src/cli.mjs serve --port 3100 --cdp-port 9222
# 或 Windows 双击 start.bat
# 或 npm start
```

启动后：

- HTTP API：`http://127.0.0.1:3100`
- CDP：`http://127.0.0.1:9222`（`ws://...` 见 `/health`）
- 健康检查：`GET http://127.0.0.1:3100/health`

#### HTTP 接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/health` | 健康检查、浏览器版本、CDP 地址、并发状态 |
| GET | `/v1/cdp` | 获取 CDP 地址 |
| POST | `/v1/fetch` | 抓取页面：HTML / text / links / selector |
| POST | `/v1/screenshot` | 截图，默认返回 PNG 二进制；`base64: true` 返回 JSON |
| POST | `/v1/pdf` | 导出 PDF，默认返回 PDF 二进制；`base64: true` 返回 JSON |
| POST | `/v1/eval` | 打开页面并执行 JS 表达式 |
| POST | `/v1/run` | 执行自动化步骤序列（goto/click/fill/eval/screenshot...） |

示例：

```bash
curl -X POST http://127.0.0.1:3100/v1/fetch ^
  -H "Content-Type: application/json" ^
  -d "{\"url\":\"https://example.com\",\"dump\":\"text\",\"selector\":\"h1\"}"

curl -X POST http://127.0.0.1:3100/v1/screenshot ^
  -H "Content-Type: application/json" ^
  -d "{\"url\":\"https://example.com\",\"fullPage\":true}" ^
  --output out/example.png

curl -X POST http://127.0.0.1:3100/v1/run ^
  -H "Content-Type: application/json" ^
  -d "{\"url\":\"https://example.com\",\"steps\":[{\"action\":\"textContent\",\"selector\":\"h1\"},{\"action\":\"eval\",\"expression\":\"document.title\"}]}"
```

#### CDP 接入

任何支持 Chrome DevTools Protocol 的客户端都可以直接连：

```js
import { chromium } from 'playwright-core'

const browser = await chromium.connectOverCDP('http://127.0.0.1:9222')
const context = await browser.newContext()
const page = await context.newPage()
await page.goto('https://example.com')
console.log(await page.title())
await browser.close()
```

Python：

```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222")
    page = browser.new_page()
    page.goto("https://example.com")
    print(page.title())
    browser.close()
```

Puppeteer 也可以使用 `browserWSEndpoint` 或 `http://127.0.0.1:9222`。

### 3. 自动化脚本

```json
{
  "url": "https://example.com",
  "width": 1440,
  "height": 900,
  "steps": [
    { "action": "fill", "selector": "#q", "value": "hello" },
    { "action": "click", "selector": "#go" },
    { "action": "waitForSelector", "selector": "#result" },
    { "action": "textContent", "selector": "#result" },
    { "action": "eval", "expression": "document.title" },
    { "action": "screenshot", "path": "out/result.png", "fullPage": true }
  ]
}
```

支持的 `action`：

| action | 参数 | 说明 |
|---|---|---|
| `goto` | `url`, `waitUntil?`, `waitMs?` | 跳转页面 |
| `wait` | `ms` | 等待毫秒 |
| `waitForSelector` | `selector`, `state?` | 等元素 attached/visible/hidden/detached |
| `click` | `selector`, `button?`, `clickCount?` | 点击 |
| `fill` | `selector`, `value` | 填表单 |
| `type` | `selector`, `text`, `delayMs?` | 逐字输入 |
| `press` | `key`, `selector?` | 按键，如 `Enter` |
| `selectOption` | `selector`, `value` | 下拉选择 |
| `eval` | `expression` | 页面内执行 JS 表达式，异步用 `(async () => { ... })()` |
| `textContent` | `selector` | 取元素文本 |
| `content` | `selector?` | 取 HTML |
| `title` | — | 取标题 |
| `screenshot` | `path?`, `fullPage?`, `selector?`, `type?`, `quality?` | 截图；无 path 返回 base64 |
| `pdf` | `path?`, `format?`, `landscape?` | 导出 PDF |

脚本级可选：`viewport`、`timeoutMs`、`proxy`、`allowFile`、`locale`、`timezoneId`、`userAgent`、`headers`、`ignoreHTTPSErrors`。

## 服务参数

```bash
node src/cli.mjs serve \
  --port 3100 \
  --host 127.0.0.1 \
  --cdp-port 9222 \
  --token my-secret \
  --max-concurrency 4 \
  --allow-file \
  --no-sandbox
```

- `--cdp-port 0`：关闭 CDP 端点。
- `--token`：启用 Bearer token 鉴权（`Authorization: Bearer <token>`、`X-API-Token` 或 `?token=`）；也可用环境变量 `GT_BROWSER_TOKEN`。
- 默认只监听 `127.0.0.1`；对外暴露时务必设置 token 并放在反向代理后面。
- 默认禁止 `file://`，需要时加 `--allow-file`。
- Linux 容器/root 环境可能需要 `--no-sandbox`。

## 测试

```bash
npm test
```

冒烟测试会启动本地测试页，验证抓取、截图、PDF、自动化步骤、HTTP API、token 鉴权和 CDP `connectOverCDP`。

## 和 GT_plan 的关系

- 这是独立的通用无头浏览器服务，**不修改** GT_plan 现有后端/前端代码。
- GT_plan 现有 E2E / render-smoke 仍建议继续使用 Playwright Test + Chromium；本服务适合作为“后端浏览器能力”或独立自动化工具。
- 如果需要平台集成，可以让 FastAPI 后端通过 HTTP 调用 `http://127.0.0.1:3100/v1/...`，或直接用 CDP 连接 `9222`。
- 审计报告 PDF 仍优先走现有 WeasyPrint / LibreOffice 链；本服务的 PDF 适合网页内容。
