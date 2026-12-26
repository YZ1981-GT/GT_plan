"""合并附注「🔄 重新汇总」= 所选节点子树逐节点更新 + 自下而上汇总。

spec: consol-note-header-library-and-node-reaggregate（R3 / design §8）

所选节点子树按后序（下级先于上级）逐节点处理，每个章节一个 SAVEPOINT：

- 数据叶子：按已确认映射从本企业单体附注拉数（``apply_detail_refresh(node_key=叶子)``）；
- 差额节点：按抵销 / 调整分录算差额（``fill_by_formula(node_key=差额节点)``）；本章节没有公式 ⇒ 不写，
  汇总时用已保存的数（手工录的差额）；
- 汇总节点：Σ 直接下级已保存附注数（下级汇总节点用本轮汇总结果）+ 差额节点；合计 / 小计按本表重算
  （``build_note_rows``，与明细映射拉数同一函数；「……」占位行没有数不写）；手工 / 锁定格不动；写来源标记 ``subtree_aggregate``
  与下级构成 ``_subtree_provenance``；差额户只在合计 / 小计有数的差额并入合计、标待分配（``consol_note_elim_totals``）。

个别数只从单体附注来：来源是试算表公式（``formula``）的非差额下级不计入并回报原因；没有任何非差额下级
数据时汇总节点不写（不把只有差额的结果当合并数）。下级按原因跳过（未绑定 / 待确认映射 / 锁定 …）时用它
已保存的数；下级出错（差额没算出，如合并范围未确认）时上级本章不汇总，逐级向上。写入后记录本节点公式值
快照，供后台按公式刷新判断是否过期（design §9）。与合并推送共用进程锁 + PG 事务级咨询锁。只 flush，路由 commit。
"""
from __future__ import annotations

import copy
import logging
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Awaitable, Callable, Sequence
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.consol_note_data_models import ConsolNoteData
from app.models.consol_note_mapping_models import (
    ConsolNoteDetailTemplateVersion,
    ConsolNoteMappingBinding,
    ConsolNoteTemplateBinding,
)
from app.services.consol_calc_basis import node_measures
from app.services.consol_group_tree import KIND_ELIM, ROLE_CONSOL
from app.services.consol_note_detail_apply_service import (
    ApplyError,
    apply_detail_refresh,
    placeholder_rows,
    remap_protected,
)
from app.services.consol_note_confirmed_agg import (
    AggOptionError, bound_rule_options, collect_options, split_floating_region,
)
from app.services.consol_note_mixed_rows import build_scoped_rows
from app.services.consol_note_protection import (
    parse_locked_cells,
    parse_manual_cells,
    protected_cells,
    section_locked,
)
from app.services.consol_note_formula_service import (
    NoteFormulaError,
    consol_note_tables,
    ensure_seeded,
    fill_by_formula,
    find_table,
    formula_snapshot,
    note_cell_values,
    record_write_source,
    resolve_note_template_type,
    section_formulas_many,
)
from app.services.consol_note_reaggregate_rows import accumulate_child_rows, merge_child_region
from app.services.consol_note_row_identity import note_row_key
from app.services.consol_note_topn import (
    group_unit_names,
    rerank,
    section_topn_limit,
    topn_denominator,
    topn_entries,
    topn_table,
    write_topn,
)
from app.services.consol_note_unplaced_totals import child_unplaced, unplaced_issues, unplaced_reason
from app.services.consol_tree_service import TreeNode, build_tree, find_node_by_key, iter_nodes
from app.services.consol_note_reaggregate_result import (
    ACTION_AGGREGATE, ACTION_ELIM, ACTION_PULL, _FAILED, _KEPT_MANUAL, _PERSISTED, _SKIPPED,
    _NodeTally, _Outcome, _action, _label, classify_protected_outcome,
)
from app.services.consol_note_scope_elimination import forget_section, scope_elim_cells, scope_eliminations, scope_issues
from app.services.consol_note_elim_totals import elim_unallocated, place_elim_totals

logger = logging.getLogger(__name__)

__all__ = ["ReaggregateCancelled", "WRITE_SOURCE", "reaggregate_subtree"]


class ReaggregateCancelled(RuntimeError):
    """耐久任务在章节边界收到取消/lease fence 拒绝；外层事务必须整体回滚。"""


#: 汇总节点写入来源标记（ConsolNoteTab 据此显示「🔄 子树汇总」）
WRITE_SOURCE = "subtree_aggregate"
#: 这些拉数失败要用户去「📋 明细映射」处理（列入待确认映射企业）
_PENDING_APPLY_CODES = frozenset({
    "NO_BINDINGS", "UNMAPPED_ROWS", "SOURCE_CHANGED", "SOURCE_NOTE_STALE", "VERSION_MISSING", "TEMPLATE_BINDING_MISMATCH",
})


