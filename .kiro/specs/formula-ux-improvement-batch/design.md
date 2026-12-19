# 设计：公式管理前端体验批量改进

## 现状勘察结论（2026-12-19 现扫）

- `FormulaDebugPanel.vue`（8.5KB）：已有 `showInput` prop（嵌入时可关内置输入框）、`formula` prop 外部传入、手动按钮触发、`formulaDebug.run()` 调 `POST /api/formula/debug`；错误自行展示（`_silent` 请求）。
- 后端 `backend/app/routers/formula_debug.py`：`POST /api/formula/debug` 现成——precheck 预检（422）、执行预算（504）、取数缺口进 errors、上下文摘要。只读。**零后端改动**。
- `FormulaEditDialog.vue`（1506 行）：已有「▶ 调试运行」按钮切换 `showDebugPanel`，`currentEditFormula` computed 传 formula prop 给面板；`activeFormulaIdx` 支持多条公式。
- `GtFormulaEditDialog.vue`：编辑预设库模板（scope=workpaper/report/note 但无 projectId 试算语境，注释 L441 明说「不在某个项目里」）。
- `NoteFormulaDialog.vue`：附注章节公式列表编辑，无调试能力。
- FormulaManagerDialog.vue 236KB：工具栏 9 按钮平铺 + emoji；主表 10+ 列；AJE/RJE 两列多数为空。

## D1（R1）实时试算预览

**方案：FormulaDebugPanel 加自动试算 prop，FormulaEditDialog 开启。**

- `FormulaDebugPanel` 新增 props：`autoRun?: boolean`（默认 false，独立使用/旧调用零影响）、`debounceMs?: number`（默认 800）。
- 内部：watch `formula` prop，`autoRun` 时防抖调度 `onRun()`；组件卸载清 timer；`running` 中收到新输入则标记 pending、当前请求完成后若表达式已变再发一次（简化：直接丢弃过期响应，以最后一次为准——用请求序号判断）。
- 结果区展示逻辑不变；`autoRun` 模式下隐藏「▶ 调试运行」手动按钮与「清除结果」保留。
- `FormulaEditDialog`：面板常驻显示（不再仅 `showDebugPanel` 时渲染），传 `:auto-run="true"`；`currentEditFormula` 已随 activeFormulaIdx 变化，天然联动。多公式场景：只对当前激活公式试算（现状即如此）。
- 请求防重：`api.post` 带 `_silent`；同 URL GET 去重是 http 层问题，POST 不受影响。
- 边界：`year == null` 时面板内提示（现有 MISSING_AUDIT_YEAR_MESSAGE 逻辑保留）；projectId 缺失不发请求。

## D2（R2）三套编辑 UI 合并共享内核（带成本闸门）

**勘察结论：三套 UI 数据契约差异大**——FormulaEditDialog 是「行内多公式列表 + row_code 目标」模型；GtFormulaEditDialog 是「单公式 payload + refs/来源/预设恢复」模型；NoteFormulaDialog 是「章节级公式集合」模型。完整合并 = 重写三处宿主契约，成本远超收益。

**折中方案（共享内核收敛到最大公约数）**：把「公式输入区」抽成共享组件 `FormulaExpressionEditor.vue`：
- 内容 = FormulaInput + 三组快捷按钮（取数/比较/函数/审计）+ FormulaSyntaxHelp。
- 快捷按钮组按 scope 裁剪（GtFormulaEditDialog 现无快捷按钮组则新增可选 props 控制显隐）。
- FormulaEditDialog 与 GtFormulaEditDialog 先接入；NoteFormulaDialog 若其输入形态差异大（章节表格而非表达式），保持不动并在 tasks 记录裁决。
- 🔴 若抽取过程发现 FormulaEditDialog 的插入逻辑（insertRef）与按钮组耦合过深无法参数化，降级为只抽「语法帮助 + 按钮组文案常量」，停下汇报。

## D3（R3）emoji 治理试点

范围 = FormulaManagerDialog + FormulaEditDialog + FormulaDebugPanel 三个文件：
- 工具栏按钮：「📊 公式看板」→「公式看板」等，emoji 一律去掉（按钮文字自明）。
- 分类 tab：`⚡ 自动运算`/`🔍 逻辑审核`/`💡 提示合理性`/`⬜ 未配置`/`✏️ 用户自定义`/`📜 历史`/`📤 公式推送`/`🔗 数据链路` —— tab 保留图标属平台惯例（el-tabs 无图标规范），**统一改为不带 emoji 的纯文字**，用 el-tag/颜色区分而非 emoji。
- 保留例外：`↩ 当前页`/`🌐 全局浏览` 等语义箭头可留（非 emoji 是 Unicode 符号，视觉一致）；`⚠`/`💡` 在结果/警告文本里的行内使用留（信息密度场景）。
- 同步更新断言到 emoji 文案的测试（grep `⚡|🔍|💡|📊|📈|📥|📤|📚|✏️|📜|🔗|📋|🎯|📍` 于 __tests__ 与组件 spec）。

## D4（R4）片段库 / 批量导出

- 片段库：`composables/useFormulaSnippetLibrary.ts` —— localStorage key `gt-formula-snippets:{projectId}`，数组 `{id, name, expression, createdAt}`；FormulaEditDialog 公式区加「📌 片段」下拉（存当前表达式 / 插入选中片段 / 删除）。纯前端，零后端。
- 批量导出：FormulaManagerDialog 批量操作栏加「导出 CSV」——把 `filteredRows` 序列化为 CSV（BOM + UTF-8，Excel 中文兼容），列 = 行次/项目/公式/分类/来源/计算值。`Blob` + `URL.createObjectURL` 下载。

## D5（R5）表格列精简 + CSS 变量化

- AJE/RJE 两列改 `v-if="hasAjeRjeFormulas"`（computed 扫 filteredRows 是否有非空 aje_formula/rje_formula）；无配置时不渲染，表格更紧凑。
- CSS：`header-cell-style` 的 `#edf3f9` → `var(--gt-bg-info)`；散在 template 的 `font-size: 11px` → `var(--gt-font-size-xs)`；`rgba(255,255,255,0.1)` tooltip 分隔线留（深色 tooltip 语境，非主题色）。先 grep 确认 `--gt-bg-info` / `--gt-font-size-xs` 在主题文件中已定义。

## 测试策略

- FormulaDebugPanel：新增 vitest——autoRun 防抖（fake timers：改 formula 800ms 内多次只发一次）、autoRun=false 不自动发、卸载清 timer、过期响应丢弃（请求序号）。
- FormulaEditDialog：现有 spec（FormulaManagerDialog.spec.ts 等）跑通不回归；emoji 文案断言同步改。
- useFormulaSnippetLibrary：存/取/删/跨 projectId 隔离 3 例。
- CSV 导出：行序列化纯函数 2 例（转义逗号/引号）。
- 浏览器实测：【测试】安徽项目打开公式中心 → 编辑公式 → 自动出试算结果 → 截图存证。

## 风险与回退

- R2 是最大风险项：三处宿主契约不同，闸门见 D2；共享组件抽取失败即降级停下。
- R3 emoji 改动可能碰到快照测试：逐个改断言，不改测试语义。
- 全部改动前端单侧，回退 = git revert 单批提交。