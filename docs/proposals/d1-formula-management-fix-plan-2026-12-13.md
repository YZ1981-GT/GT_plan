# D1 公式管理复盘与修复方案（2026-12-13）
> 后续科目接入公式元数据机制按 [公式中心新科目接入指南](formula-center-subject-onboarding-guide.md) 做（2026-12-14）。

对象：spec `d1-formula-center-instance-driven`（9/9 完成，已提交：分支 `spec/d1-formula-center-instance-driven`，PR #31）落地后的 D1 应收票据公式管理。
本文先复盘，再给满意度评估，最后逐项给修复方案。所有数字均为 2026-12-13 现查，出处写在对应条目里。

---

## 一、复盘

### 1.1 已达成的

| 目标 | 现状 | 证据 |
|---|---|---|
| 公式文字只写一处 | 82 条公式文字只在前端 JSDoc 标签里写，扫描生成 `backend/data/formula_meta/d1.json`，手写目录 `D1_CATALOG` 已删 | `gen_d1_formula_meta.py --check` 通过；`test_d1_formula_meta_gen.py` |
| 目录随底稿实例变化 | 表过滤、按票据种类展开、未识别种类条、稳定 id `D1:{表}:{元数据 id}[:{实例键}]` | 【测试】安徽 D1 宿主底稿实测 93 条，隐藏表 / 新增种类场景见 `tmp_d1_instance/RECONCILE.md` §4 |
| 可一键回退 | `D1_INSTANCE_CATALOG_ENABLED` 默认开；关 = 元数据原样 82 条，不读库 | `test_d1_instance_catalog_switch.py` |
| 不抛 500 | 实例读失败 ⇒ 元数据原样带 `degraded`；元数据读不出 ⇒ 空列表 | 同上 |
| 表内顺序 = 业务顺序 | `@order` 表内序号，15 张表顺序与原手写目录一致 | `order_check.json` 15/15 |
| 当前值可见 | 「计算值」列回退显示 `current_value` | `FormulaManagerDialog.surfacedCurrentValue.spec.ts`，浏览器复测截图 `tmp_d1_instance/shots_fix/` |
| 性能 | `GET /api/workpapers/{wp}/formulas` 5 次 126~184 ms（中位 130 ms） | 2026-12-13 对 9980 实测 |

### 1.2 复盘发现的问题（按严重度）

1. **代码未提交，但现网已在用。** 开关默认值改成了 True，开发服务器热重载已生效；`d1_formula_instance.py`、`formula_meta/`、`d1FormulaDeclarations.ts` 都是未跟踪文件，`wp_surfaced_d1.py` 的手写目录已在工作区删除。并发会话一旦 stash / checkout / 清理未跟踪文件，`wp_formula.py` 的 D1 分支 `from app.services.formula_hub.d1_formula_instance import surfaced_for_wp` 会 ImportError，D1 公式列表直接 500。这是当前最大风险。**已处理（F0，2026-12-13）**：见第七节。
2. **40% 的条目「文字 = 代码」没有守卫。** 82 条里 33 条放在声明文件 `d1FormulaDeclarations.ts`，离真实 computed 很远。parity 守卫对这 33 条只验证「`@symbol` 在 `@owner` 模块里出现」，不验证算式；`FORMULA_PIN` 只钉了 17 个 id。改了 computed 的算式而不改声明文件，没有任何测试会红。也就是说「单一来源」对这 33 条只是「文字只有一份」，不是「文字与代码绑定」。
   - 复盘时发现任务 2 的前提有误：声明文件的理由是「composable 内部 computed 没有模块级导出，注释挂不上」。但扫描器的 `_DECL_RE` 以 `\s*` 开头，匹配的是注释块后紧跟的 `const xxx` / `function xxx`，不要求顶层导出。缩进在 composable 函数体里的 `const debitTotal = computed(...)` 同样能挂。所以声明文件大部分条目其实可以搬回代码旁。
3. **当前值覆盖很低：93 条里只有 10 条带当前值，而该底稿值来源库里有 100 条记录。** 分布（`formula_value_provenance` 按 `wp:449c1fc8…` 前缀统计）：D1-adj-rows 28、D1-memo-rows 28、D1-entry-rows 12、D1-pledge-rows 6、D1-interest-rows 6、D1-cat-rows 4、D1-ecl-portfolio-rows 4、D1-sampling-vouching-rows 3、D1-bd-individual/portfolio 各 2、D1-ecl-individual-rows 2、D1-writeoff-reversal 2、D1-writeoff-writeoff 1。原因是实例服务的 `VALUE_KEY_TEMPLATES` 只登记了 5 条「一条公式 = 一个值」的映射。
4. **同一关系写了两份映射。** `checklist_aggregates.D1_LABEL_META` 是「值来源键 → 元数据 id」，`d1_formula_instance.VALUE_KEY_TEMPLATES` 是「元数据 id → 值来源键」。两边各自维护，已经不一致（例如 `d1-5.debit-credit-total`、`d1-12.totals`、`d1-13.exception-rate` 在前者有、后者没有）。这正是本 spec 要消灭的「写两份」，在值来源这一层又出现了。
5. **D1-10 结论保存必 422，且整批拒收。** 页面下拉 4 个选项（`D1TabInventoryCount.vue` 的 `CONCLUSION_OPTIONS`：无差异，监盘结果与账面一致 / 存在差异，已获合理解释 / 存在差异，需进一步追查 / 存在重大差异）都不在 `backend/app/routers/checklist_responses.py` D1- 分支的 conclusion 白名单里。PUT 是整批原子校验，同一次保存里的其他编辑会一起被拒。这是用户可直接撞到的真实缺陷。**已修复（F1）**
6. **D1-16「核销超计提」判定恒为 false。** `useD1WriteoffCheck` 读 `D1-ecl-total-current`，全仓没有写入方；`isWriteoffExceedsProvision(x, null)` 在 `eclTotal == null` 时直接返回 false。判定从未生效，属于静默失效。**部分处理（F2）**：已改为显式「未判定」提示，对比口径待定，见第七节。
7. **勾稽结果在公式中心不可见。** 逻辑审核条目只有算式说明，没有「通过 / 差异多少」。审计师最想看的就是勾稽是否通过。
8. **`degraded` / `template_ref` / `instance_key` 前端完全不读。** 实例读取失败时，用户看到的是「元数据原样」，没有任何提示，以为这就是本底稿的公式。
9. **页面编制提示里还有第三份公式文字。** 例如 `D1TabInterestCheck.vue` 的 `GUIDANCE_TEXTS` 写着「P×R×D/365」。重复文案守卫只扫后端（推送规则、检查表来源、FORMULA_PIN），不扫前端文案。将来改口径时这里会漏。
10. **「无记录」不等于「无值」。** `d1_value_sources.py` 第 140 行：全零且审定表持久行里没有该行时不记录。所以财务公司承兑坏账页面显示 0.00、公式中心显示「—」。两处显示不一致，审计师会以为没算。
11. **实例键依赖 rowId。** `linkage_d1.category_slug` 由 rowId 派生（`dynamic-tb-1` → `c-tb-1`）。删行重建、整键导入覆盖都会换 rowId，稳定 id 随之变化；同一票据种类在 D1-2 有两行时，会展开出两条同名条目。当前没有按稳定 id 持久化的数据，所以暂无数据损失，但「稳定 id」的稳定性边界需要写清楚。
12. **`agingSegment` 是死路径。** 展开逻辑和单测都写了，82 条元数据里没有一条用它。
13. **`manifest_sheet_codes` 不在 savepoint 里。** `load_snapshot` 里读 checklist_responses、项目年度、值来源都包了 `begin_nested`，唯独第一步读 render-config 清册没包。若这一步的 SQL 报错（如列不存在），会让本请求事务进入 aborted 状态。`surfaced` 是 `list_formulas` 的最后一步，目前后面没有别的查询，影响有限，但属于未验证的风险。
14. **测试数据还在共享库。** 任务 7 在【测试】安徽写了 30 个键；12-12 的旧脚本曾整键覆盖 `D1-cat-rows`，附注国企分类表留着孤儿行 `class-*-portfolio-c-tb-1`。
15. **INDEX 一致性测试 4 例红**，原因是另一个会话的 `d6-disclosure-groups-push` 未登记 INDEX。与 D1 无关，但会掩盖 D1 将来真正的红。

