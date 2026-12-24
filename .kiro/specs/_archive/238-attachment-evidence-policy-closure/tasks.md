# 任务：附件证据口径与治理收口

- [x] 1. 声明分级与同组判定（后端）
  - ✅ 2026-12-22：JSON 26 条补级别；`requirement_key_for` / `collect_items_for_wps`；就绪度按组判定 + 项目级一次预取；新测试 `tests/test_attachment_evidence_policy.py`；变异 M1/M2/M4/M8 打红
  - JSON 26 条要求补 `level`；解析器保留并校验；新增 `resolve_requirement_key_strict`
  - `collect_items_for_wps` 批量取四个来源；`_collect_items` 改为委托
  - 就绪度按组判定，要求行补 `level / requirement_key / provided_by / waiver / waivable / blocking`；项目级评估预取
  - 测试：解析、同组满足、函证逐笔覆盖、建议项只进 warnings；变异
  - _需求：R1、R2_

- [x] 2. 合伙人放行（后端）
  - ✅ 2026-12-22：`services/workpaper_evidence_waivers.py` + `routers/attachment_evidence_metadata.py` 两端点；角色矩阵（合伙人 / 签字合伙人 / 管理员 200，经理 / 审计员 403）、校验 422×4、归档 423、跨项目 404、审计日志两条；变异 M3/M5/M10 打红
  - 服务 `workpaper_evidence_waivers.py`：复用 `consistency_gate_acknowledgements`，加载 / 放行 / 撤销
  - 端点 POST / DELETE `/api/projects/{project_id}/evidence-waivers`
  - 测试：角色矩阵（该放行的角色真能用）、理由、函证逐笔、未声明类型、归档 423、撤销恢复；变异
  - _需求：R3_

- [x] 3. 阻断口径（后端）
  - ✅ 2026-12-22：QC-17 提示级、两段结论；归档按组去重、建议项不进、抽凭样本并入抽样记录；更新钉旧口径用例 7 个文件；变异 M6/M7/M9 打红；相关 13 个测试文件 380 passed，剩余 10 failed + 1 error 与 HEAD 基线逐条相同（改动前就有）
  - QC-17 改提示级、结论分「必传 / 建议」
  - 归档证据缺口按组去重、建议项不进、抽凭样本缺凭证并入抽样记录（非阻断）
  - 测试：更新钉住旧口径的用例并写明原因；新增去重与非阻断用例
  - _需求：R4_

- [x] 4. 前端抽屉与关联类型
  - ✅ 2026-12-22：抽屉级别标签 / 「已在 X 提供」/ 放行状态 / 合伙人放行与撤销（撤销二次确认）/ 顶部两段说明；新组件 `EvidenceWaiverDialog.vue` + 判定模块 `evidenceRequirementView.ts`；附件管理页关联类型改用 9 类；`rowEvidence.ts` 读取失败按 1 条失败；注释改正；vitest 相关 53 文件 460 例过、底稿全量 632 文件仅 2 红（大组件守卫 HEAD 同红、a17-3 PBT 随机种子偶发、单跑 3 次过）；变异 14 组打红；vue-tsc 改动文件 0 错（全量 1108 前后一致）；AttachmentManagement.vue 1127→1123 行
  - 跳过子项 7：门禁确认面板只按命中规则匹配确认、不列全部记录，证据放行记录不会出现在那里
  - 抽屉：级别、提供方、放行状态、放行 / 撤销操作（新组件 `EvidenceWaiverDialog.vue`）、说明文案
  - 附件管理页关联类型改为 9 类；`rowEvidence.ts` 读取失败如实报；注释改正
  - vitest 覆盖；vue-tsc 本批零新增
  - _需求：R3、R4、R5、R8.5_

- [x] 5. 事件箱只做留痕
  - ✅ 2026-12-22：删除 StaleClosureWorker / ClosureResult / STALE_CHANGE_SOURCE_EVENTS / _key_to_uri / SYNC_CLOSURE_THRESHOLD（−235 行），统一图保留；说明与性质测试同步；归档 spec 追加实施后更新；新守卫 `test_attachment_policy_outbox_trace_only.py` 3 例
  - 删除消费者代码，更新说明与性质测试，归档 spec 追加实施后更新
  - _需求：R6_

- [x] 6. 治理 OCR 校验归属与哈希
  - ✅ 2026-12-22：`_assert_submit_scope`（版本属于附件 / 附件属本项目未删除 / 年度 / 哈希）+ worker 字节哈希核对；`test_attachment_policy_governance_ocr.py` 10 例；变异 9 组打红
  - 提交校验版本 / 附件 / 项目 / 哈希；worker 核对字节哈希
  - 测试：跨项目拒绝、哈希不一致拒绝、worker 哈希不一致失败；变异
  - _需求：R7_

