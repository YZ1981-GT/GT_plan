# 任务：公式管理前端体验批量改进

> 波次按优先级排；每批完成即验证，最后一批统一提交推送。

## 波次 1：P0 实时试算预览（R1）

- [x] 1.1 FormulaDebugPanel 加 `autoRun` / `debounceMs` props + 防抖调度 + 请求序号防过期响应 + 卸载清 timer
- [x] 1.2 FormulaEditDialog 面板常驻（autoRun 开启），移除/保留手动按钮的裁决落地
- [x] 1.3 FormulaDebugPanel 新增 vitest（防抖/开关/卸载/过期响应 4 组）
- [x] 1.4 浏览器实测：【测试】安徽编辑公式自动出试算结果，截图存证 `tmp_formula_ux/`

## 波次 2：P1 共享内核（R2，带成本闸门）

- [x] 2.1 抽 `FormulaExpressionEditor.vue`（FormulaInput + 快捷按钮组 + 语法帮助），FormulaEditDialog 接入
- [x] 2.2 GtFormulaEditDialog 接入（按 props 裁剪按钮组）；NoteFormulaDialog 形态不合则记录裁决不动
- [x] 2.3 现有 formula 组件测试全绿（formula 相关 vitest 选集）
- [x] 2.4 🔴 闸门：若 2.1 参数化不可行，降级抽文案常量并在本任务记录后停下汇报
  - 裁决（2026-12-20）：**闸门未触发**——insertRef 可干净参数化：FormulaExpressionEditor 内置非选源按钮的模板拼接（比较/函数/审计，文案与 title 原样搬迁），选源类函数（PICKER_FUNCTIONS 九个）经 quick 事件交宿主开选择器；FormulaEditDialog 每条公式实例一个编辑器（activeFormulaIdx 经 quick 回调同步）；GtFormulaEditDialog 三类型分支接入 showQuickButtons=false（无项目试算语境，仅换高亮输入，「插入引用」按钮保留）；NoteFormulaDialog 形态为章节级公式集合表格（GtGridCell 格内编辑），非单表达式输入，**不接入**。验证：新增 FormulaExpressionEditor.spec 6 例全绿；formula __tests__ 全目录 74 文件 876 passed/3 skipped（基线 73 文件 870，零回归）；本批三文件 vue-tsc 零新增错误

## 波次 3：P1 emoji 治理试点（R3）

- [x] 3.1 FormulaManagerDialog / FormulaEditDialog / FormulaDebugPanel 按钮与 tab emoji 清理（按 design D3 白名单）
  - 完成（2026-12-19）：FormulaManagerDialog 工具栏 9 按钮 + 8 分类 tab + 批量栏 3 按钮 + 执行对比弹窗标题 + 推送空态文案 + formula_description「数据链路」提示共 ~25 处去 emoji；FormulaEditDialog 复制按钮 / 分类下拉 3 项 / 写入目标标签 / 点击定位 / 数据源一览标题去 emoji；GtFormulaEditDialog 来源 3 radio + 类型 3 radio + 插入引用 3 按钮去 emoji。保留例外：↩ 当前页 / ↩️ 恢复预设公式（导航语义）、💡/⚠ 结果与警告行内文本、✅/❌ 校验列、左侧树节点 icon 字段、「+ 新增公式」；FormulaExpressionEditor 波次 2 产物核实无 emoji。测试断言同步：FormulaManagerPageWiring.spec.ts「🔗 数据链路」→「数据链路」1 处（formulaHealthTwoCalibers 的 emoji 均为变异证明用旧值字符串、非渲染断言，不动）
- [x] 3.2 grep 测试断言中的 emoji 文案同步更新；formula 组件 vitest 全绿

## 波次 4：P2 片段库 / 批量导出（R4）

