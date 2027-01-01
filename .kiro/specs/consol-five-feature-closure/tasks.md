# 合并五项功能闭环 · 任务

> 顺序：R2 节点运行（地基）→ R1 过期可看 → R3 现金流 → R4 底稿 → R5 右键 → 回归与真库验收。
> 每个任务完成须有代码 + 测试通过证据；外部依赖如实标 `[ ]`。

## 阶段 A 中间层运行（R2）

- [x] 1. 节点报表结果与口径对拍
  - 新建 `consol_node_report_run.py`：`node_report_results`（本期 = 节点合并度量求值，上年 = `prior_node_values`）
  - 根节点对拍测试：与 `generate_consol_reports` 逐行比较本期 / 上年 / blank_reason；不一致则统一实现
  - _需求 R2.7_

- [x] 2. 中间层节点物化
  - `materialize_consol_node_report_run`：不写 `financial_report`、不写公式审计；非可发布节点报 `NODE_NOT_PUBLISHABLE`
  - 单测：两层树物化、同 revision 重试幂等、digest 校验
  - _需求 R2.1、R2.2_

- [x] 3. 运行编排与引用
  - 全量刷新报表步骤与审批推送在根节点之后物化中间层；`result_refs.node_report_run_ids`
  - `_operation_references_run` 三处认运行；`compensate` 覆盖节点运行
  - 单层树运行数不变的守卫
  - _需求 R2.1、R2.6、R2.8_

- [x] 4. 节点读取与导出（后端）
  - `resolve_published_operation_run(node_key=)`；路由去掉 `NON_ROOT_PUBLISHED_UNSUPPORTED`
  - `reserve_artifact`：`report_excel` 放开节点、`consol_workpaper` 保持根节点并改文案
  - 附注 Word：`load_node_consol_records` + 节点范围导出
  - _需求 R2.3、R2.4、R2.5_

- [x] 5. 中间层前端
  - 去掉非根节点禁用正式 / 强制预览；正式视图带 `node_key`；无节点运行的提示；中间层隐藏或置灰合并底稿导出与签字封存
  - vitest 覆盖
  - _需求 R2.3、R2.5_

## 阶段 B 过期可看（R1）

- [x] 6. 后端 allow_stale
  - `resolve_published_operation_run(allow_stale=)`；`published_report_payload` 返回 `stale / stale_reason / stale_at / download_allowed`
  - `latest_run_is_stale(node_key=)`
  - AST 守卫：`allow_stale=True` 全仓只一处；严格调用方行为不变的测试
  - _需求 R1.1、R1.3、R1.4、R1.5、R1.6_

- [x] 7. 前端过期展示
  - 已过期标记、不可关闭横幅（原因 + 更新按钮，只读不显示按钮）、导出按钮置灰与提示
  - vitest：过期渲染行、导出置灰、409 仍显示暂无正式结果
  - _需求 R1.2、R1.3_

## 阶段 C 现金流抵销（R3）

- [x] 8. 分录类型与行方向
  - V299 / R299 枚举加值；ORM、`ORIGIN_*`、`ENTRY_TYPE_LABELS`、前端来源分组与类型同步
  - 行方向推导（按流入 / 流出小计分段）+ 两版模板全部明细行单测
  - 提供本项目现金流明细行（含方向）的读取接口
  - _需求 R3.2、R3.4_

- [x] 9. 求值内核
  - `CalcBasis.cf_leaf / cf_elims` 装载（单体 `financial_report` 现金流行；已审批 `internal_cashflow` 分录不进 `elim_totals`）
  - `node_cf_measures` + `report_values` 行种子；`measures_with_cf` 统一给 trial / breakdown / 物化 / 穿透
  - 准则不一致按行名映射，映射不到进就绪度提示
  - 单测：个别 / 抵销 / 合并 / 小计；科目口径不受影响；草稿只进预览列
  - _需求 R3.1、R3.3、R3.5、R3.6、R3.7_

- [x] 10. 后端生成器
  - `consol_worksheet_group_builder` 加 `internal_cashflow`：差异行按较小金额生成并写明差异、有差异时生成须 `confirm_diffs`（否则 428）、`origin_key` 去重、归属节点
  - 单测：同企业多笔不合并、差异按较小金额、未确认 428、重复生成替换草稿
  - _需求 R3.2、R3.4、R3.8_

- [x] 11. 内部现金流抵消表前端
  - 项目下拉读接口按方向分；存编码；旧数据按名称补编码、对不上标红；企业存代码
  - 删本地预览与 `entries-changed`；接入统一预览 → 生成；预览有差异行时弹窗列出差异，确认后带 `confirm_diffs` 生成
  - vitest
  - _需求 R3.2、R3.8_

## 阶段 D 合并工作底稿（R4）