- [x] 7. 顺带修复
  - ✅ 2026-12-22：账务匹配按年度 + get_active_filter；Paperless 三处读 Settings、未配置直接返回；ATTACHMENT_MAX_UPLOAD_BYTES 进 Settings；ORM 默认 local；替换版本端点下线（路由清单 / 鉴权审计计数 / UAT 断言同步）；`test_attachment_policy_router_fixes.py` 11 例；变异 7 组打红；attachments.py 928→924 行
  - 前端注释与删行平移失败（R8.5）见任务 4
  - 账务匹配按年度取活跃数据集；Paperless 读配置；上传上限进 Settings；ORM 默认值；替换版本端点下线
  - 测试逐条覆盖；行数门不超
  - _需求：R8_

- [x] 8. 清理和平药房测试附件
  - ✅ 2026-12-22：前置校验（118 条全 apfe- 开头、无版本 / 引用 / 保全 / OCR 任务）→ 备份行与文件（`tmp_attachment_policy/hpyf_backup/`，118 行 + 16 条关联 + 118 个文件）→ 平台接口解除关联 16×200、删除 118×200、回收站永久删除 118×200 → 库内与磁盘为 0，和平药房剩余附件 0
  - 备份 → 解除关联 → 删除 → 永久删除 → 核对为 0
  - _需求：R9_

- [x] 9. 回归差集、真实项目实走、浏览器实测
  - ✅ 2026-12-22 回归：口径相关 60 个文件工作区 1043 passed / 基线 1026 passed，失败集合相同（26 条，改动前就有），新增红 0；清除相关 35 个文件新增红只有 2 条，都是新 pg_only 用例在不存在的隔离库下报 setup 错（环境原因），改在临时 PG 库实跑：工作区 43 passed / 基线 39 passed（差的 4 例就是新文件），临时库用完删除；其余 11 条非环境失败与基线同名同红
  - ✅ 变异：资产块清理 7 组（附件永久删除 4 组 + 项目永久删除 3 组）在临时 PG 库全部打红，两个源文件按字节还原、sha256 一致（`tmp_attachment_policy/mutation_policy.txt`）
  - ✅ 重药安徽实走（`walk_result.json`）：F2-1 提供盘点记录 ⇒ F2-5 同组满足、建议项只提示；经理放行 403、合伙人放行 ⇒ H1-3 不阻断、撤销 ⇒ 恢复阻断；就绪度新口径 ready 42 / not_ready 102 / 归档证据缺口 19（旧口径 0 / 144 / 144），放行与补证后 88 / 56 / 17
  - ✅ 实走发现并修复孤儿资产块：附件永久删除、项目永久删除都只删治理版本、不删资产块；修复后复走当天新增孤儿资产块为 0（新测试 `test_attachment_purge_orphan_blob.py` 4 例）
  - ✅ 8 个真实项目新旧口径对比（`impact_new.json` / `impact_old.json`）：not_ready 915 → 669、归档证据缺口 909 → 124、ready 0 → 246；单项目判定 0.92~4.84 秒（8 个合计 25.8 秒）→ 0.03~0.74 秒（合计 3.62 秒，项目级一次预取）；单张底稿判定 6 毫秒 → 14~113 毫秒（要读同组底稿与放行记录）；逐项目明细见 `IMPACT.txt`
  - ✅ 无头浏览器 `ui_policy.mjs` 6/6；控制台 2 条 409 是编辑锁正常冲突
  - ✅ 测试数据清零：附件 0、关联 0、当天孤儿资产块 0、放行记录 0（3 条已撤销的实测记录备份后删除，`waiver_ack_backup.json`）；H1-3 留下的编辑锁心跳已过 5 分钟，平台视为失效，下次获取时自动释放，未手工改库
  - 相关测试文件对 HEAD 基线做失败集合差集，新增红为 0
  - 重药安徽实走同组满足、放行与撤销、门禁与归档报告；测试数据清零
  - 无头浏览器实测抽屉显示与放行
  - _需求：全部_

- [x] 10. 报告与记忆
  - ✅ 2026-12-22：`tmp_attachment_analysis/REPORT.md` 追加第九节（三项待决定的处理、8 个项目新旧对比、孤儿资产块缺陷及其未复现的后果推断、共享库残留）；memory 第 71 行改写为本 spec 锚点；INDEX 活跃行改为 10/10 ✅；CATALOG 重生成，INDEX / CATALOG 两个守卫通过
  - 分析报告追加第九节；memory 一行锚点；INDEX 进度

