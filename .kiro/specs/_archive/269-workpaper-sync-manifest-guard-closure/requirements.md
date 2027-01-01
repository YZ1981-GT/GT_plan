# 需求：工作底稿同步清册守卫收口

## 背景

`page-4xx-and-open-without-write` R5 收口后，主工作区 HEAD 上 `backend/tests/workpaper_sync/` 有两份测试文件共 23 个用例失败：

- `test_task73_entry_profile_manifest.py` 16 个
- `test_sync_editor_host_discovery_contract.py` 7 个

两份 context-gatherer 调查报告的结论：23 个里 **0 个是生产缺陷**，分两类。

- **A 类：复核门未更新。** 23 个宿主挂点的源码改了，`workpaper_sync_entry_overlay.json` 的 `approved_source_digest` 仍是旧值（`b13c406e…`），清册生成器按设计拒绝重生成（`generate_workpaper_sync_manifest.py:695`），清册与前端投影停在旧版本。重生成后 task73 16→11、discovery 7→6。
- **B 类：测试判据过时。** 剩下 17 个的判据写在 2026-11-01 之前，与现行模型不符：
  1. 待裁决模型（`eaa655686`）：77 条独立入口 `capability=None` + `adjudication_state=pending`，`registry.build_report` 跳过它们，测试的 `_independent_reachable` 不跳过 ⇒ `capability_of` 抛「capability 未登记: None」。
  2. 现在全部已裁决入口都是 `bidirectional`（112 条），`single_*` 0 条、`unreachable` 0 条、`overlay.unreachable_rules=[]` ⇒ 要求「真实数据上还有反例」的判据永远不能通过。
  3. 补充入口 `xlsx/gt-d2-inspection` 没有挂点（`mounts=[]`），`profile_source` 是 `supplemental_entry` 指针，没有 `editability_fact` ⇒ 观察器抛错。
  4. 默认 canonical resolver 是 `sync_bridge_room_service`（`ae318ce9d` 起），测试期望从未提交过的 `sync_bridge_editor_host`。
  5. a51 覆盖项 `adapter_id=null` + `bidirectional` 按设计停在待裁决（abcs 切片阻断项 BP-1..BP-7）。

另：`backend/scripts/diagnose/mutate_sync_editor_host_discovery.py` 的 M05 变异锚点写的是旧 resolver 名，变异替换不到任何文本。

## R1 复核门

1.1 逐个复核 23 个变化挂点，结论写进 design：18 个 L/M 宿主 `:sheet-name="props.sheetName"` → `props.sheetName ?? ''`；5 个纯行号位移；D4 截止正反向把静态 `entry-id` 换成 `:entry-id="D4_TAB_ENTRY_ID"`，身份由 overlay 规则提供，重建后挂点相同。
1.2 复核确认入口集合（197）、统计与能力不变后，才把 `approved_source_digest` 更新为当前源码摘要（实施时现算）。
1.3 重生成清册、遗留基线、当前状态、循环投影与两个前端 `.generated.ts`，`--check` 通过。

## R2 task73 判据改写

2.1 RG-15/16/17 分层推导只评估已裁决入口（排除 `capability=None` 与 `unreachable`），并断言报告里的 `unadjudicated` 恰好等于待裁决入口集合。
2.2 「真实数据上有反例」类判据改为「合成反例 + 对照」：规则对反例必红、对合规样本必绿；真实数据只断言与报告逐条相等。
2.3 补充入口单独断言：指针指向存在的源入口、保持待裁决、不参与观察器。
2.4 反重言式（翻转全部 capability 后 profile 逐字节不变）在全是 `bidirectional` 的现状下仍要真翻（例如翻成 `single_html`）。
2.5 生成器 fail-closed 判据用合成规则触发（例如指向可达宿主的 unreachable 规则必须报 `inbound references`）。

## R3 discovery 判据改写

3.1 统计重算排除 `capability=None`，并核对 `unadjudicated_count`；`None` 只允许出现在待裁决 / 继承入口。
3.2 补充入口的挂点组件为空单独断言，且补充入口集合等于 `overlay.supplemental_entries`。
3.3 resolver 期望改为 `sync_bridge_room_service`（字面常量，不从被测数据读）。
3.4 a51 断言如实的待裁决：目标 `bidirectional`、阻断项非空、`adapter_id` 为空、来源是 abcs 切片，覆盖项的 resolver / html_store 已生效。

## R4 变异脚本

4.1 M05 锚点改到 `"canonical_resolver": "sync_bridge_room_service"`，变异后对应测试必须红。
4.2 全部变异 KILLED。

## R5 验收

5.1 两份测试文件全绿；相关 `workpaper_sync` / 遗留基线测试与前端 `sync/__tests__` 不新增红。
5.2 对 HEAD worktree 跑同一选集做失败集合差集，新增红 0。
5.3 不改生成器与生产代码；不削弱判据（每条改写都要有能打红的分支）。

## 范围外

- 补充入口观察器签名（要改 `entry_source_facts` 的签名，不在本 spec）。
- 给 a51 补 `adapter_id`（会绕过双判据门）。
- 把 overlay 默认 resolver 改回 `sync_bridge_editor_host`（40 条入口无收益变动）。
