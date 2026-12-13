# D1 公式中心读底稿实例 · 任务

> 按交付单元合并为 9 个任务；每个任务勾选须有代码 + 测试通过证据；外部依赖未实测的如实标 `[ ]`。
> 依赖：1 → 2 → 3 → 4 → 5；6 依赖 2；7 依赖 4；8 依赖 4、7；9 依赖 5、6、8。

- [x] 1. 标签规范 + 扫描器 + 生成物 + 一致性守卫
  - 定稿标签语法（含多块、`@expand`、`@source` 模板引用）；写 `gen_d1_formula_meta.py`（`--write/--check`）、生成物 `backend/data/formula_meta/d1.json`、`test_d1_formula_meta_gen.py`（一致、id 唯一、分类白名单、必有 sheet）
  - 验收：变异（改标签文字 / 删标签 / 改分类）各自变红
  - _R2.1 R2.2 R5.2_

- [x] 2. 给 D1 前端函数补标签 + 声明文件
  - 约 60 个 (a) 类函数补标签（以现有 JSDoc 为起点，约 42 个已含公式字符）；新建 `composables/d1FormulaDeclarations.ts` 承载无模块级导出的 `computed` 与 (b)(c) 类（约 22 条）
  - 验收：生成物条数 = 82（附注两版共用一份）；vitest 不受影响
  - _R2.1 R2.3_

- [x] 3. 实例展开服务 `d1_formula_instance.py`
  - 表过滤、种类展开、账龄段展开、稳定 id、当前值键；失败降级 `degraded`
  - 验收：单测覆盖「隐藏表 / 新增种类 / 无明细 / 5 年段 / 自定义段 / 值来源缺失」；种类推导与前端 `deriveD1NoteTypeRows` 对拍夹具
  - _R3.1–R3.5_

- [x] 4. 接入 `list_formulas` + 开关
  - `wp_formula._build_surfaced_formulas` 增加 D1 分支（仿 F2 先例）；`D1_INSTANCE_CATALOG_ENABLED`；响应新增可选字段
  - 验收：开关关 = 与现状字节一致；开关开 = 条目来自实例清单；其他循环零回归（`tests/formula_management` 全量）
  - _R1.1–R1.3 R7_

- [x] 5. 守卫改数据源 + 新增实例守卫 + 变异
  - `test_d1_surfaced_catalog_parity.py` 四判据读生成物，`FORMULA_PIN` 目录片段取元数据；新增「展开不丢条目」「稳定 id 唯一」；变异 5 类各自变红
  - _R5.1–R5.3_

- [x] 6. 收口归一：文案引用元数据 id
  - 推送规则 D1 的 `formula_text` → `formula_ref`（向后兼容）、`checklist_value_sources` 标签取元数据；重复文案守卫
  - 验收：`gen_formula_push_owned_keys --check`、规则加载校验、推送相关测试全过
  - _R4.1 R4.2_

- [x] 7. D1 全表测试数据填充
  - 复用 `tmp_d1_fill/` 脚本，补齐仍无数据的子表；`fill-` 前缀、写前备份、可 restore；覆盖 D1-1 至 D1-16 与附注
  - 验收：脚本读回对账全绿；统一刷新成功
  - _R6.1_

- [x] 8. 对账与浏览器实测
  - 改造前后各导出 82 条基线逐条对账；公式中心逐表核对条目、当前值、勾稽；新增种类 / 隐藏表场景实测；控制台 0 error
  - _R6.2 R6.3_

- [x] 9. 退役手写目录 + 收尾
  - 对账一致后默认开关为开；`D1_CATALOG` 手写条目删除（保留 `D1_NO_COMPUTATION_SHEETS` / `D1_SHARED_SHEETS` 声明）；更新 INDEX / memory / CATALOG
  - 验收：全量 `formula_management` + 推送 + 前端 D1 相关 vitest 全过
  - _R1.1 R7.2_
