"""M/N 循环（股东权益 / 税费）审定表值来源（spec m-n-cycle-formula-second-tier-closure 波次 2，R1 路径 B）。

M1~M10 / N1~N5 与 I/H/L 循环同型：**不做审定表行同步**（行清单 / entries / disclosure JSON 整类
不做，KEYS_FINAL 1.1 终裁），本模块把审定表**锚点标量**原样透传进值来源库（键
``wp:{wp_id}:{item}:_aggregate:{field}``，形态同 :mod:`checklist_l_sources`），供公式管理
「数据链路 / 值来源」回答 ``M{c}-1-tb-amount`` / M6 审定合计等键从哪来。

裁决依据 ``tmp_mn_formula_review/KEYS_FINAL.md``（2026-12-18 现扫）：
* 只记 remark 为**可解析数值**的键（``read_number`` 判定，空白 / 脏数据不记——宁缺勿造）；
* 全 0 科（M1/M3/M7/M8/M10）的 ``tb-amount`` **登记但 0 值不记**（design §2.3：0 与未录入
  页面语义相同；这些键是推送规则写入的 TB 快照，0 即「TB 无此科目」信号，记了无信息量）；
* M5 三个小计/合计键不记（唯一样本 = 0，等真实项目刷新出现非 0 再补记）；
* N3 ``N3-1-end-balance-total`` 在 **conclusion 列**（N3Binding storage_field），读取列与
  其他科不同；0 值同样不记；
* 行清单 / entries / disclosure JSON（``N*-entries``、``M6-2-row-*-data``、``N4-1-rows``、
  ``N1-disclosure-*``）整类不记（H7 先例；``N4-1-rows`` 的勾稽消费在波次 3 直接读 responses
  原键，与值来源记录是两条独立通道）。

标签口径：聚合标签自拼「<科目标签> · 值 = <字段中文名>」（字段中文名取
:mod:`value_source_field_names`，不露英文字段名——labels_chinese 守卫判据）。

两个触发点（``linkage_mn``）：统一刷新「底稿表间关联」步骤 + ``WORKPAPER_SAVED`` 保存事件。
本模块**不得**在顶层 import ``checklist_value_sources``（反向依赖成环，同 :mod:`i_cycle_registry` 注记）。
"""
from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from typing import Any

# 🔴 导入顺序：先主模块、后伴生模块，不要重排
from app.services.formula_hub.checklist_value_sources import _amount_atom  # isort: skip
from app.services.formula_hub.f_cycle_common import js_round2 as _r  # isort: skip
from app.services.formula_hub.value_provenance import wp_value_key
from app.services.formula_push.js_compat import parse_num, read_number

logger = logging.getLogger(__name__)

Record = tuple[str, float, list[dict[str, Any]], str, str]

