# 设计：D1 应收票据公式管理与保存可靠性收口

## 1. 现状（2026-12-09 现读代码 + 真库只读 + 浏览器拦截写请求实测）

| 编号 | 现象 | 证据 |
|---|---|---|
| F1 | 只读目录 6 条与代码不符 | `wp_surfaced_d.py` D1 段 vs `useD1FormulaEngine.ts`：业务模式（旧反向逻辑）、年初余额（旧口径 `年度=截止年度−1`，代码 `YEAR(收到) < YEAR(截止)`、空白=0）、信用评级缺 `A`、贴息 `÷360`（代码 `/365`）、贴息天数「按 0」（代码取负）、TB 核对「1121」（代码净额） |
| F2 | D1-4 三条引用的函数页面不用 | `calcExpectedLossRate/calcProvision/calcDifference` 只被 `useD1NotesReceivable.ts`（legacy barrel）导入；`useD1BadDebt.ts` 只导 `calcSubtotal/calcBadDebtEndBalance` |
| F3 | 缺 8 张表 + 期初核对 | `D1_SHEET_LABEL_MAP` 19 项，目录只有 D1-1~9、D1-15 |
| F4 | 目录没有守卫 | `test_wp_surfaced_presets.py` 只数 I1 条数 |
| F5 | 试算平衡表数两行「编辑」可点、来源「自定义」、无值、无名称 | 浏览器 D1-1 节点；`FormulaManagerDialog.loadWpFormulas` tierA 映射丢 `value`/`readonly`/`label`；`_isRowOwnedByPush` 依赖 `pushWpCodes`（推送页签加载前为空）判不出 |
| F6 | 改这两行不生效 | 库里 `D1-adj-tb-amount` 已有推送值 19046910.15 ⇒ `seed_tier_a_reconciliation` 手工优先跳过；推送用 `formula_push_rules.json` 自己的表达式（push 域覆盖在 `formula_setting`，与 wp 域 `wp_formula` 是两套） |
| F7 | 溯源说明过期 | `presets.py` Tier B `D1-adj-tb-amount`：「TB('1121','期末余额')（1121 总额）」 |
| F8 | D1 18 处页面各自 `http.put`，无版本校验 | grep `checklist-responses` 于 `d1/*.vue`；`useD1FormData.doSave` 不带 `if_match` |
| F9 | 保存失败静默 | 多个 Tab `saveDebouncedText` `.catch(() => {})` |
| F10 | 切在线编辑不等写入 | `flushHtml` 调同步 `flushPendingSave()`（不等 PUT 回执）；15 个 Tab composable 私有 `saveTimer` 不在 `pendingWrites` 屏障里 |
| F11 | 宿主提供的统一保存无人用 | `provide('d1SaveImmediate')` 0 个 inject |
| F12 | 旧页面覆盖后台写入 | `link_d1` 带入已审批调整写 `D1-adj-rows` + 台账；页面 `flushAdjItems` 整批 LWW 回写 ⇒ 调整丢且台账记已带入（任务 4 复现） |

全部 21 个 Tier A 锚点（D/H/I）都是推送 `system` 独占键、表达式与推送规则逐字相同；真库 D 循环 `wp_formula` 覆盖 0 行（`_build_extraction_block` 只处理 D1~D7）。

## 2. 批 1：只读目录（R1）

- D1 段从 `wp_surfaced_d.py` 移到新模块 `wp_surfaced_d1.py`（`wp_surfaced_d.py` 696 行，补齐后会超 800），`wp_surfaced_d.CATALOG` 并入它，`CYCLE_SHEET_FORMULAS["D1"]` 不变形。
- 条目结构不变 `(项目名, 公式, 分类, 说明, 来源)`。说明里括号引用函数名（现行写法）。
- 每条公式文字逐条照对应函数 JSDoc / 实现写；附注两版按 `useD1Disclosure` / `d1DisclosureConsistency`；无计算的表登记到 `D1_NO_COMPUTATION_SHEETS`（附理由）。
- 守卫 `backend/tests/formula_management/test_d1_surfaced_catalog_parity.py`（读前端源码，纯文本）：
  1. **函数在用**：说明里引用的函数名（`calcXxx`/`computeXxx`/… 驼峰标识符）必须出现在该 sheet 生产 Tab（`D1_SHEET_TAB` 映射：sheet → Tab `.vue` + 其直接 composable）源码的 import 闭包（深度 2）里。
  2. **文字 = JSDoc**：登记表 `FORMULA_JSDOC_PIN`：`{函数名: 必须同时出现在目录公式与该函数 JSDoc 的规范化片段}`（如 `calcDiscountInterest: "/365"`→ 目录写「÷ 365」规范化后比对）。片段规范化：去空白、`÷`→`/`、`×`→`*`、`−`→`-`。
  3. **表全覆盖**：`D1_SHEET_LABEL_MAP` 的每个键 ∈ 目录键 ∪ `D1_NO_COMPUTATION_SHEETS`；豁免表须被证伪：其 Tab 源码不含 `computed(` 求和/算式。
  4. 变异：`/365`→`/360`、删 D1-16、把 D1-4 条目引用改回 `calcProvision`，各自打红。