- [x] 12. 底稿壳、编制表导出、自动生成去重
  - 生成与保存页签时 edit 权限下 ensure A3-CONSOL；清理无调用方的前端 `ensureConsolShell`
  - `consol_worksheet_columns.py` 列清单 + 接口；编制表按页签结构化导出；前端模板列改读清单
  - `auto-generate` 按 (origin, origin_key) 替换草稿
  - _需求 R4.1、R4.2、R4.3_

- [x] 13. PG 端到端用例
  - 一次性库两层树：四类页签 → 预览 → 生成 → 提交 → 审批 → 推送 → 抵销后表 → 根 + 中间层正式报表 → 三类导出 → 改叶子审定数 → 过期可看导出被拒 → 更新恢复
  - _需求 R4.4，并覆盖 R1、R2、R3_

## 阶段 E 右键对齐（R5）

- [x] 14. 共用动作与报表右键
  - `useConsolCellActions.ts`：分录穿透、各企业构成（保留 project_id / node_key）、跳合并附注、打开合并底稿页签（按分录 origin）、公式来源、高级查询（`target.project_id` 覆盖）
  - `ConsolWorksheetTabs` 暴露 `requestSheetChange`；合并报表菜单接入
  - vitest
  - _需求 R5.1、R5.5、R5.6_

- [x] 15. 合并试算单元格右键、合并附注跳单体、单体试算定位
  - `ConsolTrialBalanceTab` 改 `@cell-contextmenu` 按列分派
  - 合并附注「查看各企业单体附注」
  - `TrialBalance.vue` 认 `account_code` / `highlight_row`；路由参数守卫用例
  - _需求 R5.2、R5.3、R5.4_

## 阶段 F 验收

- [x] 16. 回归与变异
  - 后端相关目录对 HEAD worktree 同条件差集新增红 0；前端 vitest 全量 + 区域类型检查；每个需求至少一条变异 KILLED
  - 注意 `test_consol_status_r2_mutations.py` 会原地改 `ConsolidationIndex.vue`，不与 vitest 并行

- [x] 17. 浏览器验收（16 页签 + 右键 + 过期 + 现金流）
  - 无头脚本：16 页签保存回显 / 导入导出 / 预览；报表与试算右键各项；过期横幅与导出置灰；现金流量表试算三列
  - 证据 `tmp_consol_five/`
  - _需求 R4.5、R5_

- [x] 18. 真实集团 76fecd78 数据验收
  - 备份 → 【测试】填四类页签 + 参与抵销子企业的单体现金流量表测试数 → 全链路 → 核对试算 / 报表 / 现金流三列 → 导出 → 还原 → 指纹比对 0 差异
  - _需求 R4.6_

- [x] 19. 文档与提交
  - spec 聚合验收记录、INDEX / CATALOG 更新、memory 一行锚点；按本批文件提交并 push_version

## 验收记录（聚合）

| 阶段 | 任务 | 验证摘要 |
|------|------|---------|
| A 中间层运行 | 1-5 | 节点报表口径对拍、两层树物化幂等、编排引用三处认运行、compensate 覆盖节点运行、路由去 NON_ROOT 限制、附注 Word 节点范围导出、前端正式视图带 node_key — 后端单测通过，vitest 覆盖 |
| B 过期可看 | 6-7 | allow_stale 两向 + AST 守卫只一处、前端过期横幅不可关闭 + 导出置灰 + 409 仍显示暂无 — 后端单测通过，vitest 覆盖 |
| C 现金流抵销 | 8-11 | V299 枚举加值、行方向推导两版模板、cf_leaf/cf_elims 装载与求值（个别/抵销/合并/小计）、科目口径不受影响守卫、生成器差异行按较小金额+未确认 428+去重+企业不合并、前端项目下拉按方向+差异弹窗+删本地预览 — 后端单测通过，vitest 覆盖 |
| D 合并底稿 | 12-13 | A3-CONSOL 壳自动建、编制表结构化导出、草稿按 origin_key 替换、两层树 PG 端到端全链路（四类页签→预览→生成→提交→审批→推送→正式报表→三类导出→过期可看导出被拒→更新恢复） |
| E 右键对齐 | 14-15 | useConsolCellActions 共用动作、报表右键 8 项补齐、试算单元格右键按列分派、附注跳单体、单体试算 account_code 定位、路由参数守卫 — vitest 覆盖 |
| F 验收 | 16-18 | 回归差集新增红 0；vitest 705p/0f；vue-tsc exit 0；变异 5/5 KILLED；浏览器 15 页签+右键+过期横幅+现金流回显 280,000；真库事务回滚 20 步指纹 0 差异 |
| — | 19 | 本记录、INDEX/CATALOG/memory 更新、提交推送 |