---

## 二、满意度评估

**结论：架构方向满意，落地质量不满意，需要再做一轮。**

| 维度 | 分数 | 理由 |
|---|---|---|
| 架构与可回退性 | 9 | 元数据单一来源 + 实例展开 + 开关 + 降级，结构清楚，失败面都兜住了 |
| 目录正确性 | 8 | 82 条与原目录逐字一致、顺序一致；但 33 条文字与代码没有绑定（问题 2） |
| 值可追溯性 | 4 | 10/93 条有当前值，库里 100 条记录大部分没接上；勾稽无结果；零值与无记录混淆 |
| 用户可感知 | 5 | 降级无提示、勾稽无结果、D1-10 保存 422 |
| 交付状态 | 3 | 评估时未提交、现网依赖未跟踪文件（分数按评估时）；现已全部提交推送：F0 在 PR #31，spec 三批推到 `spec/d1-formula-center-value-and-binding-closure`，已经 PR #32 合入 dev1.0（474f036ec） |

不满意的核心有三点：
- 「单一来源」只做到一半：文字只写一次，但 40% 的文字和代码之间没有守卫；
- 「公式中心直接读底稿实例」只做到结构层：表和种类是实例的，值和勾稽结果大多不是；
- 交付没闭环。

---

## 三、修复方案

### 总体批次

| 批次 | 内容 | 前置 | 估计改动 |
|---|---|---|---|
| **批 0（立即）** | F0 提交落地 | 无 | 只提交，不改代码 |
| **批 1（P0 缺陷）** | F1 D1-10 结论白名单；F2 D1-16 ECL 计提总额断链 | 批 0 | 后端 1 文件 + 前端 1~2 文件 + 守卫 |
| **批 2（单一来源补完）** | F3 标签搬回代码旁 + PIN 扩覆盖；F4 值映射合一 | 批 0 | 前端 ~10 文件注释、后端 2 文件、守卫 |
| **批 3（可追溯性）** | F5 多值条目当前值；F6 零值与无记录；F7 勾稽结果；F8 降级提示 | 批 2 的 F4 | 后端 2 文件、前端 1 文件 |
| **批 4（收尾）** | F9 页面文案常数守卫；F10 实例键边界；F11 agingSegment 去留；F12 savepoint；F13 测试数据清理；F14 INDEX | 批 3 | 小改为主 |

批 1 与批 2 互不依赖，可并行；批 3 依赖 F4。跨前后端且 3+ 组件，按用户偏好**批 2~3 须先写 spec 三件套**（建议 spec 名 `d1-formula-center-value-and-binding-closure`），批 0、批 1 是缺陷修复可直接做。

> 进度：批 0、批 1 已完成；批 2~3 及批 4 中 F9、F10、F12 与新增 F15 已由 spec `d1-formula-center-value-and-binding-closure` 实施完成（13/13，分三批推送）。详见第七节。

---

### F0 提交落地（批 0）

> 状态：✅ 已完成（2026-12-13）。分支 spec/d1-formula-center-instance-driven，提交 c27a9302a / 20fb6cf89 / e81a07e45，标签 v1.0.509，PR https://github.com/YZ1981-GT/GT_plan/pull/31。与原计划的差异：分支叠在 E1 工作分支 da4d81af2（v1.0.508，未合入 dev1.0）之上，因为 checklist_aggregates 的 D1-5/D1-7/D1-12 聚合器来自该分支；合并时 E1 分支需先合或与 PR #31 一起合。

**目标**：本 spec 的改动进入版本库，现网不再依赖未跟踪文件。

**思路**：按 2026-12-13 用户裁定走工作分支（`dev1.0` 禁止直接 commit / push），在临时分离头 worktree 里按文件、按 hunk 拆出本 spec 的改动提交，推 `work/2026-12-13-d1-formula-center-instance` 后走 PR。

**步骤**：
1. `git fetch --prune`，确认 `origin/dev1.0` 头（当前 `5f554a34f` / v1.0.507；本地 dev1.0 领先 2 个提交 `a88e30fbf`、`4eb0ca93c`，属并发会话）。
2. 在仓库根建 `tmp_d1_commit/verify_wt`（`git worktree add --detach tmp_d1_commit/verify_wt origin/dev1.0`，`git worktree lock`）。
3. 从主工作区导出本 spec 的改动：
   - 整文件拷贝（本 spec 独有）：`d1_formula_instance.py`、`formula_meta.py`、`backend/data/formula_meta/d1.json`、`scripts/gen/gen_d1_formula_meta.py`、`wp_surfaced_d1.py`、`d1FormulaDeclarations.ts`、6 个 D1 测试文件、`tests/fixtures/d1_formula_instance_note_types.json`、`FormulaManagerDialog.surfacedCurrentValue.spec.ts`、spec 目录。
   - 按 hunk 拆（混有他人改动）：`wp_formula.py`（只要 D1 分支与 F2 分支压缩）、`wp_surfaced_d.py`（只要两处 D1 删除）、`core/config.py`、`formula_push_rules.json`（只要 `D1.note.main` 一行）、`formula_push/rules.py`（`formula_ref` 部分）、`checklist_aggregates.py` / `checklist_value_sources.py`（D1 标签部分）、`FormulaManagerDialog.vue`（N2 部分）、8 个 D1 composable（只要 JSDoc 标签行）、`build_spec_catalog.py`、`CATALOG.md`、`INDEX.md`、`memory.md`（只要 D1 锚点那一行）、`dev-history.md`（只要追加那一节）。