## 3. 批 2：推送独占锚点只读（R2）

- `d_cycle_extraction/presets.py` 新增 `overlay_push_owned(db, project_id, wp_code, bindings)`：对每条 binding，找推送规则清单里 `target.wp_code == wp_code ∧ target.item_id == anchor ∧ source.kind == formula` 的规则；命中 ⇒ 表达式换成 `effective_push_rules(db, project_id)` 中该规则的有效表达式，`source="push"`、`readonly=True`、`push_rule_id`、`push_status`；规则 `status != active` ⇒ `source=disabled`（种子跳过、GET 值空并给原因）。`resolve_effective` 末尾调用（GET 与 render 种子同一入口 ⇒ R2.3 自动成立）。
- 读失败 fail-open：保留原 binding（与 `resolve_effective` 既有口径一致），记 warning。
- 绑定加 `label`：`d_cycle_extraction_presets.json` 8 条 D 循环锚点补中文 `label`（如「试算平衡表数（期末）」）。
- `wp_formula.save_formula`：`_reject_non_wp_kind` 之后查 `push_owned_rule_id(base_wp_code, target_cell)`，命中 ⇒ 409 `FORMULA_ANCHOR_OWNED_BY_PUSH`，中文「该格由公式推送规则 X 写入，请在『公式推送』页改写」。判据用推送规则清单（与 `owned_keys` 同源），不依赖灰度开关。
- 前端 `loadWpFormulas` tierA 映射（改现有一行组，不加行数）：带上 `readonly: !!b.readonly`、`row_name: b.label`、`computed_value: b.value`（与表格「计算值」列同字段，现读确认后定名）、`formula_source: b.readonly ? '公式推送规则 ' + b.push_rule_id : '四表提取(Tier A)'`。`isReadonlyProjectionRow` 认 `readonly` ⇒ 编辑按钮不出现。
- Tier B 说明改净额口径。
- 影响面：D2~D7 的 6 个同类锚点同样只读（R2.5）。H / I 不经 `_build_extraction_block`，不受影响。

## 4. 批 3：保存可靠性（R3）

### 4.1 宿主持久层（`useD1FormData.ts`，参照同循环 `useD4FormData.ts`）

- `cas = createChecklistCasClient()`；GET 后 `cas.remember(responses)`。
- `queue = createChecklistWriteQueue({ readLatest, persist, blockOnError: isNonRetryableChecklistSaveError, retry: { attempts: 3, initialDelayMs: 500 } })`；`persist` 先剔除 `isOwnedKey('D1', id)`（R3.5），空批直接返回；失败：4xx ⇒ 置 `conflict` 状态（不弹 toast，由横幅说明）；其余 ⇒ `ElMessage.error`。
- 对外：`save(items)`（立即）、`saveDebounced(item)`（2s，宿主一个定时器）、`flushPending(): Promise<void>`（清定时器 + `await queue.flush()`，并登记 `registerPendingFlusher`）、`reload()`、`conflict`、`refreshIfStale()`。
- `reload()`：`reloading=true` → GET（失败保留冲突态并提示）→ `queue.discard(pending)` + `resetBlockedError()` → 替换 `allResponses` 与版本 → `dataEpoch++` → `await nextTick()` → `reloading=false`。`reloading` 期间到达的保存一律丢弃（旧 Tab 卸载时用旧数据 flush 的那一批，正是要放弃的）。
- `refreshIfStale()`（切换 sheet 时）：无 pending 时 GET，版本有变才走 `reload` 的替换 + 重挂；有 pending 则先 `flushPending`。理由：后台关联在保存后改 `D1-adj-rows`，D1-1 挂载时若读旧值，下一次整批保存必 409（常见路径：改 D1-2 → 去 D1-1）。

### 4.2 页面收口

