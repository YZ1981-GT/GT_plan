# 任务

- [x] 1. 目录登记：`b_cycle_ie_manifest.yaml`、生成器 `_ALL_CYCLES` 加 `b`
- [x] 2. 服务层冲突策略（`merge_rows` 只填空位、`import_data` 三策略）与批量适配器 `_b_cycle_adapters.py`
- [x] 3. 循环显示名 `cycle_display_name`（对话框 / README）
- [x] 4. 发新目录批次并同步钉死清单四处、两个生成物、前端生成注册表
- [x] 5. 守卫更新（ie-sync 循环组、x3 清单登记字面量、IE 台账注册触发、usability 名称、前缀可达性设计形态 B 清单）与新测试 `test_b60_bulk_adapter.py`
- [x] 6. 变异测试与回归差集
- [x] 7. 隔离副本库 + 隔离后端 / 前端浏览器实测（批量导出 → 改值 → 批量导入），共享库零写入
- [x] 8. 文档（INDEX / CATALOG / memory）与提交推送，清理副本库与 worktree

## 验收记录（2026-12-31）

- 目录批次 `20261231103446`（`generate_catalog.py --check` 0）；`check_ie_catalog_sync` / `check_x3_deviation_registry --check` / `fix_acnr_dangling_api_prefix --check` / `fix_acnr_catalog_ie_gap --check` / `gen_cycle_import_export_registry.py --check`（79 / 89）均 0。
- 新测试 `test_b60_bulk_adapter.py` 12 例、`test_ie_prefix_shape_b_by_design.py` 2 例通过；前缀可达性守卫新增设计形态 B 清单（见 design「守卫」末条）。
- 变异 15/15 KILLED（`tmp_b60_bulk/mutate.py`）：适配器不传策略、拒绝当成功、只填空位不跳过已有格、拒绝不判、拒绝不看是否改动、未知策略不拒、B 无中文名、包不导入 B 适配器、生成器不纳入 b、设计形态 B 清单漏 b60 / 越过基线 / 连基线一起塞可达前缀、不可达清单不并设计形态 B、给 B60-1 工时面板挂 `b60-hour-budget` dropdown、前端镜像比对改回含设计形态 B（对照）。
- 回归差集（对 HEAD `20eac7e0c` 的 worktree，同条件不连库）：后端 273 个守卫 / 相关文件，新增红 3 条已逐条处理（生成器差量判据、前缀可达性、CATALOG 漂移）；前端 25 个 spec 新增红 0、修复 1：`cycleImportExportRegistry.spec`「运行期前缀 ⊆ registry ∪ GAP_REGISTRY」在 HEAD 即红，是 v1.0.757 新增 B60 路由时没登记 registry / 豁免表，上一批回归漏掉，本批 B60-1 进 catalog 后由生成器派生进 registry 而转绿。`test_ie_lifecycle_guard_coverage::test_five_class_guards_actually_pass` 在 HEAD 同样红（不连库的 2 个错误 + `test_wp_template_deref` 1 红），非本批。
- 隔离副本库 `gt_b60_bulk_1231`（共享库去掉 `tb_ledger` / `tb_aux_ledger` 数据，1071 MB）+ 隔离后端 9987（Redis 库 7）+ 隔离前端 3037，无头浏览器 10/10：空白模板填数导入、导出数据改值导入、原样导回标「未修改」不写库、B60 主底稿条目指纹不变、共享库 B60-1 工时行仍为 0。
- 已知：包内文件名 `B/B60/B60-1_B61-1工时预算与控制板_按阶段_*.xlsx` 沿用目录里的 sheet 名（属于 15 个页签名对不上之一），按用户要求本批不修。
