"""旧格式附注表按模板列定义补认数据列（note_writer 超行数门，抽出；spec d3-d4-formula-hub-linkage §4.3）。

「营业收入、营业成本」这类「本期 / 上期 × 收入 / 成本」分组表：同一期两列计量不同，按表头认不出唯一的期末列 ⇒ 规则
字段 ``end_revenue`` / ``end_cost`` 等原来一列也写不进（2026-12-09 真库：安徽 八、64 四列全空）。模板生成的表 ``columns``
带着这些语义键，就是这张表的列定义，不是猜。
"""
from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any


def fill_template_column_keys(table: Mapping[str, Any], keys: list[str], *, known: Collection[str] | None = None,
                              skip: Collection[str] | None = None) -> None:
    """表头认不出（``_col{i}``）的数据列，按 ``columns[].key`` 补认：键须在 ``known``（缺省 = 附注字段登记
    ``note_writer.NOTE_FIELDS``）里、不在 ``skip``（缺省 = 期末 / 期初通用金额，仍只按表头认）里、且没被别的列占用；
    已认出的列不改。原地改 ``keys``。"""
    if known is None or skip is None:
        from app.services.formula_push.note_writer import _LEGACY_FIELDS, NOTE_FIELDS

        known = NOTE_FIELDS if known is None else known
        skip = {f for f, _side, _label in _LEGACY_FIELDS} if skip is None else skip
    columns = table.get("columns")
    if not isinstance(columns, list) or len(columns) != len(keys) + 1:
        return
    used = set(keys)
    for i, col in enumerate(columns[1:]):
        key = col.get("key") if isinstance(col, dict) else None
        if keys[i].startswith("_col") and isinstance(key, str) and key in known and key not in skip and key not in used:
            keys[i] = key
            used.add(key)


def _norm(text: Any) -> str:
    return "".join(str(text or "").split())


_GROUPED_BALANCES = {
    "债权投资情况": ("账面余额", "end_gross", "prior_gross"),
    "在建工程": ("账面余额", "end_book", "begin_book"),
    "持有待售资产": ("账面余额", "end_gross", "prior_gross"),
    "实收资本": ("投资金额", "end_amount", "begin_amount"),
}


def grouped_balance_key(name: str, defs: list[dict], field: str) -> str | None:
    spec = _GROUPED_BALANCES.get(_norm(name))
    if not spec:
        return None
    measure, end, prior = spec
    current = field == "end_amount"
    periods = {"期末余额", "期末数"} if current else {"年初余额", "期初余额", "期初数"}
    expected = end if current else prior
    matches = [d for d in defs if _norm(d.get("group")) in periods and _norm(d.get("label")) == measure]
    if len(matches) != 1 or matches[0].get("key") != expected or matches[0].get("format", "amount") != "amount":
        return None
    return expected if sum(d.get("key") == expected for d in defs) == 1 else None


def sub_table_template_keys(table_data: Mapping[str, Any], name: str, defs: list[dict],
                            value_keys: Collection[str]) -> dict[str, str | None]:
    """子表（F2）按模板同名表的列定义补认规则字段：模板列 ``{key: end_revenue, group: 本期发生额, label: 收入}``
    ↔ 子表列 ``{key: endRevenue, group: 本期发生额, label: 收入}``（分组 + 列名都相同且唯一才认）。

    底稿披露表写子表用自己的业务键（D4 是 ``endRevenue`` / ``endCost``…），推送规则字段是模板语义键；原来认不出就把
    ``row["end_revenue"]`` 写成编辑器不显示的残留键 ⇒ 推送「成功」而附注仍空（2026-12-10 真库：安徽 八、64）。
    返回 {规则字段: 子表键}；只补 ``NOTE_FIELDS`` 里、期末 / 期初通用金额以外、子表列里没有的字段；模板有这一列而子表
    认不出唯一对应列 ⇒ 记 None（不写、跳过并说明，不写残留键）。"""
    from app.services.formula_push.note_writer import _LEGACY_FIELDS, NOTE_FIELDS

    skip = {f for f, _side, _label in _LEGACY_FIELDS}
    tpl = next((t for t in table_data.get("_tables") or []
                if isinstance(t, dict) and _norm(t.get("name")) == _norm(name)), None)
    if tpl is None or not isinstance(tpl.get("columns"), list):
        return {}
    out: dict[str, str | None] = {}
    for col in tpl["columns"]:
        key = col.get("key") if isinstance(col, dict) else None
        if not isinstance(key, str) or key not in NOTE_FIELDS or key in skip or key in value_keys:
            continue
        hits = [d["key"] for d in defs if isinstance(d, dict) and not d.get("is_label") and isinstance(d.get("key"), str)
                and _norm(d.get("group")) == _norm(col.get("group")) and _norm(d.get("label")) == _norm(col.get("label"))]
        out[key] = hits[0] if len(hits) == 1 and hits[0] not in out.values() else None
    return out