- 宿主 `provide(D1_PERSISTENCE_KEY, { save, saveDebounced })`（键放 `useD1FormData.ts` 导出），18 处 Tab 的本地 `http.put` 包装改为 `inject` 后调用；不再各自 catch 吞错。
- 15 个 Tab composable 的私有 `saveTimer`：防抖保留在 composable（载荷由本地行序列化），每个补 `registerPendingFlusher`（清定时器 + 立即 persist 并返回宿主 save 的 Promise），使屏障覆盖（与 `pendingWritesCoverageRatchet` 的 `hasPendingOnlyFlusher` 判据同形）。
- 宿主 `flushHtml` 改 `await flushPending()`。
- Tab 链外包一层 `<div :key="dataEpoch">`，`reload` 后整体重挂（Tab 挂载时从 `allResponses` 读一次本地行，这是 §8.3 #5 的根因）。

### 4.3 提示

- 冲突横幅（宿主 `globalAlerts` 旁，`el-alert` warning）：「页面数据已被后台或他人更新，最近一次修改未保存。」+ 按钮「载入最新数据」。
- 推送提示条：`subscribeProjectEvent(projectId, 'formula.pushed')`，`wp_ids` 含本底稿 ∧ `!dry_run` ∧ `changed_items` 有 `D1-` 开头 ⇒ 「后台推送更新了 N 项」+「载入最新数据」（同一个 `reload`）。不自动载入（`RAW_CONSUMER_RECOVERY['formula.pushed']='manual_dirty_safe_reload'`）。

### 4.4 刻意不做

- 不做 localStorage 草稿（G 循环有）：冲突即「最近修改基于旧数据」，明确告知未保存，用户在新数据上重做；关闭页面时与今天相同。
- 不对派生键做自动 rebase：`refreshIfStale` 把常见路径消掉，剩下的真冲突走横幅。

### 4.5 风险与对策

| 风险 | 对策 / 验证 |
|---|---|
| 后台关联每次保存后跑，误报冲突 | 关联只在值变化时写（`sync_derived_into_rows` 无变化返回 None、台账相同不写）；D1-2 页不同步审定表；切 sheet 重读 |
| 推送独占键无版本 ⇒ 整批 428 | persist 剔除独占键 |
| `reload` 时旧 Tab 卸载 flush 旧数据 | `reloading` 窗口丢弃 |
| 既有 Tab 测试 mock `http.put` | 改为 provide 假持久层断言载荷 |

## 5. 验证

- 每批：改动文件相关后端 / 前端用例，与 HEAD 基线 worktree 同批失败集合差集为空；磁盘变异打红；区域 vue-tsc 相对 HEAD 新增 0。
- 批 2、3 浏览器：Playwright 拦截全部非 GET 写请求后在重药安徽 D1 实测显示；批 3 的保存 / 冲突在【测试】项目或回滚事务验证（写库前请用户放行）。
- 任务 4：回滚事务复现 F12（改前覆盖、改后 409）。

## 6. 实施记录与勘误（2026-12-09，代码为准）

- §4.1 名称：冲突态实名 `blocked`（不是 `conflict`）；`refreshIfStale()` 落成 `reload({ onlyIfChanged: true })`（有待存 / 防抖 / 冻结时不重载，版本没变不重载）；对外 `save` 返回 `boolean`（成功 true，失败已提示、返回 false），各页 composable 的 `SaveFn` 随之放宽为 `Promise<unknown>`（15 个文件一行）。
- `persist` 带 `_silent`：提示只由写入层给（网络类 `ElMessage.error`、4xx 进横幅），浏览器实测原先全局拦截器会再弹一次「Network Error」。
- 页面私有防抖：14 个 composable 按 D4 同款生成 `flushPending*()`（`if (!timer) return` → 清掉 → 立即调原保存）并 `registerPendingFlusher`；原有卸载落库保留。三处页面本身的缺陷顺带修掉：
  - D1-1 审定表（`useD1Adjudication`）卸载时只清计时器不保存 ⇒ 改完 2 秒内切表这次修改丢掉，改为卸载即落库；
  - D1-14 政策检查、D1-15 测算表的本页防抖共用一个计时器 ⇒ 2 秒内先改一段再改另一段，前一段从未保存；D1-14 改为逐条交宿主防抖，D1-15 改为累积待存区段（`pendingRowSections`）；
  - D1-15 打开页面就回写三条合计（hydrate 触发合计变化），改为只写真变了的合计；
  - D1-15 原先无卸载落库，补 `onScopeDispose(flushPendingSave)`。
