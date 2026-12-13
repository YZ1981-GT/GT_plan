---
inclusion: always
---

# 领域术语速查

> 审计平台专用术语。对话中直接使用缩写/术语，无需每次解释。

| 术语 | 含义 |
|------|------|
| wp / 底稿 | working paper，审计工作底稿 |
| wp_code | 底稿编码（如 A1/D2-1/F3A），唯一标识底稿类型 |
| wp_index | 底稿索引表（wp_code 在此表，WorkingPaper 主表无 wp_code，需 JOIN） |
| componentType | 前端渲染类型（如 audit-sheet/a-program-console） |
| render-config | `GET /workpapers/{id}/render-config` 返回的渲染配置 |
| RENDERER_DISPATCH | 后端 componentType→render 策略函数映射（11 种） |
| htmlRendererRegistry | 前端 componentType→Vue 组件映射（37 种，单一来源） |
| _WP_CODE_OVERRIDE | wp_code→componentType 精确映射（wp_code_overrides.json，550+ 条，mtime 热重载） |
| 程序表 | 审计程序清单（每个循环的 xxxA 底稿） |
| 审定表 | 科目审定汇总（每个循环的 xxx-1 底稿，回写 trial_balance） |
| auto_data_source | 程序表步骤的自动取数标识（如 adjustment_count_aje） |
| resolver | `auto_data_resolvers._REGISTRY` 中注册的取数函数（35+ 个） |
| field_overrides | 用户对自动值的手动覆盖（per project/year/scope） |
| render schema | 底稿渲染 YAML 配置（`backend/data/.../wp_render_schema/`，441 个） |
| guidance | 底稿编制指导（`backend/data/wp_guidance/` 静态 JSON，343 个） |
| tb / 试算表 | trial_balance 表，各科目审定额汇总（v2 正数口径） |
| tb_balance | 余额表原始数据（v1 口径：借正贷负，前端方向列显示用） |
| tb_ledger | 序时账明细（损益类发生额从此取） |
| tb_aux_balance | 辅助维度余额表（按维度冗余存储，校验须 GROUP BY aux_type） |
| audited_amount | 审定数（报表/审定表取数权威字段） |
| unadjusted_amount | 未审数（trial_balance 列） |
| AJE | 审计调整分录 |
| RJE | 重分类调整分录 |
| direction | 科目借贷方向字段（SELECT tb_balance 返前端必带，漏查则备抵科目错） |
| EventBus | 进程内事件总线（publish=EventPayload 走 handlers+SSE / broadcast_raw=纯 SSE） |
| WORKPAPER_SAVED | 底稿保存事件（触发一致性检查+C/F/D~N 循环联动） |
| CCR / cross-ref | 跨底稿交叉引用（cross_wp_references，ref_index chip 可跳转） |
| address_registry | 地址坐标注册表 V1（5 域：tb/report/note/wp/aux；运行时动态目录，公式选址用） |
| address_registry_v2 | 地址坐标静态依赖图（l2 语义 / l3 依赖 / stale 影响分析） |
| ACNR | 地址坐标名称注册中心（Address Coordinate & Naming Registry）；平台级目录真源，收敛 classification/种子/I/E/labels/CCR；见 `docs/proposals/address-coordinate-name-registry-architecture.md` |
| addr_id | ACNR 稳定主键 `{wp_code}/{sheet_code}/{coordinate_key}`，不因 sheet 改名而变 |
| ledger_datasets | 数据集版本治理（staged→active→superseded，可见性靠 status 非 is_deleted） |
| get_active_filter | 四表查询统一入口（禁止裸写 `TbX.is_deleted==False`） |
| B15 | 重要性水平底稿（redirect 到 Materiality 模块） |
| A~S 循环 | 审计循环分类（A报表/调整 B计划 C控制 D~N实质性 S专项，14 大类） |
| d-form-* | D 类检查表 5 子模式（table/paragraph/qa/confirmation/review） |
| Univer | 前端 Excel 编辑组件（替代 OnlyOffice，复杂公式底稿用） |
| OnlyOffice | 文档编辑服务（docx/复杂 xlsx，secret 硬编码 onlyoffice-dev-2026） |
| migration_runner | 运行时 SQL 迁移（`backend/migrations/V*.sql`，非 alembic） |
| ResponseWrapperMiddleware | 包装所有 2xx JSON 为 `{code,message,data}` 信封 |
| codegraph | 代码知识图谱 MCP（搜符号/调用链/影响面，优先于 grep） |
| gt-plan MCP | 领域 MCP：wp_lookup/spec_status/migration_status（`tools/gt-plan-mcp/`） |
| MCP 铁律 | 选型阶梯见 memory.md §MCP 使用铁律；postgres/github/docker 默认只读 |
| RTK | CLI token 压缩代理（shell 命令加 `rtk` 前缀） |
| spec 三件套 | requirements.md + design.md + tasks.md |
| PBT | Property-Based Testing（hypothesis 框架，max_examples=5） |