#: 标量透传：科 → (条目, 字段, 标签, 读取列)。读取列缺省 remark；N3 条目走 conclusion
#: （N3Binding storage_field="conclusion"，读取列必须与 binding 一致）。
_SCALARS: dict[str, tuple[tuple[str, str, str, str], ...]] = {
    # M 系：tb-amount = 推送规则 M{c}.tb_amount 写入（M8 无推送规则=无标准科目，条目恒空仅 prune 覆盖）
    "M1": (("M1-1-tb-amount", "value", "M1-1 试算表2232期末余额", "remark"),),
    "M2": (("M2-1-tb-amount", "value", "M2-1 试算表4001期末余额", "remark"),),
    "M3": (("M3-1-tb-amount", "value", "M3-1 试算表4201期末余额", "remark"),),
    "M4": (("M4-1-tb-amount", "value", "M4-1 试算表4002期末余额", "remark"),),
    "M5": (("M5-1-tb-amount", "value", "M5-1 试算表4101期末余额", "remark"),),
    "M6": (
        ("M6-1-tb-amount", "value", "M6-1 试算表4104期末余额", "remark"),
        # 以下五键 = 前端审定表/取数保存写入（useM6Adjudication.saveAdjudication / useM6TbFill），活数据。
        # 🔴 m6-adj-tb-pl-audited（损益调整行审定）在 KEYS_FINAL 裁决「记」但首版记录器漏登记，
        # 2026-12-18 波次 2 收尾补上（真库【测试】安徽 -1,900,000 现扫坐实）
        ("M6-1-total-audited", "value", "M6-1 审定合计", "remark"),
        ("M6-1-total-endBalance", "value", "M6-1 期末余额合计（期初+贷方−借方）", "remark"),
        ("M6-1-m6-adj-tb-4104-audited", "value", "M6-1 试算表4104取数行审定", "remark"),
        ("M6-1-m6-adj-tb-pl-audited", "value", "M6-1 损益调整取数行审定", "remark"),
        ("M6-M6-2-retained-end", "value", "M6-2 结转后期末", "remark"),
    ),
    "M7": (("M7-1-tb-amount", "value", "M7-1 试算表4301期末余额", "remark"),),
    # M8 一般风险准备无标准科目（note_direct _NO_ACCOUNT_REASONS），推送规则不存在 ⇒ 条目恒空，
    # 登记仅为 prune 覆盖历史存量（若曾有写入）
    "M8": (("M8-1-tb-amount", "value", "M8-1 试算表期末余额", "remark"),),
    "M9": (("M9-1-tb-amount", "value", "M9-1 试算表4003期末余额", "remark"),),
    "M10": (("M10-1-tb-amount", "value", "M10-1 试算表4401期末余额", "remark"),),
    # N 系：N3 走 conclusion 列（storage_field），其余 remark
    "N1": (("N1-1-tb-amount", "value", "N1-1 试算表1811期末余额", "remark"),),
    "N2": (("N2-1-tb-amount", "value", "N2-1 试算表2221期末余额", "remark"),),
    "N3": (("N3-1-end-balance-total", "value", "N3-1 递延所得税负债期末审定合计", "conclusion"),),
    "N4": (("N4-1-tb-amount", "value", "N4-1 试算表6403本期发生额", "remark"),),
    "N5": (("N5-1-tb-amount", "value", "N5-1 试算表6801本期发生额", "remark"),),
}


def records(code: str, wp_id: Any, responses: Mapping[str, Any]) -> list[Record]:
    """组一张 M/N 底稿的值来源记录；没有数据 ⇒ []。纯标量透传（无行清单重算，KEYS_FINAL 终裁）。

    🔴 0 值不记（design §2.3 / KEYS_FINAL）：parse 出的值恰为 0 ⇒ 跳过。理由：M/N 系锚点键的
    0 全部来自「TB 无此科目或科目无余额」的推送快照与未审录入，与「未录入」无区分度，
    记 0 会让公式中心显示无信息量的「值为 0」条目（D1 current_value=0 口径分歧同源教训）。
    """
    out: list[Record] = []
    for item, field, label, column in _SCALARS.get(code, ()):
        text = _scalar_text(responses, item, column)
        if text is None:
            continue
        value = parse_num(text)
        if not math.isfinite(value) or value == 0:
            continue
        key = wp_value_key(wp_id, item, "_aggregate", field)
        out.append((key, _r(value), [_amount_atom("WP_ROW", "已存审定锚点值", value)],
                    f"{label} · 值 = {field_name_cn(item, field)}",
                    "试算表推送 / 审定表保存时落库的锚点值，原样记录"))
    return out


def prune_items(code: str) -> list[str]:
    """该科拥有的检查表条目（清旧键用）；只含本模块记的标量条目。"""
    return list(dict.fromkeys(item for item, _field, _label, _col in _SCALARS.get(code, ())))


def _scalar_text(responses: Mapping[str, Any], item: str, column: str) -> str | None:
    """标量条目原文（按登记列 remark / conclusion 读）。空白或解析不出数 ⇒ None。

    🔴 必须用 :func:`read_number`（非有限数返回 None）而不是 ``parse_num``：后者把
    「not-a-number」「Infinity」都折成 0，会让脏数据被当成「记了 0」写进值来源库（宁缺勿造）。
    """
    raw = responses.get(item)
    if not isinstance(raw, Mapping):
        return None
    text = raw.get(column)
    if not isinstance(text, str) or not text.strip():
        return None
    return text if read_number(text) is not None else None


def field_name_cn(item: str, field: str) -> str:
    from app.services.formula_hub.value_source_field_names import field_name

    return field_name(item, field) or field