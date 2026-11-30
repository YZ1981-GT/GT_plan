"""Stale Propagation Engine — 统一联动总线 (Sprint 2)

**唯一对外入口**：`on_change` 方法。所有 stale 传播事件通过 event_handlers 订阅本类。
详细分层说明见 backend/docs/STALE-PROPAGATION-LAYERS.md

统一入口：变更 → BFS → 写 DB → SSE 推送
降级模式：依赖图加载失败 / Redis 断连 → 回退 event_handlers 粗粒度 mark_stale

Validates: Requirements F6, F7, F8, F25, F28
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session as async_session_factory

logger = logging.getLogger(__name__)


def _coerce_uuid(value: UUID | str | None) -> UUID | None:
    """把 `project_id` 归一到 UUID（ORM UUID 列需要真 UUID，字符串由 asyncpg 拒绝）。

    None / 空串返回 None（列可空）；非法字符串记 WARN 并返回 None，不让审计
    日志写失败拖垮调用方（该方法本身是「失败不阻断主流程」语义）。
    """
    if value is None:
        return None
    if isinstance(value, UUID):
        return value
    raw = str(value).strip()
    if not raw:
        return None
    try:
        return UUID(raw)
    except (ValueError, AttributeError, TypeError):
        logger.warning("[StalePropagation-Audit] 非法 project_id，按 NULL 写入: %r", value)
        return None

# Data directory for unified_dependency_graph.json
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


# ─── 起点身份（acnr-foundation-defect-closure T21，需求 9.3，design §10.2） ────────
#
# 图键与写入口都经 ``acnr.v2_canonical`` 算 identity_key（只调 exact_identity，不用正则从表显示名里猜
# sheet_code）：同一物理格 / 同一张表同一标签的多种写法并入同一个键；算不出身份的输入不写库并返回原因。


def _is_addr_form(uri: str) -> bool:
    """addr_id 形态 ``{wp_code}/{sheet_code}/{末段}``（首个 ``/`` 之前不含冒号）。"""
    head = uri.split("/", 1)[0]
    return ":" not in head and uri.count("/") >= 2


def _identity_of(uri: str, index: Any = None) -> Any:
    """WP 写法或 addr_id → ``CanonicalNode``；非 WP 域返回 None（按字面）。"""
    from app.services.acnr import v2_canonical

    if uri.startswith("WP:"):
        return v2_canonical.canonical_uri(uri, index=index)
    if _is_addr_form(uri):
        return v2_canonical.canonical_addr(uri, index=index)
    return None


def _report_targets(uris: list[str], standard: str | None) -> tuple[list[str], dict[str, set[str]]]:
    """REPORT 图键 → (不限报表类型的行次, {报表类型: 行次})，只留本项目准则的。

    图键 ``REPORT:{行次}:{准则}:{报表类型}``：四套准则的行次各自编号（listed 的 BS-042 与 soe 的 BS-042
    不是同一项目），原先只取行次写库 ⇒ 别的准则的依赖边把本项目无关行标过期，报表重算后约 1 秒又被标回
    （【测试】安徽 soe 单体：BS-042 / BS-053 恒过期，交付件出具门禁永远过不去）。
    准则段为空（``REPORT:BS-027::``）或本项目准则未知（``standard`` 为 None）时按行次标（宁可多标，不漏标）。
    """
    codes: set[str] = set()
    pairs: dict[str, set[str]] = {}
    for uri in uris:
        parts = uri.split(":")
        code = parts[1].strip() if len(parts) > 1 else ""
        if not code:
            continue
        uri_standard = parts[2].strip() if len(parts) > 2 else ""
        report_type = parts[3].strip() if len(parts) > 3 else ""
        if uri_standard and standard and uri_standard != standard:
            continue
        if report_type and uri_standard and standard:
            pairs.setdefault(report_type, set()).add(code)
        else:
            codes.add(code)
    return sorted(codes), pairs


async def _project_report_standard(session: AsyncSession, project_id: UUID | str) -> str | None:
    """本项目报表准则（soe_standalone 等）；解析失败返回 None（调用方按行次全标）。"""
    try:
        from app.services.report_config_service import ReportConfigService

        pid = _coerce_uuid(project_id)
        if pid is None:
            return None
        # 保存点：只读查询失败也不能让后面的过期写入落在 aborted 事务里
        async with session.begin_nested():
            return str(await ReportConfigService.resolve_applicable_standard(session, pid) or "") or None
    except Exception as exc:  # noqa: BLE001 —— 准则取不到时退回旧口径（按行次标），不阻断传播
        logger.warning("[StalePropagation] 取项目报表准则失败，按行次标过期: %s", exc)
        return None


#: 推迟加载时第一次被读到才补齐的实例字段（spec backend-startup-and-request-overhead R1.4）。
#: 2026-10-30 合入远端 T21：原 `_addr_id_index` 已换成按目录版本惰性构建的 `_identity_index` / `_identity_version`。
_DEFERRED_FIELDS: Final[frozenset[str]] = frozenset(
    {"_graph", "_reverse_graph", "_identity_index", "_identity_version", "_degraded", "_loaded"}
)
#: 推迟加载 / 重新加载互斥：两个线程同时第一次读到时只加载一次，读者看不到加载到一半的图。
_load_lock = threading.RLock()


class StalePropagationEngine:
    """统一 Stale 传播引擎。

    - on_change(): 统一入口
    - _bfs(): BFS 遍历依赖图，visited 防环，max_depth 截断
    - _mark_stale_by_uri(): 按 URI 前缀分发写 DB
    - _notify_frontend(): SSE 推送 linkage:stale-changed 事件

    ``defer_load=True``（模块单例用）：构造时不读图（依赖图 JSON 约 12 MB，导入时读要 0.1 s 以上），
    ``_DEFERRED_FIELDS`` 里任一字段第一次被读到时在临时实例里加载完、再一次补进本实例。
    字段仍是普通实例属性：直接读写 ``_graph`` 的调用方、先赋值 / monkeypatch 某个字段的测试都不用改；
    已经有的字段不覆盖（与「导入时加载、之后再改」的结果相同）。只补一次：之后缺字段照常
    AttributeError（``mock.patch`` 退出时据此把原值放回）。
    """

    def __init__(self, *, defer_load: bool = False) -> None:
        if defer_load:
            self.__dict__["_deferred_load"] = True
            return
        self._graph: dict[str, list[str]] = {}  # adjacency list (source → targets)
        self._reverse_graph: dict[str, list[str]] = {}  # target → sources
        # identity_key → 图键列表（同一身份的多种写法）；按目录版本惰性构建（T21）
        self._identity_index: dict[str, list[str]] = {}
        self._identity_version: str | None = None
        self._degraded: bool = False
        self._loaded: bool = False
        self._load_graph()

    def __getattr__(self, name: str) -> Any:
        # 只在常规查找找不到时才进来
        if name in _DEFERRED_FIELDS and self.__dict__.get("_deferred_load"):
            with _load_lock:
                if self.__dict__.get("_deferred_load"):
                    self._finish_deferred_load()
            if name in self.__dict__:
                return self.__dict__[name]
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    def _finish_deferred_load(self) -> None:
        """在临时实例里完整加载，再把本实例还没有的字段补上（调用方须持有 ``_load_lock``）。"""
        loaded = StalePropagationEngine()
        for name in _DEFERRED_FIELDS:
            self.__dict__.setdefault(name, loaded.__dict__[name])
        self.__dict__["_deferred_load"] = False

    # ─── Graph Loading ────────────────────────────────────────────────────

    def _load_graph(self) -> None:
        """从 unified_dependency_graph.json 加载依赖图到内存邻接表。"""
        graph_path = DATA_DIR / "unified_dependency_graph.json"
        if not graph_path.exists():
            logger.warning(
                "unified_dependency_graph.json not found at %s, entering degraded mode",
                graph_path,
            )
            self._degraded = True
            return

        try:
            data = json.loads(graph_path.read_text(encoding="utf-8"))
            edges = data.get("edges", [])
            for edge in edges:
                source = edge.get("source", "")
                target = edge.get("target", "")
                if source and target:
                    self._graph.setdefault(source, []).append(target)
                    self._reverse_graph.setdefault(target, []).append(source)
            self._loaded = True
            self._degraded = False
            # 身份索引在首次使用时按当前目录构建（避免导入期加载目录）
            self._identity_index = {}
            self._identity_version = None
            logger.info("StalePropagationEngine: loaded %d edges into adjacency list", len(edges))
        except (json.JSONDecodeError, OSError, KeyError) as e:
            logger.warning(
                "Failed to load unified_dependency_graph.json: %s, entering degraded mode",
                e,
            )
            self._degraded = True

    def _ensure_identity_index(self) -> dict[str, list[str]]:
        """identity_key → 图键列表；目录版本变化时重建。

        - ``WP:`` 图键经 ``v2_canonical.canonical_uri`` 算身份，同一身份的多种写法进同一个列表（不再
          ``setdefault`` 先到者胜出）；算不出身份的图键只能按字面命中。
        - 其他图键（TB: / REPORT: / addr_id 形态等）只按字面：addr_id 形态的图键若由旧构建器用正则归一得到，
          不能当作可信身份（design §10.2、§16 Q6）。
        """
        from app.services.acnr.catalog import get_catalog

        catalog = get_catalog()
        # 版本含图键数：启动后注入的边（workpaper_trace_stale_integration）新增图键时重建
        version = f"{getattr(catalog, 'registry_version', '') or id(catalog)}#{len(self._graph)}"
        if self._identity_version == version:
            return self._identity_index
        index: dict[str, list[str]] = {}
        for key in self._graph:
            index.setdefault(key, []).append(key)
            if key.startswith("WP:"):
                ident = _identity_of(key, catalog).identity_key
                if ident and ident != key:
                    index.setdefault(ident, []).append(key)
        self._identity_index = index
        self._identity_version = version
        return index

    def _start_keys(self, source_uri: str) -> tuple[list[str], Any]:
        """写入口：输入 → (BFS 起点图键, 无法确定身份时的 CanonicalNode)。

        WP 写法 / addr_id 先算 identity_key 再查索引；identity_key 为空时不给起点并返回原因。
        身份算出但图中无此节点 → ([], None)（空影响，不是错误）。非 WP 域按字面、不加载目录。
        """
        node = _identity_of(source_uri)
        if node is None:
            return ([source_uri] if source_uri in self._graph else []), None
        if not node.identity_key:
            return [], node
        keys = list(self._ensure_identity_index().get(node.identity_key, []))
        if source_uri in self._graph and source_uri not in keys:
            keys.append(source_uri)
        return keys, None

    def reload_graph(self) -> None:
        """重新加载依赖图（用于图更新后刷新）。身份索引随之清空、下次使用时重建。"""
        with _load_lock:
            self._graph.clear()
            self._reverse_graph.clear()
            self._identity_index = {}
            self._identity_version = None
            self._loaded = False
            self._load_graph()

    # ─── BFS Traversal (Task 2.2) ────────────────────────────────────────

    def _bfs(self, start: str, max_depth: int = 5) -> list[str]:
        """BFS 遍历依赖图，返回受影响的下游 URI 列表。

        - visited 集合防环
        - max_depth 截断防止无限传播
        - 不包含 start 自身
        """
        if not self._graph:
            return []

        visited: set[str] = set()
        visited.add(start)
        queue: deque[tuple[str, int]] = deque()
        queue.append((start, 0))
        affected: list[str] = []

        while queue:
            current, depth = queue.popleft()
            if depth >= max_depth:
                continue
            neighbors = self._graph.get(current, [])
            for neighbor in neighbors:
                if neighbor not in visited:
                    visited.add(neighbor)
                    affected.append(neighbor)
                    queue.append((neighbor, depth + 1))

        return affected

    def _bfs_many(self, starts: list[str], max_depth: int = 5) -> list[str]:
        """多起点 BFS（同一身份的多种写法）：起点自身都不计入结果。"""
        if len(starts) == 1:
            return self._bfs(starts[0], max_depth=max_depth)
        affected: list[str] = []
        seen: set[str] = set(starts)
        for start in starts:
            for uri in self._bfs(start, max_depth=max_depth):
                if uri not in seen:
                    seen.add(uri)
                    affected.append(uri)
        return affected

    @staticmethod
    def _unresolved_response(node: Any) -> dict[str, Any]:
        return {
            "affected": [],
            "total": 0,
            "degraded": False,
            "unresolved_code": node.unresolved_code,
            "unresolved_reason": node.unresolved_reason,
        }

    # ─── Mark Stale by URI (Task 2.3) ────────────────────────────────────

    async def _mark_stale_by_uri(
        self,
        uris: list[str],
        project_id: UUID | str,
        year: int,
        *,
        source_uri: str | None = None,
        strict: bool = False,
    ) -> dict[str, Any]:
        """按 URI 前缀分发写 DB：

        - WP:* → UPDATE working_paper SET prefill_stale=true WHERE wp_code=...
        - REPORT:* → UPDATE financial_report SET is_stale=true WHERE ...
        - NOTE:* → 经 ``stale_state.mark_note_stale`` 按章节写入
        - DELIVERABLE:{word_export_task_id}:{section_code} → UPDATE deliverable_section_state SET is_stale=true
        """
        pid = str(project_id)
        counts: dict[str, int] = {"wp": 0, "report": 0, "note": 0, "deliverable": 0}
        from app.services.stale_state import StaleSource, mark_note_stale

        source_prefix = str(source_uri or "").split(":", 1)[0].upper()
        note_source = {
            "TB": StaleSource.TRIAL_BALANCE,
            "ADJ": StaleSource.ADJUSTMENT,
            "REPORT": StaleSource.REPORT,
            "WP": StaleSource.WORKPAPER_SYNC,
            "NOTE": StaleSource.LINKAGE_PROPAGATION,
        }.get(source_prefix, StaleSource.LINKAGE_PROPAGATION)

        # Group URIs by module prefix
        wp_codes: list[str] = []
        note_codes: list[str] = []
        # DELIVERABLE:{word_export_task_id}:{section_code}
        deliverable_codes: list[tuple[str, str]] = []

        # REPORT:{行次}:{准则}:{报表类型}：同一行次在不同准则下是不同项目（listed 的 BS-042 ≠ soe 的 BS-042），
        # 写库前按本项目准则 / 报表类型过滤，见 _report_targets
        report_uris: list[str] = []

        for uri in uris:
            parts = uri.split(":", 2)
            module = parts[0].upper() if parts else ""
            code = parts[1] if len(parts) > 1 else ""
            if module == "WP" and code:
                wp_codes.append(code)
            elif module == "REPORT" and code:
                report_uris.append(uri)
            elif module == "NOTE" and code:
                note_codes.append(code)
            elif module == "DELIVERABLE" and code:
                section_code = parts[2] if len(parts) > 2 else ""
                if section_code:
                    deliverable_codes.append((code, section_code))

        async with async_session_factory() as session:
            try:
                # 项目级底稿无年度列：必须在本次实际写事务内锁定并重读项目。
                if wp_codes:
                    import sqlalchemy as sa
                    from app.models.workpaper_models import WorkingPaper, WpIndex
                    from app.services.formula_settings.project_year_guard import matches_project_year

                    if not await matches_project_year(session, project_id, year, lock=True):
                        raise RuntimeError("项目审计年度已变化或项目不可写，未执行项目级依赖图写入")
                    project_uuid = UUID(pid)
                    idx = sa.select(WpIndex.id).where(
                        WpIndex.project_id == project_uuid,
                        WpIndex.wp_code.in_(wp_codes), WpIndex.is_deleted == sa.false())
                    result = await session.execute(sa.update(WorkingPaper).where(
                        WorkingPaper.project_id == project_uuid,
                        WorkingPaper.wp_index_id.in_(idx), WorkingPaper.is_deleted == sa.false(),
                    ).values(prefill_stale=True).execution_options(synchronize_session=False))
                    counts["wp"] = result.rowcount or 0

                # Mark reports stale（只标本项目准则下的行次；带报表类型的按 行次 + 类型 精确命中）
                if report_uris:
                    standard = await _project_report_standard(session, project_id)
                    report_codes, report_pairs = _report_targets(report_uris, standard)
                    total_report = 0
                    if report_codes:
                        result = await session.execute(
                            text(
                                "UPDATE financial_report SET is_stale = true "
                                "WHERE project_id = :pid AND year = :year "
                                "AND row_code = ANY(:codes)"
                            ),
                            {"pid": pid, "year": year, "codes": report_codes},
                        )
                        total_report += result.rowcount or 0
                    for report_type, codes in sorted(report_pairs.items()):
                        result = await session.execute(
                            text(
                                "UPDATE financial_report SET is_stale = true "
                                "WHERE project_id = :pid AND year = :year "
                                "AND CAST(report_type AS TEXT) = :rtype AND row_code = ANY(:codes)"
                            ),
                            {"pid": pid, "year": year, "rtype": report_type, "codes": sorted(codes)},
                        )
                        total_report += result.rowcount or 0
                    counts["report"] = total_report

                # Mark notes stale through the single DisclosureNote state entry point.
                if note_codes:
                    counts["note"] = await mark_note_stale(
                        session,
                        project_id,
                        source=note_source,
                        sections=note_codes,
                        year=year,
                    )

                # Mark deliverable sections stale (deliverable_section_state)
                if deliverable_codes:
                    total_deliverable = 0
                    for wid, sc in deliverable_codes:
                        res = await session.execute(
                            text(
                                "UPDATE deliverable_section_state SET is_stale = true "
                                "WHERE word_export_task_id = :wid "
                                "AND section_code = :sc "
                                "AND is_stale = false"
                            ),
                            {"wid": wid, "sc": sc},
                        )
                        total_deliverable += res.rowcount or 0
                    counts["deliverable"] = total_deliverable

                await session.commit()
                logger.info(
                    "[StalePropagation] Marked stale: wp=%d report=%d note=%d deliverable=%d (project=%s)",
                    counts["wp"],
                    counts["report"],
                    counts["note"],
                    counts["deliverable"],
                    pid,
                )
            except Exception as e:
                await session.rollback()
                logger.warning("[StalePropagation] _mark_stale_by_uri failed: %s", e)
                if strict:
                    raise
                # 整个事务已回滚，不能把失败前累计的 rowcount 当成成功。
                return {**dict.fromkeys(counts, 0), "error": str(e)}

        return counts

    # ─── SSE Notify Frontend (Task 2.4 + Sprint 4 Task 4.6) ─────────────────────

    async def _notify_frontend(
        self, project_id: UUID | str, affected_uris: list[str]
    ) -> None:
        """SSE 推送 linkage:stale-changed 事件给前端。

        事件格式：
        {
            "event_type": "LINKAGE_STALE_CHANGED",
            "project_id": "...",
            "extra": {
                "linkage_event": "stale-changed",
                "affected_uris": [...],
                "total_affected": N,
                "affected_modules": ["WP", "REPORT", "NOTE"]
            }
        }
        """
        try:
            from app.models.audit_platform_schemas import EventPayload, EventType
            from app.services.event_bus import event_bus

            # 提取受影响的模块列表
            affected_modules = list(set(
                uri.split(":")[0].upper()
                for uri in affected_uris
                if ":" in uri
            ))

            await event_bus.publish_immediate(
                EventPayload(
                    event_type=EventType.LINKAGE_STALE_CHANGED,
                    project_id=str(project_id),
                    extra={
                        "linkage_event": "stale-changed",
                        "affected_uris": affected_uris[:50],  # 限制 payload 大小
                        "total_affected": len(affected_uris),
                        "affected_modules": affected_modules,
                    },
                )
            )
        except Exception as e:
            logger.warning("[StalePropagation] _notify_frontend failed: %s", e)

    # ─── Audit Log ────────────────────────────────────────────────────────

    async def _write_audit_log(
        self,
        source_uri: str,
        affected_uris: list[str],
        project_id: UUID | str,
        duration_ms: int = 0,
    ) -> None:
        """写入传播审计日志到 linkage_audit_log 表。

        2026-11-25 由裸 SQL 改 ORM（`LinkageAuditLog`）——三层一致：表由 V278
        迁移持有、模型在 `app.models.rescued_runtime_tables`、本处走 ORM 写入。
        `id` / `created_at` 由 DB server_default 生成（模型已声明），写入方不传。
        """
        from app.models.rescued_runtime_tables import LinkageAuditLog

        try:
            async with async_session_factory() as session:
                session.add(LinkageAuditLog(
                    source_uri=source_uri,
                    affected_count=len(affected_uris),
                    duration_ms=duration_ms,
                    # ORM 列是 UUID 类型：字符串 id 也能绑，但统一走 uuid.UUID 更安全
                    project_id=_coerce_uuid(project_id),
                ))
                await session.commit()
        except Exception as e:
            # 审计日志写入失败不应阻断主流程
            logger.warning(
                "[StalePropagation-Audit] Failed to write audit log: %s (source=%s affected=%d)",
                e,
                source_uri,
                len(affected_uris),
            )

    # ─── Degraded Fallback (Task 2.6) ────────────────────────────────────

    async def _fallback_mark_stale(self, project_id: UUID | str) -> dict[str, Any]:
        """降级模式：跳过 BFS，回退到 event_handlers 粗粒度 mark_stale。"""
        logger.warning(
            "[StalePropagation] Degraded mode: fallback to bulk mark_stale for project=%s",
            project_id,
        )
        try:
            async with async_session_factory() as session:
                from app.services.prefill_engine import mark_stale
                count = await mark_stale(session, str(project_id))
                await session.commit()
                return {"degraded": True, "affected": [], "total": count}
        except Exception as e:
            logger.warning("[StalePropagation] Fallback mark_stale failed: %s", e)
            return {"degraded": True, "affected": [], "total": 0, "error": str(e)}

    # ─── Unified Entry Point (Task 2.5) ──────────────────────────────────

    async def on_change(
        self, source_uri: str, project_id: UUID | str, year: int, *, strict: bool = False,
        skip_modules: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        """统一入口：变更 → BFS → 写 DB → SSE 推送。

        Parameters
        ----------
        source_uri : str
            变更源 URI（T21：起点只按精确身份，见 ``_start_keys``）：
            - ``WP:{wp_code}:{表名/别名/编码}:{A1 或标签}`` → 经 exact_identity 算 identity_key 后查图
            - addr_id ``{wp_code}/{sheet_code}/{cell}`` → 同上
            - 非 WP 域（REPORT:/TB:/NOTE: 等）→ 按字面
            身份算不出时不写库，返回 ``unresolved_code`` / ``unresolved_reason``。
        project_id : UUID | str
            项目 ID
        year : int
            冻结审计年度；strict=True 时必须为大于 2000 的整数。
        strict : bool
            耐久传播显式开启：拒绝无年度降级，写事务失败上抛，失败不发送成功通知或审计。
            默认兼容模式在写入回滚后返回 degraded/error，不把回滚前计数当成成功。
        skip_modules : frozenset[str]
            不标过期的目标模块（``REPORT`` / ``WP`` / ``NOTE`` / ``DELIVERABLE``）。报表重算后发的
            ``REPORT_ROW_CHANGED`` 传 ``{"REPORT"}``：报表行之间的依赖在同一次重算里已按拓扑顺序算完，
            再标过期会让刚算好的行立刻变回过期（出具门禁永远过不去）。

        Returns
        -------
        affected/total 为图命中范围，不代表数据库写入数量；有影响且写入成功时，
        written 返回四类实际事务计数，marked 为其合计。空影响与身份未解析沿用原回执。
        """
        if strict and (type(year) is not int or year <= 2000):
            raise ValueError("严格依赖图传播需要冻结审计年度")
        # 严格执行自身拒绝无年度 fallback，预览正常也不能替代本次检查。
        if self._degraded:
            self._load_graph()
            if self._degraded:
                if strict:
                    raise RuntimeError("依赖图不可用，未执行不限定年度的降级写入")
                return await self._fallback_mark_stale(project_id)

        start_time = time.time()

        # 起点只按精确身份（T21 / 需求 9.3）：算不出身份不写库、返回原因
        start_keys, unresolved = self._start_keys(source_uri)
        if unresolved is not None:
            logger.info("[StalePropagation] 起点无法确定身份，不写 stale：%s（%s）",
                        source_uri, unresolved.unresolved_code)
            from app.services.acnr.metrics import get_acnr_metrics

            get_acnr_metrics().record_stale_start_unresolved(unresolved.unresolved_code)  # T26
            return self._unresolved_response(unresolved)

        # BFS 遍历
        affected_uris = self._bfs_many(start_keys, max_depth=5) if start_keys else []
        # skip_modules：调用方已在同一次运算里重算过的模块（如报表全量生成后的报表内部依赖），不再标过期
        if skip_modules:
            skip = {m.upper() for m in skip_modules}
            affected_uris = [u for u in affected_uris if u.split(":", 1)[0].upper() not in skip]

        if not affected_uris:
            return {"affected": [], "total": 0, "degraded": False}

        # 图命中数量不代表数据库写入成功；严格调用必须消费实际事务结果。
        kwargs = {"strict": True} if strict else {}
        written = await self._mark_stale_by_uri(
            affected_uris, project_id, year, source_uri=source_uri, **kwargs,
        )
        keys = ("wp", "report", "note", "deliverable")
        valid = (isinstance(written, dict) and not written.get("error")
                 and all(type(written.get(k)) is int and written[k] >= 0 for k in keys))
        if not valid:
            message = (written.get("error") if isinstance(written, dict) else None) or "依赖图未返回有效写入结果"
            if strict:
                raise RuntimeError(message)
            return {"affected": affected_uris, "total": len(affected_uris),
                    "degraded": True, "error": message, "written": written}

        # SSE 推送前端（仅在 stale 事务成功之后）
        await self._notify_frontend(project_id, affected_uris)

        # 审计日志
        duration_ms = int((time.time() - start_time) * 1000)
        await self._write_audit_log(source_uri, affected_uris, project_id, duration_ms)

        logger.info(
            "[StalePropagation] on_change completed: source=%s affected=%d duration=%dms",
            source_uri,
            len(affected_uris),
            duration_ms,
        )

        return {
            "affected": affected_uris,
            "total": len(affected_uris),
            "degraded": False,
            "written": written,
            "marked": sum(written[k] for k in keys),
            "duration_ms": duration_ms,
        }

    def preview_impact(self, source_uri: str, max_depth: int = 5) -> dict[str, Any]:
        """只读下游影响预览：只做 BFS，不写 DB、不推 SSE、不记审计。

        供 ``GET /api/linkage-bus/impact-by-addr`` 用——该端点原来是会写库的 GET
        （调 :meth:`on_change`），改为只读预览后不再有副作用（spec
        acnr-foundation-defect-closure D8 / 需求 10）。

        降级模式下尝试重载图；仍降级则返回空影响 + ``degraded=True``（不回退到
        粗粒度 mark_stale——那是写操作，只读预览不该触发）。
        """
        if self._degraded:
            self._load_graph()
            if self._degraded:
                return {"affected": [], "total": 0, "degraded": True}

        start_keys, unresolved = self._start_keys(source_uri)
        if unresolved is not None:
            return self._unresolved_response(unresolved)
        affected_uris = self._bfs_many(start_keys, max_depth=max_depth) if start_keys else []
        return {
            "affected": affected_uris,
            "total": len(affected_uris),
            "degraded": False,
        }

    @property
    def is_degraded(self) -> bool:
        """当前是否处于降级模式。"""
        return self._degraded

    @property
    def graph_size(self) -> int:
        """依赖图边数。"""
        return sum(len(v) for v in self._graph.values())


# ─── Module-level singleton ──────────────────────────────────────────────────

# 导入时不读图：第一次用到（on_change / is_degraded / 直接读 _graph）时才加载
stale_engine = StalePropagationEngine(defer_load=True)