async def reaggregate_subtree(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    *,
    node_key: str | None = None,
    section_ids: Sequence[str] | None = None,
    template_type: str | None = None,
    tree: TreeNode | None = None,
    progress: Callable[[int, int, str], Awaitable[bool]] | None = None,
    actor: Any = None,
) -> dict[str, Any]:
    """所选节点子树逐节点更新并自下而上汇总；返回逐节点 / 逐章节结果。

    ``progress`` 由耐久任务传入：每章开始/完成时返回 False 即在章节边界抛
    :class:`ReaggregateCancelled`。路由同步调用不传，原有语义不变。
    """
    from app.services.consol_push_service import _advisory_lock, _process_lock

    async with _process_lock("target", project_id, year):
        await _advisory_lock(db, project_id, year)
        run = await _Run.prepare(
            db, project_id, year, node_key=node_key, section_ids=section_ids, template_type=template_type,
            tree=tree,
        )
        from app.services.consol_note_trace_access import SourceAccess
        run.access = SourceAccess(db, actor, project_id) if actor is not None else None
        total = len(run.section_ids)
        for index, section_id in enumerate(run.section_ids, start=1):
            if progress is not None and not await progress(index - 1, total, f"正在重新汇总 {section_id}"):
                raise ReaggregateCancelled("重新汇总任务已取消或租约已失效")
            await run.process_section(section_id)
            if progress is not None and not await progress(index, total, f"已重新汇总 {section_id}"):
                raise ReaggregateCancelled("重新汇总任务已取消或租约已失效")
        return run.result()


# ─────────────────────────────── 编排 ───────────────────────────────


