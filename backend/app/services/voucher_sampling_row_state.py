"""一键抽凭写入行的「引擎原样」判据（spec voucher-sampling-batch-hardening R1，design ADR-1 / ADR-2）。

合并重抽与按批撤销只动引擎写入后没人动过的行。判据从行样式本身推出来，不手写字段清单
（原来合并与撤销各维护一份清单、互相对不上，引擎写的固定备注被撤销当成用户填写，用户填的审计结论
又被撤销当成没填）：

- 用几组不同样本各生成一遍行：随样本变的字段是内容字段（凭证号、日期、金额、摘要、名称……），
  不变的是常量字段，取值就是引擎缺省值（含固定备注、预填判断、空核对项）；
- 常量字段出现与缺省不同的非空值、模板外字段非空，算用户填写；改回空不算；
- 内容字段写入时记短哈希（``_gt.ch``），之后非空且哈希不同算用户改过；没有 ``ch`` 的旧行不判内容字段；
- 行的来源不只是引擎（挂过凭证、手工行）、采纳过 AI 建议、确认过存续核对，都算已填写。

嵌套对象按叶子路径比较（D4-14 穿行的合同 / 发货等子对象）；列表按位置整体比较（核对项勾选）。
规范化把 None / False / 0 / 空串 / 全空的列表与对象都当空，数字与数字字符串按十进制规范形，
页面读入再保存时补的空字段、改的数字格式不会让原样行变成「已填写」。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Any, Iterator

META_KEY = "_gt"
DIGEST_KEY = "ch"
# 序号、行号类字段：页面增删行会重排或重新编号，不当内容比
POSITIONAL = frozenset({"id", "rowId", "rowKey", "seq", "seqNo", "index", "attSlot"})
_NUMBER = re.compile(r"[-+]?(\d+(\.\d*)?|\.\d+)")

# 推导样式画像用的样本：借 / 贷、本期 / 期后、现金 / 银行 / 其他货币资金 / 固定资产 / 费用、
# 有 / 无摘要、有 / 无往来单位、有 / 无凭证号，让依赖这些输入的字段都能变出来。
_PROBES: tuple[dict[str, Any], ...] = (
    {"voucher_key": "vk-probe-a", "line_fp": "fp-probe-a", "voucher_no": "0001", "voucher_date": "2025-03-15",
     "summary": "采购办公设备", "account_code": "1601.01", "account_name": "固定资产-电子设备",
     "debit_amount": 1234.56, "credit_amount": None, "counterpart_account": "1002",
     "counterpart_account_name": "银行存款", "party_name": "甲公司", "party_aux_type": "客户",
     "_row_period": "occurrence", "_target_row_id": "anchor-1", "_target_name": "甲公司", "why": "mus"},
    {"voucher_key": "vk-probe-b", "line_fp": "fp-probe-b", "voucher_no": "0102", "voucher_date": "2025-11-30",
     "summary": "处置旧车辆", "account_code": "1001", "account_name": "库存现金",
     "debit_amount": None, "credit_amount": 789.0, "counterpart_account": "6602",
     "counterpart_account_name": "管理费用", "party_name": "", "party_aux_type": "",
     "_row_period": "post", "_target_row_id": "", "_target_name": "", "why": "key"},
    {"voucher_key": "vk-probe-c", "line_fp": "fp-probe-c", "voucher_no": "", "voucher_date": "2026-01-10",
     "summary": "", "account_code": "1012.02", "account_name": "",
     "debit_amount": 50.5, "credit_amount": None, "counterpart_account": "",
     "counterpart_account_name": "", "party_name": "乙公司", "party_aux_type": "供应商",
     "_row_period": "occurrence", "_target_row_id": "anchor-2", "_target_name": "乙公司", "why": "random"},
    {"voucher_key": "vk-probe-d", "line_fp": "fp-probe-d", "voucher_no": "记-0314", "voucher_date": "2025-12-31",
     "summary": "结转本期损益", "account_code": "6602.03", "account_name": "管理费用-办公费",
     "debit_amount": None, "credit_amount": 99999.99, "counterpart_account": "4103",
     "counterpart_account_name": "本年利润", "party_name": "丙单位", "party_aux_type": "往来单位",
     "_row_period": "post", "_target_row_id": "", "_target_name": "", "why": "cutoff"},
)


def normalize(value: Any) -> Any:
    """比较用的规范形；空值（None / False / 0 / 空串 / 全空容器）返回 None。"""
    if value is None or value is False:
        return None
    if value is True:
        return "true"
    if isinstance(value, (int, float, Decimal)):
        return _decimal_text(Decimal(str(value)))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if _NUMBER.fullmatch(text):
            try:
                return _decimal_text(Decimal(text))
            except InvalidOperation:
                return text
        return text
    if isinstance(value, (list, tuple)):
        items = tuple(normalize(item) for item in value)
        return None if all(item is None for item in items) else items
    if isinstance(value, dict):
        items = tuple(sorted((str(k), v) for k, v in ((k, normalize(v)) for k, v in value.items()) if v is not None))
        return items or None
    return str(value)


def _decimal_text(number: Decimal) -> str | None:
    if number.is_nan() or number == 0:
        return None
    return format(number.normalize(), "f")


def leaves(row: dict) -> Iterator[tuple[str, Any]]:
    """行的叶子字段（跳过 ``_gt``）：嵌套对象按「父.子」路径展开，列表整体是一个叶子。"""
    for key, value in row.items():
        if key == META_KEY:
            continue
        yield from _walk(str(key), value)


def _walk(path: str, value: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        for key, child in value.items():
            yield from _walk(f"{path}.{key}", child)
    else:
        yield path, value


def field_hash(normalized: Any) -> str:
    text = json.dumps(normalized, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


@dataclass(frozen=True)
class StyleProfile:
    """一种行样式的常量字段缺省值（规范形）与内容字段。"""

    defaults: dict[str, Any]
    content: frozenset[str]


@lru_cache(maxsize=None)
def style_profile(style: str) -> StyleProfile | None:
    from app.services.voucher_sampling_rows import build_row_unstamped

    if not style:
        return None
    try:
        rows = [build_row_unstamped(dict(probe), style=style, phase="final", batch_id="probe", index=i)
                for i, probe in enumerate(_PROBES)]
    except Exception:  # noqa: BLE001 — 推不出画像就按「不敢判」处理，调用方一律保留行
        return None
    flats = [dict(leaves(row)) for row in rows]
    keys = set().union(*flats)
    defaults: dict[str, Any] = {}
    content: set[str] = set()
    for key in keys:
        values = {field_hash(normalize(flat.get(key))) for flat in flats}
        if len(values) > 1:
            content.add(key)
        else:
            defaults[key] = normalize(flats[0].get(key))
    return StyleProfile(defaults, frozenset(content))


def _positional(path: str) -> bool:
    return path.split(".", 1)[0] in POSITIONAL


def content_digest(row: dict, style: str) -> dict[str, str]:
    """内容字段的短哈希（写入时记进 ``_gt.ch``）；空值与序号类字段不记。"""
    profile = style_profile(style)
    if profile is None:
        return {}
    out: dict[str, str] = {}
    for path, value in leaves(row):
        if path not in profile.content or _positional(path):
            continue
        norm = normalize(value)
        if norm is not None:
            out[path] = field_hash(norm)
    return out


def stamp_content_digest(row: dict, style: str) -> dict:
    meta = row.get(META_KEY)
    if isinstance(meta, dict):
        digest = content_digest(row, style)
        if digest:
            meta[DIGEST_KEY] = digest
    return row


def _user_touched_meta(meta: dict) -> bool:
    if meta.get("src") != ["engine"] or meta.get("ai_adopt"):
        return True
    survival = meta.get("sv")
    return isinstance(survival, dict) and bool(str(survival.get("ackAt") or "").strip())


def engine_pristine(row: Any, style: str | None) -> bool:
    """引擎写入后没人动过：合并重抽可替换、按批撤销可删除。判不了一律返回 False（保留）。"""
    if not isinstance(row, dict):
        return False
    meta = row.get(META_KEY)
    if not isinstance(meta, dict) or _user_touched_meta(meta):
        return False
    profile = style_profile(style) if style else None
    if profile is None:
        return False
    digest = meta.get(DIGEST_KEY) if isinstance(meta.get(DIGEST_KEY), dict) else None
    for path, value in leaves(row):
        norm = normalize(value)
        if norm is None:
            continue
        if path in profile.content:
            if digest is None or _positional(path):
                continue
            if digest.get(path) != field_hash(norm):
                return False
        elif path in profile.defaults:
            if norm != profile.defaults[path]:
                return False
        else:
            return False
    return True


def style_for_container(target: Any, container: str) -> str:
    """一张抽凭表里某个数组用的行样式（与合并写入时一致）。"""
    shape = getattr(target, "shape", "")
    if shape == "e1_pack":
        return {"debitRows": "e1_debit", "creditRows": "e1_credit"}.get(container, target.row_style)
    if shape == "g6_rows":
        return "g6"
    if shape == "g10_pack":
        return "g10"
    return target.row_style
