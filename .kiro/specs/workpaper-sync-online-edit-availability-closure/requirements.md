# 需求：底稿在线编辑可用性收口（只改现有，不新增功能）

## 背景（2026-12-08 共享库与代码现查）

用户 2026-12-08 提出「HTML 生成 Excel 替换 OnlyOffice、按钮触发回写」。核对后：现有链路两个方向本来就是按钮触发
（「在线编辑」才生成 Excel，「结构化视图 / 保存并回到表单」才提取写回），问题不在触发方式。用户裁决「按建议来，
原则上优化修改，不新增」。本 spec 只做建议第 1 项（映射层与可用性），其余（导入导出统一到契约、上传 Excel 复用
提取流程、LLM 采纳写回、样板代码归并）另立。

现查事实：

| 项 | 数值 |
|---|---|
| 已发布在线编辑版本（底稿 × 入口的当前版本） | 99 个，其中 **49 个冻结契约与磁盘现行契约不一致**（47 个入口；和平药房 34、重药安徽 11、【测试】4），1 个无契约（`opaque-*`） |
| 同步操作失败 / 被拒 | 1,230 次里 259 次；**只集中在 5 个入口**，D4 营业收入占大头（行身份 / 骨架 / 结构类错误），D2 次之 |
| 11 月仍出现的失败 | D4：`adapter_unmanaged_region_drift`（11-21）、`roundtrip_projection_mismatch`（11-16）、`NameError`（11-17） |
| 静态四路检查 `verify_bidirectional_roundtrip.py --pg` | 92 个入口 91 过，N1 递延所得税资产 instrumentation 失败 |
| D4 整册真栈 `verify_d4_full_book_real_stack.py` | 跑不起来：`ObservedIdentityDriftError`（已发布结构 hash 与现算不一致） |
| 重发布 | `republish_entry_from_template.py` 不先发新定义，契约变过就被 `StaleAdapterError` 拒；D1 / L 循环各有一份专用脚本先发定义 |

结论：失效版本（契约改了没重发布）比映射错误影响面更大；映射错误集中在少数复杂入口；现有体检脚本只覆盖静态四路和 D1 / D4 两个入口的整册往返。

## 需求

### R1 全量体检：一次看清每个已发布版本能不能用

1. 现有 `verify_bidirectional_roundtrip.py --pg` 的第 ⑤ 路扩为：逐个「底稿 × 入口」当前版本，比对冻结契约 / 模板 / instrumentation digest 与磁盘现算值，判 `current / stale / no_contract`。
2. 现有 `verify_d1_full_book_real_stack.py` 改为按入口参数化（`--entry`、`--wp-id`、`--all-current`），对判为 `current` 的版本跑「生成 → 提取 → 受管区外字节不变 → 往返等价」，全程只读（不提交、不写 artifact 到正式目录）。`verify_d4_full_book_real_stack.py` 并入后删除。
3. 报告按「底稿 × 入口」一行，列客户、状态、失败阶段与错误码；同一份报告供 R2 / R3 取清单。
4. 已知不能参数化的入口（多 store、两级动态等特例）在报告里显式标「未覆盖 + 原因」，不得静默跳过。

### R2 重发布一步化

1. `republish_entry_from_template.py` 在发新版本前，用现有 `ProjectionDefinitionProvisioner` / 各入口 `publish_definitions` 先发（或复用）新的 template / instrumentation / contract / bundle；`--check` 预演这一步并回滚，报告将复用 / 新建哪些阶段。
2. 支持按 R1 报告批量处理（`--from-report`），逐个底稿独立事务；有人在线编辑的跳过并写明原因；任一失败不影响其他。
3. 写真实项目前必须逐批得到用户放行；【测试】项目可直接执行。
4. 与业务数据不冲突：用底稿当前 store 发新版本（现脚本行为），store 行身份与骨架不匹配时给出具体字段，不得退回传空 store 掩盖问题。
5. `fix_d1_republish_representation.py`、`fix_l_cycle_republish_representation.py` 的能力并入后删除。

### R3 现存映射失败逐类修根因

1. 先按 R2 把失效版本重发布，再按 R1 报告取「仍失败」清单，逐类复现（真实底稿回放，不改数据）。
2. 已知待查：N1 instrumentation 受管行区间、D4 受管区外结构漂移与往返不一致、D4 `NameError`。
3. 每类修主代码根因，并加用该真实形态做夹具的回归用例与变异证明；不得通过放宽等价判据或加豁免让报告变绿。

### R4 发布后不再悄悄失效

1. 现有 `check_sync_provider_golden_digest.py --update` 在契约 digest 变化时，打印受影响入口并提示「已发布版本需重发布」及 R2 命令（不连库，只提示）。
2. 前端「在线编辑不可用」的原因里，冻结契约与现行契约不一致时明确写「底稿模板已更新，需重新发布在线编辑版本」，而不是笼统的「未通过运行时校验」。

## 验收

- R1 报告覆盖全部已发布版本，「未覆盖」项逐条有原因。
- R2 执行后，报告里 `stale` 只剩用户未放行的批次。
- R3 处理后，`current` 版本整册往返全部通过，或剩余项逐条登记原因与后续 owner。
- 删除的脚本无残留调用方；改动处测试与变异证明齐全。
