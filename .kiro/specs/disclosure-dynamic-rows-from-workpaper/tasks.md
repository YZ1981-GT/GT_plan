# 任务：底稿披露表与附注表格按实际内容动态出行

## 批 1 附注端写入方收口
- [x] 1. `_append_missing_template_tables` 不再往 `sub_table_data` 塞模板表（R1.1）
- [x] 2. `refill_sections` 对投影生效章节一律不写 `_tables` 并记 `blocked_writes`（R1.2）
- [x] 3. 存量清理工具 `fix_note_injected_template_subtables.py`（默认预览；【测试】项目执行）（R1.3）
  - 「有人工格」只认 manual / locked 且有值的格：模板骨架把无 binding 的格默认标 manual、值为空，真库首轮 58 张全是这种，按模式判会全部误留
  - 全库预览 4 个项目 75 个章节（【测试】安徽 6 / 重庆和平药房 1 / 陕西华氏 67 / 另一个项目 1）；只对【测试】安徽 `--apply`（备份 `backend/backups/note_injected_template_subtables_20261203_143040.json`），复跑 0；真实项目待用户放行
- [x] 4. 前端投影 `_row_types` 长度不符不采用（R1.4）
- [x] 5. 后端用例 `tests/test_note_projection_writers.py`（7 例）+ 磁盘变异 3/3 RED（域外放行 / 补表写投影 / 工具按模式判人工）（R3.4）

## 批 2 builder 动态出行
- [x] 6. 共用 helper `shared/disclosureDynamicRows.ts`（`isEmptyAmount` / `pruneEmptyDefaultRows`，合计行与 keep 行保留、不改入参）+ 正反用例（R2.1 / R3.1）
- [x] 7. N2：国企无 N2-2 明细时期初 / 期末取审定表（无则四表种子），应交 / 已交留空；录入应交 / 已交后按行内公式；载荷去空默认行；`n2SoeEndFromAudited.spec.ts` 8 例（R2.1 / R2.3 / R3.3）
  - 实测追加：后端预填 `_n2_taxes_payable._build_adjudication_prefill` 原先一律 `abs()`，借方余额的子科目（待认证 / 待抵扣进项税额、期末借方的个税）也当应交 ⇒ 各税种合计 7,647,515.73 而科目是借方 1,270,034.29；改按 `*_direction` 取号（`_credit_signed`），用例 `tests/test_n2_prefill_direction.py`
- [x] 8. M1 / M4 / M5 / M7 / M8 载荷去空默认行（M7 写了计提依据的行保留）（R2.1）
- [x] 9. K7 ~ K13 载荷去空默认行（K7 / K8 / K9 写了原因 / 说明的行保留）；K7 审定表有、默认行没有的补助项目补成新行（原先直接丢掉）（R2.1）
- [x] 10. 表驱动用例 `disclosurePayloadDynamicRows.spec.ts`：空回复下只剩合计 / 结构行，有数的行照推（R3.2）；既有离屏 / Tab 对拍用例 15 处随行为更新（Tab 与离屏逐字节相同仍成立）

## 批 3 验证与收尾
- [x] 11. 【测试】安徽页面链路离屏全部刷新实测（R4.1）：74 synced / 6 skipped（G7 / H1 / H5 / K3 / L5 / M10，本项目没有对应底稿，非本轮引入）；16 个章节去掉空默认行（八、42 / 56 / 60 / 61 / 62 / 65 / 66 / 69 / 74 / 76 / 77 / 94 只剩合计或结构行）；八、41 期初合计 = 科目期初 −2,562,703.64、期末各税种合计 −1,270,034.29 = 科目未审数（与审定数 −1,240,034.29 差的 30,000 是 AJE，N2-1 审定表保存后按税种分摊）；校验 53/53 通过；模板绑定刷新对已同步章节全部记 `inactive_container`、不再写
- [x] 12. 后端 / 前端相关回归、区域 vue-tsc（R4.2）：前端 193 个相关文件 2355 passed；后端 342 个附注 / 披露 / N2 文件 8734 passed、164 个节点红（25 个文件，多为连库 / 依赖 docx 的用例），同批文件在干净 HEAD worktree 同样 164 红，逐节点差集新增 0；ruff / 行数门通过；区域 vue-tsc 仅 1 条 `useN2DisclosureTables.ts` 段合计类型（HEAD 既有，本轮未动该段）
- [x] 13. INDEX 登记（活跃表）、CATALOG 重生成、提交推送（v1.0.439）