## 复盘修复（2026-12-22 晚 ~ 12-23，v1.0.659 已推送 dev1.0；源于用户「该清理清理，在复盘下刚才的修改」）

问题清单与逐条处置：`tmp_attachment_policy/review_findings.md`（前端完整复盘 `review_c.md`）。三路只读复盘（后端口径 + 永久删除 / 治理 OCR·路由·配置 / 前端）+ 主会话逐条读代码核实，P0 2 项、P1 5 项、P2 若干。

- 清理共享库残留
  - ✅ 11-15/16 两个已软删测试项目（E2E-D4发布测试项目_请勿动_2099、【测试】公式同步甲）的 7 条孤儿资产块：确认无版本 / 知识库 / 晋升 / AI 资源引用、无附件行指向同路径后单事务删除；磁盘上仍在的 3 个 png 删除。备份 `orphan_blob_backup_1115.json` + `orphan_files_1115/`，删后全平台无人引用的资产块为 0
  - ✅ H1-3 实测留下的过期编辑锁：按平台惰性清理语义置 `released_at`（备份 `stale_lock_backup.json`）；审计日志哈希链 6 条放行 / 撤销记录删不掉，保留
- 修 P0 / P1
  - ✅ 前端放行按钮与后端判定不同源（`roleContext.isPartner` 是跨项目最高角色、换账号不重置）⇒ 底稿附件视图下发 `can_waive_evidence`（与放行写路径同一实现），抽屉只认它
  - ✅ 替换版本端点下线后 wave9 两例与 UAT-13 仍在调用（发布门禁必跑）⇒ 改为断言端点不可达；保全下的破坏性操作改用删除附件（423）
  - ✅ 通用门禁确认端点能伪造 / 覆盖 / 撤销证据放行 ⇒ 读侧只认放行服务写入的记录（status、放行方式、指纹）；通用端点拒绝 `EVIDENCE-WAIVER:` 前缀，撤销核对项目
  - ✅ 治理 OCR worker 读附件当前文件而非任务所绑版本（多版本折叠链必失败）⇒ 按版本取字节；Paperless 下载补 `original=true`
  - ✅ 视图 `waivable` 按本工作簿、写路径按整组判函证 ⇒ 读写共用 `_group_has_confirmations`，项目级按声明键缓存
- 修 P2：放行记录角色、兼容端点只报阻断缺项、并发放行 409、门禁文案写明缺哪类与组、提交哈希大小写与空哈希、提交校验先判归属、写入识别文字时换租约令牌（底稿页回写 / 回函识别 / 提取字段后台识别三处）、账务匹配只认 active 数据集、「已有新版本」按完整关联判、删恒真 P20 用例、盘点清单标注已下线端点、QC-17 注释、放行弹窗说明按级别、关联弹窗重置类型；补用例：路由真接可见性门、批量永久删除两条附件共用一个资产块（PG）
- 验证
  - ✅ 变异 50 组全部打红并按字节还原：后端口径 18（`mutation_review_a.txt`）、治理 OCR 15（`_b`）、前端 7（`_f`）、视图函证与令牌 7（`_r`）、共用资产块 3（`_t`，临时 PG 库）
  - ✅ 合并回归：引用本 spec 与复盘全部改动模块的 210 个测试文件，工作区 3024 passed / 基线 2903 passed，新增红 5 条逐条归因后为 0（4 条新 pg_only 用例连不上隔离库、已在临时库实跑通过；1 条是 hypothesis 样例库旧反例，拷到基线同样红），消失红 0（`regress_final/DELTA.txt`）
  - ✅ 真实开发服务器只读核对：合伙人 / 管理员 `can_waive_evidence=true`、经理 false（`api_can_waive_result.json`）；无头浏览器 H1-3 抽屉合伙人见放行按钮、经理不见，0 console error / 0 个 5xx（`ui_waive_button_result.json`），编辑锁均已正常释放
  - ✅ 重药安徽 883 张底稿就绪度逐张结论与改动前一致，评估耗时中位 0.47→0.51 秒（`perf_review_r.txt`）
  - ✅ UAT 文件 tsc 0 错、`playwright --list` 收集 7 例含 UAT-13；wave9 `--collect-only` 13 例（两者都不实跑：wave9 按设计写共享库、UAT 要起服务）；行数门 exit 0；前端 vitest 20 文件 191 例全过、vue-tsc 1108 条与改动前一致
- 记录不改（理由见清单）：roleContext 换账号不重置（全平台问题，抽屉已不依赖）、只缺建议项时签字 / 导出不提示、项目级评估逐张保存点（已在 design §8 记实测）、`can_waive_evidence` 不看审计年度、`resolve_project_context` 多条委派任取一条等