4. 在 worktree 里跑：`gen_d1_formula_meta.py --check`、`gen_formula_push_owned_keys.py --check`、`check_staged_tree_self_consistency.py`、`tests/formula_management -k d1`、`tests/formula_hub/test_d1_formula_instance.py`、`test_d1_formula_text_single_source.py`、前端 `vitest run d1 D1 FormulaManagerDialog`。
5. `python <主工作区>/.git-hooks/push_version.py push --branch work/2026-12-13-d1-formula-center-instance -c "D1 公式中心改读底稿实例清单" -c "公式文字改由前端标签单一来源生成" --dry-run`，确认后去掉 `--dry-run`。
6. 建 PR 到 dev1.0；主工作区**不切分支**，同样改动保留供并发会话共用（memory 已记：主工作区 dev1.0 上的改动勿提交进 dev1.0）。
7. 用完 `worktree unlock` + `worktree remove --force` + `prune`。

**坑点**：
- 生成物与源码必须同批提交：只提交 `d1.json` 不提交前端标签（或反之），worktree 里 `--check` 就会红。拆 hunk 时 8 个 composable 的标签行要全带上，包括 `@order`。
- `wp_formula.py` 行数门禁上限 1534；HEAD 为 1534，本 spec 净 −2（1532）。拆 hunk 时如果只带了 D1 分支、漏了 F2 分支压缩，会变成 +2 超门禁。
- `formula_push_rules.json` 里同时有 D6 和 F1 的改动，hunk 只取 `D1.note.main`；`rules.py` 的 `formula_ref` 解析依赖 `formula_meta.py`，两者必须一起提交。
- `checklist_aggregates.py` 引 `formula_meta.meta_name`；`checklist_value_sources.py` 有并发会话的 E1/F 分支，拆的时候别把 `elif wp_code.startswith("F")` 带进来，否则会引用 worktree 里不存在的 `f_cycle_registry`。
- 工作树文件是 CRLF，`git apply` 补丁时注意 `--ignore-whitespace` 不要用（会把 CRLF 差异吃掉变成整文件改写）；用 `git diff --binary` 导出、`git apply --3way` 应用。
- `CATALOG.md` 的差异比 D1 多（含 d6 行、checklist-value-provenance 计数），worktree 里应重跑生成器而不是拷贝主工作区版本。
- 推送前必须 `ls-remote` 看远端头，避免与并发会话重复打标签。

**验收**：PR 上 CI 通过；worktree 里上述测试全绿；`git ls-remote` 看到分支与 v1.0.N 标签。

---

### F1 D1-10 结论白名单（批 1）

> 状态：✅ 已完成（2026-12-13）。提交 1cec952a6，标签 v1.0.510。白名单加入 4 个选项；新守卫 backend/tests/test_checklist_conclusion_options_whitelisted.py（显式登记表 REGISTRY + 扫描未登记写入点；变异 7/7 打红）；D1/D2 其余写 conclusion 的取值均在白名单内。422 时前端会冻结写队列并显示「保存被拒绝」横幅，不是静默吞掉。浏览器四个选项各保存成功并读库确认。

**目标**：D1-10 核对区选任一结论都能保存；同类问题在 D 循环全部查一遍。

**逻辑**：前端下拉选项必须是后端白名单的子集。后端白名单在 `checklist_responses.py` 的 D1- 分支 `allowed` 元组。

**步骤**：
1. 把 4 个选项加入 D1 `allowed`。
2. 触类旁通：写守卫 `backend/tests/test_checklist_conclusion_options_whitelisted.py`，扫描 `components/workpaper/d1/*.vue` 及其 composable 中**写入 `conclusion` 字段**的下拉选项常量，断言 ⊆ 后端白名单。第一版只做 D1、D2（两者有白名单），其余循环是 `pass`（自由格式）不需要。
3. 确认前端保存 422 时的提示：整批拒收后，页面是否提示失败、是否保留本地待写。若静默吞掉，单列缺陷。

**思路取舍**：不改成「D1 跳过白名单」。白名单防的是 conclusion 字段被写入任意值（程序表状态等），放开会失去这层校验。

**坑点**：
- 守卫要识别「写入 conclusion」而不是「所有 el-option」。很多下拉写的是 remark（JSON 打包），不受白名单约束。判别方法：追 `updateReconConclusion` 这类函数最终调用的保存参数里哪个字段装了这个值。做不到静态精确时，退为「已知写 conclusion 的常量清单」显式登记，并在注释里说明登记方式。
- 白名单元组里的字符串含全角逗号「，」，复制时别换成半角。
- 改完要在浏览器选每个选项各保存一次，读库确认 `conclusion` 字段落库（memory：D1-policy-change-flag 也落 conclusion，读库核对别只看 remark）。

**验收**：4 个选项各保存一次，库里 `checklist_responses.conclusion` 为对应值；守卫在白名单删掉一项时变红。

---

### F2 D1-16 ECL 本期计提总额断链（批 1）

> 状态：✅ 已完成（2026-12-13）。见 PR「fix(d1): D1 修复方案 F2/F11/F13 收口」。用户选口径 (a) D1-4 本期计提合计（单项 + 组合，模板 F22=F12+F17）；`readD1BadDebtChangeTotals` 加 `provision`，`useD1WriteoffCheck` 改用 `d14ProvisionTotal`，`D1-ecl-total-current` 读取已删；三态判定保留（D1-4 未填 / 本期计提 ≤0 ⇒ 未判定并显示原因）；FORMULA_PIN 钉比较式与兜底；vitest 覆盖 null / 0 / 超 / 不超与验收场景（计提 3 万、核销 5 万 ⇒ 超）；浏览器实测：真实数据（核销 3 万 vs 计提 22.5 万）判未超、拦截注入超计提场景出提示。此前的部分完成：提交 ca30e7141，标签 v1.0.510，三态判定与 FORMULA_PIN 现行比较式。

**目标**：「核销超计提」判定真正生效。

**逻辑**：`isWriteoffExceedsProvision(writeoffTotal, eclTotal)` 在 `eclTotal` 为 null 时返回 false；`eclTotal` 读 `D1-ecl-total-current`，无写入方 ⇒ 判定恒 false。

**思路**：不新增一个持久键去「补写入方」，而是让读取方改读已有的权威来源（memory 教训：跨表取数键以写入方存在为准）。候选来源：
- (a) D1-4 坏账准备「本期计提」合计（`readD1BadDebtChangeTotals` 已有同类读取）；
- (b) D1-15 ECL 测算「应计提合计」。

