# 设计：附件证据口径与治理收口

## 1. 决定与理由

| 编号 | 决定 | 理由 | 没选的方案 |
|---|---|---|---|
| ADR-AEP-01 | 声明加 `level`，必传 = signed / confirmation / bank_statement / stocktake，建议 = voucher / contract / note | 必传项是外部第三方或签字文件，审计准则要求留存、平台数据替代不了；凭证、合同、票据通常在现场查验并把关键信息记进底稿，影像不是必须 | 24 条全必传（914 张底稿一跑质控全被拦）；全部只提示（签字前失去控制点） |
| ADR-AEP-02 | 同一声明键下的底稿算一组，组内任一张有证据即满足 | 声明按「审计区域」写（F2 = 存货），证据挂在组内实际执行程序的那张底稿上；逐张判定要求 31 张 F2 底稿各挂一份盘点记录 | 把声明改成逐张精确编码（要逐个循环判断证据该挂哪张，容易配错） |
| ADR-AEP-03 | 放行记录复用 `consistency_gate_acknowledgements`（V217），不新建表 | 该表就是「门禁阻断项逐项确认留痕」：理由、确认人、角色、撤销、同键唯一；用户要求能不新加表就不加；V292 有复用先例 | 新建 `workpaper_evidence_waivers`（语义更直，但多一张表、一套迁移） |
| ADR-AEP-04 | 放行权限 = 项目合伙人 / 签字合伙人 / 系统管理员或合伙人 | 与调整分录证据豁免同一判定（`resolve_project_context`）；放行解除的是签字、导出、归档门 | 经理也可放行（解除的是合伙人级门禁，控制偏弱） |
| ADR-AEP-05 | QC-17 改提示级；签字、导出包、归档才阻断 | 抽屉原文案就是「不阻断编制」；回函、对账单常在外勤后期才到，编制阶段拦提交只会让人上传凑数；签字前是准则要求的控制点 | 必传项在提交复核时也阻断（组内每张底稿都被拦） |
| ADR-AEP-06 | 事件箱只做留痕，删除消费者代码 | 没有任何读取方；补消费者要统一事件名、payload、URI、边方向，还要新建证据过期状态、让签字/导出改走 FormalOutputGate，约 12~20 个文件；「附件已有新版本」已在读取时现算 | 立 spec 做真正的消费者 |
| ADR-AEP-07 | 两套 OCR 确认不打通，只修治理 OCR 的跨项目提交 | 治理 OCR 无人使用（0 次确认、无列表接口），跨项目提交是安全缺陷必须修 | 治理确认时同步写附件确认戳 |

## 2. 声明与判定（后端）

### 2.1 声明结构

```json
"F2": [
  {"type": "stocktake", "label": "存货盘点记录", "level": "required"},
  {"type": "contract", "label": "合同或权属证明", "level": "recommended"}
]
```

`_parse_evidence_requirements` 保留 `level`；缺省 `required`；不是这两个值时抛 `ValueError`（严格版上抛 ⇒ 判定 unknown）。新增 `resolve_requirement_key_strict(wp_code)` 返回命中的声明键（`=A10` / `F2` / None），匹配规则不变。

### 2.2 同组判定

- 组 = 同项目、未删除、编码经 `_resolve_requirements` 命中同一个键的底稿。
- `attachment_wp_view.collect_items_for_wps(svc, wp_ids, strict)` 一次取多张底稿的四个来源（整稿关联、reference、函证挂载、证据链接），按底稿分组；`_collect_items` 改为调用它取单张，返回结构不变。
- 每条要求：`provided_by` = 组内有匹配证据（`state == available` 且 `item_satisfies_type`）的底稿编码，按编码排序；`satisfied = bool(provided_by)`。
- 函证逐笔覆盖照旧在其后执行：登记了函证时 `satisfied = breakdown.missing == 0`，`waivable = False`。
- 项目级评估先一次取出全部底稿元数据、已声明底稿的附件项、本年度放行记录，再逐张判定，不再每张重复查询。

### 2.3 要求行字段（抽屉、质控、归档共用）

| 字段 | 说明 |
|---|---|
| `type` / `label` | 原有 |
| `level` | `required` / `recommended` |
| `requirement_key` | 命中的声明键，如 `F2`、`=A10` |
| `satisfied` | 组内已有证据（或函证逐笔已齐） |
| `provided_by` | 提供证据的底稿编码列表 |
| `waiver` | 生效的放行：`{kind, kind_label, reason, waived_role, waived_at}`，没有为 null |
| `waivable` | 能否放行（函证逐笔判定的为 false） |
| `blocking` | `level == required` 且未满足且没有放行 |
| `breakdown` / `samples` | 原有 |

