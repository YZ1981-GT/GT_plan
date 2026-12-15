"""合并附注汇总三档规则 — 纯函数判定模块（spec consol-note-agg-rules-three-tiers 任务 1）。

四个纯函数，全部无 DB 依赖：
- ``classify_table_kind``：表档位自动判定（固定 / 浮动 / 混合）；
- ``resolve_scope``：汇总范围解析（all / direct / picked → node_key 列表）；
- ``suggest_merge_column``：归并键列启发式（单位列 > 类型/性质/种类列）；
- ``merge_group_key``：归并组值归一化（复用 ``consol_note_detail_suggest._label_key`` 口径）。

树遍历不导入 ``consol_tree_service`` / ``consol_calc_basis``（它们带 sqlalchemy / models
导入），只在本模块内用 3 行复刻同口径的先序遍历与数据叶子判据
（``kind == KIND_DATA and not children``，与 ``consol_calc_basis.data_leaves`` 一致），
保证本模块可独立 import 单测。
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.services.consol_node_naming import ELIM_ROLES, KIND_DATA
from app.services.consol_note_detail_suggest import _label_key

if TYPE_CHECKING:  # 仅类型标注用，运行时不导入（避免拉入 sqlalchemy / models）
    from app.services.consol_tree_service import TreeNode

#: 归并列为空文本的组标签：上层把这些行归入该组（R8 / design §7，宁缺勿造）
EMPTY_GROUP_LABEL = "（未填单位/类型）"

#: 归并键列启发式关键词（R3.4）：单位列优先，其次类型列
_UNIT_KEYWORDS = ("单位",)
_TYPE_KEYWORDS = ("类型", "性质", "种类")


# ── 表档位判定（R1） ─────────────────────────────────────────────────────────


def classify_table_kind(
    template_rows: list[dict[str, Any]] | None,
    source_rows_union: list[Any] | None,
) -> dict[str, Any]:
    """判定每张合并表的档位：``{"fixed": [...], "floating": [...], "kind": ...}``。

    - 固定行 = 模板 ``target_row_id`` 身份行（原样返回模板行 dict）；骨架有但无来源
      命中的行仍是固定行（值空占位语义）。
    - 浮动行 = 来源行名（``_label_key`` 归一化后）不在骨架行名集合（canonical_name +
      aliases 归一化）里的来源行；返回来源行名原文（去重保序）。
    - kind：全部固定 = ``fixed``；全部浮动 = ``floating``；并存 = ``mixed``；
      两者皆空（空模板 + 空来源）= ``fixed``（无浮动行，缺省维持现状语义）。

    ``source_rows_union`` 元素可为行名（str）或带 ``label`` 键的 dict（与
    ``consol_note_detail_suggest`` 的 source_rows 形状兼容）；空行名跳过。
    """
    skeleton_keys: set[str] = set()
    fixed: list[dict[str, Any]] = []
    for tr in template_rows or []:
        if not isinstance(tr, dict) or not str(tr.get("target_row_id") or "").strip():
            continue
        fixed.append(tr)
        key = _label_key(tr.get("canonical_name", ""))
        if key:
            skeleton_keys.add(key)
        for alias in tr.get("aliases") or []:
            ak = _label_key(alias)
            if ak:
                skeleton_keys.add(ak)

    floating: list[str] = []
    seen: set[str] = set()
    for sr in source_rows_union or []:
        label = sr.get("label") if isinstance(sr, dict) else sr
        text = str(label or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        if _label_key(text) not in skeleton_keys:
            floating.append(text)

    if floating and not fixed:
        kind = "floating"
    elif fixed and floating:
        kind = "mixed"
    else:
        kind = "fixed"
    return {"fixed": fixed, "floating": floating, "kind": kind}


# ── 汇总范围解析（R4） ───────────────────────────────────────────────────────


def _iter_nodes(root: Any):
    """先序遍历（含根）；与 ``consol_tree_service.iter_nodes`` 同口径的本地复刻。"""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def _data_leaves(node: Any) -> list[Any]:
    """数据叶子（含 node 本身若是叶子）；与 ``consol_calc_basis.data_leaves`` 同口径。"""
    return [n for n in _iter_nodes(node) if n.kind == KIND_DATA and not n.children]


def _node_index(root: Any) -> dict[str, Any]:
    return {n.node_key: n for n in _iter_nodes(root)}


def resolve_scope(tree: Any, scope_option: dict[str, Any] | None) -> list[str]:
    """按范围选项解析出参与汇总的 node_key 列表（去重保序）。

    - ``all`` → ``[根 node_key]``（现状默认路径，上层按根子树 data_leaves 取数）；
    - ``direct`` → 根的直接子节点中 ``kind=data`` 且非差额角色（``ELIM_ROLES``）的
      实体子节点，各自子树数据叶子的并集；差额节点（elim / aggregate）不进；
    - ``picked`` → 勾选 node_keys 各自子树数据叶子并集（去重）；勾选的 key 不在树上时
      **原样保留在结果里**，上层用 :func:`unknown_picked_nodes` 检测并报 NODE_NOT_IN_TREE。

    ``tree`` 为 None 返回空列表；``scope_option`` 缺失 / kind 缺失按 ``all`` 处理；
    未知 kind 抛 ``ValueError``。
    """
    if tree is None:
        return []
    kind = str((scope_option or {}).get("kind") or "all")
    if kind == "all":
        return [tree.node_key]
    if kind == "direct":
        out: list[str] = []
        seen: set[str] = set()
        for child in tree.children:
            if child.kind != KIND_DATA or child.role in ELIM_ROLES:
                continue
            for leaf in _data_leaves(child):
                if leaf.node_key not in seen:
                    seen.add(leaf.node_key)
                    out.append(leaf.node_key)
        return out
    if kind == "picked":
        nodes = _node_index(tree)
        out: list[str] = []
        seen: set[str] = set()
        keys_seen: set[str] = set()
        for key in (scope_option or {}).get("node_keys") or []:
            text = str(key or "")
            if not text or text in keys_seen:
                continue
            keys_seen.add(text)
            node = nodes.get(text)
            if node is None:
                out.append(text)  # 超树节点原样保留，供上层检测
                continue
            for leaf in _data_leaves(node):
                if leaf.node_key not in seen:
                    seen.add(leaf.node_key)
                    out.append(leaf.node_key)
        return out
    raise ValueError(f"未知的汇总范围类型：{kind}")


def unknown_picked_nodes(tree: Any, scope_option: dict[str, Any] | None) -> list[str]:
    """``picked`` 范围里不在树上的 node_key（上层据此报 NODE_NOT_IN_TREE）；tree 为 None 时全算未知。"""
    if scope_option is None or str(scope_option.get("kind") or "all") != "picked":
        return []
    known = set(_node_index(tree)) if tree is not None else set()
    out: list[str] = []
    seen: set[str] = set()
    for key in scope_option.get("node_keys") or []:
        text = str(key or "")
        if text and text not in known and text not in seen:
            seen.add(text)
            out.append(text)
    return out


# ── 归并键列启发式（R3.4）与组值归一化（R3） ─────────────────────────────────


def _header_text(header: Any) -> str:
    """表头文本：str 直接用；dict 按 label/name/header/title 依次取；其余转字符串。"""
    if isinstance(header, dict):
        for k in ("label", "name", "header", "title"):
            v = header.get(k)
            if v:
                return str(v).strip()
        return ""
    return str(header or "").strip()


def suggest_merge_columns(headers: list[Any] | None) -> dict[str, Any]:
    """按列名启发式给出**两档**归并键候选（R3.4，供工作台载荷 ``suggested_merge_columns``）：

    ``{"unit": {"header", "index"} | None, "type": {"header", "index"} | None}``。

    单位档 = 含「单位」的最靠左一列；类型档 = 含「类型/性质/种类」的最靠左一列；
    两档相互独立（用户可分别选按单位/按类型归并），某档无命中给 ``None``。
    """
    texts = [_header_text(h) for h in headers or []]
    out: dict[str, Any] = {"unit": None, "type": None}
    for slot, keywords in (("unit", _UNIT_KEYWORDS), ("type", _TYPE_KEYWORDS)):
        for i, text in enumerate(texts):
            if text and any(k in text for k in keywords):
                out[slot] = {"header": text, "index": i}
                break
    return out


def suggest_merge_column(headers: list[Any] | None) -> dict[str, Any] | None:
    """单档候选（向后兼容的薄封装，复用 :func:`suggest_merge_columns` 单一实现）：
    单位档优先于类型档（与列先后顺序无关）；全无 → ``None``
    （上层明示「该表无可归并列，只能平汇」）。返回 ``{"header", "index"}`` 或 ``None``。
    """
    cols = suggest_merge_columns(headers)
    return cols["unit"] or cols["type"]


def merge_group_key(value: Any) -> str:
    """归并组值归一化键：复用 ``_label_key`` 口径（去空白、括号全半角统一、去尾冒号等）。

    空 / 全空白 / None → 空字符串 ``""``；上层把键为空串的行归入
    :data:`EMPTY_GROUP_LABEL`（「（未填单位/类型）」）组，不丢弃。
    """
    return _label_key(value)