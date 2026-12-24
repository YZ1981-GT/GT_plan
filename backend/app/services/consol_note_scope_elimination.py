"""合并附注部分范围差额归属（参与方口径）。

spec ``consol-note-d1-refresh-integrity``（R6.1 / R6.4 / design「部分范围差额归属」）；设计依据
``tmp_consol_realrun/phase4/C1_PLAN.md`` §3 / §5 / §6。

表级汇总范围（``agg_options``）只勾了部分企业时，差额户（``:consol_elim`` / ``:branch_elim``）只计入
「参与企业都在本表范围内」的已审批分录：

- **只判归属、不拆金额**：一笔分录整笔计入或整笔不计入（ADR-CTREE-003 禁止用参与企业分摊金额）。
- **正式口径不动**：``CalcBasis``、差额表、合并试算、报表、推送都不读参与企业；本模块只给
  「部分范围章节 × 差额户」临时换一份差额户度量。
- **整组入选**：差额户的上级汇总户下有单体项目的数据户全部入选 ⇒ 整户计入，不逐笔判定。
- **归属不明按 (a) 回退**：本表涉及的分录里有归属不明的 ⇒ 该差额户在本表整体沿用全集团结果并提示；
  全量重建的差额户金额与计算口径对不上时同样回退。
- **不去根企业代码**：母公司是真实交易方；没有单体项目的数据户永远不在表级范围内。

本模块不写库：写入与证据落库在 ``consol_note_reaggregate_integrity.elimination_snapshot``。
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID

from app.services.consol_calc_basis import (
    MEASURE_CONSOLIDATED, ElimTotals, data_leaves, load_tree_entries, node_measures, records_from_entries,
    to_cents,
)
from app.services.consol_elimination_sheet_service import _related_list
from app.services.consol_group_tree import KIND_DATA
from app.services.consol_note_formula_service import (
    _first_cell, find_table, header_key, note_cell_values, note_rows,
)
from app.services.consol_note_report_snapshot import hoist_for_node
from app.services.consol_report_view_service import entry_drill_rows
from app.services.consol_tree_service import TreeNode, iter_nodes

__all__ = [
    "EntryVerdict", "ISSUE_CODES", "M1_MODES", "MODE_FALLBACK", "MODE_HOST_COVERED", "MODE_PARTICIPANT",
    "MODE_UNAFFECTED", "ScopeElimNote", "elim_bucket", "forget_section", "host_covered", "participant_verdicts",
    "remember_note", "scope_elim_cells", "scope_eliminations", "scope_issues", "scope_pids",
]

STATUS_INCLUDED = "included"      # 参与企业都在本表范围内：计入
STATUS_EXCLUDED = "excluded"      # 参与企业都对得上，但有一家不在本表范围内：不计入，待复核
STATUS_UNCLEAR = "unclear"        # 归属不明：没登记 / 只有一家 / 对不到本合并范围内唯一的数据户

MODE_PARTICIPANT = "participant"  # 按参与方口径重算（有分录未计入）
MODE_UNAFFECTED = "unaffected"    # 本表涉及的分录都计入 ⇒ 与全集团口径一致
MODE_FALLBACK = "fallback"        # 归属不明或对账不等 ⇒ 本表整体沿用全集团结果
MODE_HOST_COVERED = "host_covered"  # 上级汇总户整组入选 ⇒ 整户计入，不逐笔判定

#: M1（C1_PLAN §5）：上级汇总户只被部分选中时，差额户改由重新汇总持有（推送只标待更新，不改回全集团数）
M1_MODES = frozenset({MODE_PARTICIPANT, MODE_UNAFFECTED, MODE_FALLBACK})
#: 本模块写进 ``_source_trace.issues`` 的提示码
ISSUE_CODES = frozenset({"scope_pending_review", "scope_unclear_fallback", "scope_fallback"})

_TEXT_LIMIT = 5        # 提示文字最多逐笔列几笔 / 几格
_EVIDENCE_LIMIT = 50   # 结构化证据最多存几笔
_RECONCILE_REASON = "已审批分录与合并计算口径对不上（汇总期间分录可能有变化）"
ZERO = Decimal("0")


def _money(value: Decimal | None) -> str:
    return "空" if value is None else f"{to_cents(value):,.2f}"


@dataclass(frozen=True)
class EntryVerdict:
    """一笔已审批分录在「部分范围 × 本表」下的判定。"""

    entry_id: UUID
    entry_no: str
    status: str
    parties: tuple[str, ...]   # 参与企业代码（去空白、去重、排序）
    labels: tuple[str, ...]    # 参与企业名称（树上找不到的用代码）
    reason: str
    amount: Decimal            # 分录借方合计（录入额）

    def to_dict(self) -> dict:
        return {"entry_id": str(self.entry_id), "entry_no": self.entry_no, "status": self.status,
                "parties": list(self.parties), "labels": list(self.labels), "reason": self.reason,
                "amount": str(self.amount)}

    def describe(self) -> str:
        parties = "↔".join(self.labels) if self.labels else "未登记参与企业"
        return f"{self.entry_no} {parties} {_money(self.amount)}" + (f"（{self.reason}）" if self.reason else "")


def _listed(items: Sequence[EntryVerdict]) -> str:
    text = "；".join(item.describe() for item in items[:_TEXT_LIMIT])
    return text + (f"；等共 {len(items)} 笔" if len(items) > _TEXT_LIMIT else "")


def _numbers(items: Sequence[EntryVerdict]) -> str:
    text = "、".join(item.entry_no for item in items[:_TEXT_LIMIT])
    return text + (f" 等 {len(items)} 笔" if len(items) > _TEXT_LIMIT else "")


@dataclass
class ScopeElimNote:
    """差额户在本表的判定与证据；``elimination_snapshot`` 据此写穿透、提示与 M1。"""

    section_id: str
    node_key: str
    mode: str
    scope_count: int                       # 本表范围内有单体项目的企业数
    verdicts: list[EntryVerdict] = field(default_factory=list)   # 只含本表涉及的分录
    full_cells: list[dict] = field(default_factory=list)         # 全集团口径的公式格（M1 快照）
    cells: list[dict] = field(default_factory=list)              # 本表实际写入的公式格
    detail_ok: bool = True                 # 承载项目就是本次合并项目（否则上级只写笔数）
    label: str = ""                        # 差额户名称
    fallback_reason: str | None = None     # 对账不等时的回退原因
    diffs: list[tuple[str, Decimal | None, Decimal | None]] = field(default_factory=list)  # (格位, 本表, 全集团)

    def _of(self, status: str) -> list[EntryVerdict]:
        return [v for v in self.verdicts if v.status == status]

    @property
    def held_by_reaggregate(self) -> bool:
        return self.mode in M1_MODES

    @property
    def needs_review(self) -> bool:
        """有分录未计入，或本表回退到全集团口径。"""
        return self.mode == MODE_FALLBACK or bool(self._of(STATUS_EXCLUDED))

    def excluded_ids(self) -> set[UUID]:
        return {v.entry_id for v in self._of(STATUS_EXCLUDED)}

    def brief_text(self) -> str:
        """不带分录明细的提示（下级合并项目承载的差额，在上级只写笔数）。"""
        count = len(self._of(STATUS_EXCLUDED)) + len(self._of(STATUS_UNCLEAR))
        what = "保留全集团口径" if self.mode == MODE_FALLBACK else f"有 {count} 笔分录未计入"
        return f"{self.label}的部分范围差额{what}，待复核：请到承载该差额的合并项目查看合并附注"

    def cell_reason(self) -> str:
        """差额户每个公式格的说明。"""
        if self.mode == MODE_HOST_COVERED:
            return "所选企业覆盖该差额户的全部合并范围，按已审批分录整户计入"
        if self.mode == MODE_FALLBACK:
            why = self.fallback_reason or "本表涉及的分录有归属不明的"
            return f"{why}，本表差额保留全集团口径（已按正式差额节点取已审批分录）"
        if self.mode == MODE_UNAFFECTED:
            return "已按参与方口径取已审批分录；本表涉及的分录参与企业都在范围内，与全集团口径一致"
        return "已按参与方口径取已审批分录：只计入参与企业都在本表范围内的分录，其余待复核"

    def text(self) -> str:
        head = f"部分范围差额（本表 {self.scope_count} 家企业"
        included, excluded, unclear = self._of(STATUS_INCLUDED), self._of(STATUS_EXCLUDED), self._of(STATUS_UNCLEAR)
        if self.mode == MODE_HOST_COVERED:
            return f"{head}）：所选企业覆盖该差额户的全部合并范围，差额整户计入"
        if self.mode == MODE_FALLBACK and self.fallback_reason:
            return f"{head}）：{self.fallback_reason}，本表差额保留全集团口径，请重新汇总"
        if self.mode == MODE_FALLBACK:
            text = f"{head}）：{len(unclear)} 笔分录归属不明，本表差额保留全集团口径：{_listed(unclear)}"
            if excluded:
                text += f"；另有 {len(excluded)} 笔参与方不全在范围内的分录因此未剔除：{_listed(excluded)}"
            return text + "；补登参与企业后重新汇总"
        if self.mode == MODE_UNAFFECTED:
            if not included:
                return f"{head}）：本表没有涉及的已审批分录，与全集团口径一致"
            return f"{head}）：计入 {len(included)} 笔（{_numbers(included)}），参与企业都在范围内，与全集团口径一致"
        parts = [f"计入 {len(included)} 笔" + (f"（{_numbers(included)}）" if included else ""),
                 f"{len(excluded)} 笔参与方不全在范围内，未计入，待复核：{_listed(excluded)}"]
        if self.diffs:
            shown = "；".join(f"{where} 本表 {_money(left)}，全集团 {_money(right)}"
                              for where, left, right in self.diffs[:_TEXT_LIMIT])
            more = f"（另有 {len(self.diffs) - _TEXT_LIMIT} 格）" if len(self.diffs) > _TEXT_LIMIT else ""
            parts.append(f"与全集团口径差：{shown}{more}")
        return f"{head}，按参与方口径）：" + "；".join(parts)

    def issue(self) -> dict | None:
        """差额户 ``_source_trace.issues`` 的一条；只在需要复核时写。"""
        if not self.needs_review:
            return None
        code = "scope_pending_review"
        if self.mode == MODE_FALLBACK:
            code = "scope_fallback" if self.fallback_reason else "scope_unclear_fallback"
        return {"code": code, "node_key": self.node_key, "reason": self.text()}

    def summary(self, *, full: bool = True) -> dict:
        """结构化证据（``data._scope_elimination`` / 重新汇总回报）。金额一律字符串。

        ``full=False``：只给模式与笔数，不给分录号、参与企业与金额（下级合并项目承载的差额）。"""
        out = {
            "section_id": self.section_id, "node_key": self.node_key, "label": self.label, "mode": self.mode,
            "scope_count": self.scope_count, "detail_ok": self.detail_ok, "needs_review": self.needs_review,
            "verdict_count": len(self.verdicts),
            "counts": {s: len(self._of(s)) for s in (STATUS_INCLUDED, STATUS_EXCLUDED, STATUS_UNCLEAR)},
        }
        if not full:
            return {**out, "verdicts": [], "diffs": [], "text": self.brief_text()}
        return {**out, "verdicts": [v.to_dict() for v in self.verdicts[:_EVIDENCE_LIMIT]],
                "diffs": [{"cell": where, "scoped": None if left is None else str(left),
                           "full": None if right is None else str(right)} for where, left, right in self.diffs],
                "text": self.text()}


# ─────────────────────────────── 纯函数 ───────────────────────────────


def _leaves(host: TreeNode) -> list[TreeNode]:
    return [n for n in iter_nodes(host) if n.kind == KIND_DATA and not n.children]


def host_covered(host: TreeNode, scope_pids: Iterable[UUID]) -> bool:
    """``host`` 下有单体项目的数据户全部入选（⇒ 差额户的分录都是本表范围内部的抵销）。"""
    picked = set(scope_pids)
    pids = {leaf.project_id for leaf in _leaves(host) if leaf.project_id is not None}
    return bool(pids) and pids <= picked


def participant_verdicts(host: TreeNode, records: Sequence[Any], scope_pids: Iterable[UUID],
                         parties_of: Mapping[UUID, Any]) -> list[EntryVerdict]:
    """逐笔判定（C1_PLAN §3 的表）。

    ``records`` 是 ``records_from_entries`` 归一后的分录；参与企业另由 ``parties_of``
    （分录 id → ``related_company_codes`` 原值）给出。不去根企业代码：母公司是真实交易方。
    """
    picked = set(scope_pids)
    by_code: dict[str, list[TreeNode]] = {}
    for leaf in _leaves(host):
        code = (leaf.company_code or "").strip()
        if code:
            by_code.setdefault(code, []).append(leaf)
    return [_judge(record, tuple(_related_list(parties_of.get(record.id))), picked, by_code)
            for record in sorted(records, key=lambda r: (r.entry_no or "", str(r.id)))]


def _judge(record: Any, parties: tuple[str, ...], picked: set[UUID],
           by_code: Mapping[str, list[TreeNode]]) -> EntryVerdict:
    labels = tuple((by_code[c][0].company_name or c) if len(by_code.get(c) or ()) == 1 else c for c in parties)
    amount = to_cents(sum((line.debit for line in record.lines), ZERO))

    def verdict(status: str, reason: str) -> EntryVerdict:
        return EntryVerdict(record.id, record.entry_no or "", status, parties, labels, reason, amount)

    if not parties:
        return verdict(STATUS_UNCLEAR, "未登记参与企业")
    if len(parties) < 2:
        return verdict(STATUS_UNCLEAR, "只登记了一家参与企业，无法判定交易对方")
    outside = [c for c in parties if c not in by_code]
    if outside:
        return verdict(STATUS_UNCLEAR, f"{'、'.join(outside)} 不在该差额户的合并范围内")
    ambiguous = [c for c in parties if len(by_code[c]) > 1]
    if ambiguous:
        return verdict(STATUS_UNCLEAR, f"{'、'.join(ambiguous)} 在合并范围内对应多个数据户")
    missing = [by_code[c][0] for c in parties if by_code[c][0].project_id not in picked]
    if missing:
        names = "、".join((leaf.company_name or leaf.company_code)
                         + ("（没有单体项目）" if leaf.project_id is None else "") for leaf in missing)
        return verdict(STATUS_EXCLUDED, f"{names} 不在本表范围内")
    return verdict(STATUS_INCLUDED, "")


def elim_bucket(records: Iterable[Any]) -> dict[str, ElimTotals]:
    """按科目累加差额户的桶，与 ``build_calc_basis`` 的累加同一写法（``ElimTotals.add``）。"""
    bucket: dict[str, ElimTotals] = {}
    for record in records:
        for line in record.lines:
            bucket.setdefault(line.account_code, ElimTotals()).add(record.entry_type, line.debit, line.credit)
    return bucket


def _totals_key(totals: ElimTotals) -> tuple:
    return (totals.adj_debit, totals.adj_credit, totals.elim_debit, totals.elim_credit, dict(totals.by_type))


def buckets_equal(left: Mapping[str, ElimTotals], right: Mapping[str, ElimTotals]) -> bool:
    return set(left) == set(right) and all(_totals_key(left[k]) == _totals_key(right[k]) for k in left)


# ─────────────────────────────── 编排（差额户 × 本表） ───────────────────────────────


def scope_pids(run: Any) -> set[UUID]:
    """本表范围内的单体项目。没有表级范围，或范围覆盖所选节点下全部单体项目 ⇒ 空集（全范围，走现有口径）。"""
    if run.scope_keys is None:
        return set()
    leaves = [leaf for leaf in data_leaves(run.node) if leaf.project_id is not None]
    picked = {leaf.project_id for leaf in leaves if leaf.node_key in run.scope_keys}
    return set() if picked >= {leaf.project_id for leaf in leaves} else picked


def _host_of(run: Any, node: TreeNode) -> TreeNode | None:
    return next((n for n in iter_nodes(run.tree) if any(child is node for child in n.children)), None)


def _touched(run: Any, sid: str, node: TreeNode) -> set[UUID]:
    """本表任一公式格穿透到的分录；公式不能展开到科目时会列出全部相关分录（偏保守）。"""
    formulas = run.formulas.get(sid) or []
    rows = [*run.view.rows, *note_rows(formulas)]
    return {UUID(line["entry_id"])
            for pseudo in note_rows(formulas)
            for line in entry_drill_rows(run.view.basis, run.trace_entries, rows, row_code=pseudo.row_code,
                                         measure=MEASURE_CONSOLIDATED, node_key=node.node_key)["lines"]}


def _cell_label(table: Mapping[str, Any], row: int, col: int) -> str:
    rows, headers = table.get("rows") or [], table.get("headers") or []
    label = _first_cell(rows[row]).strip() if row < len(rows) else ""
    name = header_key(headers[col]) if col < len(headers) else ""
    return f"{label or f'第 {row + 1} 行'}·{name or f'第 {col + 1} 列'}"


def _decimal(value: Any) -> Decimal | None:
    return None if value is None or value == "" else Decimal(str(value))


async def scope_elim_cells(run: Any, sid: str, node: TreeNode,
                           children: Sequence[tuple[str, Any]]) -> tuple[list[dict], ScopeElimNote | None]:
    """差额户本表的公式格值与判定。全范围章节返回 ``(现有口径的格值, None)``，不多查任何数据。"""
    full = await note_cell_values(
        run.view.rows, run.formulas[sid], run.measures[node.node_key], categories=run.view.basis.categories,
        children=list(children), hoisted=await run._hoist(node, list(children)),
    )
    pids = scope_pids(run)
    if not pids:
        return full, None
    note = ScopeElimNote(sid, node.node_key, MODE_HOST_COVERED, len(pids), full_cells=full, cells=full,
                         detail_ok=node.host_project_id == run.project_id,
                         label=node.display_name or node.company_name or node.node_key)
    host = _host_of(run, node)
    if host is not None and host_covered(host, pids):
        return full, note
    if not hasattr(run, "trace_entries"):
        run.trace_entries = await load_tree_entries(run.db, run.tree, run.year)
    basis = run.view.basis
    records, _invalid = records_from_entries(run.trace_entries)
    mine = [r for r in records if basis.attributed.get(r.id) == node.node_key]
    if host is None or not buckets_equal(elim_bucket(mine), basis.elim_totals.get(node.node_key) or {}):
        note.mode, note.fallback_reason = MODE_FALLBACK, _RECONCILE_REASON
        return full, note
    touched = _touched(run, sid, node)
    parties_of = {entry.id: getattr(entry, "related_company_codes", None) for entry in run.trace_entries}
    note.verdicts = [v for v in participant_verdicts(host, mine, pids, parties_of) if v.entry_id in touched]
    if any(v.status == STATUS_UNCLEAR for v in note.verdicts):
        note.mode = MODE_FALLBACK
        return full, note
    excluded = note.excluded_ids()
    if not excluded:
        note.mode = MODE_UNAFFECTED
        return full, note
    note.mode = MODE_PARTICIPANT
    # 只剔除本表涉及且参与方不全在范围内的分录；本表不涉及的分录对本表格值没有贡献，留在桶里不影响结果
    note.cells = await _scoped_cells(run, sid, node, children, [r for r in mine if r.id not in excluded])
    table = find_table(run.template_type, sid) or {}
    note.diffs = [(_cell_label(table, local["row_index"], local["col_index"]),
                   _decimal(local.get(MEASURE_CONSOLIDATED)), _decimal(whole.get(MEASURE_CONSOLIDATED)))
                  for local, whole in zip(note.cells, full)
                  if _decimal(local.get(MEASURE_CONSOLIDATED)) != _decimal(whole.get(MEASURE_CONSOLIDATED))]
    return note.cells, note


async def _scoped_cells(run: Any, sid: str, node: TreeNode, children: Sequence[tuple[str, Any]],
                        records: Sequence[Any]) -> list[dict]:
    """换一份差额户度量后求值。报表行快照与度量成对缓存在 ``run._scope_hoisted``，绝不写 ``run._hoisted``
    （那份缓存按差额户共用、与章节无关，串了会把部分范围差额漏进全范围章节）。"""
    cache = getattr(run, "_scope_hoisted", None)
    if cache is None:
        cache = run._scope_hoisted = {}
    key = (node.node_key, frozenset(r.id for r in records))
    basis = run.view.basis
    if key not in cache:
        scoped = dataclasses.replace(basis, elim_totals={**basis.elim_totals, node.node_key: elim_bucket(records)})
        measures = node_measures(scoped)[node.node_key]
        cache[key] = (measures, await hoist_for_node(None, run.view, {node.node_key: measures}, node.node_key,
                                                     list(children)))
    measures, hoisted = cache[key]
    return await note_cell_values(run.view.rows, run.formulas[sid], measures, categories=basis.categories,
                                  children=list(children), hoisted=hoisted)


# ─────────────────────────────── 登记与回报 ───────────────────────────────


def remember_note(run: Any, note: ScopeElimNote) -> None:
    """差额户证据落库后登记（``elimination_snapshot`` 末尾调用）；整节锁定、写入失败的不登记。"""
    if not hasattr(run, "scope_notes"):
        run.scope_notes = {}
    run.scope_notes[(note.section_id, note.node_key)] = note


def forget_section(run: Any, sid: str) -> None:
    """章节开始或整章节回滚时丢掉该章节的登记：只回报真正落库的差额户与差额并入合计（``consol_note_elim_totals``）。"""
    run.scope_notes = {k: v for k, v in getattr(run, "scope_notes", {}).items() if k[0] != sid}
    run.elim_placements = {k: v for k, v in getattr(run, "elim_placements", {}).items() if k[0] != sid}


def scope_issues(run: Any, sid: str, node: TreeNode) -> list[dict]:
    """汇总户 ``_source_trace.issues`` 并入本子树差额户的提示（下级合并项目承载的差额只写笔数）。"""
    keys = {n.node_key for n in iter_nodes(node)}
    out = []
    for (section, key), note in getattr(run, "scope_notes", {}).items():
        issue = note.issue() if section == sid and key in keys else None
        if issue is not None:
            out.append(issue if note.detail_ok else {**issue, "reason": note.brief_text()})
    return out


def scope_eliminations(run: Any) -> list[dict]:
    """本次重新汇总各部分范围差额户的摘要（重新汇总回报），需复核的排在前面。"""
    notes = sorted(getattr(run, "scope_notes", {}).values(), key=lambda n: not n.needs_review)
    return [note.summary(full=note.detail_ok) for note in notes]
