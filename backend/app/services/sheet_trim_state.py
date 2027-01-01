"""底稿表级裁剪状态（spec c-class-one-click-trim R4）：一张表 / 一个程序行此刻是否已裁、理由是什么。

判定 = 表级裁剪记录（``workpaper_sheet_trims``，C 类一键裁剪写入）∪ 粗裁（``procedure_instances`` 经
``TrimmedScope``：程序行裁掉了，它管的表也算裁掉）。两个出口都用它：
- render-config 带 ``trim_state=1`` 时给已裁页签标 ``trimmed`` / ``trim_reason``（:func:`annotate_render_sheets`）；
- 程序表渲染时把引用的底稿表全部已裁的程序行投影成「随底稿表裁剪」（:func:`project_program_trims`）。
只读；读取失败由调用方降级为「不标记」，不阻塞渲染。
"""
from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.procedure_models import ProcedureInstance, WorkpaperSheetTrim
from app.models.workpaper_models import WorkpaperSheetClassification
from app.services.c_class_trim_profile import (
    INDEX_KEY, Profile, is_sheet_code, load_profile, program_row_key, sheet_trim_key,
)
from app.services.procedure_row_trim_service import normalize_program_no
from app.services.procedure_scope_retention import TrimmedScope

#: 表级记录的来源：C 类一键裁剪（项目有这类有效记录 ⇒ 已裁剪内容默认隐藏，R4）
C_CLASS_SOURCE = "c_class_profile"
#: 程序表派生裁剪的理由前缀：撤销时据此识别哪些不适用是本功能投影出来的（用户自己裁的不动）
DERIVED_SHEET_PREFIX = "随底稿表裁剪："
DERIVED_ROW_PREFIX = "随 C 类一键裁剪："
DERIVED_PREFIXES = (DERIVED_SHEET_PREFIX, DERIVED_ROW_PREFIX)
#: 程序行状态为空 / 待执行时才投影（已开始编制的不改）
_PROJECTABLE_STATUSES = frozenset({"", "pending"})
#: 与前端 parseLinkedWorkpapers 同一组分隔符
_REF_SPLIT = re.compile(r"[/,;、，；\n\r]+")
logger = logging.getLogger(__name__)


async def load_active_sheet_trims(db: AsyncSession, project_id: UUID) -> dict[str, WorkpaperSheetTrim]:
    rows = (await db.execute(sa.select(WorkpaperSheetTrim).where(
        WorkpaperSheetTrim.project_id == project_id, WorkpaperSheetTrim.is_deleted == sa.false(),
    ))).scalars().all()
    return {r.trim_key: r for r in rows}


@dataclass(frozen=True)
class SheetTrimState:
    profile: Profile
    sheet_reasons: Mapping[str, str]              # 表级 / 程序行键 → 理由
    scope: TrimmedScope                            # 程序行真实状态
    row_reasons: Mapping[str, str] = field(default_factory=dict)  # 已裁程序行编码 → 理由
    c_class_active: bool = False                   # 有 C 类一键裁剪的有效记录

    def _probe(self, key: str) -> str:
        item = self.profile.items.get(key)
        return item.group[0] if item is not None and item.category == "subprogram" and item.group else key

    def reason(self, key: str | None) -> str | None:
        """已裁 ⇒ 理由（程序行覆盖的带「随程序行 X 裁剪：」前缀）；未裁 / 不可判定 ⇒ None。"""
        if not key:
            return None
        if key in self.sheet_reasons:
            return self.sheet_reasons[key] or "已裁剪"
        if not is_sheet_code(key):
            return None
        verdict = self.scope.decided_by(self._probe(key))
        if verdict is None or not verdict[1]:
            return None
        return f"随程序行 {verdict[0]} 裁剪：{self.row_reasons.get(verdict[0]) or '未填写理由'}"

    def is_trimmed(self, key: str | None) -> bool:
        return self.reason(key) is not None


async def load_sheet_trim_state(db: AsyncSession, project_id: UUID, profile: Profile | None = None) -> SheetTrimState:
    profile = profile or load_profile()
    trims = await load_active_sheet_trims(db, project_id)
    rows = (await db.execute(sa.select(
        sa.func.coalesce(ProcedureInstance.wp_code, ProcedureInstance.procedure_code),
        ProcedureInstance.status, ProcedureInstance.skip_reason,
    ).where(ProcedureInstance.project_id == project_id, ProcedureInstance.is_deleted == sa.false()))).all()
    scope = TrimmedScope.from_rows((r[0], r[1]) for r in rows)
    row_reasons = {str(r[0]).strip().upper(): (r[2] or "").strip() for r in rows if r[0]}
    return SheetTrimState(profile, {k: t.reason for k, t in trims.items()}, scope, row_reasons,
                          c_class_active=any(t.source == C_CLASS_SOURCE for t in trims.values()))