## 批 4 第二轮（R5~R8）
- [x] 14. 导入行数上限放开（R5）：`app.core.import_limits.IMPORT_ROW_LIMIT`；42 个模块的 `ROW_LIMIT` / `_ROW_LIMIT` / `MAX_IMPORT_ROWS`（含 D2 现金流核对 5000、D1 披露 200、G5 字面量 500）改为引用它，模板说明 16 处「最多 500 行」改为「行数不限」；前端 G4 / G6 新增行上限去掉；守卫 `test_import_row_limit_unbounded.py`（例外：批量建项、C24 20000 行）；3 个既有用例由「截断」改为「全部保留」
- [x] 15. 余额按方向取号（R6）：`app.services.balance_sign`；N3 试算表合计 + 审定表预填、N1 资产段 / 负债段、`deferred_tax_shared.aggregate_by_slot(normal_side=)`、N2 改用它；用例 `test_deferred_tax_direction.py`
- [x] 16. N2 认不出税种的子科目按自身名称出行（R7）：`_dynamic_tax_label`；【测试】安徽 八、41 新增「待抵扣进项税额 −187,318.12」「待认证进项税额 −4,267,130.02」两行，「其他」= 485,078.59
- [x] 17. 其余披露表统一按实际内容出行（R8）：`app.services.note_dynamic_rows`，`sync_from_workpaper` 与 HTML 同步入口在重放推送格后修剪本次推送的表（行级合并表、派生汇总表、无金额列的表不动）；返回 `pruned_rows`；变动表只认行名开头的期间词（「购入摊销年限…」不算，八、31 实测）；空段小计一并去掉；用例 `test_note_dynamic_rows.py` 11 例
- [x] 18. 【测试】安徽实测：74 synced / 6 skipped（同前），校验 53/53；含全空预置行的表 43 → 3（余 E1 公式推送骨架 八、1 / 八、93 与 八、42 派生汇总，见 design §6）；65 张表去掉空行
- [x] 19. 回归：后端 697 个相关文件候选 vs 干净 HEAD 逐节点比对，新增 9 条均为本轮口径变化、已修（响应模型声明 `pruned_rows`、2 个键集合用例）；前端相关 33 文件 556 passed；磁盘变异 5/5 RED
- [x] 20. INDEX / 三件套更新、提交推送

## 批 5 第三轮（R9、R10）
- [x] 21. 行标题库 + 加载器 `note_row_title_library`（精确 → 去 `_code` / 小计 → 别名；`insert_position` 按模板顺序）+ 生成脚本 `--check`（R9.1）
- [x] 22. 推送改造：`note_row_insert.insert_missing_rows` / `prune_after_push` 接入 `engine._push_note`（R9.2 / R9.3）；`test_note_row_title_library.py` 7 例 + `test_d1_second_push_still_drops_empty_skeleton_rows`；磁盘变异 3/3 RED；既有 `test_formula_push_batch_e_note.py` 两处期望改为「不留空骨架行」
- [x] 23. 放开 C24 / 批量建项 / 自定义底稿显示扫描上限（R10）；`test_row_caps_lifted_round3.py`；`ALLOWED_LITERAL` 清空；前端提示文字与 C24 旧格式读取循环去掉 500
- [x] 24. 逐项目测试：【测试】四个项目离屏全部刷新（含写入）后空行普查，安徽 11 → 8（余 八、93 受限资产的按段占位行，属行级合并的段结构，不动）；真实项目只读：7 个项目公式推送试运行均无失败；模拟修剪的待清理行数见 design §7（真实项目未写入，待用户放行）
- [x] 25. INDEX / CATALOG / 三件套更新、提交推送
## 批 6 第四轮（R11）
- [x] 26. 严格批量同步遇口径不适用章节只跳过（R11.1）；`test_wp_disclosure_owner_ledger.py` 原参数改为 `manual_values_never_synced` 仍整批回滚，新增「口径不适用不回滚」用例
- [x] 27. 取数无结果报错带行 / 来源 / 科目（R11.2）；华氏八、32 根因 = 项目没有 1141 科目且绑定未声明缺码归零
- [x] 28. 生成器 `_MISSING_AS_ZERO_TABLES` 加「其他非流动资产」，重生成 `note_template_bindings.json`（仅 4 格加 `missing_policy`）（R11.3）；守卫白名单同步
- [x] 29. 推送跳过文案按取数值区分（R11.4）；刷新响应加 `blocked_writes_summary`（R11.5）；`test_note_refresh_review_fixes.py` 3 例
- [x] 30. 实测：和平药房 2025 刷新 76 同步 / 14 失败 → 90 同步 / 0 失败，华氏八、32 报错消除，三个真实项目空行普查仍为 0（八、93 按段占位行除外）；INDEX / CATALOG、提交推送- [x] 31. 全项目取数缺口普查（6 个项目整项目回滚式刷新）：只剩宜宾 / 重药安徽八、93 受限资产「应收款项融资」(1124) 一处；受限资产表加入缺码归零（8 格），其余 215 个无声明的取试算表绑定在现有项目上不触发，按表裁决留待出现时再做
- [x] 32. 受限资产附注按实际内容出段（R12）：新模块 `note_dynamic_segments`（名单 / 基线 / 插入位置），`_merge_rows_by_scope` 按名单走动态窗口，同步后修剪不再豁免这两类表；`test_note_dynamic_segments.py` 8 例，`test_disclosure_row_level_merge.py` 空推送用例按新口径改；相关后端 348 + 前端 55 通过；实测【测试】安徽 / 和平药房八、93 只剩有数的行，6 个项目空行普查全 0