@echo off
cd /d "%~dp0"
if not exist node_modules (
  echo [gt-headless-browser] 正在安装依赖...
  call npm install
)
node src\cli.mjs serve --port 3100 --cdp-port 9222
