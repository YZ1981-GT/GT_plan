"""批量导出包的文案与附加文件：跳过原因、README、报表 / 附注 / 试算表。

从 ``bulk_export_service`` 原样抽出（该文件超过 800 行的行数门）；``bulk_export_service`` 重新导出
这里的名字，调用方与测试照旧从那里导入。附注改走统一排版模式见 spec note-word-export-entry-unification R5。
"""
from __future__ import annotations

import logging
from typing import NamedTuple
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.bulk_tab.manifest_builder import BulkManifest
from app.services.bulk_tab.zip_handler import ZipAssembler
from app.services.note_export_mode import (
    NoteTemplateMissingError,
    resolve_note_export_mode,
    warnings_text,
)

logger = logging.getLogger(__name__)

#: 附注导出提醒（模板里没有对应位置而未导出的章节等），与交付中心「生成附注」同一份
NOTE_WARNINGS_PATH = "_附注/导出提醒.txt"


# ---------------------------------------------------------------------------
# 跳过原因中文文案（Req 8.1 / 8.2）
#
# 单一真源：零 Tab 拦截的错误汇总、README 的「跳过原因」段、`_底稿目录.xlsx` 的状态列
# 三处共用。原实现三处各自输出英文代码（`resolve_instance_miss` 等），用户看不懂也不知道
# 下一步该做什么 —— 真栈实测就是在这里卡住的（导出 0 张底稿，界面只说「已导出」）。
#
# `manifest.json` 里仍写原始代码（供程序读取，导入侧与外部工具依赖它）。
# ---------------------------------------------------------------------------

#: `skip_reason` → 用户可读的中文短标签（用于 `_底稿目录.xlsx` 状态列、README 分类计数）
SKIP_REASON_LABELS: dict[str, str] = {
    "resolve_instance_miss": "未生成底稿",
    "no_data": "无数据",
    "unchanged": "与上次导出相同",
    "export_failed": "导出失败",
    "no_adapter": "该表格暂未接入导入导出",
    "trimmed": "已裁剪",
    "unknown": "原因未知",
}

#: `skip_reason` → 一句「这是什么、你可以怎么办」。零 Tab 拦截时按类别汇总给用户。
SKIP_REASON_ADVICE: dict[str, str] = {
    "resolve_instance_miss": (
        "有 {n} 张表格找不到对应底稿（尚未生成，或同一编号存在多份无法确定用哪份），"
        "请先在「底稿列表」点「生成底稿」"
    ),
    "no_data": (
        "有 {n} 张表格没有数据，被「仅导出有数据的 Tab」过滤掉了，"
        "取消该选项可导出空白表格"
    ),
    "unchanged": (
        "有 {n} 张表格与上次导出内容相同，被「增量导出」跳过，"
        "取消该选项可导出全部"
    ),
    "export_failed": "有 {n} 张表格导出时出错，请稍后重试或联系技术支持",
    "no_adapter": "有 {n} 张表格所属类型暂未接入批量导入导出",
    "trimmed": "有 {n} 张表格所在页签已裁剪（C 类一键裁剪或程序裁剪），要导出请先恢复",
    "unknown": "有 {n} 张表格因未知原因未能导出",
}

#: 一张都没导出、且 `skipped` 也是空的（全部被可见集过滤掉）时的说明。
#: 🔴 刻意不提「有多少张被权限挡住」—— 那会泄露不可见底稿的存在性（Task 10 可见集设计）。
NOTHING_VISIBLE_MESSAGE = "所选循环中没有您可导出的底稿"

#: 零 Tab 拦截错误信息的开头。
NOTHING_TO_EXPORT_PREFIX = "没有可导出的底稿，已取消导出"