#: 同一请求（会话）内的读取缓存键：render-config 标记页签、整册里各程序表页签投影共用一份
STATE_CACHE_KEY = "c_class_sheet_trim_state"


async def try_load_sheet_trim_state(db: AsyncSession | None, project_id) -> SheetTrimState | None:
    """渲染用：读取放进保存点，失败（表未迁移、清单损坏等）只记 warning 返回 None，不污染外层事务。
    同一会话按项目只读一次；写表级记录的一方（C 类执行）负责清掉缓存。"""
    if db is None or not project_id:
        return None
    try:
        pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
        cache = db.info.setdefault(STATE_CACHE_KEY, {})
        if pid not in cache:
            async with db.begin_nested():
                cache[pid] = await load_sheet_trim_state(db, pid)
        return cache[pid]
    except Exception as exc:  # noqa: BLE001 — 显示增强，失败按「不标记」降级
        logger.warning("底稿表级裁剪状态读取失败，按未裁剪显示 project=%s: %s", project_id, exc)
        return None


async def annotate_render_result(db: AsyncSession, result: dict) -> int:
    """render-config ``trim_state=1``：按响应里的项目给已裁页签加标记（原地），顶层 ``c_class_trim_active``
    说明项目有没有生效的 C 类一键裁剪（前端据此决定已裁内容是否默认隐藏）；返回标记张数。"""
    sheets = result.get("sheets") if isinstance(result, dict) else None
    if not sheets:
        return 0
    state = await try_load_sheet_trim_state(db, result.get("project_id"))
    if state is None:
        return 0
    result["c_class_trim_active"] = state.c_class_active
    return annotate_render_sheets(state, sheets)


def annotate_render_sheets(state: SheetTrimState, sheets: list[dict]) -> int:
    """给已裁的页签加 ``trimmed: true`` 与 ``trim_reason``（原地，未裁的不加字段）；返回标记张数。"""
    marked = 0
    for sheet in sheets:
        reason = state.reason(sheet_trim_key(sheet.get("sheet_name")))
        if reason:
            sheet["trimmed"] = True
            sheet["trim_reason"] = reason
            marked += 1
    return marked


def parse_ref_codes(text: str | None) -> list[str]:
    """程序行「关联底稿」文本 → 编码列表（去空白、转大写、去重保序；``A 1-1`` → ``A1-1``）。"""
    codes: list[str] = []
    for part in _REF_SPLIT.split(str(text or "")):
        token = re.sub(r"\s+", "", part).upper()
        if token and token not in codes:
            codes.append(token)
    return codes


def _derived_reason(state: SheetTrimState, row: dict, table: str) -> str | None:
    no = normalize_program_no(row.get("program_no"))  # 6 / 6.0 / "6" 同一行
    if table and no.isdigit():
        key = program_row_key(table, int(no))
        if key in state.sheet_reasons:
            item = state.profile.items.get(key)
            return DERIVED_ROW_PREFIX + ((item.note if item else "") or "专项程序")
    refs = parse_ref_codes(row.get("linked_workpapers"))
    # 只认清单里的表编码：引用了 T1、A1-15、科目码等清单外编码的程序行不派生（无从判断）
    if not refs or any(not is_sheet_code(r) or r not in state.profile.items for r in refs):
        return None
    return DERIVED_SHEET_PREFIX + "、".join(refs) if all(state.is_trimmed(r) for r in refs) else None


def project_program_trims(state: SheetTrimState, programs: list[dict], table_code: str) -> bool:
    """程序表投影（原地，返回是否改动）。

    - 引用的底稿表全部已裁、或程序行本身在 C 类清单里被裁（``K8A#6``），且行状态为空 / 待执行 ⇒
      ``not_applicable`` + 带前缀的理由；已开始编制的行不改。
    - 状态是本功能投影出来的不适用（理由带前缀）而条件已不成立 ⇒ 回到 ``pending``、去掉理由（撤销复原）。
    控制台保存会把投影后的状态写进页面数据，所以撤销必须靠第二条规则复原。
    """
    table = str(table_code or "").strip()  # program_row_key 统一大写
    changed = False
    for row in programs:
        status = str(row.get("status") or "").strip()
        current = str(row.get("trim_reason") or "")
        derived = _derived_reason(state, row, table)
        if derived and status in _PROJECTABLE_STATUSES:
            row["status"], row["trim_reason"] = "not_applicable", derived
            changed = True
        elif status == "not_applicable" and current.startswith(DERIVED_PREFIXES):
            if derived is None:
                row["status"] = "pending"
                row.pop("trim_reason", None)
                changed = True
            elif derived != current:
                row["trim_reason"] = derived
                changed = True
    return changed


