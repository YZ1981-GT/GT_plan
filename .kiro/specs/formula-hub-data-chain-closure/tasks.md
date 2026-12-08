# 任务：公式管理数据中枢收口

- [x] 1. 值来源入库（R2）
  - [x] 1.1 迁移 V285 建 `formula_value_run` / `formula_value_provenance` + ORM 模型（共享 PG 回滚事务内执行 DDL + upsert 两次通过，未留表）
  - [x] 1.2 `ProvenanceDomain` 增加 tb / adjustment / wp；记录器 `formula_hub/value_provenance.py`
  - [x] 1.3 接入 `recalc_unadjusted` / `recalc_adjustments` / `recalc_audited` / `publish_rows` / `write_audited_row`
  - [x] 1.4 单测 7 例 + 变异（删调整列 / 发布记录、草稿进调整来源均打红；「未审数明细按标准码过滤」为等价变异，只影响查询量）

- [x] 2. 统一来源查询与链路状态（R3 / R4）
  - [x] 2.1 `formula_hub/source_service.py`（六域分派 + upstream 推导 + 脱敏）
  - [x] 2.2 `formula_hub/chain_status.py`
  - [x] 2.3 路由 `routers/formula_hub.py` 注册 + 端点鉴权测试（非成员 403 / 只读提交 403 / 编辑级 200）

- [x] 3. 统一刷新（R1）
  - [x] 3.1 `formula_hub/refresh.py` 步骤与依赖 + executor（耐久任务、会话级咨询锁、进度、步骤结果）
  - [x] 3.2 路由：提交 / 查询 / 进行中任务；提交统一经 `formula_hub/refresh_jobs.enqueue_refresh`
  - [x] 3.3 `execute-full-chain` / 重试 / 批量执行改建中枢任务；`draft-refresh` / 回滚 / 刷新范围放开到项目成员；同步旧测试
  - [x] 3.4 单测（依赖补齐、失败只跳过依赖步、租约失效停止）+ 变异打红

