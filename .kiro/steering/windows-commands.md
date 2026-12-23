---
inclusion: always
---

# Windows 命令执行规范

## Python 执行路径

在 Windows 上执行 Python 相关命令时：

- **始终使用 `python`** 而非 `python3`
- **禁止使用 `&&`** 连接多条命令。Windows 原生命令分隔符是 `;` 或换行。
  - ❌ `python -m pytest backend/tests/ && python -m mypy backend/`
  - ✅ `python -m pytest backend/tests/ ; python -m mypy backend/`
- 执行目录固定的命令时使用 `cwd` 参数，**禁止使用 `cd`** 切换目录：
  - ❌ `command: "cd backend && python -m pytest"`
  - ✅ `command: "python -m pytest"`, `cwd: "backend"`
- 长命令超时建议设为 `120000ms`（2分钟），以便完整测试套件运行

## Shell 类型

当前环境 `shell: bash`，但底层平台 `platform: win32`。执行外部命令时：

- CMD/PowerShell 命令可直接执行（如 `dir`, `Get-ChildItem`）
- Bash 命令在 Git Bash / WSL 环境下运行
- 混用时注意路径格式：`\`（CMD）vs `/`（Bash）

## native 命令 stderr 误报修复（2026-12-20 实测坐实）

🔴 **根因**：PowerShell 5.1 固有行为——`native_cmd 2>&1 | pipeline` 会把 native 命令写到 stderr 的**正常信息**（git 的 `Updating files: 100%`、`To github.com...`、`HEAD is now at` 等）包装成 `System.Management.Automation.RemoteException`（FullyQualifiedErrorId=`NativeCommandError`）error record。Kiro execute_pwsh 工具层据此判 **Exit Code 1**，即使 `$LASTEXITCODE=0`、命令实际成功。**与 `$ErrorActionPreference` 无关**（Continue 也触发）。本会话 git commit/push/worktree 全部真实成功却反复报 exit 1 即此因。

**触发写法（避免）**：
- ❌ `git xxx 2>&1 | Select-Object -Last N`
- ❌ 任何 `native 2>&1 | <管道>` 组合

**安全写法**：
- ✅ **`Invoke-SafeNative` / `sn`**（profile 已加载，见 `~\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1`）：`sn "git log --oneline -3" | Select-Object -Last 3`——内部用 `cmd /c "<cmd> 2>&1"` 把 stderr 合并进 stdout，外层管道不见 stderr，不产生 error record（实测 exit 0 干净）
- ✅ **赋值捕获**：`$out = native 2>&1 | Out-String`（赋值不进管道，不触发）
- ✅ **不重定向**：`native` 直接跑，stderr 自然漏到工具输出（git 进度信息常见，可接受）
- ✅ **判断成败只认 `$LASTEXITCODE`**，不认「有没有 error record / 工具报的 exit code」

**profile 注意**：PS 5.1 用系统 ANSI(GBK) 读 profile，**profile 内容必须纯 ASCII**（中文注释/字符串字面量会解析错乱）；辅助函数与说明已按此写。

**`.ps1` 脚本同理**（2026-12-22 实测）：`powershell -File x.ps1` 也按 GBK 读 UTF-8 无 BOM 的脚本，**中文注释会吞掉紧跟的下一行**（探针：中文注释后一行 `$env:X = ...` 不执行，再下一行正常）。当天回归脚本里设 `DATABASE_URL` 的那行就这样被吞，测试按代码默认值连上了共享库。⇒ 要用 `-File` 跑的脚本内容写纯 ASCII；跑完用一行 `python -c "import os;print(os.environ.get(...))"` 核对关键环境变量真的生效。另：`control_pwsh_process` 起的后台终端**不继承**当前会话设的环境变量（实测 `DATABASE_URL` 为空）。

## 测试执行

- 运行 pytest：`python -m pytest`
- 运行单个测试文件：`python -m pytest backend/tests/test_file.py`
- 带详细输出：`python -m pytest backend/tests/ -v --tb=short`
- 使用 `;` 而非 `&&` 连接多个测试命令

## 文件操作

- Windows 不区分大小写路径，但代码中应保持一致的大小写
- 路径分隔符统一用 `/`（Python 自动处理）
