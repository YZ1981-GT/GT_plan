"""抽凭行核对项判据（spec voucher-evidence-recognition-ai R3.1–R3.3，ADR-6 / ADR-7）。

映射在 ``data/voucher_check_criteria.json``：行样式 → 核对列字段 → 判据代码。
没有核对列的样式登记为「不适用」。判据是纯函数，只产出 ``_gt.ai``，不改核对列。

金额只认合计：凭证借贷合计、发票价税合计、回单金额、分录行金额。单价和数量不参与是否一致。
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

NA = "不适用"
CRITERIA = (
    "original_complete",
    "authorization",
    "accounting",
    "counterparty",
    "cutoff",
)
_SUPPORT_TYPES = frozenset({"invoice", "bank_receipt", "bank_slip"})
_TOTAL_KEYS = ("debit_total", "credit_total", "invoice_total", "receipt_amount")
_IGNORED_AMOUNT_KEYS = frozenset({
    "unit_price", "price", "qty", "quantity", "face_value", "faceValue",
})
_DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "voucher_check_criteria.json"


@lru_cache(maxsize=1)
def load_criteria_map() -> dict[str, Any]:
    """读映射。坏文件直接报错，不静默当成没有核对列。"""
    raw = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    styles = raw.get("styles")
    names = raw.get("criteria")
    if not isinstance(styles, dict) or not isinstance(names, dict):
        raise ValueError("voucher_check_criteria.json 缺少 styles 或 criteria")
    if set(names) != set(CRITERIA):
        raise ValueError("判据代码与五类不一致")
    for style, spec in styles.items():
        if spec == NA:
            continue
        if not isinstance(spec, dict) or not spec:
            raise ValueError(f"{style} 既不是不适用，也没有核对列映射")
        unknown = set(spec.values()) - set(CRITERIA)
        if unknown:
            raise ValueError(f"{style} 有未登记的判据代码：{sorted(unknown)}")
    values = raw.get("values") or {}
    if not isinstance(values, dict):
        raise ValueError("voucher_check_criteria.json 的 values 不是对象")
    for style, cols in values.items():
        if style.startswith("_"):
            continue
        fields = styles.get(style)
        if not isinstance(fields, dict) or not isinstance(cols, dict):
            raise ValueError(f"values 里的 {style} 不是有核对列的行样式")
        for pattern, choice in cols.items():
            if not any(_path_matches(pattern, field) for field in fields):
                raise ValueError(f"values 里的 {style}.{pattern} 对不上任何核对列")
            if not isinstance(choice, dict) or not choice or set(choice) - _VERDICTS:
                raise ValueError(f"values 里的 {style}.{pattern} 取值无效")
    item_styles = raw.get("item_styles") or {}
    if not isinstance(item_styles, dict):
        raise ValueError("voucher_check_criteria.json 的 item_styles 不是对象")
    for item, style in item_styles.items():
        if item.startswith("_"):
            continue
        if not isinstance(styles.get(style), dict):
            raise ValueError(f"item_styles 里的 {item} 指向没有核对列的行样式 {style}")
    return raw


def _path_matches(pattern: str, path: str) -> bool:
    """``checks.*`` 匹配 ``checks.0``；其余要求全等。"""
    if pattern.endswith(".*"):
        head = pattern[:-2]
        return path.startswith(head + ".") and "." not in path[len(head) + 1:]
    return pattern == path


def column_values(row_style: str, path: str) -> dict[str, Any] | None:
    """这一列采纳时 yes / no / unknown 各写什么。没登记返回 None（不准采纳）。"""
    cols = (load_criteria_map().get("values") or {}).get(row_style)
    if not isinstance(cols, dict):
        return None
    exact = cols.get(path)
    if isinstance(exact, dict):
        return exact
    for pattern, choice in cols.items():
        if pattern.endswith(".*") and _path_matches(pattern, path) and isinstance(choice, dict):
            return choice
    return None


def style_fields(row_style: str) -> dict[str, str] | None:
    """这一行样式的「核对列 → 判据」。不适用或未登记返回 None。"""
    spec = load_criteria_map()["styles"].get(row_style)
    if not isinstance(spec, dict):
        return None
    return dict(spec)


def row_style_for_place(item_id: str, side: str = "", container: str = "") -> str:
    """台账行所在抽凭表的判据样式。大额检查包按借贷拆成 e1_debit / e1_credit。

    同一行样式下页面核对内容不同的表（K1 族的 G5 / K4 / K5 / K9、J1 借方区）按 ``item_styles``
    改用自己的映射：先认「抽凭表#区段」，再认抽凭表。
    """
    from app.services.voucher_sampling_batch_targets import target_by_item

    target = target_by_item(item_id or "")
    if target is None:
        return ""
    if target.shape == "e1_pack":
        return "e1_credit" if side == "C" else "e1_debit"
    overrides = load_criteria_map().get("item_styles") or {}
    if container and f"{item_id}#{container}" in overrides:
        return overrides[f"{item_id}#{container}"]
    return overrides.get(item_id) or target.row_style


def criteria_from_recognized(recognized: Any) -> dict[str, Any]:
    """识别结果收成判据输入。可传一张凭证全部附件的识别结果（列表）。

    规则解析的金额（非合计）不放进合计，避免拿文中数字判一致；单据日期不取记账凭证日期（R8.2）。
    """
    if isinstance(recognized, dict):
        return recognized
    from app.services.voucher_recognized_criteria import criteria_input

    return criteria_input(recognized if isinstance(recognized, (list, tuple)) else [recognized])


def ledger_for_sample(info: dict | None, voucher_date: str, facts: Any) -> dict[str, Any]:
    """账面侧：整张凭证借贷合计 + 这一行的科目、方向、金额。"""
    info = info or {}
    return {
        "voucher_date": voucher_date or "",
        "book_date": voucher_date or "",
        "debit_total": info.get("debit_total"),
        "credit_total": info.get("credit_total"),
        "account_code": getattr(facts, "account_code", "") or "",
        "side": getattr(facts, "side", "") or "",
        "amount": getattr(facts, "amount", "") or "",
        "counterparty": info.get("counterparty") or "",
        "attachment_count": info.get("attachment_count"),
    }


def build_ai_suggestions(
    row_style: str,
    recognized: Any,
    ledger: dict | None,
    *,
    at: str | None = None,
) -> dict[str, dict[str, str]]:
    """``{核对列: {v, why, at}}``。不适用、未登记或没有可写列时返回空，调用方不要造空键。"""
    fields = style_fields(row_style)
    if not fields:
        return {}
    recognized_dict = criteria_from_recognized(recognized)
    book = ledger or {}
    stamp = at or datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    judged: dict[str, tuple[str, str]] = {}
    out: dict[str, dict[str, str]] = {}
    for field_name, code in fields.items():
        if code not in judged:
            judged[code] = _JUDGES[code](recognized_dict, book)
        verdict, why = judged[code]
        out[field_name] = {"v": verdict, "why": why, "at": stamp}
    return out


def write_row_ai(row: dict, suggestions: dict | None) -> bool:
    """只写 ``_gt.ai``。没有建议不加键；不改核对列，不改 ``ai_adopt``。"""
    if not suggestions:
        return False
    meta = row.get("_gt")
    if not isinstance(meta, dict):
        meta = {}
        row["_gt"] = meta
    meta["ai"] = suggestions
    return True


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _norm_name(value: Any) -> str:
    return "".join(_text(value).split()).casefold()


def _decimals(value: Any) -> list[Decimal]:
    if isinstance(value, list):
        found: list[Decimal] = []
        for item in value:
            found.extend(_decimals(item))
        return found
    if isinstance(value, dict):
        return []
    text = _text(value).replace(",", "").replace("，", "")
    if not text:
        return []
    try:
        number = Decimal(text)
    except (InvalidOperation, ValueError):
        return []
    return [abs(number)]


def _same_amount(left: Decimal, right: Decimal) -> bool:
    return abs(left - right) <= Decimal("0.01")


def _period(value: Any) -> str:
    text = _text(value).replace("/", "-").replace(".", "-")
    if len(text) >= 7 and text[4] == "-":
        year, month = text[:4], text[5:7]
        if year.isdigit() and month.isdigit() and 1 <= int(month) <= 12:
            return f"{year}-{int(month):02d}"
    return ""


def _count(value: Any) -> int | None:
    if value is None or value is False or _text(value) == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _documents(recognized: dict) -> list[dict] | None:
    raw = recognized.get("documents")
    if raw is None:
        return None
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _support_present(recognized: dict) -> bool | None:
    """True 有发票或回单，False 看过附件但没有，None 没看过。"""
    if recognized.get("has_invoice") or recognized.get("has_bank_receipt"):
        return True
    doc_type = _text(recognized.get("doc_type"))
    if doc_type in _SUPPORT_TYPES:
        return True
    docs = _documents(recognized)
    if docs is None and not doc_type:
        return None
    types = {doc_type} if doc_type else set()
    for doc in docs or []:
        types.add(_text(doc.get("type") or doc.get("doc_type")))
    if types & _SUPPORT_TYPES:
        return True
    if docs is not None or doc_type:
        return False
    return None


def judge_original_complete(recognized: dict, ledger: dict) -> tuple[str, str]:
    """有发票或银行回单，且张数与凭证所附张数一致，才判齐全。"""
    present = _support_present(recognized)
    if present is None:
        return "unknown", "没有识别到附件种类，无法判断原始凭证是否齐全"
    if present is False:
        return "no", "附件里没有发票或银行回单"
    got = _count(recognized.get("attachment_count"))
    expected = _count(recognized.get("voucher_attachment_count"))
    if expected is None:
        expected = _count(ledger.get("attachment_count"))
    if expected is None:
        return "unknown", "有发票或银行回单，但没有凭证所附张数，无法判断是否齐全"
    if got is None:
        return "unknown", f"有发票或银行回单，凭证所附 {expected} 张，已上传单据的张数无法核对"
    if got == expected:
        return "yes", f"附件有发票或银行回单，张数 {got} 与凭证所附张数一致"
    return "no", f"附件张数 {got} 与凭证所附张数 {expected} 不一致"


def judge_authorization(recognized: dict, _ledger: dict) -> tuple[str, str]:
    """识别出审核人或审批签字才判已授权。键在但为空 = 没有；键不在 = 无法判断。"""
    keys = ("approver", "reviewer", "approval_sign", "signed_by")
    present = [key for key in keys if key in recognized]
    names = [_text(recognized.get(key)) for key in present]
    found = next((name for name in names if name), "")
    if found:
        return "yes", f"识别出审核人或审批签字：{found}"
    if present:
        return "no", "未识别出审核人或审批签字"
    return "unknown", "没有审核人信息，无法判断是否授权审批"


def _account_same(left: str, right: str) -> bool:
    a, b = _text(left), _text(right)
    if not a or not b:
        return False
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def _side(value: Any) -> str:
    text = _text(value).upper()
    if text in {"D", "DEBIT", "借", "借方"}:
        return "D"
    if text in {"C", "CREDIT", "贷", "贷方"}:
        return "C"
    return ""


def _total_amounts(recognized: dict) -> list[Decimal]:
    """合计类金额。单价、数量即使和账面相等也不收。"""
    found: list[Decimal] = []
    for key in _TOTAL_KEYS:
        found.extend(_decimals(recognized.get(key)))
    if recognized.get("strict_amount"):
        found.extend(_decimals(recognized.get("amount")))
        found.extend(_decimals(recognized.get("totals")))
    for line in recognized.get("lines") or []:
        if not isinstance(line, dict):
            continue
        found.extend(_decimals(line.get("amount")))
    return found


def _ledger_amounts(ledger: dict) -> list[Decimal]:
    found: list[Decimal] = []
    for key in ("amount", "debit_total", "credit_total"):
        found.extend(_decimals(ledger.get(key)))
    return [item for item in found if item != 0] or found


def _line_accounts(recognized: dict) -> list[str]:
    accounts = []
    own = _text(recognized.get("account_code") or recognized.get("account"))
    if own:
        accounts.append(own)
    for line in recognized.get("lines") or []:
        if isinstance(line, dict):
            code = _text(line.get("account") or line.get("account_code"))
            if code:
                accounts.append(code)
    return accounts


def _line_sides(recognized: dict) -> list[str]:
    sides = []
    own = _side(recognized.get("side"))
    if own:
        sides.append(own)
    for line in recognized.get("lines") or []:
        if isinstance(line, dict):
            side = _side(line.get("side"))
            if side:
                sides.append(side)
    return sides


def judge_accounting(recognized: dict, ledger: dict) -> tuple[str, str]:
    """科目、方向、合计金额与序时账一致。单价和数量不拿来判一致。"""
    conflicts: list[str] = []
    matched: list[str] = []
    book_account = _text(ledger.get("account_code"))
    accounts = _line_accounts(recognized)
    if book_account and accounts:
        if any(_account_same(book_account, item) for item in accounts):
            matched.append("科目")
        else:
            conflicts.append("科目")
    book_side = _side(ledger.get("side"))
    sides = _line_sides(recognized)
    if book_side and sides:
        if book_side in sides:
            matched.append("方向")
        else:
            conflicts.append("方向")
    totals = _total_amounts(recognized)
    book_amounts = _ledger_amounts(ledger)
    if totals and book_amounts:
        if any(_same_amount(got, want) for got in totals for want in book_amounts):
            matched.append("金额")
        else:
            conflicts.append("金额")
    if conflicts:
        return "no", "与序时账不一致：" + "、".join(conflicts)
    if "金额" in matched:
        return "yes", "分录" + "、".join(matched) + "与序时账一致（只比较合计金额）"
    if _text(recognized.get("unit_price")) or _text(recognized.get("quantity")) or _text(recognized.get("qty")):
        return "unknown", "只有单价或数量，没有合计金额，不判断账务是否一致"
    return "unknown", "没有可与序时账比较的合计金额"


def _parties(recognized: dict) -> list[str]:
    names: list[str] = []
    for key in ("buyer", "seller", "payer", "payee", "counterparty"):
        name = _norm_name(recognized.get(key))
        if name:
            names.append(name)
    for doc in _documents(recognized) or []:
        for key in ("buyer", "seller", "payer", "payee", "counterparty"):
            name = _norm_name(doc.get(key))
            if name:
                names.append(name)
    return names


def judge_counterparty(recognized: dict, ledger: dict) -> tuple[str, str]:
    """发票购销方或回单收付款方与辅助账往来单位是否同一户。"""
    book = _norm_name(ledger.get("counterparty") or ledger.get("aux_name"))
    parties = _parties(recognized)
    if not book or not parties:
        return "unknown", "缺少往来单位，无法比较"
    if any(book == name or book in name or name in book for name in parties):
        return "yes", "发票或回单上的单位与辅助账往来单位一致"
    return "no", "发票或回单上的单位与辅助账往来单位不一致"


def _document_period(recognized: dict) -> str:
    period = _period(recognized.get("document_date"))
    if period:
        return period
    for doc in _documents(recognized) or []:
        period = _period(doc.get("date") or doc.get("document_date"))
        if period:
            return period
    # 不退回记账凭证日期：那是拿凭证和自己比，恒判同一期间（R8.2）
    return ""


def judge_cutoff(recognized: dict, ledger: dict) -> tuple[str, str]:
    """单据日期与记账日期在同一会计期间（到月）。"""
    document = _document_period(recognized)
    book = _period(ledger.get("book_date") or ledger.get("voucher_date") or ledger.get("period"))
    if not document or not book:
        return "unknown", "缺少单据日期或记账日期，无法判断截止"
    if document == book:
        return "yes", f"单据日期与记账日期同在 {book}"
    return "no", f"单据在 {document}，记账在 {book}，不在同一会计期间"


_JUDGES = {
    "original_complete": judge_original_complete,
    "authorization": judge_authorization,
    "accounting": judge_accounting,
    "counterparty": judge_counterparty,
    "cutoff": judge_cutoff,
}


# ─── 采纳（R3.4–R3.6）────────────────────────────────────────────────────────
# 建议先落在 ``_gt.ai``。人点采纳才把 ``v`` 写进核对列，并记 ``_gt.ai_adopt``。
# 批量只放行「是 + 有附件 + 有识别字段 + 比对齐全」；否 / 无法判断 / 依据不全跳过，不改核对列。
# 打开附件只记 opened，不改核对列、不写结论。

_OPENED_KEY = "_opened"
_VERDICTS = frozenset({"yes", "no", "unknown"})
_RECOGNIZED_META = frozenset({"source", "method", "strict_amount", "strictAmount"})


def _parts(path: str) -> list[str | int]:
    if not path or path.startswith(".") or path.endswith(".") or ".." in path:
        raise ValueError(f"核对列路径无效：{path}")
    parts: list[str | int] = []
    for seg in path.split("."):
        if not seg:
            raise ValueError(f"核对列路径无效：{path}")
        parts.append(int(seg) if seg.isdigit() else seg)
    return parts


class NotAdoptable(ValueError):
    """这一列不能采纳：取值没登记，或这一档在页面上没有对应选项。"""


def cell_for_verdict(verdict: str, row_style: str, path: str) -> Any:
    """建议值换成页面选项（照 ``values`` 登记写）。

    以前按当前值类型猜：文本格写英文 yes/no，初始为 None 的三态格也写成字符串。
    页面下拉认不出这些值，例外判定（如 D1 只认「不恰当」）也会漏算。
    """
    if verdict not in _VERDICTS:
        raise ValueError("建议值无效")
    if path not in (style_fields(row_style) or {}):
        # 行上可能留着旧映射给的建议键（如 K9 第 5 项「费用分类正确」曾按往来单位判）
        raise NotAdoptable("该列不是本表登记的核对项，请在页面上手工填写")
    choice = column_values(row_style, path)
    if choice is None:
        raise NotAdoptable("该列取值未登记，请在页面上手工填写")
    if verdict not in choice:
        label = {"yes": "是", "no": "否", "unknown": "无法判断"}[verdict]
        raise NotAdoptable(f"该列没有「{label}」对应的选项，请手工填写")
    return choice[verdict]


#: 页面先读 ``checks``、没有才读扁平 ``check1..5``，保存时两份都写；Excel 导入只写扁平键（H4 / H8 / H6）。
_DUAL_CHECK_STYLES = frozenset({"h4_add", "h4_dec", "h8", "h6"})
#: 与这几页 ``_bool`` / ``_boolLike`` 同一口径
_FLAT_TRUE = frozenset({True, "Y", "y", "是", 1, "1", "TRUE", "true"})
_FLAT_CHECK = re.compile(r"^checks\.(?:check([1-5])|([0-4]))$")


def _flat_check_slot(path: str) -> tuple[str, bool] | None:
    """``checks.check2`` / ``checks.1`` → (``check2``, 是否对象形态)。"""
    m = _FLAT_CHECK.match(path)
    if m is None:
        return None
    return (f"check{m.group(1)}", True) if m.group(1) else (f"check{int(m.group(2)) + 1}", False)


def _seed_checks_from_flat(row: dict, as_object: bool) -> None:
    """行里没有 ``checks`` 但有扁平键（导入的行）：先按扁平键补齐，否则采纳一项会让其余项显示成未勾。"""
    if isinstance(row.get("checks"), (dict, list)):
        return
    flags = [row.get(f"check{n}") in _FLAT_TRUE for n in range(1, 6)]
    if not any(f"check{n}" in row for n in range(1, 6)):
        return
    row["checks"] = {f"check{n}": flags[n - 1] for n in range(1, 6)} if as_object else flags


def write_check_cell(row: dict, path: str, verdict: str, row_style: str) -> Any:
    """按字段路径写入。``checks.0`` 进数组，``checks.check1`` 进对象，不把整段路径当顶层键。

    先换值再改结构：不能采纳时整行一处都不动。
    """
    value = cell_for_verdict(verdict, row_style, path)
    flat = _flat_check_slot(path) if row_style in _DUAL_CHECK_STYLES else None
    if flat is not None:
        _seed_checks_from_flat(row, flat[1])
    parts = _parts(path)
    parent: Any = row
    for index, part in enumerate(parts[:-1]):
        nxt = parts[index + 1]
        want_list = isinstance(nxt, int)
        if isinstance(part, int):
            if not isinstance(parent, list):
                raise ValueError(f"核对列路径 {path} 对不上现有结构")
            while len(parent) <= part:
                parent.append([] if want_list else {})
            if not isinstance(parent[part], list if want_list else dict):
                parent[part] = [] if want_list else {}
            parent = parent[part]
            continue
        if not isinstance(parent, dict):
            raise ValueError(f"核对列路径 {path} 对不上现有结构")
        slot = parent.get(part)
        if want_list:
            if not isinstance(slot, list):
                if part in parent and slot is not None:
                    raise ValueError(f"核对列路径 {path} 对不上现有结构")
                parent[part] = []
        elif not isinstance(slot, dict):
            if part in parent and slot is not None:
                raise ValueError(f"核对列路径 {path} 对不上现有结构")
            parent[part] = {}
        parent = parent[part]
    leaf = parts[-1]
    if isinstance(leaf, int):
        if not isinstance(parent, list):
            raise ValueError(f"核对列路径 {path} 对不上现有结构")
        while len(parent) <= leaf:
            parent.append(False)
        parent[leaf] = value
    else:
        if not isinstance(parent, dict):
            raise ValueError(f"核对列路径 {path} 对不上现有结构")
        parent[leaf] = value
    if "." in path:
        row.pop(path, None)
    if flat is not None and flat[0] in row:
        row[flat[0]] = value  # 导出读扁平键，不同步会导出旧值
    return value


def _meta(row: dict) -> dict:
    meta = row.get("_gt")
    if not isinstance(meta, dict):
        meta = {}
        row["_gt"] = meta
    return meta


def _adopt_map(meta: dict) -> dict:
    raw = meta.get("ai_adopt")
    if not isinstance(raw, dict):
        raw = {}
        meta["ai_adopt"] = raw
    return raw


def _opened_already(adopt: dict, key: str) -> bool:
    own = adopt.get(key)
    flag = adopt.get(_OPENED_KEY)
    return (isinstance(own, dict) and own.get("opened") is True) or (
        isinstance(flag, dict) and flag.get("opened") is True
    )


def record_adoption(row: dict, key: str, *, by: str, at: str) -> None:
    """记采纳人、时间，并保留此前「打开过附件」。不改核对列。"""
    if not by or not at:
        raise ValueError("采纳记录缺少人或时间")
    adopt = _adopt_map(_meta(row))
    prev = adopt.get(key) if isinstance(adopt.get(key), dict) else {}
    opened = _opened_already(adopt, key) or prev.get("opened") is True
    adopt[key] = {"by": by, "at": at, "opened": opened}


def mark_attachment_opened(row: dict) -> bool:
    """用户打开附件预览。只把 opened 记到 ``_gt.ai_adopt``，不改核对列、不写结论。"""
    meta = _meta(row)
    ai = meta.get("ai") if isinstance(meta.get("ai"), dict) else {}
    adopt = _adopt_map(meta)
    keys = [key for key in list(ai) + list(adopt) if key != _OPENED_KEY]
    changed = False
    for key in keys:
        prev = adopt.get(key) if isinstance(adopt.get(key), dict) else {}
        if prev.get("opened") is True:
            continue
        item = dict(prev)
        item["opened"] = True
        adopt[key] = item
        changed = True
    flag = adopt.get(_OPENED_KEY) if isinstance(adopt.get(_OPENED_KEY), dict) else {}
    if flag.get("opened") is not True:
        adopt[_OPENED_KEY] = {**flag, "opened": True}
        changed = True
    return changed


def has_recognized_fields(recognized: Any) -> bool:
    """识别结果里至少有一个实质字段（来源、方法这类标记不算）。"""
    if not isinstance(recognized, dict):
        return False
    for key, value in recognized.items():
        if key in _RECOGNIZED_META or str(key).startswith("_"):
            continue
        if value in (None, "", [], {}, False):
            continue
        return True
    return False


def batch_block_reason(suggestion: dict | None, basis: dict | None) -> str | None:
    """批量采纳的拦截原因。返回 None 才允许写入核对列。"""
    if not isinstance(suggestion, dict):
        return "没有建议"
    verdict = suggestion.get("v")
    if verdict == "no":
        return "建议为否，须逐行处理"
    if verdict == "unknown":
        return "无法判断，须逐行处理"
    if verdict != "yes":
        return "建议不是「是」"
    basis = basis or {}
    if not basis.get("has_attachment"):
        return "没有附件"
    if not has_recognized_fields(basis.get("recognized")):
        return "没有识别字段"
    why = str(suggestion.get("why") or "").strip()
    if basis.get("compare_complete") is False or not why or "无法判断" in why:
        return "比对不齐全"
    return None


def suggestion_keys(row: dict) -> list[str]:
    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}
    ai = meta.get("ai") if isinstance(meta.get("ai"), dict) else {}
    return [key for key, item in ai.items() if isinstance(item, dict)]


def adopt_suggestions(
    row: dict,
    keys: list[str],
    *,
    by: str,
    at: str,
    mode: str,
    row_style: str,
    basis: dict | None = None,
) -> dict[str, Any]:
    """采纳这些核对列。``mode="one"`` 逐行写建议值；``mode="batch"`` 先校验再写。

    写入值按 ``values`` 登记换成页面选项；没登记的列跳过。
    不改没点到的核对列，不改 ``conclusion``。跳过的列原样留下。
    返回 ``written``：每列实际写入的值，调用方（页面）照它更新本地行。
    """
    if mode not in {"one", "batch"}:
        raise ValueError("采纳方式无效")
    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}
    ai = meta.get("ai") if isinstance(meta.get("ai"), dict) else {}
    adopted: list[str] = []
    written: dict[str, Any] = {}
    skipped: list[dict[str, str]] = []
    for key in keys:
        suggestion = ai.get(key) if isinstance(ai.get(key), dict) else None
        if suggestion is not None and suggestion.get("v") == "fill":
            from app.services.voucher_recognized_criteria import fill_value

            if mode == "batch":
                skipped.append({"key": key, "reason": "填入单据字段须逐行确认"})
                continue
            try:
                written[key] = fill_value(row, key, suggestion, row_style)
            except ValueError as exc:
                skipped.append({"key": key, "reason": str(exc)})
                continue
            record_adoption(row, key, by=by, at=at)
            adopted.append(key)
            continue
        if mode == "batch":
            reason = batch_block_reason(suggestion, basis)
            if reason:
                skipped.append({"key": key, "reason": reason})
                continue
        elif suggestion is None or suggestion.get("v") not in _VERDICTS:
            skipped.append({"key": key, "reason": "没有这条建议"})
            continue
        try:
            written[key] = write_check_cell(row, key, str(suggestion["v"]), row_style)
        except ValueError as exc:
            skipped.append({"key": key, "reason": str(exc)})
            continue
        record_adoption(row, key, by=by, at=at)
        adopted.append(key)
    return {"adopted": adopted, "written": written, "skipped": skipped}


def adopted_without_opening(row: dict) -> bool:
    """这一行有人采纳了建议，且没有打开过附件。"""
    meta = row.get("_gt") if isinstance(row.get("_gt"), dict) else {}
    adopt = meta.get("ai_adopt") if isinstance(meta.get("ai_adopt"), dict) else {}
    if any(isinstance(item, dict) and item.get("opened") is True for item in adopt.values()):
        return False
    return any(
        key != _OPENED_KEY and isinstance(item, dict) and item.get("by") and item.get("at")
        for key, item in adopt.items()
    )


def count_adopted_without_opening(rows: list[dict]) -> int:
    """没打开过附件就采纳的笔数（一行算一笔，不论采纳了几列）。"""
    return sum(1 for row in rows if isinstance(row, dict) and adopted_without_opening(row))


def basis_from_attachments(attachments: list[dict] | None, suggestion: dict | None = None) -> dict[str, Any]:
    """服务端再校验用的依据：附件、识别字段、比对是否齐全。不信客户端自报。"""
    recognized: dict[str, Any] = {}
    for att in attachments or []:
        fields = att.get("recognized") if isinstance(att, dict) else None
        if not isinstance(fields, dict):
            continue
        for key, value in fields.items():
            if key not in recognized and value not in (None, "", [], {}):
                recognized[key] = value
    why = str((suggestion or {}).get("why") or "")
    return {
        "has_attachment": bool(attachments),
        "recognized": recognized,
        "compare_complete": bool(why.strip()) and "无法判断" not in why,
    }