就绪度：`missing_types` 只收 `blocking` 的类型（加原有的关键证据识别未确认）；建议项未满足且未放行写进 `warnings`（`EVIDENCE_RECOMMENDED_MISSING`，`blocking: false`）。状态：有 `missing_types` 为 not_ready，否则 ready。

## 3. 放行

### 3.1 存储（复用 V217）

| 列 | 取值 |
|---|---|
| `project_id` / `year` | 项目 / 项目审计年度（取不到年度拒绝放行） |
| `check_name` | `EVIDENCE-WAIVER:{requirement_key}:{type}` |
| `branch_id` | `offline` / `not_applicable` |
| `status` | `waived` |
| `result_fingerprint` | `compute_result_fingerprint(check_name, kind, "waived", {})` |
| `reason` / `acknowledged_by` / `acknowledged_role` | 理由 / 操作人 / 判权限时的角色 |

写入走 `gate_acknowledgement_service.acknowledge`（同键旧记录自动撤销、理由至少 10 字、写审计日志），撤销走 `revoke`。`gate_engine` 按命中规则指纹匹配确认，证据放行的 check_name 不会与任何一致性检查重名。

### 3.2 端点（`routers/attachment_evidence_metadata.py`，已注册）

- `POST /api/projects/{project_id}/evidence-waivers`，请求体 `{wp_id, evidence_type, kind, reason}`，返回 `{waiver, requirement_key, evidence_type}`。
- `DELETE /api/projects/{project_id}/evidence-waivers?wp_id=&evidence_type=`，返回 `{revoked: true|false}`。

判定顺序：`assert_project_permission(edit)`（含归档 423）→ 底稿属于本项目且未删除（否则 404）→ 底稿可见性 `gate_wp`（读）→ 合伙人级判定（403 `EVIDENCE_WAIVER_PARTNER_REQUIRED`）→ 底稿有该类声明（422 `EVIDENCE_TYPE_NOT_DECLARED`）→ 不是函证逐笔判定（422 `EVIDENCE_WAIVER_NOT_ALLOWED`）→ 理由（422）。服务层只 flush，路由 commit。

## 4. 阻断口径

- `qc_engine.AttachmentSufficiencyRule.severity = "warning"`；`qc_rule_attachment_sufficiency` 结论分两段：「必传证据未齐：…」「建议补充：…」；只有建议项缺失时也出一条提示。
- `archive_completeness_evidence`：新增 `check_evidence_detail` 返回 `(gaps, unreplied, sample_gaps)`，`check_evidence` 保留两元组包装；`blocking` 的要求按 `(requirement_key, type)` 去重成一条（写组内底稿数）；建议项不进归档；抽凭样本缺凭证进 `sample_gaps`，由完整性报告并入非阻断的 `sampling_records`。
- 签字 / 导出包门禁 `EvidenceReadinessRule`、合伙人 p5、合并就绪度都读就绪度状态，自动跟随。

## 5. 前端

- `WorkpaperAttachmentsDrawer.vue`：要求行显示「必传 / 建议」，满足时写「已在 X 提供」，放行时写「线下留存 / 不适用 · 理由 · 时间」；合伙人级（`useRoleContextStore().isPartner` 或管理员）显示「标记线下留存或不适用」与「撤销」；放行表单抽到新组件 `EvidenceWaiverDialog.vue`；顶部说明改为「必传证据缺 N 类：签字、导出和归档前必须补齐或由合伙人标记；建议补充 M 类，只提示」。
- `AttachmentManagement.vue`「关联到底稿」类型改用 `EVIDENCE_TYPE_OPTIONS`。
- `rowEvidence.ts`：读取链接失败返回 1（按失败提示用户核对）。
- apiPaths 登记 `evidenceWaivers(projectId)`。

## 6. 事件箱、治理 OCR、顺带修复

- 删除 `StaleClosureWorker` / `ClosureResult` / `STALE_CHANGE_SOURCE_EVENTS` / `_key_to_uri` / `SYNC_CLOSURE_THRESHOLD`（只被删除对象使用时），`UnifiedGraph` / `UnifiedGraphBuilder` 保留；性质测试只保留统一图闭包部分。归档 spec `attachment-ocr-ai-evidence-governance-hardening` 的 design / tasks 追加「实施后更新」说明（只追加不改原文）。
- `OCRGovernanceOrchestrator.submit_ocr_job`：版本属于附件、附件属于项目且未删除、哈希一致；`process_governance_job` 核对 `sha256(content) == job.content_hash`。
- R8 各项按需求逐条改；`routers/attachments.py` 已超行数门，改动净增行数不得为正。

## 7. 验证