# ---------------------------------------------------------------------------
# 整张底稿是否已裁（spec trim-refresh-sampling-defect-closure R1）
# ---------------------------------------------------------------------------
#
# 表级裁剪键是模板页签编码，底稿索引编码来自 wp_account_mapping，两套同号不同义：页签 D2-6 是
# 「关联方及交易检查表」，底稿 D2-6 是「D2-6至D2-13」整册（打开后 12 张页签）。所以整张底稿只在两种
# 情况下算已裁：程序行粗裁裁掉了它；或它打开后显示的页签（与 render-config 同源的模板级分类表，按
# 编码候选取第一个有记录的编码）全部已裁。含审定表、附注等锁定页签的整册永远不会被判为已裁。

#: 分类表的进程内缓存：(行数, 最大更新时间) → 编码 → 页签键
_WORKBOOK_CACHE: dict[str, object] = {"sig": None, "map": {}}
WORKPAPER_JUDGE_CACHE_KEY = "workpaper_trim_judge"


async def load_workbook_sheet_keys(db: AsyncSession) -> Mapping[str, frozenset[str]]:
    """底稿编码 → 打开后显示的页签键（去掉底稿目录与旧页签）。分类表有记录但没有可判定页签的编码映射到空集。"""
    cls = WorkpaperSheetClassification
    sig = tuple((await db.execute(sa.select(sa.func.count(cls.id), sa.func.max(cls.updated_at)))).one())
    if _WORKBOOK_CACHE["sig"] == sig:
        return _WORKBOOK_CACHE["map"]  # type: ignore[return-value]
    keys: dict[str, set[str]] = {}
    for code, name in (await db.execute(sa.select(cls.wp_code, cls.sheet_name))).all():
        norm = str(code or "").strip().upper()
        if not norm:
            continue
        bucket = keys.setdefault(norm, set())
        key = sheet_trim_key(name)
        if key and key != INDEX_KEY:
            bucket.add(key)
    frozen = {code: frozenset(v) for code, v in keys.items()}
    _WORKBOOK_CACHE.update(sig=sig, map=frozen)
    return frozen


@dataclass(frozen=True)
class WorkpaperTrimJudge:
    """一个项目的整张底稿裁剪判定（看板、逾期、经理看板、列表、委派、QC、归档、导出包共用）。"""

    state: SheetTrimState
    workbooks: Mapping[str, frozenset[str]]

    def sheet_keys(self, wp_code: str | None) -> frozenset[str]:
        """底稿编码 → 打开后显示的页签键集合。

        优先从分类表（``workbooks``）查；分类表无记录时（底稿从未被打开过），
        从 C 类裁剪清单（``Profile``）按科目聚合该科目的全部 sheet 键作为兜底，
        确保未打开过的底稿也能被正确判定是否整张已裁。
        """
        from app.services.wp_classification_service import WpClassificationService

        code = str(wp_code or "").strip().upper()
        for candidate in WpClassificationService._build_wp_code_candidates(code) if code else ():
            if candidate in self.workbooks:
                return self.workbooks[candidate]
        # 兜底：从清单 Profile 按科目聚合 sheet 键
        return self._profile_sheet_keys(code) if code else frozenset()

    def _profile_sheet_keys(self, wp_code: str) -> frozenset[str]:
        """从 C 类裁剪清单按科目编码聚合页签键（不含程序行、不含锁定类型）。"""
        profile = self.state.profile
        keys: set[str] = set()
        for item in profile.items.values():
            if item.kind == "sheet" and item.account == wp_code and not item.locked:
                keys.add(item.key)
        return frozenset(keys)

    def reason(self, wp_code: str | None) -> str | None:
        """已整张裁掉 ⇒ 理由；否则 None。"""
        code = str(wp_code or "").strip().upper()
        if not code:
            return None
        verdict = self.state.scope.decided_by(code)
        if verdict is not None and verdict[1]:
            return f"随程序行 {verdict[0]} 裁剪：{self.state.row_reasons.get(verdict[0]) or '未填写理由'}"
        keys = sorted(self.sheet_keys(code))
        if not keys:
            return None
        reasons = [self.state.reason(k) for k in keys]
        if not all(reasons):
            return None
        return reasons[0] if len(keys) == 1 else f"所含 {len(keys)} 张表均已裁剪：{reasons[0]}"

    def is_trimmed(self, wp_code: str | None) -> bool:
        return self.reason(wp_code) is not None