**步骤**：
1. 先对照致同 2025 修订版 D1-16 模板原表，确认「核销超过」比较的是哪个数（本期计提？期初余额 + 本期计提？）。**口径未确认前不动代码**。
2. 按确认的口径改 `useD1WriteoffCheck.eclCurrentTotal` 的取数；同步改 `d1-16.writeoff-exceeds-provision` 的 `@formula` 标签文字与 `@source`，重新生成 `d1.json`。
3. 把这条加进 `FORMULA_PIN`，钉住新的比较式。
4. 删除 composable 文件头注释里「读入 D1-ecl-total-current」。

**坑点**：
- 「本期计提」与「期末余额」口径差很大，选错会让判定从「永不报」变成「总是报」。
- D1-4 无数据时取值为 0，`eclTotal <= 0` 也返回 false，这个兜底要保留，但页面应显示「D1-4 未填，未判定」，而不是静默 false。
- 同型排查：grep 全部 D1 composable 里 `allResponses.value.get('D1-…')` 读取的键，逐个确认有写入方（脚本列「只读不写」的键清单）。

**验收**：填 D1-4 计提 3 万、D1-16 核销 5 万，页面出现超计提提示；vitest 覆盖 null / 0 / 正常三种。

---

### F3 标签搬回代码旁 + PIN 扩覆盖（批 2）

> 状态：✅ 已完成（2026-12-13）。提交 8b13ac341，标签 v1.0.511。声明文件 33 条标签搬回代码旁 32 条，剩 `d1-4.net-provision` 1 条登记在 `DECLARATION_REGISTRY` 并写理由；FORMULA_PIN 候选 75 条全部钉住，覆盖率 1.00。

**目标**：每条元数据的标签紧贴执行它的代码；「文字 = 代码」守卫覆盖所有含算术的条目。

**逻辑**：
- 扫描器已支持缩进的 `const` / `function` 声明，标签可以直接写在 composable 内部的 `computed` 上方；
- 守卫判据 2 用 `_definition_block(symbol)` 取「JSDoc + 定义起 80 行」，标签在代码旁时它取到的就是这段代码本身。

**步骤**：
1. 逐条迁移声明文件里的 33 条：把整组标签剪切到 `@owner` 模块里 `@symbol` 声明的正上方，删掉 `@owner` / `@symbol`（缺省值就对了）。一个声明对应多组标签的（如 `crossCheckRows` 两组）合到同一个注释块。
2. 不能迁的留在声明文件，并在文件头列出原因。目前已知：`calcSourceEclProfitLoss` 在 `gCycleSourceEcl.ts`（G 循环共用，不在扫描范围）。两种处理：把 `gCycleSourceEcl.ts` 加进 `SCAN_GLOBS`（要确认该文件里没有其他会被误扫的 `@formula`），或继续留声明文件。
3. 新增守卫 `test_declaration_file_only_holds_registered_entries`：声明文件里的条目 id 必须在一个显式登记表里并写理由，防止以后又往里堆。
4. `FORMULA_PIN` 扩覆盖：对所有 `category ∈ {计算, logic_check}` 且公式含运算符（+ − × ÷ < > Σ）的条目补代码片段。先跑一个脚本列出候选（估计 50~60 条），逐条读代码写片段。目标覆盖率写进守卫：`len(FORMULA_PIN) / 候选数 ≥ 0.9`，未覆盖的显式豁免并写理由。
5. 迁移后 `--write` 重新生成；`file` 字段变化、`owner` 不变，对账脚本 `compare_catalog.py` 应仍 0 差异。

**坑点**：
- 迁移会改 `d1.json` 里 33 条的 `file` 字段，`--check` 漂移是预期，要同批提交生成物。
- 搬到 composable 内部后，标签块缩进变深，注意行宽；扫描器续行规则「两侧都是中文直接拼接，否则加空格」会因断行位置不同而改变拼接结果，迁移后必须跑 `compare_catalog.py` 逐字对账，不能只看条数。
- `_definition_block` 只在固定文件列表里找定义（`useD1*.ts`、`d1*.ts`、`gCycleSourceEcl.ts`、`templateChangeRate.ts`、`d1/*.vue`），同名符号在多个文件出现时取第一个命中，迁移后要确认取到的是对的那个（如 `summaryRow`、`sumAmount` 这类通用名）。
- 不要把标签挂在 `.vue` 的 `<template>` 里，扫描器只扫 `<script>`。
- 改动的 composable 可能有并发会话改动，按 memory 先看 git diff；只加 / 移注释，不改函数体。
- 变异验收要包含「改 computed 算式、不改标签」这一类，迁移前对声明文件条目这类变异是存活的，迁移后必须打红。

**验收**：声明文件只剩登记条目；变异「改 `debitTotal` 求和字段」「改 `isPledgeWarning` 阈值」「改 `reconDifference` 减数」各自打红；`compare_catalog.py` 0 差异。

---

### F4 值映射合一（批 2，批 3 的前置）

> 状态：✅ 已完成（2026-12-13）。提交 8b13ac341，标签 v1.0.511。新模块 `d1_value_bindings.py` 一张登记表，来源标签与当前值都从它派生；`D1_LABEL_META`、`VALUE_KEY_TEMPLATES` 已删。

**目标**：「元数据 id ↔ 值来源键」只有一份登记，标签和当前值都从它派生。

**逻辑**：现有两份映射描述的是同一件事：
- `D1_LABEL_META`：`(item, field) → (meta_id, part)`，用于检查表来源标签取 `name`；
- `VALUE_KEY_TEMPLATES`：`meta_id → (item, row 模板, field)`，用于实例清单挂当前值。

**思路**：建一张表，两个方向都由它生成。放后端（值来源键是后端概念），不放前端标签（避免前端标签引入后端键名）。

```python
# backend/app/services/formula_hub/d1_value_bindings.py（建议新模块，只依赖标准库）
@dataclass(frozen=True)
class Binding:
    meta_id: str        # 元数据 id
    item: str           # checklist 条目，如 "D1-entry-rows"
    row: str            # "_aggregate" | "{k}"（按实例键展开）| "*"（逐行）
    field: str          # 值字段，如 "debitTotal"
    part: int | None    # 元数据 name 按「 / 」拆的第几段；None = 整段
BINDINGS: tuple[Binding, ...] = (...)
```

- `checklist_aggregates` 的标签函数改为按 `(item, field)` 反查 `BINDINGS`；
- `d1_formula_instance` 的当前值按 `meta_id` 正查 `BINDINGS`。