- [x] 4.1 `useFormulaSnippetLibrary.ts`（localStorage 项目级）+ 编辑对话框片段下拉
  - 完成（2026-12-19）：`composables/useFormulaSnippetLibrary.ts`（key `gt-formula-snippets:{projectId}`，save 同名覆盖 / remove / clear，空 projectId 不存取，localStorage 异常静默降级）；FormulaEditDialog 公式区头部加「片段」el-dropdown（插入到当前激活公式末尾 / ElMessageBox.prompt 输名保存 / 清空）
- [x] 4.2 公式表格批量导出 CSV（BOM UTF-8，行次/项目/公式/分类/来源/计算值）
  - 完成（2026-12-19）：纯函数 `formulaCsvExport.ts` rowsToCsv（逗号/引号/换行转义 + \uFEFF BOM）；FormulaManagerDialog 批量操作栏加「导出 CSV」按钮，导出 filteredRows，计算值取 surfacedValueText(formulaResults)，Blob 下载文件名 `公式导出_{wpCode或scope或公式管理}_{date}.csv`
- [x] 4.3 片段库与 CSV 纯函数测试
  - 完成（2026-12-19）：formulaSnippetLibrary.spec.ts 5 例 + formulaCsvExport.spec.ts 3 例全绿；全量回归 formula __tests__ + FormulaManagerDialog.spec.ts = 77 文件 890 passed / 3 skipped / 0 failed（基线 74 文件 876+3 之上净增本批 8 例，零回归）；vue-tsc 本批文件经 HEAD 基线 worktree 对照零新增错误（FormulaManagerDialog 477/877 两条系 HEAD 476/875 预存同型）。🔴 环境：jsdom 依赖残缺致 vitest 收集失败，`npm install cssstyle` 修复（package.json/lock 新增 cssstyle 显式依赖）

## 波次 5：P2 表格列精简 + CSS 变量化（R5）

- [x] 5.1 AJE/RJE 列按数据存在性显隐
  - 完成（2026-12-19）：computed hasAjeRjeFormulas（filteredRows 任一 aje_formula/rje_formula 非空），两列 v-if 显隐
- [x] 5.2 主表硬编码色值/字号替换为 `--gt-*` 变量（先核实变量已定义）
  - 完成（2026-12-19）：gt-tokens.css 已定义 --gt-bg-info(#ecf5ff)/--gt-font-size-xs(12px)；表头 #edf3f9→var(--gt-bg-info)（暗色模式自动跟随）、fontSize 12px→var；文件内 5 处 font-size: 11px→var(--gt-font-size-xs)。保留：校验列 #67c23a/#f56c6c/#e6a23c（主题无对应状态色变量）、tooltip rgba 分隔线（design 裁决）、健康卡渐变 #edf3f9/#d6e6f5（装饰性渐变非语义色）
- [x] 5.3 浏览器视觉复核截图

## 波次 6：收口

- [x] 6.1 formula 域 vitest 全量 + 与 HEAD 基线差集（新增红 0）
- [x] 6.2 提交（只挑本批文件，工作区混并发脏文件须核对）+ push_version 推送
  - 完成（2026-12-20）：本批全部代码改动已随 b2a658088 提交并推送（远端 origin/dev1.0 = c16e93122 / v1.0.626，merge-base 逐提交验证 b2a658088/e8b4e4659/91c51bd76/3b2f0d05b/c16e93122 均已在远端，无需新推送）。spec 状态文件（tasks.md + tasks.meta.json）本地提交留待下批随车推送——主工作区 HEAD 上有他人 ahead 提交（7e068fe57，属 I1 测试修复，非本批范围），推送会越界带人
- [x] 6.3 INDEX 登记状态更新 + 归档拍板
  - 完成（2026-12-20）：INDEX.md 活跃表行与统计行均已更新为 18/18 ✅ 收口态（实施主体 b2a658088 已推送至 v1.0.624~626；收口状态回写 612daa8d6 本地待随车推送）；归档物理移动（→ `_archive/`）待用户拍板后另行执行，本任务不做