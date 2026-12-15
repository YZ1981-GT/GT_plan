# C 类一键裁剪设计

[需求](requirements.md) · [实施任务](tasks.md) · [建议书](../../../docs/proposals/c-class-one-click-trim-2026-12-15.md)

## 1 总体

```
backend/wp_templates/D~N（模板页签）
  └─ scripts/gen/gen_c_class_trim_profile.py（规则 + 逐张判定表 + 拍板结论；--check 漂移检查）
       └─ data/c_class_trim_profile.json（唯一清单）
            ├─ 弹窗：GET plan → POST preview → POST apply（services/c_class_trim_service.py）
            │    ├─ 表级：workpaper_sheet_trims（新表）
            │    └─ 整行：ProcedureTrimService.preview_scheme / apply_scheme（现有粗裁）
            └─ 显示：services/sheet_trim_state.py（表级裁剪 ∪ TrimmedScope）
                 ├─ render-config?trim_state=1 → 页签 trimmed / trim_reason
                 └─ _a_program 程序表投影 → 「随底稿表裁剪」
```

## 2 清单

### 2.1 表编码

唯一实现 `app/services/c_class_trim_profile.py::sheet_trim_key(sheet_name)`，生成器与 render 时共用：

1. 名称含旧页签词（GT_Custom、修订说明、参考、示例、提示、删除、修订前、原版、备份、旧版、原底稿、移至、「（原）」「-原」、「底稿目录 (」）⇒ `None`。
2. 以「底稿目录」开头 ⇒ `底稿目录`。
3. 含「附注披露」⇒ 含「上市」为 `附注上市`，含「国企 / 国有」为 `附注国企`。
4. 其余取名称里最后一个 `[A-N]\d{1,2}(-\d{1,2}){0,2}A?`：`审定表D2-1` → `D2-1`，`货币资金实质性程序表E26A` → `E26A`，`折旧测算表（含减值）H1-12` → `H1-12`；取不到 ⇒ `None`。

同一编码的多版页签（`E1-3` 人民币 / 外币两版、`H3-1` 成本 / 公允两版）共用一个键、一个处理。

### 2.2 数据格式

```json
{
  "version": "2026-12-15",
  "default_reason": "C 类业务（一般审计业务）风险较低，按简化方案只保留审定表、披露表、调整表、明细表、抽凭表、截止测试表及与披露表关联的底稿表",
  "categories": {"program": {"label": "程序表", "locked": true}, "...": {}},
  "accounts": [{
    "code": "D1", "name": "应收票据", "cycle": "D",
    "sheets": [{"key": "D1-6", "names": ["应收票据业务模式分析D1-6"], "category": "trim",
                "note": "金融工具分类判断（业务模式）", "trim": true, "group": null}],
    "program_rows": [{"key": "K8A#6", "table": "K8A", "seq": 6, "content": "对具体费用项目……", "trim": true}]
  }]
}
```

### 2.3 分类与默认处理

| 分类 | 含义 | 默认 | 弹窗 |
|---|---|---|---|
| program / index / audited / disclosure | 程序表、底稿目录、审定表、披露表 | 保留 | 锁定 |
| detail / adjustment / voucher / cutoff / disc_link | 明细、调整、抽凭、截止、披露关联 | 保留 | 可改 |
| confirm | 函证 | 保留 | 可改 |
| count | 监盘与盘点 | 保留；H 循环长期资产监盘裁剪 | 可改 |
| pending_keep / pending_trim | 待确认（建议保留 / 建议裁剪） | 按建议 | 可改 |
| trim | 分析、政策、关联方、测算复核、IPO 专项等 | 裁剪 | 可改 |
| subprogram | 子程序表（E26A、D4-22A、F2-21A、F2-55A、F2-61A） | 随组 | 锁定，组内其余全裁才裁 |

### 2.4 生成器

`backend/scripts/gen/gen_c_class_trim_profile.py` 读模板 xlsx 的 `xl/workbook.xml` 取页签名，按 2.1 取键，按规则 + 逐张判定表分类，套拍板结论得 `trim`；K 循环程序表从 `procedure_table_templates.json` 取 `applicable_note` 为 IPO 标注的行。输出排序稳定；`--check` 不写文件，与磁盘不一致 exit 2，守卫测试调用同一个比较函数。

## 3 存储

### 3.1 为什么不放进 procedure_instances

- 编码空间冲突：wp_index `D2-6` 是「应收账款检查」整册（D2-6 至 D2-13），表 `D2-6` 只是关联方检查表。在 procedure_instances 加一条已裁的 `D2-6`，`TrimmedScope` 会判 wp `D2-6` 已裁，整册连同抽凭表 D2-7 进回收站。
- 程序裁剪页列表、统计卡片、智能裁剪、委派、导出、看板都读 procedure_instances，表级子行会混进这些地方。

### 3.2 新表 `workpaper_sheet_trims`（V289 / R289，号在实施时按磁盘与共享库最大值 +1 现取）

```sql
CREATE TABLE IF NOT EXISTS workpaper_sheet_trims (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    trim_key        VARCHAR(64) NOT NULL,          -- 表编码 D1-6，或程序行 K8A#6
    kind            VARCHAR(20) NOT NULL DEFAULT 'sheet',
    account_code    VARCHAR(20) NOT NULL,
    reason          TEXT        NOT NULL,
    reason_code     VARCHAR(50) NOT NULL DEFAULT 'c_class_simplified',
    source          VARCHAR(30) NOT NULL DEFAULT 'c_class_profile',
    profile_version VARCHAR(30),
    created_by      UUID REFERENCES users(id) ON DELETE SET NULL,
    deleted_by      UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted      BOOLEAN     NOT NULL DEFAULT false,
    deleted_at      TIMESTAMPTZ,
    CONSTRAINT ck_wst_kind CHECK (kind IN ('sheet', 'program_row'))
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_wst_active ON workpaper_sheet_trims (project_id, trim_key) WHERE is_deleted = false;
```

恢复 = 软删（记 deleted_by / deleted_at），再裁 = 新插一行，记录保留作审计轨迹。ORM `WorkpaperSheetTrim` 放 `models/procedure_models.py`。理由码 `TrimReasonCode.C_CLASS_SIMPLIFIED = "c_class_simplified"`（后端 enum + 前端镜像 `trimReasonCodes.ts` 同改，人工判据，不进 `MACHINE_REASON_CODES`）。

## 4 服务与接口

`app/services/c_class_trim_service.py`；路由 `app/routers/c_class_trim.py`，在 `router_registry/collaboration.py` 注册；plan / preview / apply 挂 `require_project_delegator_pid`，status 只读、挂 `require_project_access("readonly")`（程序裁剪页对只读成员也开放）；service 只 flush、路由 commit。

| 端点 | 请求 | 说明 |
|---|---|---|
| `GET /api/projects/{project_id}/c-class-trim/status` | — | `{active}`：有没有生效的 C 类裁剪记录（程序裁剪页决定默认隐藏，5.5） |
| `GET /api/projects/{pid}/c-class-trim/plan` | — | 分类与资格、默认理由、已执行情况、按循环 / 科目的表与程序行（含当前状态、锁定原因）；每个科目带 `generated`：本项目有未删除、未进回收站的底稿（`account_of_table` 归并：D2-6 → D2、I1A → I1、K10-1 → K10） |
| `POST …/c-class-trim/preview` | `trim_keys`、`reason` | 目标集合、表级增删、整行条目、粗裁预览凭证与回收站预览、`plan_digest` |
| `POST …/c-class-trim/apply` | 同上 + `preview_id`、`request_id`、`confirm_substantive_recycle`、`plan_digest` | 执行 |

### 4.1 目标集合

- T = `trim_keys` ∩ 可改键（锁定键、其他原因已裁的键忽略）；子程序表：组内其余键全在 T 时加入，否则移出。
- 新增 = T − 现有表级记录；恢复 = 现有（source = c_class_profile）− T。

### 4.2 程序行归属与整行条目

- 归属：用本项目程序行（状态一律当执行）建 `TrimmedScope`，`decided_by(键)[0]` 即归属行；子程序表按组首码归属。不新增补充程序行。
- 整行裁剪：归属键非空、全在 T、当前执行 ⇒ `not_applicable`，理由 = 弹窗理由，理由码 `c_class_simplified`。
- 整行恢复：当前已裁、理由码 `c_class_simplified`、归属键不全在 T ⇒ `execute`。
- 其他原因已裁的行不出条目，它管的表在 plan 里锁定并显示原理由。

### 4.3 预览与执行

- preview：算 T 与整行条目；有整行条目时调 `ProcedureTrimService.preview_scheme` 拿一次性凭证与 `recycle_preview`；`plan_digest` = sha256(清单版本、T、理由、实际变更：表级增删 + 整行裁剪 / 恢复的程序行)。
- apply：先取项目咨询锁（两人同时执行时排队，后一方读到前一方已提交的结果），重算；`plan_digest` 不同且有要写的变更 ⇒ 409「数据已变化（可能有其他人刚执行过），请重新预览」，确认框之外的变更一律不写。有整行条目先 `apply_scheme`（消费凭证，版本 / 成员 / 编制内容未确认均 409，零副作用），再写表级增删，同一事务；表级插入撞部分唯一索引（不经咨询锁的并发写入）⇒ 409。
- 摘要不符但重算后没有要写的变更（同一 `request_id` 重试、别人刚做了同样的修改）⇒ 无变化成功返回。2026-12-15 前摘要只含 T 与理由，两人勾选不同时后执行的一方会按过期的确认框覆盖对方（SQLite 与 PG 并发用例复现后修正）。
- 资格：T 非空且项目分类不是 C ⇒ 409；T 为空（撤销）不限分类。

## 5 显示

### 5.1 判定（`services/sheet_trim_state.py::SheetTrimState`）

- `trimmed(键)` = 有表级记录，或键是编码且 `TrimmedScope.is_trimmed(键)`；读取失败抛错由调用方降级为「不标记」。
- 理由：表级记录的理由；程序行覆盖的取程序行理由，前缀「随程序行 X 裁剪：」。

### 5.2 render-config

- 新查询参数 `trim_state`（默认 False）。为 True 时对已裁页签设 `trimmed: true`、`trim_reason`，未裁的页签不加字段；顶层 `c_class_trim_active`（有没有 `source = c_class_profile` 的有效记录）。读取失败只记 warning，不加任何字段。
- 契约：`SheetRenderConfig` 加两个可选字段、`RenderConfigResponse` 加 `c_class_trim_active`，测试 `PARAM_GATED_SHEET_FIELDS` / `PARAM_GATED_ROOT_FIELDS` 登记；前端 `SheetRenderConfigWire` / `RenderConfigWire` 与 `RENDER_CONFIG_FIELD_STATUS`（active）同步。
- `useWpRenderer.load` 改为 `?share_html_data=1&trim_state=1`（仍写在 URL 里，不加 config）。

### 5.3 程序表投影（`sheet_trim_state.project_program_trims`）

- 在 `_a_program.py` 两处 `project_row_applicability` 之后调用；只读投影，失败不阻塞渲染。
- 引用编码取 `linked_workpapers`（分隔符同前端 `parseLinkedWorkpapers`），只认清单里的表编码；全部已裁、行状态为空或待执行 ⇒ `not_applicable`，`trim_reason`「随底稿表裁剪：D1-6、D1-14（理由）」。
- 程序行键（`K8A#6`）有表级记录 ⇒ 同样处理，理由前缀「随 C 类一键裁剪：」。
- 撤销：状态 `not_applicable`、理由以这两个前缀开头、条件已不成立 ⇒ 回 `pending` 并去掉理由。控制台保存会把投影后的状态写进页面数据，所以撤销靠这条规则复原。
- GtAProgramConsole：理由带这两个前缀的行不显示「恢复执行」；新增「显示已裁剪（N）」开关，默认值 inject 渲染器 provide 的「默认隐藏」（= 顶层 `c_class_trim_active`），不在渲染器里时照常显示。

### 5.4 页签与底稿目录

- `composables/trimmedSheets.ts`：`useTrimmedSheetFilter(sheets, initialSheet, hiddenByDefault)` 返回 visibleSheets / trimmedCount / showTrimmed / 已裁编码集合；全部页签被裁时返回全部。GtWpRenderer 原 visibleSheets 计算换成它，`hiddenByDefault` 传 `renderConfig.c_class_trim_active === true`；页签栏加开关组件 `GtWpTrimmedToggle`，并 `provide` 已裁编码集合与「默认隐藏」。
- 开关默认值统一用 `showTrimmedToggle(hiddenByDefault)`：用户没动过时跟随项目（标记与页签同一个响应到达，没有先显示再隐藏的闪动），动过之后以用户为准；页签、程序表、程序裁剪页三处共用。
- GtBIndex：`inject` 已裁编码集合，`index_ref` 命中的目录行置灰并标「已裁剪」。

### 5.5 程序裁剪页

- 工具栏「✂️ C 类一键裁剪」打开 `CClassTrimDialog`，执行成功后重载程序行与粗裁状态。
- 表格数据换成 `displayedProcedures`（纯函数 `trimRowVisibility.ts`）：统计筛选为空且未打开「显示已裁剪」时，去掉已保存为裁剪的行；「已保存为裁剪」在加载和保存成功后按状态设置。批量「全部执行 / 全部不适用」仍作用于 `filteredProcedures`。
- 「显示已裁剪」默认值跟随 status 接口：每次加载循环与程序行并行读一次（执行 / 撤销后重载本循环即刷新），读不到按「没有」处理。

## 6 前端弹窗

- `services/cClassTrimApi.ts`、`components/workpaper/trim/CClassTrimDialog.vue`、`components/workpaper/composables/cClassTrimSelection.ts`（初始勾选、计数、子程序表随组、恢复默认，纯函数）。
- 布局：左侧按循环列科目（裁 n / 共 m），右侧表格（编号、名称、类型、说明、当前状态、裁剪开关）；底部理由输入与按钮（撤销 C 类裁剪 / 预览并执行）。
- 左栏搜索框与「只看已生成底稿的科目（N）」：有科目 `generated` 时显示并默认勾选，勾选时提示「另有 M 个科目未生成底稿，执行时同样按勾选处理」；过滤只影响列表，提交的勾选仍是全部科目（`filterCycles(plan, keyword, onlyGenerated)`）。
- 「默认保留，现改为裁剪」提醒只列弹窗里能改的表（锁定的、其他原因已裁的不算这次改的；2026-12-15 无头实测发现粗裁后误列，已修）。
- 执行：preview → 汇总确认框 → 有回收站项时 `confirmTrimRecycle` → apply；409 提示重新预览。

## 7 边界

1. 在程序裁剪页手工恢复了本功能整行裁掉的程序行：表级记录还在，表仍隐藏；弹窗里这些表显示已裁，可以在弹窗恢复。
2. 项目改成 A / B 类：不能再执行裁剪，可以撤销。
3. 映射表子编码名称与模板不一致（如 wp `E1-11` 名为「未达账项明细」，模板 `E1-11` 是银行账户情况承诺）不在本规格处理；不新增补充程序行，只对目录里已有的程序行做整行裁剪。
4. 合并册（D2 册含 D0 函证页签）按页签名逐张判定，同一编码处处一致。
5. 名称里取不到编码的页签不会被裁。

## 8 行数门禁

- `wp_render_config.py`（白名单 1135）、`GtWpRenderer.vue`（1509）、`procedure_trim_service.py`（1166）净增不超过白名单，新逻辑放新模块。
- `ProcedureTrimming.vue`（HEAD 4159 / 白名单 4012）、`GtAProgramConsole.vue`（1896 / 1889）在 HEAD 已超白名单，本规格只加必要的少量行，提交时按实际行数登记并写明原因。

## 9 测试

- 后端 `tests/c_class_trim/`：清单守卫（覆盖、键唯一、分类合法、拍板结论）、键函数、服务（plan / preview / apply / 撤销 / 资格 / 409 / 幂等 / 只恢复本功能）、render 标记、程序表投影；契约测试登记新字段。
- 前端：`trimmedSheets.spec.ts`、`cClassTrimSelection.spec.ts`、`CClassTrimDialog.spec.ts`、`trimRowVisibility.spec.ts`；`renderConfigSharedHtml.spec.ts` 的 URL 断言随改。
- 浏览器：新建隔离测试项目（C 类），生成 D1 / D2 / E1 / K8 底稿后执行、核对、撤销。
- 并发：`tests/c_class_trim/test_concurrency_pg.py`（pg_only，提交型临时 schema，`workpaper_sheet_trims` 用 V289 原文建）：勾选不同 ⇒ 一方成功一方 409；勾选相同 ⇒ 后一方无变化成功；去掉咨询锁 ⇒ 部分唯一索引兜底 409。
- 无头脚本：`evidence/cct_e2e.mjs`（粗裁一条程序行 → 无 C 类时照常显示 → 弹窗过滤 → 执行 → 逐张恢复 → 撤销 → 复原），结果 `evidence/browser-e2e-2026-12-15.md`。