**步骤**：
1. 新建模块，把两份映射合并迁入；合并时逐条核对，冲突处以真库已有的值来源键为准（用 SQL 列出 `wp:449c1fc8…` 下全部 `item:row:field` 组合核对）。
2. 两个消费方改读新表，删除旧映射。
3. 守卫：每条 `Binding` 的 `meta_id` 在元数据里存在、`part` 不越界；`(item, field)` 在 `checklist_value_sources` / `d1_value_sources` 的产出里真实出现（用 F5 的夹具跑 `records()` 收集产出键）。
4. 原 `LABEL_FIELDS_KEPT` 白名单（行内录入原值）保留，不进 `BINDINGS`。

**坑点**：
- 循环导入：`checklist_value_sources` → `checklist_aggregates` 有固定导入顺序（memory：伴生模块须先 import 主模块），新模块只依赖标准库，不要反向 import formula_hub 其他模块。
- `formula_push.rules` 也间接依赖 `formula_meta`，新模块不要放进会被推送规则加载链拉起的位置。
- `D1-adj-rows` 的键由 `adj_value_key(wp_id, section, slug, period, part)` 拼成，字段名是 `current-unadj` 这种带连字符的，和检查表的驼峰字段不同，`Binding.field` 原样存，别做大小写归一。
- 合并后检查表来源标签文字会因取 `name` 的段号变化而变，跑 `test_d1_formula_text_single_source.py` 并人工看一遍标签差异。

**验收**：全仓 grep 不再有 `D1_LABEL_META`、`VALUE_KEY_TEMPLATES` 两个名字；值来源相关测试全过；标签与当前值行为与合并前一致（合并本身不新增映射）。

---

### F5 多值条目的当前值（批 3）

> 状态：✅ 已完成（2026-12-13）。提交 59dff9e5b，标签 v1.0.513。新模块 `d1_formula_values.py` 组装多段 `current_values` 与逐行 `value_summary`，值来源按底稿前缀一次读取；真库底稿 449c1fc8 有记录的条目 24 条在公式中心全部有值或行数，`GET /formulas` 中位 108~149 ms。

**目标**：值来源库里已有的值，公式中心都能看到；当前覆盖 10/93，目标覆盖所有在库里有记录的条目。

**逻辑**：条目与值的关系有三种：
| 关系 | 例子 | 展示 |
|---|---|---|
| 一条一值 | `d1-12.pledge-ratio` | 现有 `current_value` |
| 一条多段 | `d1-5.debit-credit-total`（借方合计 / 贷方合计）、`d1-12.totals`、`d1-5.aje-rje-total` | 新字段 `current_values: [{label, value, value_key}]`，前端显示「150,000.00 / 150,000.00」 |
| 一条逐行 | `d1-9.discount-interest`（每行一个）、`d1-7.*`、`d1-15.*`、`d1-16.*` | 新字段 `value_summary: {count, value_key_prefix}`，前端显示「6 行」，点开走现有值来源下钻 |

**步骤**：
1. 在 F4 的 `BINDINGS` 上加 `row="*"` 表示逐行，实例服务按 `wp:{wp}:{item}:` 前缀统计行数（一次 `LIKE` 查询，带 `project_id`、`year` 条件）。
2. 一条多段的按 `part` 组装 `current_values`。
3. 前端「计算值」列：`current_values` 显示斜杠拼接；`value_summary` 显示「N 行」并链接到值来源面板（复用 formula-hub sources 下钻，不新建面板）。
4. 契约：新字段可选，不改已有字段；`current_value` 保持「一条一值」语义不变。

**坑点**：
- 逐行条目**不要挑一行当 `current_value`**（宁缺勿造，任务 3 已定）。
- `LIKE 'wp:…:D1-memo-rows:%'` 要走索引：先 `EXPLAIN` 看 `formula_value_provenance(project_id, year, value_key)` 是否有前缀可用的 btree（`text_pattern_ops` 或 `COLLATE "C"`）；没有就改为先取该底稿全部 `wp:{wp}:` 键一次性分组（单底稿约 100 行，量很小）。
- `d1-13.exception-rate` 是一条元数据对 3 个值（存在性 / 准确性 / 记录恰当性），`name` 不能按「 / 」拆，要在 `Binding` 里给每个值单独的显示标签。
- 前端 `formulaResults` 优先级规则保持：有执行结果时不显示 `current_value(s)`。
- 6000 并发下每次打开公式中心多一次查询，现在 130 ms，加查询后要复测，目标仍 < 300 ms。

**验收**：【测试】安徽 D1 底稿库里有记录的条目在公式中心全部有值或行数；新增 vitest 覆盖三种展示；API 响应时间复测。

---

### F6 零值与「无记录」（批 3）

> 状态：✅ 已完成（2026-12-13）。提交 59dff9e5b，标签 v1.0.513。按方案 (a)：展开出的种类全零也写值来源；财务公司承兑坏账四个字段落库为 0，公式中心显示 0.00。

**目标**：页面上是 0 的值，公式中心也显示 0，不显示「—」。

**逻辑**：`d1_value_sources.py` 140 行「全零且审定表持久行里没有该行才不记」。实例按 D1-2 种类展开坏账条目，展开出了审定表持久行里没有的种类（财务公司承兑），值来源就没有记录。

**两个方案**：
- (a) 写入方：坏账段在 D1-2 有该种类时也记录 0（与该行注释「有行的全零格也记」的意图一致）。改动在一处，语义最干净。
- (b) 读取方：实例服务对「展开出的种类在值来源里没有记录」显示「0（上游无金额）」。属于推断值，违反宁缺勿造。

**建议 (a)**。

**步骤**：
1. 读 `d1_value_sources.py` 120~180 行，确认 `existing` 的来源（D1-adj-rows 持久行）和页面实际渲染行（D1-2 种类派生）的差别。
2. 把「审定表没有这一行」的判定改为「D1-2 / D1-4 派生的种类集合里没有这个种类」。
3. 跑统一刷新，确认 `bd-c-finance` 四个字段落库为 0。

**坑点**：
- 改了写入集合，`prune_wp_values` 的保留集合随之变化，确认不会误删其他键。
- 0 值记录会让值来源列表变长，确认值来源面板没有「只显示非零」的过滤造成新的不一致。
- 这是值来源层的改动，影响 D1 以外？`d1_value_sources` 只服务 D1，但要 grep 是否有别的模块复用 `_same_row` / 该判定。

**验收**：财务公司承兑坏账在公式中心显示 0.00，悬浮提示带值来源键；页面与公式中心一致。

---

### F7 勾稽结果可见（批 3）

> 状态：✅ 已完成（2026-12-13）。提交 59dff9e5b，标签 v1.0.513。勾稽结果写进运行记录 `detail.checks`，公式中心逻辑审核条目显示「一致 / 差异 X」与「截至」时间；核销差额方向改为 D1-16 − D1-4，与元数据同向。

**目标**：逻辑审核条目显示「一致 / 差异 X」。

