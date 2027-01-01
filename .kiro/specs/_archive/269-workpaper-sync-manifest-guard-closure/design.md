# 设计：工作底稿同步清册守卫收口

## 1. 复核门（R1）

### 1.1 23 个变化挂点的复核结论

复核材料：`tmp_page_4xx_autosave/review_mounts2.txt`（新旧挂点逐条对比）、`review_attr.txt`（属性差异）、`review_rebuilt.txt`（overlay 套用后重建的挂点）。

| 类别 | 数量 | 变化 | 结论 |
|---|---|---|---|
| L/M 宿主 | 18 | `:sheet-name="props.sheetName"` → `props.sheetName ?? ''` | 只给空值兜底，身份、能力不变 |
| 纯行号位移 | 5 | D1、GtWpRenderer、D4 客户结构、D4 截止正向 / 反向 | 行号变，属性不变 |
| D4 截止 | 2（含在上一行） | 静态 `entry-id` → `:entry-id="D4_TAB_ENTRY_ID"`（D4TabCutoffForward.vue:330 注释写明有意） | 动态绑定由 overlay 规则补身份，重建后挂点与旧版相同 |

入口集合 197、统计、能力均不变。136 条入口只有 `profile_source` 变（行号），另 18 条 `wp_match` 的 sheet 表达式变（`?? ''`）。先例：`3bedd1d34`「复核批准 approved_source_digest（D1 宿主挂点行号位移）」。

### 1.2 步骤

1. 现算 `discover_source()["sourceDigest"]`，替换 overlay 里唯一一处旧摘要。
2. `generate_workpaper_sync_manifest.py --apply`，再 `generate_workpaper_sync_artifacts.py --write`，两者 `--check` 退出 0。
3. 遗留基线守卫 `test_workpaper_sync_legacy_baseline.py` 绿（必要时 `generate_workpaper_sync_legacy_baseline.py --apply`）。

## 2. task73 判据改写（R2）

共用辅助函数：

- `_independent_adjudicated(manifest)`：独立入口里 `capability` 非 `None`、非 `unreachable` 的那些。分层推导与 RG 用例改用它。
- `_observable_independent(manifest)`：独立、非 `unreachable`、非补充入口。观察器类用例用它（待裁决入口有真实挂点，照样要能观察）。
- `_pending_ids(manifest)`：独立入口里 `capability is None` 的 id 集合。断言报告 `unadjudicated` 与它相等，并断言每条都是 `adjudication_state == "pending"`。
- `_is_supplemental(entry)` / `_assert_supplemental_entries_stay_pending(manifest)`：`profile_source.kind == "supplemental_entry"` 的入口；断言它们 `mounts=[]`、`capability=None`、`pending`。

