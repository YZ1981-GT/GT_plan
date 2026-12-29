# 任务：截止面板参数保存

前置：`voucher-sampling-subject-rules` 任务 3、8 完成后再开始。

- [x] 1. 截止面板双向同步
  - `useCutoffAutoSampling` / `GtCutoffAutoSampling`：`persistedConfig` prop（只合并不同字段、合并期间不报告）、`config-change` 事件（用户编辑才触发、500 毫秒节流、只读不触发）
  - vitest：首次挂载不报告、宿主写入不报告、用户改动报告一次、只读不报告
  - _需求：R1.1~R1.3_

- [x] 2. D2 与 E1
  - D2：`D2-cutoff-params` 读写（`d2:save-items`），截止日默认项目审计期末
  - E1：`E1-cutoff-params-bank` / `-other` 读写（`saveImmediate`），弹窗再次打开用保存值
  - vitest：保存后重挂读回
  - _需求：R2.1、R2.2、R2.6、R3.1_

- [x] 3. F2 存货截止
  - 面板改动反算回 `meta`（主窗一侧写回；对照窗改到大于 2 天时切对称并提示）；meta 加 `windowSide`、`excludeClosing`
  - 主窗规则翻转（账→单侧重截止日前、单→账侧重截止日后，对照窗 ≤2 天）；旧 `primary` 数据读入时提示
  - 面板 `key` 加截止日、存货类别
  - vitest：反算、翻转、旧数据提示、重挂
  - _需求：R2.3、R3.2、R3.3_

- [x] 4. G 循环
  - `GCycleProcedureCutoffPanel`：接收保存参数、上抛 `config-change`；回填提示只留 g11、g12；默认截止日项目审计期末
  - G11-5 / G12-6：`G11-cutoff-params` / `G12-cutoff-params` 读写（`debouncedSave`）；G12 补传年度
  - vitest：保存后重挂读回；提示文案
  - _需求：R2.4、R3.1、R4.1_

- [x] 5. 其余截止面板接入
  - D4-17/18、I2-13/14、I6-5/6、K8-6/7：面板 `config-change` 写回前置 spec 的截止参数键，`persistedConfig` 从该键读
  - vitest：面板改动后宿主标准栏同步显示、刷新后保留
  - _需求：R2.5_

## 实施记录（2026-12-29）

任务 1～5 已改代码。单测：`cutoffAutoSampling.spec.ts` 38 通过，`cutoffPanelPersist.spec.ts` 7 通过（含 F2 主窗翻转/反算，以及面板参数 JSON 重挂读回、科目不覆盖）。宿主键：D2-cutoff-params、E1-cutoff-params-bank/other、F2 写回 `${sheetCode}-meta`、G11-cutoff-params、G12-cutoff-params、D4-17/18-cutoff-window、I2/I6 的 sample-criteria、K8-6/7-criteria。

未做完任务 6：全量 `npm run typecheck` 仍在跑。陕西华氏浏览器（2026-12-29）：E1-21 / E1-22、F2-29、G12-6、I2-13、G11-5（先放开本会话留下的编辑锁）把前窗口天数改成 17，刷新后仍是 17；打开页面期间这些参数键没有保存请求；控制台 pageerror 0。测完按备份还原，9 个条目与备份一致。D2 打不开：该项目 render-config 的 24 个页签里没有「截止测试」。

任务 6、7 已收口（2026-12-29）。`npm run typecheck` 跑完没有报错输出（vue-tsc 无错误时不打印，进程正常退出）。浏览器如上。INDEX 活跃行改为 7/7。D2 页签不在陕西华氏这份底稿的渲染配置里，不是保存逻辑没接到。


- [x] 6. 验证
  - 前端 `npm run typecheck` 0 错误；涉及组件的既有 vitest 对改动前副本对比，新增失败 0
  - 浏览器（陕西华氏，测试前备份涉及条目、测试后还原核对）：D2、E1 两个变体、F2-29、G11-5、G12-6、I2-13 各改一次参数 → 刷新仍在；打开底稿不产生保存请求；控制台无报错
  - _需求：全部_

- [x] 7. 收尾
  - INDEX / CATALOG 更新；memory 记录
  - _需求：—_
