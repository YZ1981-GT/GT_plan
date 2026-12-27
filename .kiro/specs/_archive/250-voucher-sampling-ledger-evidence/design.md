# 设计：抽凭台账、导出与电子凭证附件识别填充

## 1. 决策
- **D1 台账读抽凭表本身，不读 `sampled_vouchers`**。登记表是凭证级，不记抽凭表、金额和摘要，手工录入的行也不登记；用户要的是「每个科目抽凭底稿里现在有哪些凭证」。正向用批次号筛：行元数据 `_gt.b` 命中，或分录指纹 `_gt.lfp` 在这些批次的日志 `filled_line_fps` 里（一键抽凭遇到表里已有同一分录的旧行时不新写行，旧行仍是本次样本）。
- **D2 附件挂凭证级证据链接**（`evidence_links.voucher_key`，表页和单元格为空）。各宿主行内的附件位置键各不相同（如 D2 的 `D2-7` / `row:{id}`），全部登记成本不划算；凭证级链接由行元数据单元里的 `VoucherEvidenceTag` 按凭证键显示，跨底稿查询也认它。一个文件只建一份附件，第一张底稿走 `create_evidence`，其余底稿用 `create_voucher_link` 引用同一附件。
- **D3 不加表**。识别结果写回附件的 `ocr_fields_cache`（`finalize_linked_ocr_writeback`，已人工确认的不覆盖），台账读取时现场比对。
- **D4 逐个文件、逐张凭证请求**，与一键抽凭逐科目请求同一做法。前端显示进度，单个失败不影响其余，也不会出现几百个文件的大请求。
- **D5 先按文件名匹配、确认后再上传**。没匹配上的文件不落库，免得出现孤儿附件。按文件内容识别凭证号再去匹配不做（YAGNI）：电子凭证导出的文件名一般带凭证号；对不上的由用户手工选。

## 2. 模块
| 文件 | 内容 |
|---|---|
| `services/voucher_sampling_ledger.py` | 读抽凭表 → 行解析 → 认凭证 → 补账面信息、附件和识别比对 → 两层台账 |
| `services/voucher_sampling_ledger_rows.py` | 纯函数：取出 payload 里的行、行字段提取、核对状态、填充文本 |
| `services/voucher_sampling_ledger_match.py` | 纯函数：文件名解析与匹配；识别字段提取（规则）与比对 |
| `services/voucher_sampling_ledger_export.py` | openpyxl 两张工作表 |
| `services/voucher_sampling_ledger_evidence.py` | 上传挂链接；识别填充（读附件文字 → 字段 → 写回附件 → 写抽凭表行） |
| `routers/voucher_sampling_ledger.py` | 5 个端点，登记在 `router_registry/workpaper.py` 抽凭组 |
| 前端 `voucher-sampling/VoucherSamplingLedgerDialog.vue` | 台账、导出、批量上传、一键识别 |
| 前端 `voucher-sampling/voucherLedgerFiles.ts` | 选文件后的匹配状态整理（纯函数，可单测） |
| `BatchVoucherSamplingDialog.vue` / `ProjectDashboard.vue` | 只加入口：跑完后「查看本次抽凭台账」，看板上「抽凭台账」 |

## 3. 端点（前缀 `/api/projects/{project_id}/sampling/ledger`）
| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `` | readonly | `batch_ids` 逗号分隔，空 = 反向汇总全部 |
| GET | `/export` | readonly | 同口径 xlsx |
| POST | `/attachments/match` | edit | `{file_names, batch_ids}` → 每个文件的匹配结果和候选 |
| POST | `/attachments` | edit | multipart `file` + `voucher_key` (+ `batch_ids`) → 挂到哪些底稿、跳过了哪些 |
| POST | `/recognize` | edit | `{voucher_key, batch_ids}` → 识别字段、比对、写了哪些行 |

## 4. 行解析
- 取行：payload 为数组时逐项取 dict；为对象时取所有「元素是 dict 的数组」（`occurrenceRows` / `postCollectionRows` / `debitRows` / `creditRows` / `journalLines` / `samples` / `rows` 等），同时记下行所在的数组键。行号键存法（L8-5）每个条目就是一行。
- 凭证键：`_gt.vk` 优先。否则凭证号取 `voucherNo` / `voucher_no` / `voucherRef` / `voucher.number`，日期取 `voucherDate` / `date` / `bookDate` / `recordDate` / `disposalDate` / `voucher.date`。
- 金额：`_gt.lfp` 能解析时用指纹里的科目、借贷栏和金额。否则取行上的借方、贷方或金额字段。
- 核对状态：`checks` 里有勾选，或 `check*` 字段有值，记「已核对」；否则「未测」。
- 行号：`rowId` / `id` / `rowKey`，填充时按「抽凭表 + 数组键 + 行号或指纹」定位。

## 5. 文件名匹配
- 从文件名主干里取：日期（`2025-03-05`、`20250305`、`2025年3月5日`）或月份（`2025-03`、`3月`），凭证字（`记`、`收`、`付`、`转` 或台账里出现过的凭证字），凭证号。凭证号取去掉日期后的最后一段数字或字母数字串。
- 候选：凭证号去掉前导零后相等，或原串相等。再按日期、月份、凭证字依次缩小，某一步缩小后为空就不用这一步。

## 6. 识别
- 文字：附件已有识别文字时直接用；否则取原件（`_local_file`，与识别端点同一取法），经 `attachment_content_extractor.extract` 提取。
- 字段：先用大模型按凭证字段（凭证号、日期、凭证字、借贷合计、摘要）抽取，失败时退回规则解析 `wp_ocr_voucher_service.parse_voucher_from_text`。
- 比对：凭证号按忽略前导零和凭证字比较；日期按 YYYY-MM-DD 比较；金额与整张凭证借方合计或本行金额差额小于 0.01 即一致。有不一致就判「不一致」；没有不一致、至少一项一致判「一致」；否则「无法判定」。
- 填充：说明栏依次找 `supportingDoc` / `supportDoc` / `supportingDocs` / `supportDocs` / `supportingDocDesc` / `otherSupportDocs` / `otherEvidence`，没有就用 `remark`；有 `ocrAttachment` 键的同时写文件名。两者都没有时，把文件名写进 `attachmentIndex` / `attachmentRef` / `ocrAttachment`；再没有就不写，回报「没有说明栏」。不在行上新增字段，因为页面不显示、保存时还会丢。文本里已含「[电子凭证] 文件名」时不重复写。经 `ChecklistResponseWriter` 写回。

## 7. 风险
- 用户正开着某张底稿编辑时，后端写入可能被页面下一次保存覆盖。一键抽凭本身也有这个问题，这里沿用，在界面提示「请先关闭正在编辑的底稿」。
- 大模型不可用时只靠规则，凭证号和日期还能取到，金额取到的概率低，结果多为「无法判定」。
- 一键抽凭代码未提交，本 spec 依赖它，提交须与之同批或晚于它。

## 8. 验证
- 纯函数单测：行解析（多种存法）、文件名匹配、识别比对、填充不重复不勾核对。
- 服务测试：正向和反向筛选，导出两张表的表头和行数。
- 真实项目实测（不碰并发会话正在用的四川物流）：一键抽凭，再看本次台账、导出、上传、识别；结束后按备份还原。