- [ ] 4. 审定表与明细表关联（R5）
  - [x] 4.1 注册表 `wp_table_linkage.json` + 引擎 `formula_hub/table_linkage.py`（canary H1：三块按分类动态补行）
  - [x] 4.2 接入中枢步骤 `link_workpapers` 与 `WORKPAPER_SAVED`
  - [x] 4.3 现算清单 `gen_wp_table_linkage_inventory.py` + 棘轮（已关联 ≥1、读不到审定合计 ≤9）
  - [x] 4.4 前端 H1 审定表显示「明细合计 / 与明细差异」，组合函数原样保留后端关联字段
  - [ ] 4.5 其余 D~N 主编码逐循环逐科目登记关联（用户 2026-12-07：从 D1 开始逐个做。现算 81 码已关联 D1、H1、I1 三码，棘轮 已关联 ≥3 / 读不到审定合计 ≤9）
    - [x] D1 应收票据：前端审定表本已按 D1-2（原值，按票据种类，动态种类成行）/ D1-4 按票据种类小计（坏账）跟随，逐格四态不覆盖人工值，但只在打开页面时同步 ⇒ 后端逐函数移植 `syncD1DerivedIntoRows` 为 `formula_hub/linkage_d1.py`（注册表 `handler: d1_adjudication`），明细条目不存在时落同一份四表种子；前后端对拍夹具 `d1_adjudication_sync_parity.json`（7 例，前端真函数生成）；11 组磁盘变异全红；真库回滚事务实测重药安徽 D1：落 D1-2 / D1-4 种子 + 审定表 3 行（含动态「信用证」），再跑 unchanged；和平药房 D1 无明细跳过
    - [x] D1 全链路（用户 2026-12-07「先彻底把 D1 修复好」，design §8）：附注主表推送改读审定表模型（`d1_disclosure_extract.adjudication_totals`，对拍夹具加审定表合计 8 例）+ 动态票据种类补行；20 条披露子表推送规则 `D1.disc.*`（可编辑三态，10 张子表 × 国企 / 上市）+ 前端契约用例；已审批调整自动带入审定表（台账 + 审批 / 撤回事件，弹窗排除已带入组）；D1-4 按票据种类小计未填时推送告警。验证：后端相关 168 文件与 HEAD 基线失败集合相同（新增 0），前端 25952 例 0 失败，23 组磁盘变异全红，区域 vue-tsc 改动处 0 新错；真库回滚实测重药安徽见 design §8.1
    - [x] D1 复盘二（用户 2026-12-07「你在复盘下 d1」，design §8.3）：种子落库后跟随四表（`D1-seed-meta`）；旧页面整批保存冲掉后端带入的调整时补回（台账写入检查点 `_cells`，前端读台账跳过 `_` 键）；附注刷新准备阶段先关联再只推底稿、推送写披露子表 / 关联写审定表后排附注刷新；变动表期初调整、核销不一致告警。验证：相关后端文件与 HEAD 基线失败集合相同（78 = 78，新增 0），前端 D1 相关 633 例 0 失败，新增逻辑 18 + 1 组磁盘变异全红，区域 vue-tsc 无新错，真库回滚实测见 §8.3；未修：披露页开着时不重读后端写入（§8.3 第 5 条）
    - [x] D1 复盘三（用户 2026-12-07「按票据种类小计为啥要审计员填」，design §8.4）：D1-4「按票据种类小计」改为明细行按票据种类求和（明细行加「票据种类」列，显式 > 行名 > D1-2 唯一有余额推断，判不出的不计入并点名），前端 `deriveD1NoteTypeRows` / 后端 `derive_note_type_rows` 对拍（夹具 10 例），小计区只读，关联写回派生值；D1 公式全面复核清单见 §8.4（未实现 / 重复录入 / 模板缺陷未在本轮修）；design §8.2 增第 9、10 步（扫可推导的录入格、复核表间公式）。验证：回归选集候选 vs HEAD 基线新增失败 0（唯一新增为本轮改动的源码守卫，已同步），前端 D1 相关 20 文件 236 例全绿，9 组磁盘变异（前后端各：去行名推断 / 去唯一种类推断 / 未归类算进银承；后端另 2：显式未知种类回落、关联不写小计；前端另 1：取数源回到录入值）全红，区域 vue-tsc 0 错，真库回滚只读探针：重药安徽 1 行组合坏账 1,162,288.03 判不出种类、如实告警
    - [x] D1 复盘四（用户 2026-12-07「类似缺少财务公司的你需要动态插行……别写死」，design §8.5）：票据种类按 D1-2 实际内容出行（候选 / 分组 / 小计 / 附注分类表），模板预置的财务公司承兑汇票没数不出行；修 3 个 P1：D1-2 同步契约行身份 key→rowId（原对任何真实载荷都抛错）、D1-6 业务模式按模板 B21 重写、删前端调整分录写 D1-1 AJE 的重复计数路径；补 §8.4 复核表：D1-1 期初试算差异、D1-3↔D1-2、D1-12↔D1-7、D1-13 检查比例、D1-8 只导入未到期 + 替换确认、D1-7 年初余额；模板 §2-34~§2-39（哨兵 c149b1a9）。验证：后端 1111 例 / 前端 1292 例对 HEAD 基线新增失败 0，磁盘变异 11/11 红 + 阴性对照绿，区域 vue-tsc 新增 0，真库只读 render 期初 TB 净额 128,513,068.71，浏览器拦截写请求走查 D1-1 / D1-3 / D1-12 / D1-13 无控制台错误。未做：OO 固定区插行（框架限制，§8.5）。重药安徽 D1 已按新契约重发布（用户 2026-12-07 放行，`fix_d1_republish_representation.py --apply`：新 bundle eebb4dbb、revision 10→11，D1 业务载荷为空故不丢数据），整册真栈门 `verify_d1_full_book_real_stack.py` 与 `test_d1_full_book_gate_open_pg.py` 7 例通过，界面恢复「在线编辑」切换；OO 真实验收证据需按新身份重录。期初试算平衡表数补进公式管理（Tier A 预设 + 推送规则 `D1.adj_tb_amount_prior`，原先只在 render 里写死、公式管理看不到也改不了），真库 render 求得 128,513,068.71，3 组变异全红
    - [ ] D2 起按 design §8.2 步骤逐科目续做

- [x] 5. 附注动态行（R6，现状已由 _archive/198 交付）
  - [x] 5.1 统一刷新 `refresh_notes` 步骤走离屏刷新同一写入口

- [ ] 6. 前端中枢（R1.6 / R3.4 / R4）
  - [x] 6.1 `FormulaHubPanel.vue`（链路状态 + 刷新 + 进度）、`FormulaValueSourcePanel.vue`
  - [x] 6.2 公式管理挂「数据链路」页签与报表行来源；`GtRefreshScopeDialog` / `useChainExecution` 改调中枢
  - [x] 6.3 单测（vitest 3796 例，本轮引入的 1 例源码级守卫已同步）+ 区域 vue-tsc（新增文件 0 错）
  - [ ]* 6.4 浏览器实测（需启动 start-dev；启动即在共享库执行 V285，待用户确认）

- [ ] 7. 收尾
  - [x] 7.1 回归：27 个后端相关文件候选 vs HEAD 基线 worktree 复跑（含 batch-execute / retry 改动）新增失败 0；`tests/formula_hub` 全目录候选 271 / 基线 270 失败，唯一新增为 `chain_status._report` 直读 `is_stale`，已改 `stale_clause()` 并登记 `FRESHNESS_READERS`，复跑通过（其余 270 条连真库 / 并发会话预存，两侧相同）
  - [ ] 7.2 INDEX.md 登记（已完成）；提交（当前检出为受保护的 dev1.0，分支待用户确认）