## 审计 5 角色

| 角色 | 职责 |
|------|------|
| 审计助理 | 现场执行：底稿编制、取数、OCR、调整分录录入 |
| 现场经理 | 项目管理：进度把控、底稿一级复核、任务分派 |
| 业务合伙人 | 审计判断：重大事项决策、审计意见、签字 |
| 质量控制复核合伙人 | 质控：QC 28 条规则、独立质量复核（IRP） |
| EQCR 技术复核人 | 项目质量控制复核（Engagement Quality Control Review），技术层面独立复核 |

## 代码决策阶梯（ponytail 原则，v5）

> 出处 GitHub `DietrichGebert/ponytail`（MIT）v5，正文 `skills/ponytail/SKILL.md`。正文是 6 级，第 3 级「标准库或平台能力」合为一级；本节按 README 阶梯图拆成 7 级（第 3、4 级），次序与正文一致。2026-12-13 前的文档 / 代码注释按旧 6 级编号（旧第 2 级 = 现第 3 级，依次后移一级），不回改。

**先读后选**：阶梯在弄懂问题之后才用。先读任务和它触及的代码，把真实数据流走通，列出改动必须到达的地方（调用方、测试、夹具、配置、导出），再看会不会毁数据、泄露数据或让调用方失效。这些是范围，额外功能不是。对方案懒，对读代码不懒。

停在第一个能完整解决问题的层级：

1. **需要存在吗？** → 没人要的功能 / 选项 / 灵活性不写，用一行说明跳过了什么（YAGNI）；需求含糊（「做个 X」）时做能完成核心工作的最小版本
2. **代码库里已有吗？** → 复用现成的 helper / composable / service / 组件，照周围代码的用法用；自家组件优先于原生控件
3. **标准库能做？** → Python stdlib / Web API / Vue 内置
4. **平台原生能力？** → el-* 组件 / HTML 原生（`<input type="date">` 优于日期库）/ CSS 优于 JS / PG 约束与内置函数优于应用代码
5. **已装的依赖能做？** → 用项目已装的库，几行能写完的不引新依赖
6. **一行能搞定？** → 读者一眼看懂的一行；要解码才懂的一行不算短
7. **以上都不行** → 写最少够用的实现；含分支 / 循环 / 解析 / 金额 / 安全的新逻辑留一个小测试或 assert 自检，平凡改动不需要

**配套要求**：
- 方案懒，改动不懒：改动弄坏的调用方、测试、夹具一并改完
- 修 bug 前 grep 被改函数的全部调用方，在共享代码里修根因一次
- 不加没人要的抽象 / 包装 / 类型转换 / 配置 / 样板 / 「以后用」的代码；值保持平台给的原样；删优于加；保持现有分层、接口与约定
- 弄清必须触及的全部地方之后，能工作的最短 diff 胜出
- 搬移或合并代码时保留原有错误处理与校验；两个方案一样短时，选边界情况正确的那个
- 注释只写代码表达不了的原因，一行
- 有已知局限的捷径写注释 `shortcut: <局限>, <何时升级>`
- 回复结尾用一两行说明跳过了什么、没核实什么、用户需要知道的风险

底线：可信边界的校验 / 防丢数据的错误处理 / 权限与安全 / 无障碍 / 用户明确要求的内容 —— 永远不砍。少写的是业务代码，不是防御代码。