class _Run:
    """一次重新汇总：树 / 模板口径 / 绑定 / 公式 / 计算口径都只装载一次。"""

    def __init__(self, db: AsyncSession, project_id: UUID, year: int, tree: TreeNode, node: TreeNode,
                 template_type: str, section_ids: list[str]):
        self.db, self.project_id, self.year = db, project_id, year
        self.tree, self.node, self.template_type = tree, node, template_type
        self.section_ids = section_ids
        # 后序：先序倒过来 = 每个节点都排在它全部下级之后
        self.order = [n for n in reversed(list(iter_nodes(node))) if n.node_key]
        self.tallies = {n.node_key: _NodeTally(n, _action(n)) for n in self.order}
        self.skeletons: dict[str, list[tuple[str, str | None]]] = {}
        self.placeholders: dict[str, list[int]] = {}   # 骨架里的「……」占位行（R15：没有数不写）
        self.bound_sections: set[str] = set()
        self.mapping: dict[tuple[str, str], str] = {}
        self.scope_keys: set[str] | None = None
        self.scope_branches: set[str] | None = None
        self.formulas: dict[str, list[Any]] = {}
        self.source_tables: dict[str, dict[UUID, Any]] = {}
        self.records: dict[tuple[str, str | None], ConsolNoteData] = {}
        self.agg_options: dict[str, Any] = {}
        self.option_conflicts: dict[str, Any] = {}
        self.view: Any = None
        self.view_error: str | None = None
        self.measures: dict[str, Any] = {}
        self.selected: list[_Outcome] = []
        self.failures: list[dict[str, Any]] = []
        self.pending: dict[str, dict[str, Any]] = {}
        self.incomplete: dict[str, TreeNode] = {}   # 当前章节没算完整的节点
        # 报表行值按差额节点各算一次（与章节无关）；spec consol-note-reaggregate-perf P0-2
        self._hoisted: dict[str, Any] = {}
        # 部分范围差额归属（spec consol-note-d1-refresh-integrity R6.1）：逐章节判定，跨章节汇总
        self.scope_notes: dict[tuple[str, str], Any] = {}

    async def _hoist(self, node: TreeNode, children: list[tuple[str, dict[str, Decimal]]]) -> Any:
        """按**差额节点**各缓存一份（v1.0.423 曾按所选节点共用一份 ⇒ 差额格填成上级合并数）。"""
        from app.services.consol_note_report_snapshot import hoist_for_node
        key = node.node_key
        self._hoisted[key] = await hoist_for_node(self._hoisted.get(key), self.view, self.measures, key, children)
        return self._hoisted[key]

    @classmethod
    async def prepare(cls, db: AsyncSession, project_id: UUID, year: int, *, node_key: str | None,
                      section_ids: Sequence[str] | None, template_type: str | None,
                      tree: TreeNode | None) -> "_Run":
        if tree is None:
            tree = await build_tree(db, project_id)
        if tree is None or tree.role != ROLE_CONSOL:
            raise NoteFormulaError("只有合并报表项目能按企业树重新汇总附注（项目不存在、不是合并项目或企业树为空）", status=404)
        node = tree if not node_key else find_node_by_key(tree, node_key)
        if node is None:
            raise NoteFormulaError(f"节点 {node_key} 不在当前企业树中", status=404)
        tt = await resolve_note_template_type(db, project_id, template_type)
        all_sections = [str(t["section_id"]) for t in consol_note_tables(tt)
                        if t.get("section_id") and t.get("enabled", True) is not False]
        selected_sections = (
            all_sections
            if section_ids is None
            else list(dict.fromkeys(str(s) for s in section_ids))
        )
        run = cls(db, project_id, year, tree, node, tt, selected_sections)
        # 显式空数组表示零工作，不能因 Python falsy 误扩成全部章节。
        if not run.section_ids:
            return run
        await run._load_bindings()
        run.agg_options, run.option_conflicts = collect_options(await bound_rule_options(db, project_id, selected_sections))
        await ensure_seeded(db, tt)
        run.formulas = await section_formulas_many(
            db,
            project_id,
            tt,
            run.section_ids,
        )
        await run._load_records()
        if any(run.formulas.values()):
            await run._load_view()
        return run

    async def _load_bindings(self) -> None:
        bindings = (await self.db.execute(sa.select(ConsolNoteTemplateBinding).where(
            ConsolNoteTemplateBinding.project_id == self.project_id,
        ))).scalars().all()
        version_ids = {b.template_version_id for b in bindings}
        versions = {v.id: v for v in (await self.db.execute(sa.select(ConsolNoteDetailTemplateVersion).where(
            ConsolNoteDetailTemplateVersion.id.in_(version_ids),
        ))).scalars().all()} if version_ids else {}
        for b in bindings:
            self.bound_sections.add(b.section_id)
            version = versions.get(b.template_version_id)
            rows = version.rows if version is not None and isinstance(version.rows, list) else []
            if rows:
                self.skeletons[b.section_id] = [(str(r.get("canonical_name") or ""), r.get("row_type")) for r in rows]
                self.placeholders[b.section_id] = placeholder_rows(rows)
        for sid, key, status in (await self.db.execute(sa.select(
            ConsolNoteMappingBinding.section_id, ConsolNoteMappingBinding.entity_node_key,
            ConsolNoteMappingBinding.status,
        ).where(ConsolNoteMappingBinding.project_id == self.project_id))).all():
            self.mapping[(sid, key)] = status

    async def _load_records(self) -> None:
        """一次预取所选章节与子树节点记录，后序汇总只读内存工作集。"""
        node_keys = [node.node_key for node in self.order if node.node_key]
        rows = (
            await self.db.execute(
                sa.select(ConsolNoteData).where(
                    ConsolNoteData.project_id == self.project_id,
                    ConsolNoteData.year == self.year,
                    ConsolNoteData.section_id.in_(self.section_ids),
                    sa.or_(
                        ConsolNoteData.node_key.in_(node_keys),
                        ConsolNoteData.node_key.is_(None),
                    ),
                )
            )
        ).scalars().all()
        self.records = {
            (str(record.section_id), record.node_key): record
            for record in rows
        }

    async def _load_view(self) -> None:
        """差额与公式值快照共用的合并计算口径；装载失败只让这两步不可用，拉数与汇总照常。"""
        from app.services.consol_report_view_service import load_view_context

        try:
            async with self.db.begin_nested():
                self.view = await load_view_context(self.db, self.project_id, self.year, tree=self.tree)
        except Exception as exc:  # noqa: BLE001 —— 口径装载失败要回报，不能中断拉数 / 汇总
            detail = getattr(exc, "detail", None)   # 合并范围未确认等计算门是 HTTPException（409）
            message = detail.get("message") if isinstance(detail, dict) else detail if isinstance(detail, str) else None
            self.view, self.view_error = None, message or f"{type(exc).__name__}: {exc}"
            logger.warning("重新汇总装载合并计算口径失败 project=%s: %s", self.project_id, self.view_error)
            return
        if self.view is None:
            self.view_error = "合并计算口径为空（没有审计年度或合并试算）"
            return
        self.measures = node_measures(self.view.basis)

    async def process_section(self, section_id: str) -> None:
        if find_table(self.template_type, section_id) is None and section_id not in self.skeletons:
            self.failures.append({"section_id": section_id, "node_key": self.node.node_key, "status": _FAILED,
                                  "error": f"合并附注模板（{self.template_type}）中没有表格 {section_id}"})
            return
        outcomes: list[_Outcome] = []
        current: TreeNode | None = None
        self.incomplete: dict[str, TreeNode] = {}
        try:
            from app.services.consol_note_reaggregate_prefetch import prefetch_section_sources, prepare_section_scope
            self.scope_keys, self.scope_branches = prepare_section_scope(self, section_id)
            await prefetch_section_sources(self, section_id)
            forget_section(self, section_id)
            async with self.db.begin_nested():
                for n in self.order:
                    current = n
                    outcome = await self._process_node(section_id, n)
                    if outcome.status == _FAILED or outcome.incomplete:
                        self.incomplete[n.node_key] = n
                        from app.services.consol_note_reaggregate_integrity import mark_incomplete
                        await mark_incomplete(self, section_id, n, outcome.reason or "下级来源未完成")
                    outcomes.append(outcome)
                # 聚合节点只改内存 ORM；每章节统一 flush，保持章节 SAVEPOINT 原子性。
                await self.db.flush()
        except AggOptionError as exc:
            forget_section(self, section_id)   # 章节已回滚：本章差额户的部分范围判定不回报
            outcomes = [_Outcome(section_id, n, _action(n), _FAILED if n is self.node else _SKIPPED,
                                 exc.message if n is self.node or current is None else "本章节未写入",
                                 detail={"code": exc.code}) for n in self.order]
        except Exception as exc:  # noqa: BLE001 —— 意外异常整章节回滚，继续下一章节（ADR-RA-003）
            logger.exception("重新汇总章节失败 project=%s section=%s node=%s", self.project_id, section_id,
                             current.node_key if current else None)
            forget_section(self, section_id)
            error = f"{type(exc).__name__}: {exc}"
            self.failures.append({"section_id": section_id, "node_key": current.node_key if current else None,
                                  "status": _FAILED, "error": error})
            outcomes = [
                _Outcome(section_id, n, _action(n), _FAILED,
                         f"本章节出错已整章节回滚：{error}" if n is current else "同章节其他节点出错，本章节已回滚")
                for n in self.order
            ]
        for outcome in outcomes:
            if outcome.status == _FAILED:
                from app.services.consol_note_reaggregate_integrity import mark_incomplete
                await mark_incomplete(self, section_id, outcome.node, '本章节重汇总失败，旧结果待复核', annotate=False)
            self._record(outcome)

    def _record(self, outcome: _Outcome) -> None:
        self.tallies[outcome.node.node_key].add(outcome)
        if outcome.node is self.node:
            self.selected.append(outcome)
        if outcome.status == _FAILED and outcome.reason and not outcome.reason.startswith(("本章节出错", "同章节")):
            self.failures.append({"section_id": outcome.section_id, "node_key": outcome.node.node_key,
                                  "status": _FAILED, "error": outcome.reason})
        if outcome.pending:
            item = self.pending.setdefault(outcome.node.node_key, {
                "node_key": outcome.node.node_key, "label": _label(outcome.node),
                "section_count": 0, "sections": [], "reasons": [],
            })
            item["section_count"] += 1
            if len(item["sections"]) < 20:
                item["sections"].append(outcome.section_id)
            if outcome.reason and outcome.reason not in item["reasons"]:
                item["reasons"].append(outcome.reason)

    async def _process_node(self, section_id: str, node: TreeNode) -> _Outcome:
        action = _action(node)
        branches = self.scope_branches
        if branches is not None and node.node_key not in branches:
            return _Outcome(section_id, node, action, _SKIPPED, "不在该表汇总范围内")
        if getattr(self, 'access', None) is not None and not await self.access.node_allowed(node):
            return _Outcome(section_id, node, action, _SKIPPED, "来源项目无只读权限", incomplete=True)
        if action == ACTION_ELIM:
            outcome = await self._elim(section_id, node)
        elif action == ACTION_AGGREGATE:
            outcome = await self._aggregate(section_id, node)
        else:
            outcome = await self._pull(section_id, node)
        from app.services.consol_note_reaggregate_result import classify_protected_outcome
        return classify_protected_outcome(outcome)

    _classify_protected_outcome = staticmethod(classify_protected_outcome)

    # ── 数据叶子：按已确认映射从单体附注拉数 ──

    async def _pull(self, sid: str, node: TreeNode) -> _Outcome:
        def skip(reason: str, *, pending: bool = False) -> _Outcome:
            return _Outcome(sid, node, ACTION_PULL, _SKIPPED, reason, pending=pending, incomplete=pending)

        # 「前 N 名」表不经明细模板与映射（R10）：按单位重排，只看映射里是否排除了该企业
        topn = section_topn_limit(self.template_type, sid)
        if not topn and sid not in self.bound_sections:
            return skip("本章节未绑定明细模板（在「📋 明细映射」绑定模板并确认映射后才能从单体附注拉数）")
        if node.project_id is None:
            return skip("没有单体项目，无单体附注可拉")
        source = self.source_tables.get(sid, {}).get(node.project_id)
        if source is not None and source.status_code == 'not_applicable':
            return skip("本期不适用，不计入")
        status = self.mapping.get((sid, node.node_key))
        if status is None and not topn:
            return skip("未确认映射（或单体附注没有该表）", pending=True)
        if status == "stale" and not topn:
            return skip("单体附注结构已变化，需重新确认映射", pending=True)
        if status == "excluded":
            return skip("映射中已排除该企业，不计入")
        if source is not None and not source.usable:
            return skip(source.reason or '单体附注缺表或来源不可读', pending=True)
        try:
            res = await apply_detail_refresh(
                self.db, project_id=self.project_id, section_id=sid, year=self.year, node_key=node.node_key,
                scope_leaves=[node], template_type=self.template_type,
                prefetched_sources=self.source_tables.get(sid), agg_options=self.agg_options, scoped_tree=self.tree,
            )
        except ApplyError as exc:  # 全部在写库前抛出
            if exc.code == "PROTECTED_CELLS_INVALID":
                # 保护元数据损坏必须走章节 SAVEPOINT 的失败通道，不能降级成跳过，
                # 否则同章节此前已写入的节点会在错误数据旁边提交。
                raise
            if exc.code in ("PROTECTED_ROW_UNRESOLVED", "FLOATING_TOTAL_UNRESOLVED", "MERGE_SOURCE_COLUMN_UNRESOLVED",
                            "INVALID_FLOAT_ROW"):
                raise AggOptionError(exc.status, exc.code, exc.message) from exc
            return skip(exc.message, pending=True)
        if res.get("status") == "skipped_locked":
            return _Outcome(sid, node, ACTION_PULL, _SKIPPED, "整节锁定，未覆盖",
                            incomplete=self.scope_keys is not None)
        record = self._exact_record(sid, node.node_key)
        if record is None:
            record = await self._refresh_exact_record(sid, node.node_key)
        await self._snapshot(sid, node, record)
        missing = [e.get("reason") for e in res.get("skipped_entities") or [] if e.get("node_key") == node.node_key]
        return _Outcome(sid, node, ACTION_PULL, _PERSISTED,
                        f"单体附注没有读到该表：{missing[0]}" if missing else unplaced_reason(res.get("incomplete_entities"), None),
                        incomplete=bool(res.get("incomplete_entities")), detail={
                            "filled_count": res.get("filled_count", 0),
                            "kept_manual_count": res.get("kept_manual_count", 0),
                            "manual_differs_count": res.get("manual_differs_count", 0),
                            "kept_manual": res.get("kept_manual") or [],
                        })

    # ── 差额节点：按抵销 / 调整分录（公式内核） ──

    async def _elim(self, sid: str, node: TreeNode) -> _Outcome:
        if not self.formulas.get(sid):
            return _Outcome(sid, node, ACTION_ELIM, _SKIPPED, "本章节没有差额公式（汇总用已保存的差额数）")
        if self.view is None:
            return _Outcome(sid, node, ACTION_ELIM, _FAILED, f"无法计算差额：{self.view_error}")
        try:
            children = [
                (child.node_key, self.measures[child.node_key])
                for child in node.children
                if child.node_key in self.measures
            ]
            cells, note = await scope_elim_cells(self, sid, node, children)
            res = await fill_by_formula(
                self.db, self.project_id, self.year, sid, node_key=node.node_key,
                template_type=self.template_type, _view_context=self.view,
                _precomputed_cells=cells,
                _precomputed_is_root_consol=node is self.tree,
                _preloaded_records=self.records,
            )
        except NoteFormulaError as exc:
            return _Outcome(sid, node, ACTION_ELIM, _FAILED, str(exc))
        if res.get("status") == "skipped_locked":
            return _Outcome(sid, node, ACTION_ELIM, _SKIPPED, "整节锁定，未覆盖")
        if self._exact_record(sid, node.node_key) is None:
            await self._refresh_exact_record(sid, node.node_key)
        record = self._exact_record(sid, node.node_key)
        from app.services.consol_note_reaggregate_integrity import elimination_snapshot
        if record is not None:
            await elimination_snapshot(self, sid, node, record, res.get('kept_manual') or [], note=note)
        return _Outcome(sid, node, ACTION_ELIM, _PERSISTED, detail={
            "filled_count": len(res.get("filled") or []),
            "kept_manual_count": res.get("kept_manual_count", 0),
            "kept_manual": res.get("kept_manual") or [],
            **({"scope_elimination": note.summary(full=note.detail_ok)} if note is not None else {}),
        })

    # ── 汇总节点：Σ 直接下级已保存数 + 差额 ──

    def _skeleton(self, sid: str) -> tuple[list[tuple[str, str | None]], dict[int, list[str]], list[int]]:
        """骨架行（行名, 行类型）+ 原样保留的行 + 「……」占位行号：有明细模板绑定用绑定版本的行；没有用合并附注模板行
        （行类型与「从来源建议模板」同一判定 ``_row_type``；表内嵌的子表头行原样保留，不参与求和）。"""
        from app.services.consol_note_reaggregate_rows import section_skeleton
        return section_skeleton(self, sid, find_table(self.template_type, sid) or {})

    async def _aggregate(self, sid: str, node: TreeNode) -> _Outcome:
        def skip(reason: str) -> _Outcome:
            return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED, reason)

        # 下级出错（差额没算出、更下层没汇总成）⇒ 不在半截数据上汇总；按原因跳过的下级不影响（用已保存的数）
        broken = [c for c in node.children if c.node_key in self.incomplete]
        if broken:
            return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED,
                            f"下级「{_label(broken[0])}」本章没算出，本节点不汇总", incomplete=True)
        is_root = node is self.tree
        source = self._source_record(sid, node, allow_legacy=is_root)
        if source is not None and section_locked(source):
            return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED, "整节锁定，未覆盖",
                            incomplete=self.scope_keys is not None)
        topn = section_topn_limit(self.template_type, sid)
        if topn:
            return await self._aggregate_topn(sid, node, topn, source)
        skeleton, verbatim, placeholders = self._skeleton(sid)
        if not skeleton:
            return skip("没有可用的表格行（模板为空）")
        index: dict[tuple[str, int], int] = {}
        seen: Counter = Counter()
        for i, (name, _rt) in enumerate(skeleton):
            key = note_row_key(name)
            index[(key, seen[key])] = i
            seen[key] += 1

        children = self._records(sid, [c.node_key for c in node.children if c.node_key])
        amounts: dict[int, dict[int, Decimal]] = {}
        floating: list[dict[str, Any]] = []
        provenance: list[dict[str, Any]] = []
        unplaced: list[dict[str, Any]] = []
        consol_table = find_table(self.template_type, sid) or {}
        headers = list(consol_table.get("headers") or [])
        width = max(len(headers), 2)
        from app.services.consol_note_table_totals import _amount_cols

        amount_cols = set(_amount_cols(consol_table, width)) if headers else None
        entity_data = False
        for child in node.children:
            entry: dict[str, Any] = {"node_key": child.node_key, "kind": child.kind, "label": _label(child),
                                     "included": False}
            record = children.get(child.node_key)
            is_leaf = _action(child) == ACTION_PULL
            if self.scope_branches is not None and child.kind != KIND_ELIM and child.node_key not in self.scope_branches:
                entry["reason"] = "不在该表汇总范围内"
            elif is_leaf and self.mapping.get((sid, child.node_key)) == "excluded":
                entry["reason"] = "映射中已排除"
            elif is_leaf and (src := self.source_tables.get(sid, {}).get(child.project_id)) is not None and src.status_code == 'not_applicable':
                entry['reason'] = '本期不适用，不计入'
            elif record is not None and record.is_stale:
                return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED, '下级已存来源过期，需复核', incomplete=True)
            elif record is None or not isinstance(record.data, dict) or not record.data.get("rows"):
                entry["reason"] = "没有数据"
            else:
                entry["source"] = record_write_source(record)
                if child.kind != KIND_ELIM and entry["source"] == "formula":
                    entry["reason"] = "来源是试算表公式（按公式填入），个别数只从单体附注取，未计入"
                else:
                    child_rows = record.data["rows"]
                    region = []
                    if child.kind != KIND_ELIM:
                        child_rows, region = split_floating_region(record.data)
                        if record.data.get("_agg_provenance") and not region:
                            raise AggOptionError(409, "FLOATING_REGION_UNRESOLVED", "下级浮动区无法定位，已保留旧表，请复核")
                        from app.services.consol_note_trace_snapshot import direct_region
                        floating.extend(direct_region(region, record, child))
                    added, row_width = accumulate_child_rows(child_rows, index, skeleton, amounts, unplaced, child, amount_cols)
                    width = max(width, row_width)
                    added = added or bool(region)
                    entry.update(included=True, has_values=added)
                    entity_data = entity_data or (added and child.kind != KIND_ELIM)
            provenance.append(entry)
        if not entity_data:
            if unplaced:
                return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED, '来源明细未能落入当前模板', incomplete=True)
            excluded = [e for e in provenance if e.get("source") == "formula" and not e["included"]]
            return skip("下级企业都没有可汇总的单体附注数据" + (
                f"（{len(excluded)} 个下级是试算表公式数，未计入）" if excluded else ""))

        record = await self._writable_record(sid, node, source)
        data = dict(record.data) if isinstance(record.data, dict) else {}
        existing_rows = data.get("rows") if isinstance(data.get("rows"), list) else []
        if existing_rows and isinstance(existing_rows[0], (list, tuple)):
            width = max(width, len(existing_rows[0]))
        manual, locked = parse_manual_cells(data), parse_locked_cells(record)
        protected = protected_cells(record, data)
        for i in verbatim:
            amounts.pop(i, None)
        # 「……」占位行没有下级数、也没有手填值就不写；手工 / 锁定格按行名对到新行号（R15）
        option = self.agg_options.get(sid) or {}
        floating = merge_child_region(floating, option, consol_table, width)
        built, floating_start = build_scoped_rows(
            skeleton, amounts, floating, width=width, protected=protected, data=data,
            placeholders=placeholders, table=consol_table if headers else None,
        )
        new_rows, kept = built.rows, built.kept
        lost_protected = remap_protected(data, record, manual, locked, built.old_to_new)
        for i, cells in verbatim.items():
            new_rows[built.kept_index[i]] = (cells + [""] * width)[:width]
        unplaced += child_unplaced(node, children, provenance, skeleton, index, amount_cols, built, floating, floating_start, consol_table)
        elim = place_elim_totals(self, sid, node, children, unplaced, built, record, data, skeleton, floating,
                                 floating_start, consol_table)   # R6.5：差额户只在合计的差额并入合计、待分配
        now = datetime.now(timezone.utc)
        for stale_key in ("_detail_provenance", "_detail_entity_count", "_detail_applied_at"):
            data.pop(stale_key, None)
        data.pop("_agg_provenance", None)
        data.pop("_agg_floating_start", None)
        data.pop("_agg_summary", None)
        if floating:
            data.update(_agg_provenance=floating, _agg_floating_start=floating_start)
            unverified = sum(bool(item["_agg_provenance"].get("_subject_unverified")) for item in floating)
            if unverified:
                data["_agg_summary"] = {"unverified_subject_rows": unverified,
                                        "subject_warning": f"{unverified} 条浮动明细未能证明主体身份，已分开保留"}
        data.update({
            "rows": new_rows,
            "headers": data.get("headers") or headers or ["项目"] + [f"列{c}" for c in range(1, width)],
            "_last_write_source": WRITE_SOURCE,
            # 计入了数的非差额下级个数（ConsolNoteTab「🔄 子树汇总（N 个下级 + 差额）」）
            "_subtree_child_count": sum(1 for e in provenance
                                        if e["included"] and e.get("has_values") and e["kind"] != KIND_ELIM),
            "_subtree_provenance": {"children": provenance, "unplaced": unplaced[:50], "aggregated_at": now.isoformat()},
        })
        from app.services.consol_note_trace_snapshot import child_links, snapshot
        included = [(child, children[child.node_key]) for child in node.children
                    if any(e['node_key'] == child.node_key and e['included'] for e in provenance)]
        issues = unplaced_issues(unplaced) + scope_issues(self, sid, node) + elim.issues
        data['_source_trace'] = snapshot(
            new_rows, kept=kept, contributions=child_links(included, new_rows, floating, floating_start),
            issues=issues, plans=built.total_plans,
        )
        elim.annotate(data['_source_trace'])
        record.data = data
        from app.services.consol_note_stale_state import clear_stale

        clear_stale(record)
        record.updated_at = now
        # V243：来源投影
        from app.services.consol_note_source_projection import compute_source_mode, source_digest as _sd, update_source_projection

        _mode = compute_source_mode(
            "subtree_aggregate",
            manual_cells=manual,
            locked_cells=locked,
            previous_source=getattr(record, "source_mode", None),
        )
        update_source_projection(record, _mode, digest=_sd(data))
        await self._snapshot(sid, node, record)
        return _Outcome(sid, node, ACTION_AGGREGATE, _PERSISTED,
                        unplaced_reason(unplaced), incomplete=bool(unplaced), detail={
            "filled_count": len(built.automatic_written),
            "kept_manual_count": len(kept),
            "kept_manual": kept,
            "dropped_placeholders": built.dropped_placeholders,
            "lost_protected": lost_protected[:50],
            "unplaced_count": len(unplaced),
            "children": [{k: e.get(k) for k in ("node_key", "included", "reason")} for e in provenance],
        })

    async def _aggregate_topn(self, sid: str, node: TreeNode, limit: int, source: ConsolNoteData | None) -> _Outcome:
        """「前 N 名」表：下级已保存的前 N 名按单位合并重排（R10）。下级第 N 名之后的单位看不到 ⇒ 近似（写进 ``_topn``）。"""
        headers, columns = topn_table(self.template_type, sid)
        if columns is None:
            return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED, f"前 {limit} 名表认不出期末余额列，无法重排")
        children = self._records(sid, [c.node_key for c in node.children if c.node_key])
        entries: list[Any] = []
        provenance: list[dict[str, Any]] = []
        for child in node.children:
            entry: dict[str, Any] = {"node_key": child.node_key, "kind": child.kind, "label": _label(child),
                                     "included": False}
            record = children.get(child.node_key)
            if child.kind == KIND_ELIM:
                entry["reason"] = "差额户不参与前 N 名重排"
            elif self.scope_branches is not None and child.node_key not in self.scope_branches:
                entry["reason"] = "不在该表汇总范围内"
            elif _action(child) == ACTION_PULL and self.mapping.get((sid, child.node_key)) == "excluded":
                entry["reason"] = "映射中已排除"
            elif record is None or not isinstance(record.data, dict) or not record.data.get("rows"):
                entry["reason"] = "没有数据"
            elif record_write_source(record) == "formula":
                entry["reason"] = "来源是试算表公式（按公式填入），个别数只从单体附注取，未计入"
            else:
                units = topn_entries(record.data["rows"], child.node_key)
                entries.extend(units)
                entry.update(included=True, has_values=bool(units))
            provenance.append(entry)
        if not entries:
            return _Outcome(sid, node, ACTION_AGGREGATE, _SKIPPED, f"下级企业都没有可重排的前 {limit} 名数据")
        record = await self._writable_record(sid, node, source)
        denominator, note = await topn_denominator(self.db, project_id=self.project_id, year=self.year,
                                                   template_type=self.template_type, section_id=sid,
                                                   node_key=node.node_key)
        result = rerank(entries, columns=columns, limit=limit, width=max(len(headers), 2),
                        exclude=group_unit_names(self.tree), denominator=denominator, denominator_reason=note)
        now = datetime.now(timezone.utc)
        summary = write_topn(record, headers=headers, result=result, limit=limit, approximate=True,
                             denominator=denominator, denominator_note=note, data_updates={
                                 "_last_write_source": WRITE_SOURCE,
                                 "_subtree_child_count": sum(1 for e in provenance if e["included"] and e.get("has_values")),
                                 "_subtree_provenance": {"children": provenance, "unplaced": [],
                                                         "aggregated_at": now.isoformat()}})
        for stale_key in ("_detail_provenance", "_detail_entity_count", "_detail_applied_at"):
            record.data.pop(stale_key, None)
        await self._snapshot(sid, node, record)
        return _Outcome(sid, node, ACTION_AGGREGATE, _PERSISTED, detail={
            "filled_count": len(summary["filled"]),
            "kept_manual_count": len(summary["kept"]), "manual_differs_count": summary["manual_differs_count"],
            "kept_manual": summary["kept"],
            "lost_protected": summary["lost_protected"][:50],
            "topn": summary, "children": [{k: e.get(k) for k in ("node_key", "included", "reason")} for e in provenance],
        })

    # ── 记录读写 ──

    def _records(self, sid: str, node_keys: list[str]) -> dict[str, ConsolNoteData]:
        return {
            key: record
            for key in node_keys
            if (record := self.records.get((sid, key))) is not None
        }

    def _exact_record(self, sid: str, node_key: str) -> ConsolNoteData | None:
        return self.records.get((sid, node_key))

    def _source_record(
        self,
        sid: str,
        node: TreeNode,
        *,
        allow_legacy: bool,
    ) -> ConsolNoteData | None:
        exact = self._exact_record(sid, node.node_key)
        if exact is not None or not allow_legacy:
            return exact
        return self.records.get((sid, None))

    async def _refresh_exact_record(
        self,
        sid: str,
        node_key: str,
    ) -> ConsolNoteData | None:
        """叶子/差额 helper 新建记录后只补读该行；后续父节点仍走内存。"""
        record = (
            await self.db.execute(
                sa.select(ConsolNoteData).where(
                    ConsolNoteData.project_id == self.project_id,
                    ConsolNoteData.year == self.year,
                    ConsolNoteData.section_id == sid,
                    ConsolNoteData.node_key == node_key,
                )
            )
        ).scalar_one_or_none()
        if record is not None:
            self.records[(sid, node_key)] = record
        return record

    async def _writable_record(self, sid: str, node: TreeNode, source: ConsolNoteData | None) -> ConsolNoteData:
        """写入目标永远是节点专属行；根节点只有项目级兼容行时先复制（保住其中的手工格）。"""
        from app.services.consol_note_stale_state import clear_values, inherit_values

        if source is not None and source.node_key == node.node_key:
            return source
        if source is not None:
            record = ConsolNoteData(
                project_id=self.project_id,
                year=self.year,
                section_id=sid,
                node_key=node.node_key,
                data=(
                    copy.deepcopy(source.data)
                    if isinstance(source.data, dict)
                    else {}
                ),
                **inherit_values(source),
                updated_at=datetime.now(timezone.utc),
            )
            self.db.add(record)
            self.records[(sid, node.node_key)] = record
            return record
        record = ConsolNoteData(project_id=self.project_id, year=self.year, section_id=sid,
                                node_key=node.node_key, data={}, **clear_values())
        self.db.add(record)
        self.records[(sid, node.node_key)] = record
        return record

    async def _snapshot(self, sid: str, node: TreeNode, record: ConsolNoteData | None) -> None:
        """拉数 / 汇总写入后记录本节点公式值，后台按公式刷新据此判断是否过期（章节没有公式不算）。"""
        formulas = self.formulas.get(sid)
        if record is None or not formulas or self.view is None or node.node_key not in self.measures:
            return
        cells = await note_cell_values(self.view.rows, formulas, self.measures[node.node_key],
                                       categories=self.view.basis.categories)
        record.last_formula_value = formula_snapshot(cells, datetime.now(timezone.utc))

    # ── 汇总结果 ──

    def result(self) -> dict[str, Any]:
        written_any = any(t.written for t in self.tallies.values())
        kept_manual_any = any(o.status == _KEPT_MANUAL for o in self.selected)
        if self.failures:
            status = "partial" if written_any else _FAILED
        elif any(o.incomplete for o in self.selected):
            status = "partial" if written_any else _SKIPPED
        else:
            status = _PERSISTED if written_any else _SKIPPED
        # 全手工/锁定格只表示本次已处理但没有自动写入，run 级保持 skipped，
        # 具体章节通过 kept_manual 结果和 manual_differs_count 说明原因。
        if not written_any and kept_manual_any and not self.failures:
            status = _SKIPPED
        nodes = [self.tallies[n.node_key].to_dict() for n in iter_nodes(self.node) if n.node_key in self.tallies]
        return {
            "mode": "subtree",
            "project_id": str(self.project_id),
            "year": self.year,
            "node_key": self.node.node_key,
            "template_type": self.template_type,
            "status": status,
            "sections_processed": len(self.section_ids),
            "sections_updated": sum(1 for o in self.selected if o.status == _PERSISTED),
            "results": [o.to_dict() for o in self.selected],
            "failures": self.failures,
            "nodes": nodes,
            "pending_entities": list(self.pending.values()),
            "scope_eliminations": scope_eliminations(self),
            "elim_unallocated": elim_unallocated(self),
        }