async def load_workpaper_trim_judge(db: AsyncSession, project_id: UUID) -> WorkpaperTrimJudge:
    """读整张底稿裁剪判定；读取失败抛错（委派等 fail-closed 入口直接用，显示类入口用 :func:`try_load_workpaper_trim_judge`）。"""
    pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
    cache = db.info.setdefault(WORKPAPER_JUDGE_CACHE_KEY, {})
    if pid not in cache:
        async with db.begin_nested():
            cache[pid] = WorkpaperTrimJudge(await load_sheet_trim_state(db, pid), await load_workbook_sheet_keys(db))
    return cache[pid]


async def try_load_workpaper_trim_judge(db: AsyncSession | None, project_id) -> WorkpaperTrimJudge | None:
    """显示类入口：读取失败只记 warning 返回 None（按未裁剪显示）。"""
    if db is None or not project_id:
        return None
    try:
        return await load_workpaper_trim_judge(db, project_id)
    except Exception as exc:  # noqa: BLE001 — 显示增强，失败按「不标记」降级
        logger.warning("整张底稿裁剪判定读取失败，按未裁剪显示 project=%s: %s", project_id, exc)
        return None


async def trimmed_workpaper_ids(db: AsyncSession, project_id, wp_ids=None, *, strict: bool = False) -> dict[str, str]:
    """本项目整张已裁剪的底稿：``working_paper.id``（字符串）→ 理由；``wp_ids`` 给定时只看这些。

    QC 汇总、归档完整性、导出包共用（spec trim-refresh-sampling-defect-closure R8）。
    ``strict=False`` 读不到判定返回空（按未裁剪处理，不少报未签字 / 不少导出）；``strict=True`` 抛错。
    """
    from app.models.workpaper_models import WorkingPaper, WpIndex

    judge = await (load_workpaper_trim_judge if strict else try_load_workpaper_trim_judge)(db, project_id)
    if judge is None:
        return {}
    pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
    stmt = sa.select(WorkingPaper.id, WpIndex.wp_code).join(WpIndex, WorkingPaper.wp_index_id == WpIndex.id).where(
        WorkingPaper.project_id == pid, WorkingPaper.is_deleted == sa.false(), WpIndex.is_deleted == sa.false())
    if wp_ids is not None:
        ids = []
        for raw in wp_ids:
            try:
                ids.append(UUID(str(raw)))
            except ValueError:
                continue
        if not ids:
            return {}
        stmt = stmt.where(WorkingPaper.id.in_(ids))
    out: dict[str, str] = {}
    for wp_id, code in (await db.execute(stmt)).all():
        if reason := judge.reason(code):
            out[str(wp_id)] = reason
    return out


def reset_workbook_cache() -> None:
    """测试用：换库后清掉分类表缓存。"""
    _WORKBOOK_CACHE.update(sig=None, map={})


def clear_trim_caches(db: AsyncSession) -> None:
    """写裁剪记录 / 程序行状态的一方调用：同一会话里之后的判定按新记录。"""
    db.info.pop(STATE_CACHE_KEY, None)
    db.info.pop(WORKPAPER_JUDGE_CACHE_KEY, None)


# ---------------------------------------------------------------------------
# 底稿工作台列表用：按 wp_code 给行打已裁标记（看板 _trimmed_predicate 同一口径的行级版）
# ---------------------------------------------------------------------------

async def annotate_wp_code_rows(db: AsyncSession, project_id, rows: list[dict],
                                code_field: str = "wp_code") -> int:
    """原地给 ``rows`` 里每个 dict 加 ``trimmed`` / ``trim_reason``（整张底稿已被裁掉的）。

    判定与看板统计（``wp_progress_service._trimmed_predicate``）同一实现 :class:`WorkpaperTrimJudge`。
    读取失败不打标（fail-open，列表不因统计增强整体 500）。返回打标行数。
    """
    try:
        judge = await try_load_workpaper_trim_judge(db, project_id)
    except Exception:  # noqa: BLE001 — 统计增强不拖垮列表
        return 0
    if judge is None:
        return 0
    marked = 0
    for row in rows:
        code = str(row.get(code_field) or "").strip().upper()
        if not code:
            continue
        reason = judge.reason(code)
        if reason:
            row["trimmed"] = True
            row["trim_reason"] = reason
            marked += 1
        else:
            row["trimmed"] = False
    return marked
