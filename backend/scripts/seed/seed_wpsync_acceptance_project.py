"""底稿双向同步第一期验收用【测试】项目（幂等；spec workpaper-sync-phase1-bidirectional-acceptance 任务 3 / R1.1）。

做什么：
- 读入口清单（默认 ``backend/data/workpaper_sync_phase1_entries.json``，分组 nominal_bidirectional / t1_pending）；
- 逐入口定底稿编码：①``workpaper_sync_entry_wp_code_adjudication.json`` 的裁决 ``wp_codes``（目标解析的唯一
  reviewed 真源）；②裁决表没有该入口时，取该入口 provider 冻结的 ``TEMPLATE_RELATIVE_PATH`` 文件名前缀（裁决表
  ``basis_rule`` 写明的同一真源）；③仍没有才退回 manifest ``wp_match.wp_code_patterns``（启发式，常产 K4O 这类
  幻影码，模板查不到会如实列为缺失）；
- 按名字找（或新建）项目：走 ``project_wizard_service.create_project``（向导同一校验链）；
- 用平台「按模板集生成底稿」同一实现 ``TemplateEngine.generate_project_workpapers_detailed(selected_codes=…)``
  生成所需编码的并集；已存在的跳过；模板目录里找不到的编码不生成（否则会建空白册冒充模板），单列缺失；
- 输出「入口 → 底稿 id」对照 JSON，供发布 / 预检 / 往返脚本读取。

不做什么：不改任何其他项目；建项不外推集团关系、不重算本年度派生链接（本项目没有上级 / 最终控制方，
重算只会去动别的项目）；不建团队委派 —— 同步工具的目标可见性只看
``projection_target_resolution.TARGET_VISIBILITY_SQL``（底稿 / 项目 / 索引三层未删除），脚本末尾按它核对。

用法（仓库根目录）::

    .venv\\Scripts\\python.exe backend/scripts/seed/seed_wpsync_acceptance_project.py --check
    .venv\\Scripts\\python.exe backend/scripts/seed/seed_wpsync_acceptance_project.py --apply

``--check`` 只读，打印要建什么；有待建内容时退出码 2，完整时 0（此时刷新输出 JSON）。``--apply`` 全部写入
在同一事务，结尾提交一次；任何异常回滚并删掉本次落的底稿文件。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence
from uuid import UUID

ROOT = Path(__file__).resolve().parent.parent.parent  # backend/
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
REPO_ROOT = ROOT.parent

import sqlalchemy as sa  # noqa: E402

DEFAULT_ENTRIES_FILE = ROOT / "data" / "workpaper_sync_phase1_entries.json"
ADJUDICATION_FILE = ROOT / "data" / "workpaper_sync_entry_wp_code_adjudication.json"
MANIFEST_FILE = ROOT / "data" / "workpaper_sync_entry_manifest.json"
DEFAULT_OUTPUT = REPO_ROOT / "tmp_wpsync_phase1" / "acceptance_project.json"
DEFAULT_TEMPLATE_SET_NAME = "标准年审"
OUTPUT_SCHEMA = "wpsync-acceptance-project:v1"

#: 企业代码前 17 位（稳定业务键，切勿改：改了重复运行会撞名字幂等之外的唯一索引）；第 18 位按国标校验码现算
COMPANY_CODE_BASE17 = "9150000WPYNCAC025"

#: 与真实单体国企项目（重庆和平药房_2025）一致的建项参数
PROJECT_DEFAULTS: Mapping[str, Any] = {
    "project_type": "annual",
    "accounting_standard": "enterprise",
    "template_type": "soe",
    "report_scope": "standalone",
    "company_subtype": "type_c",
    "business_category": "C",
    "scenario": "normal",
}

#: 文件名前缀算编码时只认规整编码（K4 / B60-1 / M10 / F3A）；「D2-6至D2-13」这类区间命名不猜
_TEMPLATE_CODE_RE = re.compile(r"^[A-Z]\d+[A-Z]?(?:-\d+)*$")


# ═══════════════════════════════════════════════════════════════════════════
# 纯函数（单测覆盖）
# ═══════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class EntryCodes:
    """一个入口要的底稿编码与其来源。``source``：adjudication / contract_template_path / manifest_heuristic / unresolved。"""

    entry_id: str
    group: str
    wp_codes: tuple[str, ...]
    source: str
    note: str | None = None


@dataclass
class GenerationPlanView:
    """只读计划：所需编码并集、已存在、要新建，以及不能生成的编码与原因。"""

    needed_codes: list[str]
    existing_codes: list[str]
    to_create: list[str]
    missing: dict[str, str] = field(default_factory=dict)

    @property
    def nothing_to_create(self) -> bool:
        return not self.to_create


def load_entry_list(doc: Mapping[str, Any]) -> list[tuple[str, str]]:
    """入口清单 → ``[(分组, entry_id)]``，按文件顺序、同一入口只留第一次出现的分组。"""
    groups = doc.get("groups")
    if not isinstance(groups, Mapping) or not groups:
        raise ValueError("入口清单缺 groups")
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for group, ids in groups.items():
        for raw in ids or ():
            entry_id = str(raw).strip()
            if entry_id and entry_id not in seen:
                seen.add(entry_id)
                out.append((str(group), entry_id))
    if not out:
        raise ValueError("入口清单为空")
    return out


def split_project_name(name: str) -> tuple[str, int]:
    """项目名 = ``{客户名}_{年度}``（与 ``project_wizard_service._sync_basic_info_to_project`` 同式）。"""
    match = re.fullmatch(r"(.+)_(\d{4})", (name or "").strip())
    if match is None:
        raise ValueError(f"项目名 {name!r} 不是「客户名_年度」形式")
    client_name, year = match.group(1), int(match.group(2))
    if not client_name.startswith("【测试】"):
        raise ValueError(f"项目名 {name!r} 必须以「【测试】」开头（本脚本只建测试项目）")
    return client_name, year


def adjudication_by_entry(doc: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for row in doc.get("adjudications") or ():
        entry_id = str(row.get("entry_id") or "").strip()
        if not entry_id:
            continue
        if entry_id in out:
            raise ValueError(f"裁决表里 {entry_id!r} 出现多次")
        out[entry_id] = row
    return out


def manifest_patterns_by_entry(doc: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    for entry in doc.get("entries") or ():
        entry_id = str(entry.get("entry_id") or "").strip()
        patterns = (entry.get("wp_match") or {}).get("wp_code_patterns") or ()
        if entry_id:
            out[entry_id] = tuple(str(p).strip() for p in patterns if str(p).strip())
    return out


def template_path_code(relative_path: str | None) -> str | None:
    """``K/K4 其他流动负债.xlsx`` → ``K4``；区间命名或不规整的返回 None（不猜）。"""
    if not relative_path:
        return None
    name = str(relative_path).replace("\\", "/").rsplit("/", 1)[-1]
    head = name.split()[0] if name.split() else ""
    return head if _TEMPLATE_CODE_RE.fullmatch(head) else None


def _dedupe(codes: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(c for c in codes if c))


def resolve_entry_codes(
    entry_id: str,
    group: str,
    *,
    adjudication: Mapping[str, Mapping[str, Any]],
    template_paths: Mapping[str, str],
    manifest_patterns: Mapping[str, Sequence[str]],
) -> EntryCodes:
    """按「裁决表 → provider 冻结模板路径前缀 → manifest 启发式」定入口的底稿编码。"""
    verdict = adjudication.get(entry_id)
    if verdict is not None:
        if verdict.get("resolvable_for_provisioning") is False:
            reason = verdict.get("not_provisionable_reason") or "裁决为不可定位宿主底稿（未写明原因）"
            return EntryCodes(entry_id, group, (), "adjudication", f"裁决不可定位：{reason}")
        codes = _dedupe(str(c).strip() for c in verdict.get("wp_codes") or ())
        if codes:
            return EntryCodes(entry_id, group, codes, "adjudication")
    code = template_path_code(template_paths.get(entry_id))
    if code:
        note = "裁决表没有该入口，按 provider 冻结模板路径前缀定码（裁决表 basis_rule 同一真源）"
        return EntryCodes(entry_id, group, (code,), "contract_template_path", note)
    patterns = _dedupe(manifest_patterns.get(entry_id) or ())
    if patterns:
        return EntryCodes(entry_id, group, patterns, "manifest_heuristic", "裁决表与模板路径都定不了码，用 manifest 启发式")
    return EntryCodes(entry_id, group, (), "unresolved", "裁决表 / 模板路径 / manifest 都没有编码")


def build_generation_plan(
    entries: Sequence[EntryCodes],
    *,
    index_states: Mapping[str, bool],
    trimmed_codes: Iterable[str] = (),
    template_set_codes: Iterable[str],
    has_template: Callable[[str], bool],
) -> GenerationPlanView:
    """所需编码并集 → 已存在 / 要新建 / 不能生成（含原因）。

    ``index_states``：本项目已有 ``wp_index`` 行的 ``{编码: 是否已软删}``（与 ``plan_generation`` 同口径；
    同码唯一索引不含 is_deleted，软删的只能从回收站恢复）。
    """
    needed = list(dict.fromkeys(code for e in entries for code in e.wp_codes))
    trimmed = set(trimmed_codes)
    in_set = set(template_set_codes)
    existing: list[str] = []
    to_create: list[str] = []
    missing: dict[str, str] = {}
    for code in needed:
        state = index_states.get(code)
        if state is False:
            existing.append(code)
        elif state is True:
            missing[code] = "底稿在回收站中（同码只能恢复，不能新建）"
        elif code in trimmed:
            missing[code] = "已在程序裁剪中标为不执行"
        elif code not in in_set:
            missing[code] = "不在模板集里"
        elif not has_template(code):
            missing[code] = "模板目录里找不到该编码的模板（不建空白册冒充）"
        else:
            to_create.append(code)
    return GenerationPlanView(needed, existing, to_create, missing)


def build_entry_report(
    entries: Sequence[EntryCodes],
    visible_by_code: Mapping[str, Sequence[str]],
    missing_reasons: Mapping[str, str],
) -> list[dict[str, Any]]:
    """逐入口：编码、可见底稿 id、缺失编码（缺失 = 没有任何满足可见性的底稿）。"""
    report: list[dict[str, Any]] = []
    for e in entries:
        workpapers = [
            {"wp_code": code, "wp_id": str(wp_id)} for code in e.wp_codes for wp_id in visible_by_code.get(code) or ()
        ]
        missing = [code for code in e.wp_codes if not visible_by_code.get(code)]
        item: dict[str, Any] = {
            "entry_id": e.entry_id,
            "group": e.group,
            "wp_codes": list(e.wp_codes),
            "wp_code_source": e.source,
            "workpapers": workpapers,
            "missing": missing,
        }
        if e.note:
            item["note"] = e.note
        if missing:
            item["missing_reasons"] = {code: missing_reasons.get(code, "无可见底稿") for code in missing}
        if not e.wp_codes:
            item["missing_reasons"] = {"*": e.note or "定不了编码"}
        report.append(item)
    return report


def company_code_with_check_digit(base17: str) -> str:
    """补第 18 位校验码；用平台自己的 ``validate_uscc`` 判定，不另写一份算法。"""
    from app.services.uscc_validator import USCC_CHARSET, validate_uscc

    for ch in USCC_CHARSET:
        if validate_uscc(base17 + ch)[0]:
            return base17 + ch
    raise ValueError(f"企业代码前缀 {base17!r} 算不出合法校验码")


# ═══════════════════════════════════════════════════════════════════════════
# 读文件 / 读库
# ═══════════════════════════════════════════════════════════════════════════


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_contract_template_paths(entry_ids: Iterable[str]) -> dict[str, str]:
    """裁决表缺失的入口：从交付登记表找 provider（白名单内）并读它冻结的 ``TEMPLATE_RELATIVE_PATH``。"""
    from app.services.workpaper_sync.adapters import registry as reg

    rows = {str(r.get("entry_id") or ""): r for r in reg.DELIVERED_PER_ENTRY_CONTRACTS}
    out: dict[str, str] = {}
    for entry_id in entry_ids:
        module_path = str((rows.get(entry_id) or {}).get("provider_module") or "")
        if module_path not in reg._ALLOWED_PROVIDER_MODULES:
            continue  # 与注册链同一纪律：不在白名单的模块不 import
        path = getattr(importlib.import_module(module_path), "TEMPLATE_RELATIVE_PATH", None)
        if path:
            out[entry_id] = str(path)
    return out


def resolve_all_entries(entries_doc: Mapping[str, Any]) -> list[EntryCodes]:
    entry_list = load_entry_list(entries_doc)
    adjudication = adjudication_by_entry(_read_json(ADJUDICATION_FILE))
    manifest = manifest_patterns_by_entry(_read_json(MANIFEST_FILE))
    lacking = [eid for _, eid in entry_list if eid not in adjudication]
    template_paths = load_contract_template_paths(lacking) if lacking else {}
    return [
        resolve_entry_codes(eid, group, adjudication=adjudication, template_paths=template_paths,
                            manifest_patterns=manifest)
        for group, eid in entry_list
    ]


def _register_models() -> None:
    """独立运行须先注册全部 ORM 模型（同 seed_note_text_batch_uat）：建项 flush 要解析 projects 的外键表。"""
    import pkgutil

    import app.models as models_pkg

    for info in pkgutil.walk_packages(models_pkg.__path__, prefix="app.models."):
        importlib.import_module(info.name)


async def _find_project(db, name: str):
    from app.models.core import Project

    rows = (await db.execute(sa.select(Project).where(
        Project.name == name, Project.is_deleted == sa.false()))).scalars().all()
    if len(rows) > 1:
        raise RuntimeError(f"未删除项目里有 {len(rows)} 个叫 {name!r}，无法确定复用哪一个")
    return rows[0] if rows else None


async def _company_code_owner(db, company_code: str, year: int, scope: str):
    from app.models.core import Project

    return (await db.execute(sa.select(Project.id, Project.name).where(
        Project.company_code == company_code, Project.audit_year == year,
        Project.report_scope == scope, Project.is_deleted == sa.false()))).first()


async def _template_set(db, name: str):
    from app.models.workpaper_models import WpTemplateSet

    rows = (await db.execute(sa.select(WpTemplateSet).where(
        WpTemplateSet.set_name == name, WpTemplateSet.is_deleted == sa.false()))).scalars().all()
    if len(rows) != 1:
        raise RuntimeError(f"模板集 {name!r} 未删除的有 {len(rows)} 个，需恰好 1 个")
    return rows[0]


async def _visible_workpapers(db, project_id: UUID, codes: Sequence[str]) -> dict[str, list[str]]:
    """按同步工具同一可见性（``TARGET_VISIBILITY_SQL``）取本项目这些编码的底稿 id。"""
    from app.services.workpaper_sync.projection_target_resolution import TARGET_VISIBILITY_SQL

    if not codes:
        return {}
    rows = (await db.execute(sa.text(
        "SELECT wi.wp_code, wp.id AS wp_id FROM working_paper wp "
        "JOIN wp_index wi ON wi.id = wp.wp_index_id "
        "JOIN projects p ON p.id = wp.project_id "
        f"WHERE {TARGET_VISIBILITY_SQL} AND wp.project_id = :pid AND wi.project_id = :pid "
        "AND wi.wp_code = ANY(:codes) ORDER BY wi.wp_code, wp.created_at, wp.id"
    ), {"pid": project_id, "codes": list(codes)})).all()
    out: dict[str, list[str]] = {}
    for code, wp_id in rows:
        out.setdefault(code, []).append(str(wp_id))
    return out


async def _plan_for(db, project_id: UUID | None, entries: Sequence[EntryCodes], template_set) -> GenerationPlanView:
    from app.services.procedure_scope_retention import load_trimmed_scope, wp_index_states
    from app.services.wp_template_finder import find_template_file_any

    needed = list(dict.fromkeys(code for e in entries for code in e.wp_codes))
    states: dict[str, bool] = {}
    trimmed: list[str] = []
    if project_id is not None:
        states = await wp_index_states(db, project_id, needed)
        _, trimmed = (await load_trimmed_scope(db, project_id)).split(needed)
    return build_generation_plan(
        entries, index_states=states, trimmed_codes=trimmed,
        template_set_codes=template_set.template_codes or [],
        has_template=lambda code: find_template_file_any(code) is not None,
    )


async def _create_project(db, *, client_name: str, year: int, company_code: str):
    from app.models.audit_platform_schemas import BasicInfoSchema
    from app.services.project_wizard_service import create_project

    project = await create_project(
        BasicInfoSchema(
            client_name=client_name, short_name="同步验收", audit_year=year,
            company_code=company_code, **PROJECT_DEFAULTS,
        ),
        db,
        auto_commit=False,      # 整批结尾统一提交一次
        propagate_group=False,  # 没有集团关系可外推，且不得动别的项目
        sync_links=False,       # 重算本年度派生链接会改写别的项目，本项目无上级 / 最终控制方
    )
    project.audit_period_end = date(year, 12, 31)  # 与真实项目一致（年度口径 EXTRACT(YEAR FROM audit_period_end)）
    await db.flush()
    return project


def _project_facts(project) -> dict[str, Any]:
    """输出用的项目属性（库里的现值，复用时不拿默认值冒充）；须在提交 / 回滚前调用。"""
    end = project.audit_period_end
    return {
        "company_code": project.company_code,
        "audit_year": project.audit_year,
        "audit_period_end": end.isoformat() if end else None,
        "template_type": project.template_type,
        "report_scope": project.report_scope,
        "accounting_standard": PROJECT_DEFAULTS["accounting_standard"],  # projects 表无此列，只在向导状态里
    }


def _discard_files(paths: Iterable[str]) -> None:
    for raw in paths:
        try:
            if raw:
                Path(raw).unlink(missing_ok=True)
        except OSError as exc:
            print(f"  ⚠ 清理底稿文件失败 {raw}: {exc}")


# ═══════════════════════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════════════════════


def _print_entries(entries: Sequence[EntryCodes]) -> None:
    by_source: dict[str, int] = {}
    for e in entries:
        by_source[e.source] = by_source.get(e.source, 0) + 1
    print(f"入口 {len(entries)} 条，编码来源：{by_source}")
    for e in entries:
        if e.source != "adjudication":
            print(f"  · {e.entry_id} → {list(e.wp_codes)}（{e.source}）")


def _print_plan(plan: GenerationPlanView) -> None:
    print(f"所需编码 {len(plan.needed_codes)} 个：已存在 {len(plan.existing_codes)}，"
          f"待新建 {len(plan.to_create)}，不能生成 {len(plan.missing)}")
    if plan.to_create:
        print("  待新建：" + "、".join(plan.to_create))
    for code, reason in plan.missing.items():
        print(f"  ✗ {code}：{reason}")


def _write_output(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写对照：{path}")


async def run(args: argparse.Namespace) -> int:
    from app.core.database import async_session
    from app.services.workpaper_sync.projection_target_resolution import TARGET_VISIBILITY_SQL

    entries_path = Path(args.entries_file).resolve()
    entries_doc = _read_json(entries_path)
    project_name = str(args.project_name or entries_doc.get("test_project_name") or "").strip()
    client_name, year = split_project_name(project_name)
    entries = resolve_all_entries(entries_doc)
    company_code = company_code_with_check_digit(COMPANY_CODE_BASE17)
    _print_entries(entries)

    _register_models()
    created_files: list[str] = []
    async with async_session() as db:
        try:
            template_set = await _template_set(db, args.template_set_name)
            # 回滚 / 提交后 ORM 对象会过期，输出要用的值先取成普通值
            ts_id, ts_name = template_set.id, template_set.set_name
            project = await _find_project(db, project_name)
            if project is None:
                owner = await _company_code_owner(db, company_code, year, PROJECT_DEFAULTS["report_scope"])
                if owner is not None:
                    raise RuntimeError(f"企业代码 {company_code} 已被项目 {owner[1]}（{owner[0]}）占用，名字却对不上")
            else:
                company_code = project.company_code  # 复用时以库里的为准
            pid = project.id if project is not None else None
            plan = await _plan_for(db, pid, entries, template_set)
            print(f"项目：{project_name}（{'复用 ' + str(pid) if pid else '待新建'}），企业代码 {company_code}，"
                  f"模板集 {ts_name}")
            _print_plan(plan)

            if args.check:
                if pid is None or plan.to_create:
                    await db.rollback()
                    print("[CHECK] 有待建内容，未写入。")
                    return 2
                project_facts = _project_facts(project)
                visible = await _visible_workpapers(db, pid, plan.needed_codes)
                await db.rollback()
                print("[CHECK] 没有待建内容。")
            else:
                if project is None:
                    project = await _create_project(db, client_name=client_name, year=year, company_code=company_code)
                    pid = project.id
                    print(f"新建项目 {pid}")
                if plan.to_create:
                    from app.services.template_engine import TemplateEngine

                    outcome = await TemplateEngine().generate_project_workpapers_detailed(
                        db=db, project_id=pid, template_set_id=ts_id, year=year,
                        selected_codes=list(plan.to_create),
                    )
                    created_files = [wp.file_path for wp in outcome.workpapers]
                    problems = {
                        "选中但不在模板集": outcome.ignored_codes, "已裁剪": outcome.skipped_trimmed_codes,
                        "在回收站": outcome.in_recycle_codes, "空白册": list(outcome.blank_codes),
                    }
                    if any(problems.values()):
                        raise RuntimeError(f"生成回执与计划不符：{problems}")
                    print(f"新建底稿 {len(outcome.workpapers)} 份")
                project_facts = _project_facts(project)
                visible = await _visible_workpapers(db, pid, plan.needed_codes)
                invisible = [c for c in plan.existing_codes + plan.to_create if not visible.get(c)]
                if invisible:
                    raise RuntimeError(f"这些编码的底稿不满足同步可见性 {TARGET_VISIBILITY_SQL!r}：{invisible}")
                await db.commit()
                print("已提交。")
        except BaseException:
            await db.rollback()
            _discard_files(created_files)
            raise

    missing_reasons = dict(plan.missing)
    for code in plan.existing_codes:
        if not visible.get(code):
            missing_reasons[code] = "wp_index 行存在但没有满足可见性的底稿行"
    report = build_entry_report(entries, visible, missing_reasons)
    payload = {
        "schema_version": OUTPUT_SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "check" if args.check else "apply",
        "entries_file": str(entries_path.relative_to(REPO_ROOT)) if entries_path.is_relative_to(REPO_ROOT) else str(entries_path),
        "project_id": str(pid),
        "project_name": project_name,
        **project_facts,
        "template_set": {"id": str(ts_id), "name": ts_name},
        "visibility_sql": TARGET_VISIBILITY_SQL,
        "wp_codes": {code: visible.get(code, []) for code in plan.needed_codes},
        "missing_codes": missing_reasons,
        "entries": report,
    }
    _write_output(Path(args.output).resolve(), payload)
    lacking = [e["entry_id"] for e in report if e["missing"] or not e["wp_codes"]]
    print(f"入口有缺失底稿的 {len(lacking)} 条" + (f"：{lacking}" if lacking else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="底稿双向同步第一期验收用【测试】项目（幂等）")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="只读：打印要建什么（有待建内容退出码 2）")
    mode.add_argument("--apply", action="store_true", help="建项目与底稿，结尾提交一次")
    parser.add_argument("--entries-file", default=str(DEFAULT_ENTRIES_FILE), help="入口清单 JSON（含 groups）")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="入口 → 底稿对照输出 JSON")
    parser.add_argument("--project-name", default=None, help="覆盖清单里的 test_project_name")
    parser.add_argument("--template-set-name", default=DEFAULT_TEMPLATE_SET_NAME)
    args = parser.parse_args(argv)
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