- 导入 / 版本回滚：宿主 `useWorkpaperEntryInjections.reloadFn` 由 `loadAll()` 改为 `reload()`（换数据 + 重挂页面 + 记新版本）。原先只重读数据，挂载时读一次数据的页面在导入后仍显示旧值；严格版本校验后还会让下一次保存因版本过期进横幅。D1-15 / 披露表 / D1-11 / D1-12 / D1-10 / D1-13 自带的导入入口在成功后调用它（经 `useD1TabImportExport` 的其余页面原本就调）。
- 既有守卫改向：`disclosureSaveBatchDedupe.spec.ts`「保存失败不得静默」改查宿主写入层；`checklistCasCoverage.spec.ts` 的 strict 名单加 `useD1FormData.ts`。
- 新用例：`useD1FormDataCas.spec.ts`（载荷 / 独占键 / 409 冻结 / 网络错误不冻结 / 载入最新 / 重载期间丢弃旧数据 / 切表重载条件 / 测算表两段都存与卸载落库 / 合计未变不回写 / 屏障覆盖文本防抖）；`d1SaveSingleEntryGuard.spec.ts`（只有写入层发写请求、带私有保存防抖的文件都登记屏障且 flusher 有守卫、审定表卸载落库、页面经宿主写入口、导入后 reload、推送提示过滤）；后端 `test_render_snapshot_cas_version.py::test_d1_inline_snapshot_carries_version`（HEAD 上红）。
- 浏览器（拦截全部非 GET 写请求；PUT checklist-responses 模拟 409）：D1-14 输入 → 一次 PUT，`require_if_match: true` → 横幅「页面数据已被后台或他人更新……」→「载入最新数据」后横幅消失、停在 D1-14、内容换回服务端值 → 再改恢复保存（改为模拟断网后只提示一次「保存失败，请检查网络后重试」，不进横幅）；18 张表逐张打开无页面异常、无横幅。
- 任务 4.5：后端严格版本拒绝已在任务 3 的回滚事务中实测（`if_match=v1` ⇒ 409、后台值保留）；前端改后保存必带 render 快照版本由用例钉住。未在真实项目上做「改后」写入复跑（需写库）。

## 7. 续修（2026-12-09，用户「你先修复 d1，他让你满意了吗」）

- 🔴 D1-15「从D1-4取数」恒填 0：`parseD1_4Rows` 读 D1-4 行的 `currentAudited`，而 `useD1BadDebt.serializeRows` 只存录入列、期末审定是派生列、库里没有。原守卫 `d1BadDebtDownstreamContract.spec.ts` 的夹具自己造了 `currentAudited`，所以一直是绿的。改为按 D1-4 同口径现算（`calcBadDebtEndBalance` + `calcAuditedAmount`），夹具改成真实落库形态，并补一例「D1-4 页真实保存 → D1-15 取数」的端到端用例（钉住落库行没有 `currentAudited`）。全 D1 前端按「读别页落库行的派生列」形态复扫，只有这一处。
- D1-15 ④ 合计 ↔ D1-4 期末审定合计常显核对（`d1_4ProvisionCheck`，读法与 D1-1 坏账区块同为 `readD1BadDebtTotal`）：④ 只在取数时预填，D1-4 再改不会跟着变，原先两表不一致无人知晓。D1-4 未填时不提示。目录 D1-15 补两条（取数口径、核对），守卫钉住目录文字与代码片段。
- 验证：变异 5/5 打红（取数回到读派生列 / 漏重分类 / 核对方向反 / D1-4 未填也核对 / 目录与代码脱节）；前端 D1 相关 1016 例全过；目录守卫 87 例全过；区域 vue-tsc 两侧各 763；浏览器（拦截写请求）重药安徽 D1-15 显示「④ 合计 -，D1-4 期末审定合计 1,162,288.03，差异 -1,162,288.03」，与 §8.4 记录的 D1-4 组合行期末坏账一致，无页面异常。
- 仍未做（需拍板或框架能力）：
  - 在线编辑侧 D1-1 D12/D13/H12/H13（坏账区重分类）模板是空白录入格，而平台按 D1-4 重分类列带入；D1-4 有重分类时在线编辑侧审定数少算这一项。修法是模板补 `='坏账准备明细表D1-4'!D23` 等四格并改契约，但模板身份一变，已发布的项目要重新发布（写库）。
  - 在线编辑侧 D1-7 H29:I32 的 SUMIFS 只认银承 / 商承，第三种票据（如信用证）的未到期背书贴现不计入，H34 勾稽显示假差异；修法同上，需重新发布。
  - 在线编辑侧固定区插行（框架能力，见 formula-hub §8.5）。
  - 改后保存路径在【测试】项目上的真实写入复跑、重药安徽 D1 在线编辑实测记录按新版本重录（均需写库）。