| 用例 | 现状为什么红 | 改法 | 打红分支 |
|---|---|---|---|
| `test_provenance_points_at_real_source_lines` | 补充入口无 `editability_fact` | 普通入口照旧逐行核对；补充入口断言 `profile_from_entry_id` 指向清册里存在的入口、自身 `mounts=[]`、待裁决 | 指针指向不存在入口时红 |
| `test_flipping_every_capability_leaves_the_profile_byte_identical` | `bidirectional→single_onlyoffice` 与 A101 `verdict=exists` 冲突，生成器拒绝 | 翻转表改 `bidirectional→single_html`；其余不变（仍要求 ≥100 条真变、profile 逐字节不变） | 变化条数 <100 或 profile 变时红 |
| `test_room_observation_ignores_the_manifest_room_model` | 用 `_independent_reachable` 含补充入口 | 改用已裁决集合并排除补充入口；补充入口另断言待裁决 | 原判据保留 |
| `test_unreachable_host_is_derived_from_zero_inbound_references` | 真实数据 0 条 unreachable | 合成 `HostSourceFacts(inbound_references=())` 推出 unreachable，有入边的对照推出非 unreachable（照测试 720-740 行先例） | 推导恒返回同一值时红 |
| `test_report_has_no_missing_profile_and_real_drift` | 分层推导撞 `capability=None` | 用已裁决集合；断言 `unadjudicated == _pending_ids`；评估条数下限按现扫改（已裁决约 68 条独立入口） | 报告多 / 少一条时红 |
| `test_rg15_fires_on_real_entries…` | 真实反例 0 条 | 合成 profile 与 capability 矛盾的样本必抛、合规样本不抛；真实已裁决入口全部不抛 | 规则恒通过或恒抛时红 |
| `test_rg16_fires_on_single_capability_hosts…` | 0 条 single_* | single_* 用合成 descriptor；bidirectional 用真实数据必不抛 | 同上 |
| `test_drift_shrinks_to_the_rg15_layer…` | 要求 RG-15 层非空 | 去掉非空要求；用 `_mtime_coupled_observer` 证明 RG-17 层非空、合规观察器下漂移是它的真子集 | 摘掉 RG-17 时红 |
| `test_descriptor_is_absent_exactly_for_unreachable_hosts` | 补充入口观察不出 descriptor | 排除补充入口；补充入口断言待裁决 | 原判据保留 |
| `test_profile_drift_is_a_registered_blocking_fact` | 要求真实漂移非空 | 保留「门禁事实 == 报告漂移」等式；另用 monkeypatch 让观察器返回 mtime 耦合事实，证明门禁真消费非空漂移 | 门禁不读漂移时红 |
| `test_reachability_and_reviewed_unreachable_rule_must_agree` | `unreachable_rules=[]`，无可翻规则 | 合成一条指向可达宿主的 unreachable 规则，期望生成器抛 `inbound references`（生成器约 954 行） | 生成器不校验时红 |

## 3. discovery 判据改写（R3）

| 用例 | 改法 |
|---|---|
| `test_declared_stats_equal_the_recomputed_stats` / `test_the_check_detects_a_hand_edited_stats_block` | `_recount` 排除 `capability=None` 并重算 `unadjudicated_count`；断言 `None` 只出现在 `pending` / 继承入口 |
| `test_mount_components_and_flag_agree_with_the_source` | 补充入口单独断言 `mount_components=[]`，且补充入口 id 集合 == `overlay.supplemental_entries` 的 id |
| `test_only_sync_host_entries_use_the_sync_resolver`（含 live facts 版） | 期望值改为字面常量 `"sync_bridge_room_service"` |
| `test_the_a51_adjudication_is_redeemable_again` | 断言如实待裁决：目标 `bidirectional`、阻断项非空、`adapter_id is None`、来源为 abcs 切片；覆盖项的 resolver / html_store 已生效 |

## 4. 变异脚本（R4）

`mutate_sync_editor_host_discovery.py` 的 M05 锚点改为 `"canonical_resolver": "sync_bridge_room_service"`。跑全部变异，记录 KILLED 数。

> 实施后更新：测试转绿后 M01 实测 GREEN（20 passed）。原锚点只改发现器 `TARGETS` 的 Map 键，而 import 进来的挂点按 `canonicalFile` 认组件（`collectBindings`），键只管没写 import 的全局标签 ⇒ 等价变异；此前测试文件本身是红的，把它掩盖了。只改 `canonicalFile` 又会经全局标签照样发现、红在「源码文件不存在」。改为删掉整条白名单项，`must_contain="stale overlay overrides"`。发现器文件是 CRLF，脚本按目标文件换行符换算多行锚点（原先算了 `newline` 没用）。task73 另写一次性变异 13 条（`tmp_wpsync_closure/mutate_task73.py`），覆盖本次改写的每条判据。

> 实施后更新（行数门）：task73 改写后超过行数门基线，第 5、6 节移到新文件 `test_task73_cross_rules_real_manifest.py`，共用常量与推导放进 `_test_task73_manifest_support.py`；夹具不导出，留在各测试文件里。

## 5. 不做的事

- 不改生成器、`entry_source_facts`、`registry` 与 overlay 默认值。
- 不给 a51 补 `adapter_id`。
- 补充入口观察器签名调整另议。