def _summarize_skip_reasons(manifest: BulkManifest) -> tuple[str, dict[str, int]]:
    """把 `manifest.skipped` 与 `unsupported_cycles` 汇总成一句中文原因（Req 8.1）。

    一类一句、用「；」连接 —— ElMessage 会吞掉换行，多行文案在界面上会糊成一团。

    Returns:
        ``(message, counts)``：``message`` 给用户；``counts`` 按类别计数，
        只用于日志与测试（``unsupported_cycles`` 记在键 ``unsupported_cycle`` 下）。
    """
    from collections import Counter

    counts: Counter[str] = Counter(s.skip_reason for s in manifest.skipped)

    parts: list[str] = []
    # 按 SKIP_REASON_ADVICE 的声明顺序输出，让「未生成底稿」这类最常见、最可行动的排在前面
    for reason, template in SKIP_REASON_ADVICE.items():
        n = counts.get(reason, 0)
        if n:
            parts.append(template.format(n=n))
    # 声明顺序之外的新类别不能静默消失
    for reason, n in sorted(counts.items()):
        if reason not in SKIP_REASON_ADVICE:
            parts.append(f"有 {n} 张表格未能导出（{reason}）")

    if manifest.unsupported_cycles:
        from app.services.bulk_tab.scenario_registry import UNSUPPORTED_CYCLE_REASON
        from app.services.dashboard_aggregator_service import CYCLE_NAMES

        counts["unsupported_cycle"] = len(manifest.unsupported_cycles)
        names = "、".join(
            f"{c} {CYCLE_NAMES.get(c, '')}".strip() for c in manifest.unsupported_cycles
        )
        parts.append(f"{names}：{UNSUPPORTED_CYCLE_REASON}")

    if not parts:
        parts.append(NOTHING_VISIBLE_MESSAGE)

    return f"{NOTHING_TO_EXPORT_PREFIX}：" + "；".join(parts) + "。", dict(counts)


# ---------------------------------------------------------------------------
# Helper: README.txt 渲染
# ---------------------------------------------------------------------------


