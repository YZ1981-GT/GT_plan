# 设计：截止面板参数保存

需求见 `requirements.md`。前置 spec：`voucher-sampling-subject-rules`（任务 3 截止参数读写、任务 8 截止面板取侧与默认值）。

## 1. 决策

| 编号 | 决策 | 理由 |
|---|---|---|
| ADR-1 | 面板只负责「报告参数变化 / 接收保存的参数」，存到哪个键由宿主决定 | 各宿主保存通道不同（D2 `d2:save-items`、E1 `saveImmediate`、F2 `f2:save-items`、G11/G12 `debouncedSave`、I2/I6 `useCycleCutoff` 自动保存、K8 `emit('save')`、D4 `d4:save-items`），面板不该知道这些 |
| ADR-2 | 用户改动才报告：用一个「用户编辑中」标记区分用户操作与程序写入；宿主回填参数、首次挂载、年度补默认截止日都不报告 | F2 实踩过「打开底稿就触发保存 / 回声重载」，已有 hydrate 保护，面板侧同样要有 |
| ADR-3 | 报告节流 500 毫秒，只报告与上次报告不同的参数 | 输入天数时每个按键都会触发 |
| ADR-4 | 保存格式统一为六项截止参数 + 四个筛选项的 JSON（下称「面板参数」），字段名与 `CutoffConfig` 一致，另加 `windowSide`、`excludeClosing`；读入时缺的字段用默认值 | 宿主之间格式一致，一键抽凭（前置 spec）也按同一字段读 |
| ADR-5 | F2 不另存面板参数，面板改动映射回 `meta` 现有字段（`cutoffDate` / `sampleDaysBefore` / `sampleDaysAfter` / `amountThreshold`）并新增 `windowSide`、`excludeClosing` 两个 meta 字段 | F2 的 meta 已在保存、已有界面，另存一份会出现两处不一致 |
| ADR-6 | F2 主窗规则翻转：账→单 `daysBefore=前 N`、`daysAfter=min(后 M, 2)`；单→账 `daysBefore=min(前 N, 2)`、`daysAfter=后 M`。保留「对照窗留 ≤2 天」的原设计，只换侧重方向 | 与用户拍板的取侧默认一致，又不丢 F2 原来「主窗 + 小对照窗」的做法；`symmetric` 模式不变 |

## 2. 面板改动

`GtCutoffAutoSampling.vue` / `useCutoffAutoSampling.ts`：

- 新 prop `persistedConfig?: Partial<CutoffConfig>`：变化时把与当前值不同的字段合并进 `config`（ADR-2：合并期间不报告）。
- 新事件 `config-change(config: CutoffConfig)`：`watch(config, deep)` + 节流 + 只在用户编辑时触发；只读时不触发。
- `CutoffConfig` 增加 `windowSide`、`excludeClosing`（前置 spec 任务 8 引入，本 spec 只确认字段在报告里）。
- 现有 `defaultConditions` 保留，作为「没保存过时」的默认来源；`persistedConfig` 优先。

## 3. 宿主

| 宿主 | 读 | 写 | 取侧默认 |
|---|---|---|---|
| D2 `D2TabCutoff.vue` + `useD2Cutoff.ts` | `D2-cutoff-params` → `persistedConfig` | `config-change` → 写 `D2-cutoff-params`，经 `d2:save-items` | 两侧 |
| E1 `E1TabCutoffTest.vue` + `useE1CutoffTest.ts` | `E1-cutoff-params-{variant}` | 经 `saveImmediate` | 两侧 |
| F2 `F2CutoffSheet.vue` + `useF2CutoffSheet.ts` | `meta` → `persistedConfig`（经主窗换算） | `config-change` → 反算回 `meta` 字段，经 `f2:save-items`；面板 `key` 加截止日、存货类别 | 账→单 前；单→账 后（ADR-6） |
| G11-5 / G12-6 经 `GCycleProcedureCutoffPanel.vue` | 宿主把 `G11-cutoff-params` / `G12-cutoff-params` 传给面板组件 | 面板组件上抛 `config-change`，宿主 `debouncedSave` | 两侧 |
| D4-17/18、I2-13/14、I6-5/6、K8-6/7 | 前置 spec 定的各表截止参数键 | 写回同一键（I2/I6 经 `useCycleCutoff` 的 criteria 更新函数，K8 经 `emit('save')`，D4 经 `d4:save-items`） | 前置 spec 已定 |

F2 反算：面板报告的天数是「主窗换算后」的；反算时主窗一侧写回原字段，对照窗一侧只有在用户把它改得大于 2 天时才写回（并提示「已切到对称窗口」并把 `sampleWindowMode` 置为 `symmetric`），否则不动。

G 循环面板：`defaultFillHint` 只保留 g11、g12；`year` 由宿主传入（G12 补传）；截止日默认项目审计期末。

## 4. 验证

- vitest：面板首次挂载不报告；宿主写入 `persistedConfig` 不报告；用户改天数报告一次（节流）；只读不报告；合并只改不同字段。
- vitest：每个宿主保存后重新挂载能读回；F2 主窗反算与翻转；F2 旧 `primary` 数据读入提示。
- 浏览器（陕西华氏，测试前备份相关 `checklist_responses` 条目，测试后还原核对）：D2、E1（银行 / 其他货币资金）、F2-29、G11-5、G12-6 各改一次参数 → 刷新 → 参数仍在；打开底稿不产生保存请求；控制台无报错。
- 前端 `npm run typecheck` 0 错误；涉及组件的既有 vitest 对改动前对比，新增失败 0。