**逻辑**：D1 勾稽分两类：
- 后端统一刷新已算并产生告警的（审定表坏账 vs D1-4、D1-4 核销 vs D1-16 等，见 `push_formulas` 告警）；
- 只在前端 computed 里实时算的（`noteTypeCheck`、`reconDifference`、`unexpiredCheckDiff` 等）。

**思路**：第一阶段只挂后端已有结果，不在后端重写前端勾稽（重写就是第二份实现，又要对拍）。前端实时算的，公式中心标「页面实时计算，打开对应表查看」，并提供跳转。

**步骤**：
1. 盘点 D1 统一刷新产生的告警结构（job 结果里的 warnings），找到能对应到元数据 id 的。
2. 在 F4 的 `BINDINGS` 旁加 `CHECK_BINDINGS: meta_id → 告警标识`；实例服务读最近一次成功刷新的告警，附 `check_status: {ok, diff, at}`。
3. 前端逻辑审核行显示状态徽标：一致（绿）/ 差异（红，带金额）/ 未刷新（灰）。

**坑点**：
- 告警来自「最近一次刷新」，底稿保存后到下次刷新前结果是旧的，必须带时间 `at` 并在界面写「截至 某时」。
- 告警文字是给人看的，不要正则解析中文文案取数；需要的话在告警产出处加结构化字段。
- 不要在 `GET /formulas` 里同步触发刷新。

**验收**：故意让 D1-4 核销 ≠ D1-16，刷新后公式中心对应条目显示差异 30,000.00 与时间。

---

### F8 降级与模板引用的前端展示（批 3）

> 状态：✅ 已完成（2026-12-13）。提交 59dff9e5b，标签 v1.0.513。降级行显示「未读到本底稿，显示通用公式」，说明列悬浮显示模板单元格；判定逻辑在前端 `formulaSurfacedRowView.ts`。浏览器实测发现标签被单元格截断，已修。

**目标**：用户能看出「这一行是本底稿实例的」还是「通用公式（实例未读到）」。

**步骤**：
1. `FormulaManagerDialog.vue` 对 `degraded: true` 的行显示灰色标签「未读到本底稿，显示通用公式」。
2. `template_ref` 显示在说明列 tooltip：「模板单元格：J = I / 365 × H × B」。
3. `instance_key` 不显示（内部键），但展开组的行可加缩进或分组线，方便看出是同一条公式的多个种类。

**坑点**：
- 文件已 4210 行（热点文件基线早已超标），新增逻辑抽到 `formulaRowDecorations.ts` 一类小模块，主文件只加模板绑定。
- 标签文案中文；el-tag 颜色按现有 UI 规范，不要自定义色值。

**验收**：vitest 覆盖 degraded / template_ref；浏览器模拟实例读失败（Playwright 拦截响应改 degraded）截图。

---

### F9 页面编制提示里的公式常数（批 4）

> 状态：✅ 已完成（2026-12-13）。提交 06a101cb1，标签 v1.0.514。`GUIDANCE_PIN` 登记 3 个页面提示常数（D1-9 的 365、D1-12 的 50%、D1-15 的 0.005），页面或元数据任一侧改了都会红。

**目标**：口径改动时，页面文案里的常数不会漏改。

**思路**：编制提示是自然语言，不适合「完全相同即红」。只钉关键常数：在 `FORMULA_PIN` 旁加 `GUIDANCE_PIN: meta_id → [(文件, 必含片段)]`，例如 `d1-9.discount-interest → (D1TabInterestCheck.vue, "/ 365")`，并断言该常数在元数据 `formula` 里也有。

**坑点**：
- 只登记真正的常数 / 阈值（365、0.5、0.005、5%），不登记整句。
- 守卫要剔注释再找，避免注释里残留旧常数导致假绿。

**验收**：把页面文案 365 改成 360 ⇒ 红；把元数据改成 360 而文案不改 ⇒ 红。

---

### F10 实例键稳定性边界（批 4）

> 状态：✅ 已完成（2026-12-13）。提交 06a101cb1，标签 v1.0.514。同名票据种类全部加「（第 N 行）」，说明写「D1-2 有 M 行同为 …」；实例键稳定范围写进 `d1_formula_instance.py` 文档串。

**目标**：写清并守住「稳定 id」的稳定范围，处理同种类多行。

**步骤**：
1. 在 `d1_formula_instance.py` 文档串写明：固定两类（bank / commercial）稳定；动态种类的键由 D1-2 行 rowId 派生，删行重建、整键导入会变。
2. 同一票据种类名在 D1-2 出现多行时：展开条目名后加「（第 2 行）」，并在说明里提示「D1-2 有 N 行同为 XX」。不合并（值来源按 slug 分开记，合并会让值对不上）。
3. 若将来有按稳定 id 持久化的功能（收藏、批注），必须先改为按「表 + 元数据 id + 种类名」做业务键，届时另议。

**坑点**：
- rowId 含中文时 `category_slug` 会剥掉所有非 ASCII，可能得到空串，`_kinds_of` 会静默丢弃该种类。加一个用例：rowId 全中文的动态行仍能展开（或至少进「未识别种类」并点名）。

---

### F11 agingSegment 去留（批 4，需用户决定）

> 状态：✅ 已完成（2026-12-13，方案 A）。证据：`d1DisclosureSnapshot.buildD1SoeAgingRows` 对账龄明细行算损失率、按种类小计与合计。新增元数据 `note.soe-portfolio-subtotals`（附注国企 @order 25）与 `note.soe-portfolio-aging`（@expand agingSegment，@order 26），d1.json 82 → 84；账龄配置读取改在保存点内（读失败只让账龄条目降级）；真库【测试】安徽展开 6 段（1年以内…5年以上）。残余：项目实际行名（如「1年以内（含1年）」）与配置段名不同，暂无逐段当前值。

- 方案 A：补一条真实条目。附注国企「④组合计提明细」按账龄段列示，若页面对账龄行有计算（小计、损失率），补标签 `@expand agingSegment`，并用真实项目验证账龄配置读取。
- 方案 B：删除展开逻辑与单测（YAGNI），等真有需要再加。
- 建议先查页面是否有账龄行计算：有就 A，没有就 B。

---

### F12 清册读取放进 savepoint（批 4）

> 状态：✅ 已完成（2026-12-13）。提交 06a101cb1，标签 v1.0.514。`load_snapshot` 的清册读取包进 `begin_nested`；用例证明清册 SQL 出错后同一会话仍可查询。

**步骤**：`load_snapshot` 里 `manifest_sheet_codes` 调用外包 `async with db.begin_nested():`。

**坑点**：`_get_render_config_impl` 内部若自己开了事务或 commit，嵌套会报错；先读该函数确认只有查询。改完用一个故意报错的替身测试「失败后同一 session 还能继续查询」。

---

### F13 测试数据清理（批 4）

