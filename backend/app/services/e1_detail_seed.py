"""E1 货币资金明细后端自动归集（现金 / 银行 / 银行账户清单 / 数字货币）。

浏览器打开 E1 底稿时，``GtE1MonetaryFund.vue.seedFromFourTable`` 把四表预填构造成明细行放进内存，
用户编辑后才落库。一键生成 / 公式推送不开底稿 ⇒ 键不存在 ⇒ 推送计划整批跳过。

本模块是前端两个纯函数文件的逐函数 Python 移植：

- ``e1FourTablePrefill.ts``：``buildCashSeedRows`` / ``buildBankSeedRows`` / ``buildAccountListSeedRows``
- ``e1BankAccountPrefill.ts``：``buildBankSeedRowsFromAccounts`` / ``buildAccountListSeedRowsFromAccounts`` /
  ``buildDigitalSeedRows``

字段全集与顺序与前端一致（页面把落库行当已存在的行，不能是残缺行）。两侧同式由对拍夹具守卫
``backend/tests/fixtures/e1_detail_seed_parity.json``。

落库口径：persist-first，只在键不存在时写（``ON CONFLICT DO NOTHING``），不覆盖任何已有键；
只 flush 不 commit；不写跨 sheet 聚合键（聚合由公式推送按行计算）。
"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import sqlalchemy as sa

from app.services.formula_push.js_compat import js_json_number

logger = logging.getLogger(__name__)

CASH_ITEM = "E1-cash-detail-rows"
BANK_ITEM = "E1-bank-detail-rows"
ACCOUNT_LIST_ITEM = "E1-account-list-rows"
DIGITAL_ITEM = "E1-digital-rows"
BANK_VARIANT_ITEM = "E1-bank-variant"
ROW_KEYS: tuple[str, ...] = (CASH_ITEM, BANK_ITEM, ACCOUNT_LIST_ITEM, DIGITAL_ITEM)
DEFAULT_VARIANT = "multi"

FOREIGN_FC_HINT = "原币金额与汇率需手工录入（四表无原币数据）"
ACCOUNT_SLOT_ORDER: tuple[str, ...] = ("bank", "other", "finance_co")
ACCOUNT_SLOT_TO_GROUP: Mapping[str, str] = {"bank": "institution", "finance_co": "finance", "other": "other"}


# ── 取值小工具（与前端 num / str / currencyLabel 同口径）──────────────────────────


def _num(value: Any) -> float:
    """``num()``：数值 / 数字串取有限数，其余 0。"""
    if value is None or isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float, Decimal)):
        x = float(value)
        return x if math.isfinite(x) else 0.0
    try:
        x = float(str(value).strip())
    except ValueError:
        return 0.0
    return x if math.isfinite(x) else 0.0


def _amt(value: Any) -> float | int:
    """行 JSON 金额：与 ``JSON.stringify(number)`` 同形（整数值落 int）。"""
    return js_json_number(_num(value))


def _raw_amt(value: Any) -> Any:
    """四表源记录里直接透传的金额（前端 ``r.opening`` 原样）；缺失给 0。"""
    if value is None:
        return 0
    return _amt(value)


def _str(value: Any) -> str:
    return "" if value is None else (value if isinstance(value, str) else str(value))


def _currency_label(currency: Any) -> str:
    """``e1FourTablePrefill.currencyLabel``。"""
    raw = currency if isinstance(currency, str) else ""
    c = raw.upper()
    if not c or c in ("CNY", "RMB"):
        return "人民币"
    return raw or "人民币"


def _is_base_currency(currency: Any) -> bool:
    """``e1BankAccountPrefill.isBaseCurrency``。"""
    raw = currency if isinstance(currency, str) else ""
    return raw.strip().upper() in ("", "CNY", "RMB") or raw.strip() == "人民币"


def _currency_label_of(currency: Any) -> str:
    return "人民币" if _is_base_currency(currency) else _str(currency).strip()


def _unique_id(base: str, used: set[str]) -> str:
    if base not in used:
        used.add(base)
        return base
    i = 2
    while f"{base}-{i}" in used:
        i += 1
    rid = f"{base}-{i}"
    used.add(rid)
    return rid


def _rows(value: Any) -> list[Mapping[str, Any]]:
    return [r for r in value if isinstance(r, Mapping)] if isinstance(value, list) else []


# ── 构造函数（逐函数对应前端）─────────────────────────────────────────────────────


def build_cash_rows(cash: Any) -> list[dict] | None:
    """``buildCashSeedRows``：首个人民币叶子占 ``fixed-rmb``，其余 ``cash-ft-{code}``。"""
    src = _rows(cash)
    if not src:
        return None
    out: list[dict] = []
    used_fixed = False
    for r in src:
        is_cny = _currency_label(r.get("currency")) == "人民币"
        row_id = "fixed-rmb" if (is_cny and not used_fixed) else f"cash-ft-{_str(r.get('code'))}"
        if row_id == "fixed-rmb":
            used_fixed = True
        out.append({
            "id": row_id,
            "currency": _currency_label(r.get("currency")),
            "opening": _raw_amt(r.get("opening")),
            "increase": _raw_amt(r.get("increase")),
            "decrease": _raw_amt(r.get("decrease")),
            "fxRate": 1 if is_cny else 0,
            "adjustment": 0,
            "note": f"四表取数 {_str(r.get('code'))}",
        })
    return out


def _leaf_bank_row(r: Mapping[str, Any], group: str) -> dict:
    return {
        "id": f"bank-principal-{group}-ft-{_str(r.get('code'))}",
        "section": "principal",
        "group": group,
        "bankName": _str(r.get("name")),
        "totalLedgerBank": "",
        "accountNo": _str(r.get("code")),
        "accountType": "",
        "opening": _raw_amt(r.get("opening")),
        "increase": _raw_amt(r.get("increase")),
        "decrease": _raw_amt(r.get("decrease")),
        "adjustment": 0,
        "statementBalance": 0,
        "confirmAmount": 0,
        "confirmIndexNo": "",
        "statementIndexNo": "",
        "reconciliationIndexNo": "",
        "restrictedAmount": 0,
        "restrictedReason": "",
        "interestRate": 0,
        "note": f"四表取数 {_str(r.get('code'))}",
        "fxCurrency": "人民币",
        "fxRate": 1,
        "openingFc": 0,
        "increaseFc": 0,
        "decreaseFc": 0,
        "adjustmentFc": 0,
    }


def build_bank_rows_from_leaves(prefill: Mapping[str, Any]) -> list[dict] | None:
    """``buildBankSeedRows``（叶子口径）：1002 → institution，1012 → other。"""
    bank, other = _rows(prefill.get("bank")), _rows(prefill.get("other"))
    if not bank and not other:
        return None
    return [*(_leaf_bank_row(r, "institution") for r in bank), *(_leaf_bank_row(r, "other") for r in other)]


def _account_rows(account_prefill: Any) -> dict[str, list[dict]]:
    """``normalizeAccountPrefill`` 的账户部分。"""
    accounts = account_prefill.get("accounts") if isinstance(account_prefill, Mapping) else None
    accounts = accounts if isinstance(accounts, Mapping) else {}
    out: dict[str, list[dict]] = {}
    for slot in (*ACCOUNT_SLOT_ORDER, "unassigned"):
        rows: list[dict] = []
        for r in _rows(accounts.get(slot)):
            rows.append({
                "account_code": _str(r.get("account_code")),
                "account_no": _str(r.get("account_no")),
                "bank_name": _str(r.get("bank_name")),
                "currency": _str(r.get("currency")),
                "opening": _num(r.get("opening")),
                "debit": _num(r.get("debit")),
                "credit": _num(r.get("credit")),
                "parsed_level": _num(r.get("parsed_level")) or 3,
                "row_count": _num(r.get("row_count")) or 1,
            })
        out[slot] = rows
    return out


def _seed_note(row: Mapping[str, Any], foreign: bool) -> str:
    parts = [f"账户级取数 {row['account_no'] or row['account_code']}"]
    if row["row_count"] > 1:
        parts.append(f"同账号 {js_int_str(row['row_count'])} 笔已合并")
    if row["parsed_level"] >= 3:
        parts.append("账号取自辅助项名称（未解析出银行名）")
    if foreign:
        parts.append(FOREIGN_FC_HINT)
    return "；".join(parts)


def js_int_str(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def build_bank_rows_from_accounts(account_prefill: Any, variant: str = "rmb") -> list[dict] | None:
    """``buildBankSeedRowsFromAccounts``：账户级口径。无账户返回 None。"""
    accounts = _account_rows(account_prefill)
    items = [(slot, row) for slot in ACCOUNT_SLOT_ORDER for row in accounts[slot]]
    if not items:
        return None
    used: set[str] = set()
    out: list[dict] = []
    for slot, row in items:
        group = ACCOUNT_SLOT_TO_GROUP.get(slot) or "other"
        key = row["account_no"] or row["account_code"]
        foreign = not _is_base_currency(row["currency"])
        base: dict[str, Any] = {
            "id": _unique_id(f"bank-principal-{group}-acct-{key}", used),
            "section": "principal",
            "group": group,
            "bankName": row["bank_name"],
            "totalLedgerBank": "",
            "accountNo": row["account_no"],
            "accountType": "",
            "opening": _amt(row["opening"]),
            "increase": _amt(row["debit"]),
            "decrease": _amt(row["credit"]),
            "adjustment": 0,
            "statementBalance": 0,
            "confirmAmount": 0,
            "confirmIndexNo": "",
            "statementIndexNo": "",
            "reconciliationIndexNo": "",
            "restrictedAmount": 0,
            "restrictedReason": "",
            "interestRate": 0,
            "note": _seed_note(row, foreign and variant == "multi"),
        }
        if variant != "rmb":
            base["fxCurrency"] = _currency_label_of(row["currency"])
            if foreign:
                base.update(fxRate=0, openingFc=0, increaseFc=0, decreaseFc=0, adjustmentFc=0)
            else:
                base.update(
                    fxRate=1, openingFc=_amt(row["opening"]), increaseFc=_amt(row["debit"]),
                    decreaseFc=_amt(row["credit"]), adjustmentFc=0,
                )
        out.append(base)
    return out


def _account_list_row(row_id: str, bank: str, account_no: str) -> dict:
    return {
        "id": row_id,
        "bank": bank,
        "accountNo": account_no,
        "accountType": "",
        "openDate": "",
        "accountStatus": "正常",
        "closeDate": "",
        "openReason": "",
        "closeReason": "",
        "companyInfoConsistent": "",
        "inconsistencyReason": "",
        "restrictionStatus": "无",
        "openPurpose": "",
        "isNewThisPeriod": "",
        "isClosedThisPeriod": "",
        "hasBookRecord": "Y",
        "checkResult": "",
        "reason": "",
    }


def build_account_list_rows_from_leaves(prefill: Mapping[str, Any]) -> list[dict] | None:
    """``buildAccountListSeedRows``（叶子口径）。"""
    src = _rows(prefill.get("account_list"))
    if not src:
        return None
    return [_account_list_row(f"acct-ft-{_str(r.get('code'))}", _str(r.get("name")), _str(r.get("code"))) for r in src]


def build_account_list_rows_from_accounts(account_prefill: Any) -> list[dict] | None:
    """``buildAccountListSeedRowsFromAccounts``：保留零余额账户与 unassigned。"""
    accounts = _account_rows(account_prefill)
    rows = [*(r for slot in ACCOUNT_SLOT_ORDER for r in accounts[slot]), *accounts["unassigned"]]
    if not rows:
        return None
    used: set[str] = set()
    return [
        _account_list_row(
            _unique_id(f"acct-a-{r['account_no'] or r['account_code']}", used), r["bank_name"], r["account_no"],
        )
        for r in rows
    ]


def build_digital_rows(digital: Any) -> list[dict] | None:
    """``buildDigitalSeedRows``：数字货币（叶子口径）。"""
    src = _rows(digital)
    if not src:
        return None
    out: list[dict] = []
    for i, r in enumerate(src):
        foreign = not _is_base_currency(r.get("currency") or "")
        code = _str(r.get("code"))
        out.append({
            "id": f"digi-ft-{code}",
            "seq": i + 1,
            "bankName": _str(r.get("name")),
            "currency": _currency_label_of(r.get("currency") or ""),
            "fxRate": 0 if foreign else 1,
            "opening": _raw_amt(r.get("opening")),
            "increase": _raw_amt(r.get("increase")),
            "decrease": _raw_amt(r.get("decrease")),
            "adjustment": 0,
            "queryBalance": 0,
            "diffReason": "",
            "indexNo": "",
            "confirmationIndexNo": "",
            "note": f"四表取数 {code}；{FOREIGN_FC_HINT}" if foreign else f"四表取数 {code}",
        })
    return out


def build_all_rows(four_table_prefill: Mapping[str, Any], account_prefill: Any, variant: str) -> dict[str, list[dict] | None]:
    """四个键的种子行（与宿主 ``seedFromFourTable`` 同口径：账户级优先，叶子兜底）。"""
    return {
        CASH_ITEM: build_cash_rows(four_table_prefill.get("cash")),
        BANK_ITEM: build_bank_rows_from_accounts(account_prefill, variant) or build_bank_rows_from_leaves(four_table_prefill),
        ACCOUNT_LIST_ITEM: (
            build_account_list_rows_from_accounts(account_prefill) or build_account_list_rows_from_leaves(four_table_prefill)
        ),
        DIGITAL_ITEM: build_digital_rows(four_table_prefill.get("digital")),
    }


# ── 落库 ────────────────────────────────────────────────────────────────────────


class _Ctx:
    """``_build_four_table_extraction`` 只用这 4 个属性。"""

    def __init__(self, db: Any, project_id: UUID, wp_id: UUID | None, year: int) -> None:
        self.db, self.project_id, self.wp_id, self.year = db, project_id, wp_id, year


async def _find_e1_wp(db, project_id: UUID) -> str | None:
    row = (await db.execute(
        sa.text(
            "SELECT wp.id FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
            "WHERE wp.project_id = :pid AND wi.project_id = :pid AND wi.wp_code = 'E1' "
            "AND wp.is_deleted = false AND wi.is_deleted = false ORDER BY wp.created_at LIMIT 1"
        ),
        {"pid": str(project_id)},
    )).first()
    return str(row[0]) if row else None


async def _existing(db, wp_id: str, keys: tuple[str, ...]) -> dict[str, Any]:
    rows = (await db.execute(
        sa.text("SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp AND item_id = ANY(:keys)"),
        {"wp": wp_id, "keys": list(keys)},
    )).all()
    return {r[0]: r[1] for r in rows}


async def seed_e1_details(db, project_id: UUID, year: int) -> dict[str, Any]:
    """E1 明细归集：只补缺键，返回 ``{status, wp_id, written, kept, empty}``。失败抛异常由调用方 fail-open。"""
    wp_id = await _find_e1_wp(db, project_id)
    if wp_id is None:
        return {"wp_code": "E1", "status": "no_workpaper", "written": [], "kept": [], "empty": []}
    existing = await _existing(db, wp_id, (*ROW_KEYS, BANK_VARIANT_ITEM))
    missing = [k for k in ROW_KEYS if k not in existing]
    kept = [k for k in ROW_KEYS if k in existing]
    if not missing:
        return {"wp_code": "E1", "wp_id": wp_id, "status": "kept", "written": [], "kept": kept, "empty": []}

    from app.routers.wp_render_strategies._e1_monetary_fund import _build_four_table_extraction

    extraction = await _build_four_table_extraction(_Ctx(db, project_id, UUID(wp_id), year), year, strict=True)
    stored_variant = existing.get(BANK_VARIANT_ITEM)
    variant = stored_variant if stored_variant in ("rmb", "multi") else DEFAULT_VARIANT
    built = build_all_rows(extraction.get("four_table_prefill") or {}, extraction.get("account_prefill"), variant)

    written: list[str] = []
    empty: list[str] = []
    for key in missing:
        rows = built.get(key)
        if not rows:
            empty.append(key)
            continue
        res = await db.execute(
            sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, conclusion, remark, created_at, updated_at) "
                "VALUES (:id, :pid, :wp, :key, NULL, :remark, now(), now()) "
                "ON CONFLICT (wp_id, item_id) DO NOTHING"
            ),
            {
                "id": str(uuid4()), "pid": str(project_id), "wp": wp_id, "key": key,
                "remark": json.dumps(rows, ensure_ascii=False, separators=(",", ":")),
            },
        )
        if res.rowcount:
            written.append(key)
    await db.flush()
    return {
        "wp_code": "E1", "wp_id": wp_id, "status": "seeded" if written else "nothing_to_seed",
        "written": written, "kept": kept, "empty": empty, "variant": variant,
    }