def _render_readme(
    manifest: BulkManifest,
    extra_files: list[str] | None = None,
    *,
    note_failure: str | None = None,
) -> str:
    """生成 README.txt 内容（Req 1.7；跳过原因与附加文件按 Req 8.1 / 8.2 / 8.5 改写）。

    包含：
    - 导出摘要（**所选**循环逐个列状态，含 0 张的与整个不支持的）
    - 跳过原因（中文，先按类别给张数再列明细）
    - ZIP 使用说明
    - 导出信息（项目/模式/循环/导出时间）
    - 逐 Tab 文件列表（含编制提示链接引导）
    - 附加文件说明（**按实际写入**逐行生成）

    Args:
        manifest: 已完成导出的 manifest（``files`` 已剔除未导出条目）。
        extra_files: 实际写入的附加文件 zip 路径。``None`` / 空 ⇒ 该段写「本次未附带」。
            模板模式恒为空（Req 8.2）。
        note_failure: 附注没生成出来时的中文原因，写成「本次未附带附注：<原因>」（spec
            note-word-export-entry-unification R5.3；原先只记日志，包里静默缺文件）。
    """
    mode_label = "模板" if manifest.mode == "template" else "数据"
    lines: list[str] = [
        "=" * 60,
        "审计底稿批量导出",
        "=" * 60,
        "",
        f"导出时间: {manifest.exported_at}",
        f"导出人: {manifest.exported_by}",
        f"审计年度: {manifest.audit_year}",
        f"平台版本: {manifest.platform_version}",
        "",
        "─" * 40,
        "导出摘要",
        "─" * 40,
        "",
    ]

    # Per-cycle summary
    from collections import Counter
    cycle_counts: Counter[str] = Counter()
    for f in manifest.files:
        # Extract cycle from zip_path first segment
        parts = f.zip_path.split("/")
        cycle_counts[parts[0] if parts else "?"] += 1

    lines.append(f"已导出底稿: {len(manifest.files)} 张")
    lines.append(f"未导出: {len(manifest.skipped)} 张")
    lines.append("")
    lines.append("各循环状态:")
    # 🔴 逐个**所选**循环列出，不是只列有导出的：原实现用 cycle_counts（由已导出文件的
    # zip_path 首段得出）当键，于是「勾了但 0 张」的循环在 README 里整个消失 ——
    # 恰好是用户最需要解释的那些。
    _unsupported = set(manifest.unsupported_cycles)
    for cycle in manifest.cycles:
        if cycle in _unsupported:
            lines.append(f"  {cycle}: 未纳入（该循环暂未接入批量导入导出）")
            continue
        count = cycle_counts.get(cycle, 0)
        skip_count = sum(1 for s in manifest.skipped if s.parent_wp_code.startswith(cycle))
        detail = f"导出 {count} 张"
        if skip_count:
            detail += f", 未导出 {skip_count} 张"
        lines.append(f"  {cycle}: {detail}")
    # 所选循环之外的（理论上不该有，真出现说明 zip_path 首段与 cycles 不一致）也不隐藏
    for cycle in sorted(set(cycle_counts) - set(manifest.cycles)):
        lines.append(f"  {cycle}: 导出 {cycle_counts[cycle]} 张（不在所选循环内）")

    if manifest.unsupported_cycles:
        from app.services.bulk_tab.scenario_registry import UNSUPPORTED_CYCLE_REASON
        from app.services.dashboard_aggregator_service import CYCLE_NAMES

        lines.append("")
        lines.append("未纳入的循环:")
        for cycle in manifest.unsupported_cycles:
            _name = CYCLE_NAMES.get(cycle, "")
            lines.append(f"  {cycle} {_name}".rstrip() + f" — {UNSUPPORTED_CYCLE_REASON}")

    if manifest.skipped:
        from collections import Counter as _Counter

        lines.append("")
        lines.append("未导出原因:")
        # 先按类别给张数（用户先要知道「主要是什么问题」），再列明细定位具体表格
        _by_reason: _Counter[str] = _Counter(s.skip_reason for s in manifest.skipped)
        for reason, n in _by_reason.most_common():
            lines.append(f"  {SKIP_REASON_LABELS.get(reason, reason)}: {n} 张")
        lines.append("")
        lines.append("  明细:")
        for s in manifest.skipped[:20]:  # limit display
            _label = SKIP_REASON_LABELS.get(s.skip_reason, s.skip_reason)
            lines.append(f"    {s.sheet_code}: {_label}")
        if len(manifest.skipped) > 20:
            lines.append(f"    ...（共 {len(manifest.skipped)} 项，仅显示前 20 项）")

    lines.append("")
    lines.append("─" * 40)
    lines.append("附加文件")
    lines.append("─" * 40)
    # 🔴 按**实际写入**逐行生成。原实现固定列 5 个文件、再用「缺失即该项暂无数据」一句
    # 带过，模板包里也照列 —— 用户无法区分「这项没数据」与「这个包压根不该有这项」。
    _extra_notes: dict[str, str] = {
        "_报表/财务报表.xlsx": "四张财务报表（审定数）",
        "_报表/财务报表_未审数.xlsx": "四张财务报表（未审数）",
        "_附注/财务报表附注.docx": "附注正文",
        NOTE_WARNINGS_PATH: "附注导出提醒（未导出的章节等）",
        "_试算表/试算平衡表.xlsx": "科目余额试算表",
    }
    _written = list(extra_files or [])
    for path in _written:
        lines.append(f"  {path} — {_extra_notes.get(path, '')}".rstrip(" —"))
    if note_failure:
        lines.append(f"  本次未附带附注：{note_failure}")
    lines.append("  _底稿目录.xlsx — 底稿清单索引")
    lines.append("  manifest.json — 完整导出清单与逐文件 sha256")
    if not _written:
        if manifest.mode == "template":
            lines.append("  （模板包不附带报表、附注、试算表 —— 它们属于项目数据）")
        else:
            lines.append("  （本次未附带报表 / 附注 / 试算表：相应数据暂不可用）")
    lines.append("")
    lines.append("─" * 40)
    lines.append("使用说明")
    lines.append("─" * 40)
    lines.append("")

    if manifest.mode == "template":
        lines.extend([
            "本模板包只含表格骨架与表头，不附带报表、附注、试算表。",
            "",
            "1. 解压本 ZIP 到本地文件夹。",
            "2. 按需打开各 Excel 文件，参照编制提示填写数据。",
            "3. 填写完毕后，将整个文件夹重新压缩为 ZIP（保持目录结构不变）。",
            "4. 在系统中选择「导入全部数据」上传 ZIP 即可批量导入。",
            "",
            "注意事项：",
            "- 请勿修改文件名或目录结构，否则导入时将无法识别。",
            "- 请勿修改表头行（第一行），仅在数据行填写。",
            "- 支持部分导入：没改过的文件导入时自动跳过，不会覆盖系统里的数据；也可以直接删掉。",
        ])
    else:
        lines.extend([
            "1. 各 xlsx 文件可直接在 Excel 中打开编辑。",
            "2. 编辑后可通过「批量导入」功能回写平台；没改过的文件导入时自动跳过，不会覆盖系统里此后的修改。",
            "3. manifest.json 包含完整导出清单和文件哈希。",
        ])

    lines.extend([
        "",
        "─" * 40,
        "导出信息",
        "─" * 40,
        "",
        f"- 项目ID: {manifest.project_id}",
        f"- 审计年度: {manifest.audit_year}",
        f"- 导出模式: {mode_label}",
        f"- 审计循环: {', '.join(manifest.cycles)}",
        f"- 导出时间: {manifest.exported_at}",
        f"- 导出人: {manifest.exported_by}",
        f"- 平台版本: {manifest.platform_version}",
        "",
        "─" * 40,
        "文件清单",
        "─" * 40,
        "",
    ])

    for f in manifest.files:
        if f.sha256:
            lines.append(f"- [{f.sheet_code}] {f.sheet_name}")
            lines.append(f"  路径: {f.zip_path}")
            lines.append("")

    lines.append("")
    lines.append("---")
    lines.append("本文件由系统自动生成，请勿手动修改。")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 附加文件：报表 / 附注 / 试算表（Req 8.2 —— 只在数据模式写）