> 状态：✅ 已完成（2026-12-13，按用户选 A 调整）。restore 31 键（2 写回、29 删除，对账 0 不符）。计划所用备份 `backend/backups/d1_fill_backup_20261212_134142.json` 损坏（行内存的是列名），改用后端 `d1_detail_seed.seed_d1_detail_rows` 生成种子恢复 `D1-cat-rows`（3 行：银行承兑 / 商业承兑 / 信用证 dynamic-tb-1，与 `D1-seed-meta` 一致）；`class-*-portfolio-c-tb-1` 经核实与种子信用证一致（期初 55,021,577.23），不是孤儿，保留；统一刷新 succeeded（4/4，离屏执行器产物过期一次，重建后通过）；FILL_REPORT.md / RECONCILE.md 已存入 `.kiro/specs/d1-formula-center-instance-driven/`，tmp_d1_fill 已删。残余（12-12 填充遗留，未清）：`D1-adj-rows` 的 gross-c-finance / gross-c-fill-cat-lc / bd-c-fill-cat-lc 三行在 D1-2 无对应；D1-16 核销区 30,000 vs D1-4 本期核销 0 告警；D1-3 测试客户与种子 D1-2 对不上。

**步骤**：
1. 批 3 浏览器验收全部做完后再清理（清早了没数据可看）。
2. `.venv\Scripts\python.exe tmp_d1_fill\fill_d1_complete.py restore`，读回确认 31 个目标键回到备份状态。
3. `D1-cat-rows` 的历史孤儿行：按 `backend/backups/d1_fill_backup_20261212_134142.json` 与 `D1-seed-meta` 恢复种子，再删国企分类表里 `class-*-portfolio-c-tb-1` 孤儿行。只动【测试】安徽项目。
4. 清理后删除 `tmp_d1_fill/`、`tmp_d1_instance/` 里的一次性脚本与截图（保留 `RECONCILE.md` 到 spec 目录作为验收记录）。

**坑点**：restore 对「原来无」的键用 SQL 直接 DELETE，执行前确认 `wp_id` 与键清单，别带出其他项目。

---

### F14 INDEX 一致性（批 4）

> 状态：✅ 已解决。PR #33（2c17ce742）已把 d6-disclosure-groups-push 登记进 INDEX。

`d6-disclosure-groups-push` 未登记 INDEX 导致 4 例红。不属于 D1，但建议通知对应会话补登记；D1 侧不改他人 spec。

---

### F15 生成物行尾（新增，批 4）

> 状态：✅ 已完成（2026-12-13）。提交 8b13ac341，标签 v1.0.511。`.gitattributes` 加 `backend/data/formula_meta/*.json text eol=lf`；`core.autocrlf=true` 的全新检出上 `--check` 返回 0。

**来源**：批 1 推送时发现。本机 `core.autocrlf=true`，全新检出的 `d1.json` 变成 CRLF，`gen_d1_formula_meta.py --check` 按字节比较报漂移并 exit 2；Linux CI 不受影响。

**方案**：`.gitattributes` 加 `backend/data/formula_meta/*.json text eol=lf`（同文件已有 8 条同类规则）。比生成器比较前归一换行更好：一行改动，覆盖所有按字节读该文件的地方。实施前用 `git ls-files --eol` 确认索引为 LF。

**验收**：`core.autocrlf=true` 的全新 worktree 上 `--check` 返回 0；去掉规则后返回 2。

（已纳入 spec `d1-formula-center-value-and-binding-closure` 任务 1.2。）

---

## 四、明确不做的

| 项 | 理由 |
|---|---|
| 其余 20 条 D1 推送规则改 `formula_ref` | 它们描述的是「附注子表 ← 底稿区块」的取数链路，前端没有对应公式，硬对应会制造错误绑定；已登记白名单理由 |
| 后端重写前端勾稽以显示结果 | 会出现第二份实现，需要再建对拍；F7 只挂后端已有结果 |
| 实例清单加缓存 | 现测 130 ms，没有性能问题；加缓存会引入失效问题 |
| 把 D1 范式立即推广到 D2~D7 / E / F | 先把 D1 的 F3~F7 做完、范式稳定再推广，否则同样的缺口会复制到 7 个循环 |

---

## 五、总体注意事项

1. **提交前不要再改现网行为。** F0 之前的任何改动都会让拆 hunk 更难。
2. **生成物与标签同批。** 任何改了 JSDoc 标签的提交必须带上重新生成的 `d1.json`，pre-push 前跑 `--check`。
3. **变异必须进程内做。** 开发服务器热重载会读磁盘文件，在磁盘上做变异会让共享服务读到变异版本（memory：变异期间 PUT 曾被错误剔除键）。
4. **写共享库前确认没有变异脚本在跑。**
5. **跑测试设隔离库名**（`DATABASE_URL=…/nonexistent_iso_db`），连真库的用例单独跑并 rollback。
6. **基线红按失败集合做差集**，不按条数比。已知基线红：`test_wp_formula_atomic_cas_pg`（需真 PG）、D6 coverage 3 例 + push_settings 1 例、`test_note_realign_push_restore_fence` 7 error、`test_consol_push` 3 例（顺序相关）、INDEX 一致性 4 例。
7. **浏览器实测用 `http://127.0.0.1:3030`**，改完前端在内网地址再测一次。
8. **hypothesis `max_examples=5`。**
9. **memory.md ≤ 300 行**，完成项写一行锚点，细节下沉 dev-history。

---

## 六、验收总表

| 项 | 验收标准 |
|---|---|
| F0 | 工作分支推送 + PR，CI 绿 |
| F1 | 4 个结论各保存成功；选项 ⊄ 白名单时守卫红 |
| F2 | 超计提场景页面提示；口径与模板一致 |
| F3 | 声明文件只剩登记条目；「改算式不改标签」变异打红；`compare_catalog.py` 0 差异 |
| F4 | 两份旧映射删除；值来源测试全过；行为不变 |
| F5 | 库里有记录的条目全部有值 / 行数；响应 < 300 ms |
| F6 | 财务公司承兑坏账公式中心显示 0.00 |
| F7 | 后端已有勾稽结果显示状态与时间 |
| F8 | degraded 行有提示；模板引用可见 |
| F9 | 文案常数与元数据不一致时守卫红 |
| F10 | 同种类多行、中文 rowId 有用例 |
| F11 | 用户决定后执行 |
| F12 | 清册读失败后 session 仍可用 |
| F13 | 测试数据恢复，孤儿行清除 |
| F15 | autocrlf=true 全新检出 --check 返回 0 |

---

## 七、执行进度（2026-12-14 更新）

