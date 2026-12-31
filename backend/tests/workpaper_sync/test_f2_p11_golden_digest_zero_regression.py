# -*- coding: utf-8 -*-
"""F2-P11：既有 contract golden digest 零回归。

spec: f2-sync-coverage-four-entry-lanes · Task 5 · Requirements 7.3
Property 11: F2 新增 provider 不得改变既有契约文件的任何字节。

判据：逐文件 sha256(file_bytes) 与基线逐字比对。
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[3]
_BACKEND = _REPO / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
os.environ.setdefault("DB_DISABLE_SSL", "True")

CONTRACTS_DIR = _BACKEND / "data" / "workpaper_sync_contracts"

# ── 基线：2026-09-26 现算（Task 5 冻结）──────────────────────────────────
# key = filename, value = sha256 前 16 位（足够唯一，全长见证据文件）
GOLDEN_BASELINE: dict[str, str] = {
    "_example.candidate.json": "4e85a633550b8f60",
    # 🔴 2026-09-27 更新（`91beaa2a284fd8d2` → 本值）：B60 的契约新增了 `review.html_store`
    #    段并给行表字段填了 `store_item_id`，把 OO→HTML 方向打通。
    #    此前 B60 是 `NON_STORE_BACKED_ADAPTERS` 的唯一成员，理由「契约无 html_store ⇒
    #    纯 Excel entry」—— 那描述的是「前端还没有 HTML 面」这个时点事实，
    #    `b60/GtB60HourBudgetPanel.vue` 落地后不再成立。契约是**真的变了**，
    #    不是度量漂移，故更新基线而非改判据形态。
    # 🔴 2026-10-27 勘误（`aadb548da7f60e11` → 本值，spec oo-writeback-template-parity-closure R3）：
    #    上一条记的值与任何已提交版本都对不上 —— 加 html_store 的提交 8d7a52059 入库的字节是
    #    本值，其前一版 42d2f6e6f 是 `91beaa2a…`，之后再无提交改过此文件 ⇒ 当时取样的是未提交草稿，
    #    本条在 HEAD 上一直是红的。契约内容与上一条描述的变化相同，只改正记录值。
    # 🔴 2027-01-01 更新（`1b100509185361df` → 本值，spec workpaper-sync-phase1-bidirectional-acceptance
    #    任务 11）：B60-1 模板删掉断链外部关系后 sha 变了，契约里模板 sha / 结构哈希 /
    #    template 与 instrumentation 定义摘要四个值随之重算，其余字段不变（契约真的变了）。
    "b60.hour_budget.json": "721f83820681adf4",
    # 🔴 2026-09-28 更新（`62b589551bd99050` → 本值）：D1-4 三区的 `json_key` 与前端
    #    实际持久化键**不一致**（实测 13 列），契约里的 `json_pointer` 因此全是死指针
    #    —— materialize 取不到值会把 Excel 格写成 `0`/清空，extract 把值写进前端从不读
    #    的键。按裁决 B1（spec 对齐前端，前端是写入方且真库已有数据）改 spec 后重生契约。
    #    契约是**真的变了**，不是度量漂移，故更新基线而非改判据形态（同上方 b60 先例）。
    #    详见 `.kiro/specs/d1-sync-row-table-engine-and-d1-coverage/tasks.md` K 节
    #    与 `test_d1_json_key_matches_frontend_store.py`。
    # 🔴 2026-09-28 二次更新（`5cf83e3fcdfd9ea5` → 本值）：D1-4 第三区（票据种类小计
    #    R23-24）的**静态受管区**已进契约 —— `d14-managed` 多出第三个 table
    #    `bad_debt_notetype_rows`（2 固定行 × 9 列 = 18 field，无 `row_identity`
    #    ⇒ `has_dynamic_rows=False` ⇒ 归入 `static_tables`）。
    #    此前契约的 `static_tables` **全空**，该 item 没有任何 stable field key 可投影。
    #    🔴 **T7 裁决 A（2026-09-28）把静态 table 撤回**，契约从 19 table 回到 18 table
    #    （与 D4 `phase5_d4_policy_check_sheet` 相同处置，待 marker-relative content 字段落地后再扩），
    #    digest 回到 L 节改名后、O 节加静态 table 前的值。详见 tasks.md T7 节。
    # 🔴 2026-09-28 三次更新（`5cf83e3fcdfd9ea5` → 本值）：整册门根因修复。
    #    entry 模块 `phase5_d1_notes_receivable` 补出复数 `instrumentation_specs()`
    #    薄转发，并把 `instrumentation_definition_payload` 改走
    #    `build_instrumentation_payload_for_sheets`（18 组 spec，原先只投 1 组）。
    #    契约里 **只有** `instrumentation_definition_sha256` 这一个单向引用变了，
    #    `sheets` 与结构清册（248 项）逐项不变 —— 由
    #    `test_d1_full_book_gate_open_pg.py::test_root_cause_was_missing_plural_instrumentation_entry`
    #    以「差异字段集合 == 恰好这一项」的形式钉死，不是靠这里的注释自证。
    #    根因与变异证明详见 `test_d1_instrumentation_specs_forwarder.py`。
    # 🔴 2026-10-03 批量更新（D 系列 + F1）：公式推送引擎 / 逐循环 spec 实施期间
    #    D1~D7 的契约均因 instrumentation / sheet spec 扩容而变化（各 spec tasks.md
    #    有逐次变更说明），F1 因宿主接桥 + 契约重算而变。这些变化均已由各自 spec
    #    的守卫测试覆盖，此处只同步基线 digest。
    # 🔴 2026-10-26 更新 d1 / d4 / d5 / d6 / f1 / g7（spec oo-writeback-template-parity-closure R1）：
    #    这些契约的权威模板按会计口径修了公式（清单 `scripts/fix/fix_template_formula_defects.py`），
    #    契约里随之变的只有模板 sha / 结构哈希 / 定义哈希与审核依据文本，由各生成器重算。
    #    d1 / f1 的旧基线在 HEAD 上本就已过期（各自 spec 改契约时未同步本表），一并更新到现值。
    #    同日第二批：d1 再变（D1-4 G/J 两列改按加减方向对应前端键、D1-15 ④ 改为录入格，
    #    外加 D1-1 / D1-15 模板公式），d2 / d7 只是模板改公式（`75f1b401…` / `56007587…` /
    #    `735d194b…` → 现值）。
    #    同 spec 第三批：d2 的 D2-2 期初审定 H 补模板公式（`prior_audited` 改判 formula、进
    #    formula_mask）、d6 只是 D6-8 模板改公式（`1d9ff003…` / `eeb454b0…` → 现值）。
    # 🔴 2026-12-11 `ac919be5…` → `72e216c2…`：本表最后一次更新（2026-10-28）之后 D1 契约又按模板修订
    #    重生成三次（75b538b59 D1-1 审定表进 instrumentation / 1c6555a91 票据种类按实际内容出行 /
    #    d5f722cc6 D1-1 坏账区重分类取 D1-4），都是真实契约变更、本表没跟上 ⇒ 自那时起恒红。
    "d1.notes_receivable_detail.json": "72e216c250623bff",
    # 🔴 2026-10-10 更新 d2（`1714d5719d558446` → 本值），两次契约变化一并同步：
    #    ① 299c216a9（10-07）把 `d21-managed` 的 locator 从 TABLE_SHEET_ANCHOR 改为
    #       defined_name_ref，当时未同步本基线（HEAD 上本条已红：`cd80314142ae5bdf`）；
    #    ② spec d2-online-edit-platform-closure（R2）：契约里**只有**
    #       `instrumentation_definition_sha256` 一个字段变了（`46f3c617…` 单数、只覆盖 D2-2
    #       → `9e88e86b…` 复数、覆盖 D2-2/D2-3/D2-1 三张受管 sheet），与上方 D1「三次更新」
    #       同型。单数 instrumentation 正是 D2 在线编辑失败的根因之一；「契约 sheet 必须被
    #       已发布 instrumentation 覆盖」由 `test_published_instrumentation_covers_contract_sheets.py`
    #       守护。契约是**真的变了**，不是度量漂移，故更新基线。
    "d2.receivable_detail.json": "1943d1d3950f7af0",
    # 🔴 2026-10-27 更新 d3 / e1（spec oo-writeback-template-parity-closure R3 任务 9 批 A2）：
    #    d3 的旧基线在 HEAD 上本就已过期（c450c3fbf 全循环 provision、1a8f666fe D3-1 审定表进契约
    #    时未同步本表）；本批又把 D3-6 关联方表的 json_key 改成前端实际存的键（partyName / priorBalance /
    #    debit / credit / endBalance …），e1 把 E1-2 现金明细与 E1-4 数字货币的 json_key 改成前端键、
    #    E1-4 序号改 auto_source 并补管 M~Q 五列（模板有表头）。列键（column_key）不变。
    #    同 spec 批 A2c（`62bb2dd7…` → `04a93e55…`）：D3-4 两区行身份键 rowId → rowKey（前端与导入只写 rowKey），
    #    区②贷方表头改取 R20、D / E 两列接 counterCheck / remark（原共用区①四列，D 接成备注、E 没管）。
    #    同 spec 批 B1（→ `6496af76…`）：D3-5 长期挂账表 json 键改前端 customerName / endBalance /
    #    businessDescription / reason / settlementAmount（字段名守卫报出）。
    #    同 spec 批 B2a（→ 本值）：D3-7 检查表两区 json 键改前端 date / counterDetailAccount / indexRef，
    #    核对内容 J..N 改接 checkItems/0..4（boolean，未勾留空）。
    # 🔴 2026-12-11 `eab2db8e…` → `ab091460…`：执行 fix_d3_template_footer_defects.py（D3-6 合计行
    #    SUM(12:14)→SUM(12:16)、D3-5 A14 补「合计」）后模板换代，契约只有四个模板身份字段跟着变
    #    （template_sha256 / normalized_structure_hash / template_definition_sha256 /
    #    instrumentation_definition_sha256），sheets[] 不变。
    # 🔴 2026-12-31 `ab091460…` → `b7b3d538…`（spec workpaper-sync-phase1-bidirectional-acceptance 任务 8）：
    #    D3 扩容接进发布链（与 d5 / d6 / d7 任务 7 同款）—— `instrumentation_definition_sha256` 改为复数
    #    payload（D3-2 + 扩容行表 + 审定表D3-1 静态区）、扩容表补 `uuid_col`（D3-4 / D3-7 同 sheet 双区配对）。
    #    由 `test_phase1_d567_entry_wiring.py` 与 `test_published_instrumentation_covers_contract_sheets.py` 守护。
    "d3.prepaid_receipts_detail.json": "b7b3d538cddc3300",
    # 🔴 2026-12-11 `7b1d6362…` → `7ee46749…`：bffd4d57f（2026-10-28 openpyxl 重存 D4 模板，换模板身份）
    #    与 65709f0b2（2026-11-05 D4-32 建模修正）两次真实契约变更后本表未同步 ⇒ 自那时起恒红。
    "d4.revenue_detail.json": "7ee467496cf131bf",
    # 🔴 2026-12-31 d5 / d6 / d7 同批更新（`b76e345c…` / `9c03e432…` / `ce92c2f5…` → 现值，spec
    #    workpaper-sync-phase1-bidirectional-acceptance 任务 7）：d567 扩容接进发布链 ——
    #    `instrumentation_definition_sha256` 改为复数 payload（扩容行表 + 审定表静态区）、扩容表补
    #    `uuid_col`（同 sheet 双区配对）、D7-5 / D7-6 footer 行 A 列无标签不再声明「合计」footer_anchor。
    #    由 `test_phase1_d567_entry_wiring.py` 与 `test_published_instrumentation_covers_contract_sheets.py` 守护。
    "d5.receivables_financing_detail.json": "f7c54c8a9f10a8fb",
    # 🔴 2026-10-27 同批更新 d6 / d7（spec oo-writeback-template-parity-closure R3 任务 9 批 A2）：
    #    D6-3 由单区改双区（单项 R13-16 / 组合 R18-21，共用 D6-3-rows、按 category 分区），B/C/D 三列
    #    改接 priorUnadjusted / priorAje / priorRje（原 B 接成 category、priorRje 没接）；
    #    D7-4 区② 由「期末主要债权人余额分析」R27-36 改接「贷方发生额分析」R21-22（前端 D7-4-credit-rows
    #    存的是后者），D / E 两列接 counterCheck / remark。
    #    同 spec 批 B2a（`8d53379f…` / `617ef0d3…` → 现值）：D6-5 按模板 12 列改（J 发生原因 / K 索引号 /
    #    L 备注，删模板没有的 M / N）；D6-6 区② G 改贷方、H 改支持性文件，两区改两级表头；D7-7 两区按模板
    #    A..Q 重排（原整表错位）、区② 只有借方金额，核对内容接 checkItems/0..4。
    "d6.contract_assets_detail.json": "519b9c42d9200d32",
    "d7.contract_liabilities_detail.json": "56d27b129b73a7e9",
    "e1.monetary_fund_detail.json": "ddfa0e9a7e5379a3",
    "f1.prepayment_detail.json": "0439591e2e504c74",
    "g7.soe_subsidiary_disclosure.json": "6fdd12a7e008eb24",
    "h1.disposal_check.json": "e7d6c1b75af2d600",
}


class TestF2P11GoldenDigestZeroRegression:
    """既有 13 个契约文件在 F2 开发期间不得被改动。"""

    @pytest.mark.parametrize("filename,expected_prefix", list(GOLDEN_BASELINE.items()))
    def test_contract_file_unchanged(self, filename: str, expected_prefix: str) -> None:
        path = CONTRACTS_DIR / filename
        assert path.is_file(), f"契约文件丢失: {filename}"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest.startswith(expected_prefix), (
            f"{filename} 的 digest 变了: {digest[:16]} != {expected_prefix}"
        )

    def test_no_baseline_file_deleted(self) -> None:
        """基线里的文件不得被删除。"""
        for filename in GOLDEN_BASELINE:
            assert (CONTRACTS_DIR / filename).is_file(), f"基线文件 {filename} 被删除"

    def test_baseline_count_is_13(self) -> None:
        """基线包含 13 个文件（含 example.candidate）。"""
        assert len(GOLDEN_BASELINE) == 13
