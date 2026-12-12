# 设计：调整分录带明细维度

## 1. 存储
- `adjustment_entries.detail_dims JSONB NULL`（V286 / R286）。分录行的规范表是 `adjustment_entries`（`line_items` 由它组装、
  `recalc_adjustments` 也从它汇总），`adjustments` 是每行重复的组头，不加列；不建子表（五个固定键，JSONB 够用）。
- 形状 `{"counterparty": "阜阳市人民医院", "aging": "1-2年", "classification": "账龄组合", "category": "银行承兑汇票", "item": "…"}`，
  只允许五个键，值去空白、≤100 字，空值丢弃，全空存 NULL（`adjustment_detail_dims.normalize_dims`，schema 层 `field_validator`
  调同一函数，非法值 422 中文原因）。账龄段存段名，后端按项目账龄配置换段键（`aging_key`，唯一命中才算）。
- 试算表重算只按科目汇总，不看维度。

## 2. 维度登记表 `backend/data/adjustment_detail_dims.json`
- 112 条，覆盖 D~N 主底稿科目码与备抵科目：`{prefix, wp_code, label, dims: [{key, label, sources}]}`；来源
  `aux`（四表辅助账名称）/ `aging`（项目账龄配置）/ `fixed`（固定选项）/ `wp_rows`（底稿明细行已有值），选项合并去重。
  同一个键在不同科目显示名不同（D1 的「类别」叫票据种类、H1 叫资产类别、D2 的「往来单位」叫客户）。
- 科目码按最长前缀命中，`1231-02` / `1231.02` / `123102` 三种写法都认。
- 接口 `GET /api/projects/{pid}/adjustments/detail-dims?year=&account_code=`（项目 readonly 级），返回维度、候选值、对应底稿。
- 守卫 `test_adjustment_detail_dims.py`：覆盖 `wp_account_mapping.json` 里 D~N 主底稿全部科目码；`wp_rows` 的条目与字段
  在前端源码里出现；键只用五种。

## 3. 写入链路
`AdjustmentLineItem` / `AdjustmentSyncLineItem` / `AdjustmentEntryResponse` 加 `detail_dims`；`AdjustmentGroupLine` 加字段，
`write_group` 写入 `AdjustmentEntry`；新建 / 修改 / 底稿同步 / 协作补充都透传。底稿同步内容签名**只在维度非空时**追加维度段
（旧分录组签名不变，不会因升级被判「内容变了」退回草稿）。导入模板 / 导出明细表加五列，导入按列名读回、逐行报非法值。

## 4. 推送：公式中枢联动（审批 / 撤回事件 + 统一刷新）
已审批调整推到底稿审定表 / 明细表全部走后端公式中枢 `formula_hub`，触发点是 `ADJUSTMENT_APPROVED` /
`ADJUSTMENT_REVIEW_REVOKED` 事件（`table_linkage.on_adjustment_changed`，科目前缀表 `adjustment_linked()`）与统一刷新。
- **读分录**：`d1_adjustment_bringin.load_approved_groups` 连 `adjustment_entries` 取每行维度，组内同维度的行合并成 `parts`。
- **定目标**：有维度按维度精确找；明细里没有这一项 ⇒ **动态插行**（标 `insertedBy: "adjustment"`）。
  | 底稿 | 科目 | 维度 → 目标 | 缺行 |
  |---|---|---|---|
  | D1 | 1121 | 票据种类 → D1-2 种类行 / 审定表种类行 | 插 D1-2 种类（审定表随后出行）|
  | D2-2 | 1122 | 客户 → 客户行；账龄段 → `agingAudited.<段键>` | 插客户行（组合取计提方式）|
  | D2-3 | 1231-02 | 客户 → 单项子行；账龄段 → 账龄子行；类别 → 客户类型子行；只有计提方式 → 该区小计 | 插子行到小计前 |
  | H1 / I1 | 1601~1603 / 1701~1703 | 资产类别（同一归一化器）→ 审定表类别行 | 插类别行到小计前 |
- **没带维度**：D1 / D2-2 退回按摘要猜（结果标 `by: name`，D2-2 提示审定账龄要人工分配）；D2-3、H1 / I1 **不猜**，写明原因。
- **全有全无**：一个分录组拆成几部分时，有一部分定不了整组不带入（只带一半借贷不平），本组插的行一并撤掉。
- **台账** `{底稿}-adj-central-applied`（D2-3 为 `D2-bd-adj-central-applied`）：`by / type / amount / sig / parts / inserted`
  + 写入检查点 `_cells`。已在台账的组不再推；金额或维度变了（`sig`）先冲回再重推；手工带入（`by: manual`）不动；
  页面拿旧数据整批保存冲回写前值 ⇒ 补回，人改过 ⇒ 接受。多科目底稿（H1 / I1）键为 `分录组@科目前缀`（处置分录同时动原值与累计折旧）。
- **撤回后清理**：插的行冲回后全为 0 才删；D2-3 只录了小计、没有子行的区不插子行（插了小计改按子行求和会冲掉已录小计）；
  D1 插的种类要等台账不再引用才删（晚一次运行，免得冲回落空）。
- **通用推送** `formula_hub/adjustment_push.py`：登记表 `wp_table_linkage.json` 的条目加 `adjustment_push`
  （`accounts: {前缀: {item_id, direction}}`、`row_id_prefix`、`dim_label`），`link_workpaper` 按「关联 → 推调整 → 再关联」执行，
  `load_registry` 校验块与方向。新科目底稿只要登记了明细 → 审定表关联并加 `adjustment_push`，就能按类别维度推调整。

## 5. 前端
- 录入弹窗「明细维度」列 `AdjustmentLineDims`：按科目取登记的维度与候选值（缓存在途、换科目时旧结果作废），可录列表外的值；
  换科目清维度；调整大厅展开行显示维度。
- 审定表「带入调整」弹窗是手工兜底：匹配项按维度拆分（键 `组号` / `组号#n`），`guessTarget` 先按维度唯一命中，再按摘要，
  再兜底，显示定位方式；组内全选好才整组带入；读同一台账排除后端已推的组（H1 / I1 各科目块按 `@前缀` 取），手工带入也记台账。

## 6. 范围与限制
- D~N 每个科目都登记了维度，录入 / 导入导出 / 弹窗按维度定目标全部生效；**后端自动推送目前覆盖 D1、D2（D2-2 / D2-3）、H1、I1**。
  其他底稿要先在 `wp_table_linkage.json` 登记「明细 → 审定表」关联与 `adjustment_push`（或像 D1 / D2 写专用处理器）。
- 底稿推送分录（各循环 `*TabAdjustment`）自动填维度：接口已透传，逐底稿另行推进。
- 维度选填；没带维度的分录照旧按摘要猜或留给人工带入，界面标明。