| 项 | 状态 | 产出 |
|---|---|---|
| F0 提交落地 | ✅ | PR #31，v1.0.509；分支叠在 E1 分支上（见 F0 状态）；验收的 CI 绿未达成：CI 与 governance-checks 近两天全分支红 |
| F1 D1-10 结论白名单 | ✅ | 1cec952a6，v1.0.510，新守卫 + 浏览器实测 |
| F2 D1-16 计提总额 | ✅ | 口径 (a) D1-4 本期计提合计；ca30e7141 / v1.0.510 + PR「fix(d1): D1 修复方案 F2/F11/F13 收口」 |
| F3~F8、F9、F10、F12、F15 | ✅ | spec `.kiro/specs/d1-formula-center-value-and-binding-closure/` 13/13；批 2 8b13ac341 / v1.0.511，批 3 59dff9e5b / v1.0.513，批 4 06a101cb1 / v1.0.514，分支 `spec/d1-formula-center-value-and-binding-closure`；已经 PR #32 合入 dev1.0（474f036ec） |
| F11 agingSegment 去留 | ✅（方案 A） | 新增 `note.soe-portfolio-subtotals` / `note.soe-portfolio-aging`，d1.json 82 → 84 |
| F13 测试数据清理 | ✅ | restore 31 键 + 按种子恢复 `D1-cat-rows`；12-12 填充遗留三处已清：`D1-adj-rows` 删 3 行无对应行并同步删派生孤儿、D1-16 两个填充键整键删除、D1-3 按 `aggregate_d1_customer_rows_from_aux` 恢复 31 行客户种子（2026-12-14 只读核对共享库底稿 449c1fc8：`D1-adj-rows` 只剩 gross / bd 各 3 行，`D1-cust-rows` 31 行全部来自辅助余额，无 `D1-writeoff-*` 填充键，最近两次推送运行无 D1 告警） |
| F14 他人 spec INDEX | ✅ | PR #33（2c17ce742）已登记 |

**批 1 留下的事实**：
- D1-10 实测后，库里该底稿多了一行 `D1-inventory-recon-conclusion`，conclusion 与 remark 都为空（清空按钮写回 null，接口没有删除功能），属正常空记录。
- 本地分支引用 `spec/d1-formula-center-instance-driven` 停在 e81a07e45（F0 的 worktree 留下），落后远端 2 个提交，可删。

**新 spec 问题（已定）**：
1. 提交节奏：按批 2、批 3、收尾各推一次（已执行，v1.0.511 / v1.0.513 / v1.0.514）。
2. 同名票据种类：所有同名行都加「（第 N 行）」（现设计，已实施）。
3. `d1.provision_gap` 对应 `d1-1.bad-debt-vs-d1-4`：两侧口径相同，已定稿。
4. 没有后端结果的逻辑审核条目：不做跳转，只显示「页面实时计算」提示（未改）。

**spec 实施前置（结论）**：PR #31 未合入 dev1.0，spec 分支基于 `origin/spec/d1-formula-center-instance-driven`（ca30e7141）。

**spec 验收**：真库对账（底稿 449c1fc8）与浏览器实测（127.0.0.1 与内网地址）通过。

**spec 残余观察项（2026-12-14 状态）**：
- 比率类当前值按金额格式两位小数显示（质押比例 0.0801 显示 0.08）：已修（PR #37，`Binding.unit` 为 ratio 时显示百分比）。
- 「本底稿值来源」面板把 0 显示为「-」，与对话框的 0.00 不一致：已修（PR #37，`panels/sourceValueFormat.ts`）。
- D1-7 值来源直接显示英文字段名（`currentDiscounted` 等）：已修（PR #37，值来源标签中文化）。
- 票据种类原名本身含「（第 N 行）」时，可能与消歧后的名称撞名：**已修未提交**（2026-12-14 现扫：`d1_formula_instance.py` 工作区 `_disambiguate` 跳过已用序号递增 + 守卫 `test_d1_disambiguate_edge_cases.py` 6 例绿；并发会话产物，混在未提交文件里，待随批提交）。
- 固定类与动态行同名时，「D1-2 有 M 行」的 M 多算 1：**已修未提交**（同上，`_disambiguate` 加 `row_counts` 参数按 D1-2 实际明细行数计，固定类无 D1-2 行计 0）。
- `d1.prior_adjustment_not_rolled` 一致时说明仍是告警口吻（只出现在运行记录里）：已修（2026-12-14 小修批，一致时写「没有需要并入「其他」的期初调整」；不一致时进运行告警的文字逐字不变）。

**2026-12-14 复盘**：
- F0~F15 全部完成。F0 验收里的「CI 绿」未达成：CI 与 governance-checks 近几天全分支红，PR 合并时未等 CI。
- 本批小修（工作分支 `work/2026-12-14-formula-center-followups`）：①公式中心说明列不再出现函数名——D1 / D2 元数据 `@source` 改写，函数名只放在说明结尾的全角括号组里，骨架新判据 `source_identifier_problems` 卡住（白名单含 `SUM`，放行单元格地址）；②值绑定单位新增 `count`，笔数按整数显示；③数据链路与数据来源面板的运行状态显示中文（succeeded → 成功等）；④期初调整勾稽一致时改用平实口吻；⑤对拍夹具 `checklist_value_parity_d1.json` 不再写生成时间戳；⑥修复性质测试 `test_attach_values_only_uses_existing_records` 偶发红（测试参考模型只认 `"*"`，没认前缀通配 `"gross-*"`，生产 `is_each_row` 两者都认；改测试、不改生产）。
- 待办：D3 试点 spec `d3-formula-center-onboarding-pilot`（验证接入指南）；修 CI；`wp_formula.py` 已到行数上限 1534，新逻辑须抽伴生模块。

**2026-12-14 第二轮（公式管理满意度复评 + PIN 覆盖扩展，未提交）**：
- D1 PIN 守卫现扫修正：候选 77/77 覆盖 100%（旧记录「17/33」为 12-13 复盘时点数字，F3/R2 完成后已过时）；「过期 PIN」定性纠正——`d1-15.pull-from-d1-4` / `d1-7.credit-rating-suggestion` 是超额保护（`pin_fragment_problems` 不要求 id 是候选），不清。
- 映射类条目补 PIN 已实施（三处联动）：骨架 `meta_parity_skeleton.py` OPERATOR 加 `→⇒`；D1 守卫补 `d1-6.report-item` 3 片段、`d1-7.credit-rating-suggestion` 扩至 3 片段；PBT 夹具 `_WITH_OP` 加映射用例。验证 326 passed + 5 变异全绿。
- 四小项核实结论：比率显示已修（不成立）；撞名与 M 多算已修未提交（见上）；D1-10 清空留空记录 = EP `clearable` 正常行为不修；`wp_formula.py` 顶格 = 有意约束不修。
- 离屏执行器产物已重建（2026-12-14）：594 源文件新鲜度核对 ok；机制与重建命令见接入指南第六节坑表。