# ---------------------------------------------------------------------------


class ProjectDataFiles(NamedTuple):
    #: 实际写入的 zip 路径
    written: list[str]
    #: 附注没生成出来时给 README 的中文原因；生成成功为 None
    note_failure: str | None = None


async def _write_project_data_files(
    db: AsyncSession,
    project_id: UUID,
    audit_year: int,
    zip_assembler: ZipAssembler,
) -> ProjectDataFiles:
    """把项目级附加文件写进 ZIP，返回**实际写入**的 zip 路径列表与附注失败原因。

    🔴 只在 ``mode == "data"`` 时调用。改造前它无条件执行，于是「导出空白模板」这个
    明确声称「不含任何项目数据」的场景，包里照样带着审定报表、未审报表、附注、试算表
    —— 模板包被发给被审计单位或现场人员时，等于把全套项目数据一起发了出去。

    返回实际写入清单而不是布尔：README 的「附加文件」段据此逐行生成。原实现固定列 5 个
    文件、再用「缺失即该项暂无数据」一句带过，用户无法区分「这项没数据」与「这个包压根
    不该有这项」。

    fail-soft 沿用原行为：四个导出器任一抛错只记 warning，不让整包失败；附注失败另把中文原因
    带回 README（spec note-word-export-entry-unification R5.3）。
    """
    written: list[str] = []
    note_failure: str | None = None
    try:
        from app.services.report_excel_exporter import ReportExcelExporter
        report_exporter = ReportExcelExporter(db)
        # Export audited version
        report_bytes_io = await report_exporter.export(
            project_id=project_id, year=audit_year, flatten_formulas=True
        )
        report_bytes = report_bytes_io.getvalue()
        zip_assembler.write("_报表/财务报表.xlsx", report_bytes)
        written.append("_报表/财务报表.xlsx")
        # Export unadjusted version if mode parameter is supported
        import inspect
        _export_sig = inspect.signature(report_exporter.export)
        if 'mode' in _export_sig.parameters:
            try:
                report_unadj_io = await report_exporter.export(
                    project_id=project_id, year=audit_year, flatten_formulas=True, mode="unadjusted"
                )
                zip_assembler.write("_报表/财务报表_未审数.xlsx", report_unadj_io.getvalue())
                written.append("_报表/财务报表_未审数.xlsx")
            except Exception as unadj_exc:
                logger.debug("bulk_export: unadjusted report failed: %s", unadj_exc)
    except Exception as exc:
        logger.warning("bulk_export: skip reports — %s", exc)

    try:
        from app.models.core import Project
        from app.services.note_section_catalog import normalize_report_scope, normalize_template_type
        from app.services.note_word_exporter import NoteWordExporter

        project = await db.get(Project, project_id)
        # 与交付中心「生成附注」同一排版与交付口径（spec note-word-export-entry-unification R5）
        note_bytes_io, note_meta = await NoteWordExporter(db).export_with_meta(
            project_id=project_id,
            year=audit_year,
            template_type=normalize_template_type(getattr(project, "template_type", None)),
            report_scope=normalize_report_scope(getattr(project, "report_scope", None)),
            mode=resolve_note_export_mode(),
            flatten_formulas=True,
        )
        zip_assembler.write("_附注/财务报表附注.docx", note_bytes_io.getvalue())
        written.append("_附注/财务报表附注.docx")
        note_warnings = warnings_text(getattr(note_meta, "delivery_warnings", None))
        if note_warnings:
            zip_assembler.write(NOTE_WARNINGS_PATH, note_warnings.encode("utf-8"))
            written.append(NOTE_WARNINGS_PATH)
    except NoteTemplateMissingError as exc:
        # 消息只含模板类型与口径（不含服务器路径），可直接给用户看
        note_failure = str(exc)
        logger.warning("bulk_export: skip notes — %s", exc)
    except Exception as exc:
        note_failure = f"生成附注时出错（{type(exc).__name__}），请稍后重试；问题持续请联系管理员"
        logger.warning("bulk_export: skip notes — %s", exc, exc_info=True)

    try:
        # Trial balance export as xlsx
        from app.services.trial_balance_service import TrialBalanceService
        import io as _io
        from openpyxl import Workbook as _Wb
        tb_svc = TrialBalanceService(db)
        tb_rows = await tb_svc.get_trial_balance(project_id, audit_year)
        if tb_rows:
            wb = _Wb()
            ws = wb.active
            ws.title = "试算平衡表"
            ws.append(["科目编码", "科目名称", "期初余额", "未审数", "审计调整(AJE)", "重分类调整(RJE)", "审定数"])
            for r in tb_rows:
                ws.append([
                    getattr(r, 'standard_account_code', ''),
                    getattr(r, 'account_name', ''),
                    round(float(getattr(r, 'opening_balance', 0) or 0), 2),
                    round(float(getattr(r, 'unadjusted_amount', 0) or 0), 2),
                    round(float(getattr(r, 'aje_adjustment', 0) or 0), 2),
                    round(float(getattr(r, 'rje_adjustment', 0) or 0), 2),
                    round(float(getattr(r, 'audited_amount', 0) or 0), 2),
                ])
            buf = _io.BytesIO()
            wb.save(buf)
            zip_assembler.write("_试算表/试算平衡表.xlsx", buf.getvalue())
            written.append("_试算表/试算平衡表.xlsx")
    except Exception as exc:
        logger.warning("bulk_export: skip trial_balance — %s", exc)
    return ProjectDataFiles(written, note_failure)


async def split_trimmed_entries(db: AsyncSession, project_id: UUID, entries: list, manifest: BulkManifest) -> list:
    """去掉页签已裁剪的条目，在 ``manifest.skipped`` 记 ``trimmed``；读不到裁剪状态 ⇒ 原样返回（不少导出）。"""
    from app.services.bulk_tab.manifest_builder import ManifestSkippedEntry
    from app.services.c_class_trim_profile import sheet_trim_key
    from app.services.sheet_trim_state import try_load_sheet_trim_state

    state = await try_load_sheet_trim_state(db, project_id)
    if state is None:
        return entries
    kept = []
    for entry in entries:
        key = sheet_trim_key(entry.sheet_name or "") or entry.sheet_code
        if key and state.is_trimmed(key):
            manifest.skipped.append(ManifestSkippedEntry(
                addr_id=entry.addr_id, sheet_code=entry.sheet_code, sheet_name=entry.sheet_name,
                parent_wp_code=entry.parent_wp_code, skip_reason="trimmed"))
            # 只从本轮导出里去掉；Step 4 按 sha256 为空把它从 manifest.files 移除
            continue
        kept.append(entry)
    return kept