## 8. 在线编辑侧两处模板缺陷（2026-12-09，用户「那你继续修复」）

- §2-40（`fix_template_formula_defects.py`）：D1-1 坏账区重分类 D12/D13（期初）、H12/H13（期末）原是空白录入格，同行未审 / 账项调整都取 D1-4「按票据种类小计」R23/R24，而重分类没取 ⇒ D1-4 有重分类时，在线编辑侧审定数 E12/I12 少算这一项；该格在 OO 里填了也不回写（formula 列、未进 mask ⇒ materialize 不写、extract 不回写）。改为 `='坏账准备明细表D1-4'!D23` / `D24` / `M23` / `M24`；provider `phase5_d1_01_adjudication` 四格纳入 cell_mask，`prior_rje` / `current_rje` 值来源改 `cross_sheet`（与页面按 D1-4 带入一致）。
- §2-41：D1-7「已背书 / 已贴现未到期商业承兑汇票」H30/I30/H32/I32 原按 A 列 = 「商业承兑汇票」求和，备查簿区二存放除银承外的全部种类 ⇒ 第三种票据不计入，H34 勾稽显示假差异。改为「同条件全部票据 − 银行承兑那一行」：保留原 13:24 整段（两区插行时区间照常随位移扩张；只按区二 19:23 求和在区二末尾追加行时区间不扩张，弃用），小计行 K 列为空、天然不满足 K 条件。
- 模板哨兵 `c149b1a9…` → `68c08b0e…`（+15 B）；契约、golden digest（只 D1 的 contract 与 `d11-managed` 两项变）、manifest slice、三参 PREV 定位表、模板快照与总字节、`mutate_task46` 锚点随改。守卫：`test_template_formula_defects_fixed.py` 新增两例（清单点名 8 格且口径钉死；D1-1 R8~R20 B:K 的模板公式格与 cell_mask 双向相等）。变异 6/6 打红（mask 漏 D 或 H 列、模板 D12 改回空白、H30 改回只认商业承兑、清单漏减银承、清单取错列）。后端 82 个相关文件对 HEAD 基线新增失败 0（两侧同 226 failed + 14 errors，均为既有）。
- 重新发布（用户放行）：备份 `backend/backups/d1_republish_entry_state_20261209.json`（两份底稿的运行时指针整行）；`republish_entry_from_template.py` 先 `--check` 再 `--apply`。重药安徽 D1 revision 11 → 12（store 为空，无业务数据），整册真栈门 `verify_full_book_real_stack.py` 通过（30 值 / 18 表），`test_d1_full_book_gate_open_pg.py` 7 例通过；浏览器（拦截写）看到「在线编辑」切换、无「需要重新发布」。【测试】公式同步甲 D1 也已重新发布（revision 3 新代），但该项目在回收站里，整册门按可见性过滤判不可见，属预期。
- 勘误：先前说「重药安徽 D1 在线编辑实测记录按新版本重录」—— 实测平台 `working_paper_sync_test_run` 表为空，**任何入口都还没有真实 OnlyOffice 验收记录**，界面「验收证据待更新」对所有入口都显示；录验收证据要跑全平台验收工具（`check_task70_oo94_full_entry_scenario_gate.py`，需要真实 OO 与浏览器轨迹），不是 D1 单独补一份。
- 仍未做：
  - ~~写库复跑「后台带入调整后旧页面保存被拒、带入保留」~~ **已做（2026-12-12，用户放行用【测试】安徽页面链路项目 64a7549f）**：单外层事务探针 `tmp_d1_73/probe_73.py`（退出回滚，事务外核对 0 残留）——插已审批 1121 AJE 30 万 → `link_d1` 真实带入（gross-bank current-aje 0→300000，写 `D1-adj-rows` + 台账）→ ①旧页面 LWW 整批保存（无版本）复现 F12 覆盖丢失 ②strict 旧版本保存 409 拒绝、带入值保留 ③载入最新后带正确版本保存 200、带入值不被冲掉。探针复刻路由的预检+upsert 关键路径（版本判定调生产函数 `lock_and_check_versions`），未走完整 HTTP 路由（依赖注入重）；浏览器端「横幅→载入最新」交互已由 §6 拦截写实测覆盖。
  - 在线编辑侧固定区插行（框架能力，formula-hub §8.5）。
