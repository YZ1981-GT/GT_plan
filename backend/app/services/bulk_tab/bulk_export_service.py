"""BulkExportService — 项目级底稿批量导出编排（Req 1/3/6）

编排流程：
  build_manifest → for each exportable entry → export_tab → ZipAssembler.write
  → 写 manifest.json（含 sha256）+ README.txt → finalize

fail-soft：单 Tab 导出失败 → log warning, skip that tab, continue with rest。
mode=data + only_with_data：空表（无数据行）标 skipped("no_data")。
生成函数不写基线；调用方在成功边界后负责持久化、flush 与 commit。

Requirements: 1.1, 1.2, 1.7, 3.1, 3.2, 3.3, 6.3
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

# 跳过原因文案、README、附加文件在伴生模块（行数门）；这些名字仍从本模块导入（测试与调用方依赖）
from app.services.bulk_tab.bulk_export_extras import (  # noqa: F401
    NOTHING_TO_EXPORT_PREFIX,
    NOTHING_VISIBLE_MESSAGE,
    SKIP_REASON_ADVICE,
    SKIP_REASON_LABELS,
    _render_readme,
    _summarize_skip_reasons,
    _write_project_data_files,
)
from app.services.bulk_tab.exceptions import (
    BulkExportEncryptionFailedError,
    BulkExportEncryptionUnavailableError,
    BulkExportNothingToExportError,
    BulkExportPasswordInvalidError,
)
from app.services.bulk_tab.incremental_baseline import (
    BaselineUpdate,
    load_data_baseline,
)
from app.services.bulk_tab.manifest_builder import (
    ManifestFileEntry,
    ManifestSkippedEntry,
    build_manifest,
)
from app.services.bulk_tab.single_tab_adapter import export_tab
from app.services.bulk_tab.zip_handler import ZipAssembler
from app.services.bulk_tab.xlsx_content_hash import xlsx_content_sha256

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Progress callback protocol
# ---------------------------------------------------------------------------


class ProgressCallback(Protocol):
    """SSE 进度回调协议。"""

    def tick(self, message: str = "") -> None: ...


@dataclass(frozen=True)
class BulkExportResult:
    """完整 ZIP 与在成功边界后才可持久化的数据基线。"""

    buffer: io.BytesIO
    baseline_update: BaselineUpdate | None


# ---------------------------------------------------------------------------
# Helper: SHA-256
# ---------------------------------------------------------------------------


def _sha256(data: bytes) -> str:
    """计算 bytes 的 SHA-256 hex digest。"""
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Helper: 检测空 xlsx（mode=data + only_with_data）
# ---------------------------------------------------------------------------


def _is_empty_xlsx(xlsx_bytes: bytes) -> bool:
    """检测 xlsx 文件是否为空数据文件（仅有表头、无数据行）。

    策略：用 openpyxl 只读模式打开，检查第一个 sheet 的数据行数。
    若仅有 0~1 行（可能是表头）则视为空。

    对于无法解析的文件（非 xlsx），保守返回 False（不跳过）。
    """
    try:
        import openpyxl

        wb = openpyxl.load_workbook(
            io.BytesIO(xlsx_bytes), read_only=True, data_only=True
        )
        ws = wb.active
        if ws is None:
            wb.close()
            return True

        # 统计非空行数（跳过表头行）
        row_count = 0
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i == 0:
                # 第一行通常是表头
                continue
            # 判断该行是否有任何非空值
            if any(cell is not None and str(cell).strip() != "" for cell in row):
                row_count += 1
                if row_count > 0:
                    # 有至少 1 行数据即非空
                    wb.close()
                    return False

        wb.close()
        return row_count == 0
    except Exception:
        # 解析失败保守不跳过
        logger.debug("_is_empty_xlsx: 无法解析 xlsx，保守返回 False")
        return False


# ---------------------------------------------------------------------------
# 导出密码字符集（Req 8.3）
# ---------------------------------------------------------------------------

#: 密码最大长度。前端 `WpBulkDialog.vue` 有同名常量，守卫逐值比对（后端是权威）。
PASSWORD_MAX_LENGTH = 128

#: **不允许**的字符：可打印 ASCII（0x21–0x7E）之外的一切，含空格、控制字符、中文、全角。
#:
#: 🔴 为什么不能允许中文：服务端按 UTF-8 编码密码去加密，而 Windows 上相当一部分解压软件
#: 按本地代码页（GBK）处理用户输入的密码 ⇒ 同一串中文算出的字节不同 ⇒ 密码输对了也打不开。
#: 真栈实测确认：UTF-8 可读、同一密码按 GBK 报 Bad password。只有 ASCII 在各编码下字节一致。
#: 不含空格则是因为首尾空格在输入框里看不见，是「密码明明对却打不开」的第二大来源。
#:
#: 🔴 为什么写成**否定字符类**而不是 `^[\x21-\x7E]+$`：Python 的 `$` 除了字符串末尾，
#: **还匹配末尾换行符之前** ⇒ `"pass55\n"` 会被 `^[\x21-\x7E]+$` 判为合法放行，
#: 而加密用的是含 `\n` 的字节，用户在解压软件里输 `pass55` 必然打不开
#: （本文件的参数化用例抓到过这一条）。否定字符类没有锚点，不受此影响；
#: 顺带让前端那份 JS 正则与本式**语义严格一致**（JS 的 `$` 行为与 Python 不同）。
_PASSWORD_FORBIDDEN_RE = re.compile(r"[^\x21-\x7E]")

_PASSWORD_RULE_TEXT = (
    f"导出密码只能使用英文字母、数字和英文符号（不含空格），长度 1–{PASSWORD_MAX_LENGTH} 位"
)


#: 不可见字符的可读名字 —— 直接把 `\n` / 空格塞进错误文案，用户只会看到「含不支持的字符「」」
_INVISIBLE_CHAR_NAMES: dict[str, str] = {
    " ": "空格",
    "\t": "制表符",
    "\n": "换行",
    "\r": "回车",
    "\x0b": "垂直制表符",
    "\x0c": "换页",
}


def _validate_password(password: str) -> None:
    """校验导出密码字符集与长度；不合规抛 422（在任何导出工作之前）。

    Raises:
        BulkExportPasswordInvalidError: 空、超长，或含 ASCII 可打印字符以外的字符。
    """
    if not password:
        # 「留空 = 不加密」由调用处的 `if password:` 承担；走到这里说明调用方逻辑有误
        raise BulkExportPasswordInvalidError(f"{_PASSWORD_RULE_TEXT}；当前密码为空。")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise BulkExportPasswordInvalidError(
            f"{_PASSWORD_RULE_TEXT}；当前密码 {len(password)} 位，过长。"
        )
    bad_chars = _PASSWORD_FORBIDDEN_RE.findall(password)
    if bad_chars:
        seen: list[str] = []
        for ch in bad_chars:
            name = _INVISIBLE_CHAR_NAMES.get(ch, ch)
            if name not in seen:
                seen.append(name)
        shown = "、".join(seen[:5])
        raise BulkExportPasswordInvalidError(
            f"{_PASSWORD_RULE_TEXT}；当前密码含不支持的字符「{shown}」。"
            "中文、全角字符与空格在不同解压软件下会被算成不同的密码，"
            "即使输入正确也可能打不开压缩包。"
        )


# ---------------------------------------------------------------------------
# Main export functions
# ---------------------------------------------------------------------------


async def export(
    db: AsyncSession,
    project_id: UUID,
    cycles: list[str] | None,
    mode: Literal["template", "data"],
    *,
    only_with_data: bool = False,
    incremental: bool = False,
    password: str | None = None,
    exported_by: str = "",
    platform_version: str = "",
    audit_year: int = 0,
    progress: Any | None = None,
    visible_filter: Any | None = None,
) -> io.BytesIO:
    """兼容旧调用方，只返回完整 ZIP；事务型调用方应使用 ``export_with_baseline``。"""
    result = await export_with_baseline(
        db=db,
        project_id=project_id,
        cycles=cycles,
        mode=mode,
        only_with_data=only_with_data,
        incremental=incremental,
        password=password,
        exported_by=exported_by,
        platform_version=platform_version,
        audit_year=audit_year,
        progress=progress,
        visible_filter=visible_filter,
    )
    return result.buffer


async def export_with_baseline(
    db: AsyncSession,
    project_id: UUID,
    cycles: list[str] | None,
    mode: Literal["template", "data"],
    *,
    only_with_data: bool = False,
    incremental: bool = False,
    password: str | None = None,
    exported_by: str = "",
    platform_version: str = "",
    audit_year: int = 0,
    progress: Any | None = None,
    visible_filter: Any | None = None,
) -> BulkExportResult:
    """生成批量导出 ZIP，并返回成功边界后才可持久化的基线增量。

    编排流程：
    1. build_manifest 获取 BulkManifest
    2. 遍历 manifest.exportable() 逐 Tab 调 export_tab
    3. mode=data + only_with_data 时检测空表跳过
    4. 计算 sha256 更新 entry
    5. 写 manifest.json + README.txt
    6. finalize 返回 BytesIO

    fail-soft: 单 Tab 失败 → log warning, skip, continue。
    本函数不写数据库；调用方在产物成功边界后持久化 ``baseline_update``。

    Args:
        db: AsyncSession（只 flush 不 commit）。
        project_id: 项目 UUID。
        cycles: 审计循环列表（如 ["D"]）。None 导出全部。
        mode: "template" 或 "data"。
        only_with_data: mode=data 时是否仅导出有数据的 Tab（Req 3.3）。
        exported_by: 导出人用户名。
        platform_version: 平台版本号。
        audit_year: 审计年度。
        progress: SSE 进度回调（可选）。

    Returns:
        ``BulkExportResult``，包含完整 ZIP 和 data-only 基线增量；给了
        ``password`` 时 ZIP 每个条目都已 AES 加密并通过复核。

    Raises:
        AcnrCatalogUnavailableError: ACNR catalog 不可用。
        BulkExportPasswordInvalidError: 密码含可打印 ASCII 以外的字符或超长
            （HTTP 422，在任何导出工作之前）。
        BulkExportEncryptionUnavailableError: 要求密码但缺 pyzipper（HTTP 503，在任何导出工作之前）。
        BulkExportNothingToExportError: 所选范围一张 Tab 都没导出成功（HTTP 422，
            在写附加文件与增量清单之前）。
        BulkExportEncryptionFailedError: 加密失败或产物复核不通过（HTTP 500）。
    """
    # ─── Step 0: 密码先过字符集校验，再确认能加密 ──────────────────────
    # 两者都在建 manifest 之前：不做无用功、不先写增量清单。
    # 顺序是「用户可纠正的问题（422）先于服务端缺件（503）」—— 密码里打了中文时，
    # 先告诉用户改密码，而不是先报「服务器没装 pyzipper」。
    if password:
        _validate_password(password)
        _require_zip_encryption()

    # ─── Step 1: Build manifest ───────────────────────────────────────
    manifest = await build_manifest(
        db=db,
        project_id=project_id,
        cycles=cycles,
        mode=mode,
        exported_by=exported_by,
        platform_version=platform_version,
        audit_year=audit_year,
    )

    # ─── Step 2: Create ZipAssembler ──────────────────────────────────
    zip_assembler = ZipAssembler()

    # ─── Step 3: Export each tab ──────────────────────────────────────
    exportable_entries = manifest.exportable()

    # ─── Incremental: data-only v2 baseline keyed by stable addr_id ───
    prev_hashes: dict[str, str] = {}
    if mode == "data" and incremental:
        prev_hashes = await load_data_baseline(db, project_id)
    # 与 manifest.files 的本轮 ZIP 子集分开登记；unchanged 也属于成功计算。
    computed_hashes: dict[str, str] = {}

    # Task 10 · 可见集过滤（Req 8.6/8.14/9）：manifest 只由 gate 可见集构建。不可见底稿在 export_tab
    # （读正文）之前被剔除，其 sha256 保持空 → Step 4 从 manifest.files 移除，不泄露存在性。
    if visible_filter is not None:
        _visible: list[ManifestFileEntry] = []
        for _e in exportable_entries:
            try:
                _ok = await visible_filter(_e.wp_id, _e.sheet_code)
            except Exception:  # noqa: BLE001 — 过滤异常 fail-closed（不导出该条目）
                _ok = False
            if _ok:
                _visible.append(_e)
        exportable_entries = _visible

    # 已裁剪的页签（C 类一键裁剪 / 程序行粗裁）不导出，manifest 记跳过原因（spec trim-refresh-sampling-defect-closure R8）
    from app.services.bulk_tab.bulk_export_extras import split_trimmed_entries

    exportable_entries = await split_trimmed_entries(db, project_id, exportable_entries, manifest)

    # ─── Progress total tracking (Improvement #12) ────────────────────
    # +3 = 报表 / 附注 / 试算表，只有数据模式才写这三项（Req 8.3 模板包不附带项目数据）
    total_items = len(exportable_entries) + (3 if mode == "data" else 0)
    if progress and hasattr(progress, 'set_total'):
        progress.set_total(total_items)

    exported_count = 0
    skipped_count = 0

    for entry in exportable_entries:
        try:
            # 调用 SingleTabIeAdapter.export_tab
            xlsx_bytes = await export_tab(
                db=db,
                wp_id=entry.wp_id,
                api_prefix=entry.api_prefix,
                sheet_code=entry.sheet_code,
                mode=mode,
            )
        except KeyError:
            # api_prefix 未注册 → skip_reason=no_adapter（fail-soft）
            logger.warning(
                "bulk_export: skip %s — no_adapter (api_prefix=%s)",
                entry.sheet_code,
                entry.api_prefix,
            )
            manifest.skipped.append(
                ManifestSkippedEntry(
                    addr_id=entry.addr_id,
                    sheet_code=entry.sheet_code,
                    sheet_name=entry.sheet_name,
                    parent_wp_code=entry.parent_wp_code,
                    skip_reason="no_adapter",
                )
            )
            # 从 files 中移除此 entry（通过清空 sha256 标记，后续不写入）
            entry.sha256 = ""
            skipped_count += 1
            if progress:
                progress.tick(f"跳过 {entry.sheet_code}（无适配器）")
            continue
        except Exception as exc:
            # 其他异常 → fail-soft，记日志跳过
            logger.warning(
                "bulk_export: skip %s — export_tab failed: %s",
                entry.sheet_code,
                exc,
                exc_info=True,
            )
            manifest.skipped.append(
                ManifestSkippedEntry(
                    addr_id=entry.addr_id,
                    sheet_code=entry.sheet_code,
                    sheet_name=entry.sheet_name,
                    parent_wp_code=entry.parent_wp_code,
                    skip_reason="export_failed",
                )
            )
            entry.sha256 = ""
            skipped_count += 1
            if progress:
                progress.tick(f"跳过 {entry.sheet_code}（导出失败）")
            continue

        # ─── mode=data + only_with_data → 检测空表 ────────────────────
        if mode == "data" and only_with_data and _is_empty_xlsx(xlsx_bytes):
            logger.info(
                "bulk_export: skip %s — no_data (empty xlsx)",
                entry.sheet_code,
            )
            manifest.skipped.append(
                ManifestSkippedEntry(
                    addr_id=entry.addr_id,
                    sheet_code=entry.sheet_code,
                    sheet_name=entry.sheet_name,
                    parent_wp_code=entry.parent_wp_code,
                    skip_reason="no_data",
                )
            )
            entry.sha256 = ""
            skipped_count += 1
            if progress:
                progress.tick(f"跳过 {entry.sheet_code}（无数据）")
            continue

        # 哈希先登记，再判断是否写入本轮 ZIP。累计基线不能从裁剪后的 manifest 反推。
        # 语义哈希只给增量基线；manifest 的 sha256 取写入 ZIP 的原始字节摘要（导入与离线核对用）。
        content_hash = xlsx_content_sha256(xlsx_bytes)
        if mode == "data":
            computed_hashes[entry.addr_id] = content_hash

        # ─── Incremental: skip if addr_id hash unchanged ─────────────
        if mode == "data" and incremental and prev_hashes.get(entry.addr_id) == content_hash:
            entry.sha256 = ""  # mark as skipped
            manifest.skipped.append(
                ManifestSkippedEntry(
                    addr_id=entry.addr_id,
                    sheet_code=entry.sheet_code,
                    sheet_name=entry.sheet_name,
                    parent_wp_code=entry.parent_wp_code,
                    skip_reason="unchanged",
                )
            )
            skipped_count += 1
            if progress:
                progress.tick(f"跳过 {entry.sheet_code}（未变更）")
            continue

        entry.content_sha256 = content_hash
        entry.sha256 = zip_assembler.write(entry.zip_path, xlsx_bytes)
        del xlsx_bytes  # Release memory immediately after writing to ZIP buffer
        exported_count += 1

        if progress:
            progress.tick(f"已导出 {entry.sheet_code} ({exported_count})")

    # ─── Step 4: 从 manifest.files 中移除未成功导出的 entries ─────────
    # 保留 sha256 非空的 entries 在 files 中（已成功导出）
    manifest.files = [f for f in manifest.files if f.sha256]

    # ─── Step 4b: 一张都没导出 ⇒ 拒绝导出（Req 8.1）────────────────────
    # 为什么判定点必须在这里：可见集过滤、缺适配器、导出失败、无数据、未变更这五种跳过
    # 分散在上面的逐 Tab 循环里，manifest 刚建完时一种都还没发生 —— 只有这个点能看到
    # 「最终一张都没有」。抛在附加文件与增量清单之前 ⇒ 不做无用功、不留痕迹。
    #
    # 只要有 1 张成功，其余跳过仍按原 fail-soft 规则只记进 manifest（归档 spec
    # `workpaper-bulk-tab-import-export` Req 1.6 / 1.8 不变）。
    if not manifest.files:
        message, counts = _summarize_skip_reasons(manifest)
        logger.warning(
            "bulk_export: 零 Tab 拒绝导出 project=%s mode=%s cycles=%s counts=%s",
            project_id,
            mode,
            cycles,
            counts,
        )
        raise BulkExportNothingToExportError(message, counts=counts)

    # ─── Step 3b: 附加文件（报表 / 附注 / 试算表）—— 只在数据模式（Req 8.2）─────
    extra_files: list[str] = []
    note_failure: str | None = None
    if mode == "data":
        extra_files, note_failure = await _write_project_data_files(
            db=db,
            project_id=project_id,
            audit_year=audit_year,
            zip_assembler=zip_assembler,
        )
        exported_count += len(extra_files)

    # ─── Step 3c: Write index sheet (_底稿目录.xlsx) ────────────────────────
    try:
        import io as _io2
        from openpyxl import Workbook as _Wb2
        from openpyxl.styles import Font as _Font2
        from openpyxl.utils import get_column_letter as _gcl2

        wb_idx = _Wb2()
        ws_idx = wb_idx.active
        ws_idx.title = "底稿目录"
        idx_headers = ["序号", "循环", "底稿编码", "科目名称", "状态", "文件路径"]
        ws_idx.append(idx_headers)
        # Bold headers
        for col_i in range(1, len(idx_headers) + 1):
            ws_idx.cell(row=1, column=col_i).font = _Font2(bold=True)

        for seq, f in enumerate(manifest.files, start=1):
            ws_idx.append([
                seq,
                f.zip_path.split("/")[0] if "/" in f.zip_path else "",
                f.sheet_code,
                f.sheet_name,
                "已导出" if f.sha256 else "跳过",
                f.zip_path,
            ])

        # Also list skipped entries —— 状态列用中文标签（Req 8.2；原为英文 skip_reason 代码）
        seq = len(manifest.files)
        for s in manifest.skipped:
            seq += 1
            ws_idx.append([
                seq,
                s.parent_wp_code,
                s.sheet_code,
                s.sheet_name,
                f"未导出（{SKIP_REASON_LABELS.get(s.skip_reason, s.skip_reason)}）",
                "",
            ])

        # 逐循环登记的不支持循环也要出现在目录里，否则用户勾了却在目录中查无此项
        if manifest.unsupported_cycles:
            from app.services.bulk_tab.scenario_registry import UNSUPPORTED_CYCLE_REASON
            from app.services.dashboard_aggregator_service import CYCLE_NAMES

            for _cyc in manifest.unsupported_cycles:
                seq += 1
                ws_idx.append([
                    seq,
                    _cyc,
                    "",
                    CYCLE_NAMES.get(_cyc, ""),
                    f"整个循环未导出（{UNSUPPORTED_CYCLE_REASON}）",
                    "",
                ])

        # Auto-width
        for col_i in range(1, len(idx_headers) + 1):
            max_len = max(
                (len(str(ws_idx.cell(row=r, column=col_i).value or "")) for r in range(1, ws_idx.max_row + 1)),
                default=10,
            )
            ws_idx.column_dimensions[_gcl2(col_i)].width = min(max_len + 2, 50)

        buf_idx = _io2.BytesIO()
        wb_idx.save(buf_idx)
        zip_assembler.write("_底稿目录.xlsx", buf_idx.getvalue())
    except Exception as exc:
        logger.warning("bulk_export: skip index sheet — %s", exc)

    # ─── Step 5: Write manifest.json ──────────────────────────────────
    manifest_json = json.dumps(
        manifest.to_dict(),
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")
    zip_assembler.write("manifest.json", manifest_json)

    # ─── Step 6: Write README.txt ─────────────────────────────────────
    readme_text = _render_readme(manifest, extra_files, note_failure=note_failure).encode("utf-8")
    zip_assembler.write("README.txt", readme_text)

    # ─── Step 7: Finalize ─────────────────────────────────────────────
    logger.info(
        "bulk_export: project=%s mode=%s cycles=%s exported=%d skipped=%d",
        project_id,
        mode,
        cycles,
        exported_count,
        skipped_count,
    )

    # ─── Step 8: finalize / optional AES, then expose baseline update ──
    # 基线不能在此函数内 flush：同步调用方要在返回流之前 commit，异步调用方还必须先
    # 原子发布文件。只有完整 ZIP（以及可选 AES 复核）成功后才返回待提交增量。
    zip_result = zip_assembler.finalize()
    if password:
        zip_result = _encrypt_zip(zip_result, password)
    baseline_update = (
        BaselineUpdate(
            exported_at=manifest.exported_at,
            file_hashes=computed_hashes,
        )
        if mode == "data"
        else None
    )
    return BulkExportResult(buffer=zip_result, baseline_update=baseline_update)


# ---------------------------------------------------------------------------
# 密码保护（fail-closed）
#
# 旧实现在 pyzipper 缺失 / 加密抛错时只记 warning 然后返回**明文** ZIP：用户设了密码、
# 拿到的却是未加密压缩包，界面毫无提示。现在两种情况都中止导出并给出中文原因。
# ---------------------------------------------------------------------------

_ENCRYPTION_UNAVAILABLE_MESSAGE = (
    "服务器未安装 AES 加密组件（pyzipper），无法生成带密码的压缩包，已中止导出。"
    "请联系管理员安装依赖，或清空密码后重新导出（将得到未加密的压缩包）。"
)


def _require_zip_encryption() -> None:
    """确认可以生成 AES 加密 ZIP；否则抛 503（在任何导出工作之前调用）。"""
    try:
        import pyzipper  # noqa: F401
    except ImportError as exc:
        logger.error("bulk_export: 要求密码保护但 pyzipper 不可用 — %s", exc)
        raise BulkExportEncryptionUnavailableError(_ENCRYPTION_UNAVAILABLE_MESSAGE) from exc


def _encrypt_zip(zip_result: io.BytesIO, password: str) -> io.BytesIO:
    """把明文 ZIP 逐条目转写为 AES 加密 ZIP，并复核产物；任何失败都抛 500，不返回明文。

    复核只读中央目录（不解密）：条目名序列须与明文包一致，且每个条目的加密标志位
    （``flag_bits & 0x1``）都已置位 —— 防止「调用了加密库却静默产出明文条目」。
    """
    import zipfile

    try:
        import pyzipper

        plain_bytes = zip_result.getvalue()
        encrypted_buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(plain_bytes)) as src:
            names = src.namelist()
            with pyzipper.AESZipFile(
                encrypted_buf, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES
            ) as zf:
                zf.setpassword(password.encode("utf-8"))
                for name in names:
                    zf.writestr(name, src.read(name))
        with zipfile.ZipFile(io.BytesIO(encrypted_buf.getvalue())) as check:
            infos = check.infolist()
        written = [info.filename for info in infos]
        unencrypted = [info.filename for info in infos if not info.flag_bits & 0x1]
        if written != names or unencrypted:
            raise RuntimeError(
                f"加密产物复核不通过：条目一致={written == names}，未加密条目 {len(unencrypted)} 个"
            )
    except Exception as exc:  # noqa: BLE001 - 任何失败都必须中止，不得退回明文
        logger.error("bulk_export: 密码保护失败，已中止导出 — %s: %s", type(exc).__name__, exc)
        raise BulkExportEncryptionFailedError(
            f"压缩包加密失败（{type(exc).__name__}），已中止导出，不会输出未加密的压缩包。请稍后重试或联系管理员。"
        ) from exc
    encrypted_buf.seek(0)
    return encrypted_buf