- 单测：声明解析与级别、同组判定、放行角色矩阵（合伙人 / 签字合伙人 / 管理员能用，经理 / 审计员 403，理由不足、函证逐笔、未声明类型 422，撤销恢复）、QC-17 提示级、归档去重与抽凭样本非阻断、OCR 跨项目与哈希拒绝、各顺带修复。
- 关键判定做变异测试（同组判定、级别、放行生效、跨项目校验）。
- 回归：相关测试文件对 HEAD 基线做失败集合差集，新增红为 0。
- 真实项目（重药安徽）：F2 组任一张挂盘点记录后组内全部满足；合伙人放行后签字门禁不再报该类；经理放行被拒；归档报告去重。浏览器无头实测抽屉显示与放行操作。
- 测试数据用完清理，放行记录撤销。

## 8. 实施后更新（2026-12-22 复盘修复，只追加，原文不改）

复盘问题清单与处置见 `tmp_attachment_policy/review_findings.md`。以下各条覆盖前文对应说法：

- **§2.2 项目级评估的查询次数**：前文「不再每张重复查询」不完全成立。附件四个来源、底稿元数据、放行记录确实一次预取；但每张已声明底稿仍各开一对 SAVEPOINT / RELEASE，函证逐笔、抽凭样本按底稿各查一次。实测重药安徽 883 张底稿（已声明 144 张）一次评估 325 条语句、中位 0.47 秒；复盘修复后 337 条、0.51 秒。暂不优化。
- **§2.2 函证不能放行的范围**：前文「登记了函证时 `waivable = False`」原按本底稿所在工作簿判，而放行按声明组生效（组可跨工作簿，如 E1 / E1A）。现改为读写两路共用 `workpaper_evidence_waivers._group_has_confirmations`：组内任一工作簿登记了函证，组内全部底稿的函证要求都不可放行，也不认已有的放行记录。项目级评估按声明键缓存，声明里没有函证类型的组不查。
- **§3.1 放行记录只认放行服务写的**：`load_active_waivers` 只认 status=`waived`、放行方式属于 `offline / not_applicable`、指纹等于 `waiver_fingerprint(check_name, kind)` 的记录。通用门禁确认端点（`routers/gate_acknowledgements.py`）在任何模式下都拒绝 `EVIDENCE-WAIVER:` 前缀的创建与撤销（422）；撤销还会先核对记录属于本项目（否则 404）。原因：该端点 edit 级就能用，而且确认服务会自动撤销同键旧记录，能伪造、覆盖或撤销合伙人的放行。
- **§3.1 记录的角色**：`acknowledged_role` 记授予放行权限的那个角色。项目委派是合伙人或签字合伙人时记项目角色，否则记系统角色（原写法会把「系统合伙人、本项目委派经理」记成 manager）。
- **§3.2 并发**：两人同时放行同一项会撞部分唯一索引 `idx_cga_active`，路由捕获后回滚，返回 409 `EVIDENCE_WAIVER_CONFLICT`。
- **§4 门禁文案**：`EvidenceReadinessRule` 的提示改为写明缺哪几类必传证据、属于哪个组，建议动作写明可由项目合伙人在附件抽屉标记。兼容端点 `check_sufficiency` 只把阻断的必传项报为「缺少」，建议项作为不阻断提示透出。
- **§5 放行按钮**：前文「合伙人级（`useRoleContextStore().isPartner` 或管理员）显示」已废弃。`isPartner` 取的是跨项目最高角色，换账号也不重置，判不准。现在由 GET `/api/working-papers/{wp_id}/attachments` 下发 `can_waive_evidence`，它与放行写路径共用同一实现（项目编辑权限含归档 423，加合伙人级判定），抽屉只认这个字段，缺省按 false。放行弹窗的说明按级别写：建议项写「不再提示建议补充」。
- **§6 治理 OCR**：worker 按任务所绑版本的存储位置取字节（`config_snapshot.finalized_storage` 优先），不再读附件当前文件，因为资产投影把旧版本链的新版本折叠到了根附件上。Paperless 下载带 `original=true`。提交哈希两侧去空白、转小写后再比，版本没有哈希时返回 422；先判附件归属（404），再判版本。凡写入识别文字的地方都换新的租约令牌，防止在途 worker 覆盖刚写的结果：底稿页回写、回函识别、「提取字段」后台识别。只记失败原因、只写字段时令牌不动，在途 worker 仍可交付。
- **ADR-AEP-06 补充**：事件箱只留痕，`evidence_outbox` 的 pending 行会持续累积（12-22 共 798 行）。将来如果接消费者，要先处理历史行，否则会一次吃下全部旧事件，而且它们的 payload 与新契约不一定对得上。
- **永久删除与资产块**（实走发现，§6 之外）：附件永久删除和项目永久删除在删掉版本后，逐条在保存点里删除没人引用的 `asset_blobs`。外键 RESTRICT 拒绝删除时保留资产块，字节也一并保留，不进清理清单。批量删除时多条附件共用同一资产块的情况已用 PG 用例覆盖。
