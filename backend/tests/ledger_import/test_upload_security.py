"""Sprint 7 批次 A：`validate_upload_safety` 安全校验测试（F40）。

覆盖 3 类恶意文件全拒绝 + audit_log 写入：

1. `.exe` 文件改名 `.xlsx` → 被 magic/signature 检查识别为非法 MIME（415）
2. zip bomb（高压缩比）→ 被 ZIP 扫描拒绝（400）
3. xlsx 含 `xl/vbaProject.bin` 宏 → 被 zip 内部条目扫描拒绝（400）
4. xlsx 含 `xl/externalLinks/externalLink1.xml` → 同类拒绝（400）
5. 超出大小上限 → 413
6. 合法 xlsx / csv → 通过

同时校验：所有被拒上传都通过 audit_logger.log_action 写 action="upload_rejected"
审计事件；合法上传写 "upload_accepted" 事件。
"""

from __future__ import annotations

import io
import uuid
import zipfile
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException, UploadFile

from app.services.ledger_import.upload_security import (
    MAX_SIZE_BY_MIME,
    MIME_CSV,
    MIME_XLSX,
    validate_upload_safety,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _make_upload(filename: str, content: bytes, content_type: str | None = None) -> UploadFile:
    """构造 FastAPI UploadFile。

    content_type 通过 Starlette Headers 构造时传入（`UploadFile.headers` 是只读
    的 `Headers` 对象，构造后不能修改）。
    """
    from starlette.datastructures import Headers

    headers: Headers | None = None
    if content_type is not None:
        headers = Headers({"content-type": content_type})
    upload = UploadFile(
        filename=filename,
        file=io.BytesIO(content),
        size=len(content),
        headers=headers,
    )
    return upload


def _build_valid_xlsx_bytes(extra_entries: dict[str, bytes] | None = None) -> bytes:
    """构造最小合法 xlsx 骨架（仅含必要的 OOXML 结构）。

    可选通过 `extra_entries` 追加额外 zip 条目（如 vbaProject.bin 模拟宏、
    externalLinks/ 模拟外部链接）。
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        )
        zf.writestr(
            "_rels/.rels",
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>',
        )
        zf.writestr(
            "xl/workbook.xml",
            b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
        )
        if extra_entries:
            for name, data in extra_entries.items():
                zf.writestr(name, data)
    return buf.getvalue()


def _build_zip_bomb_bytes() -> bytes:
    """构造高压缩比 zip：写入 2MB 全零 → 压缩后 ~2KB（ratio ≈ 1000×）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        # 2MB 全零高度可压缩
        zf.writestr("payload.bin", b"\x00" * (2 * 1024 * 1024))
    return buf.getvalue()


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def audit_log_calls(monkeypatch):
    """拦截 audit_logger.log_action 调用，返回 (调用参数列表)。"""
    from app.services import audit_logger_enhanced

    calls: list[dict] = []

    async def _capture(**kwargs):
        calls.append(kwargs)
        return kwargs

    mock = AsyncMock(side_effect=_capture)
    monkeypatch.setattr(type(audit_logger_enhanced.audit_logger), "log_action", mock)
    return calls


# ---------------------------------------------------------------------------
# 1. .exe 改名为 .xlsx（magic number 拒绝）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_exe_renamed_as_xlsx_is_rejected(audit_log_calls):
    # PE 文件头 "MZ"（Windows 可执行文件）
    pe_bytes = b"MZ\x90\x00" + b"\x00" * 1024
    file = _make_upload("evil.xlsx", pe_bytes, content_type=MIME_XLSX)

    uid = uuid.uuid4()
    pid = uuid.uuid4()
    with pytest.raises(HTTPException) as exc_info:
        await validate_upload_safety(
            file, user_id=uid, project_id=pid, ip_address="10.0.0.1"
        )

    assert exc_info.value.status_code == 415

    # 必有 upload_rejected 审计记录
    reject_events = [c for c in audit_log_calls if c.get("action") == "upload_rejected"]
    assert len(reject_events) == 1, audit_log_calls
    rej = reject_events[0]
    assert rej["user_id"] == uid
    assert rej["project_id"] == pid
    assert rej["ip_address"] == "10.0.0.1"
    assert rej["details"]["reason"] == "unsupported_file_type"
    assert rej["details"]["filename"] == "evil.xlsx"


# ---------------------------------------------------------------------------
# 2. zip bomb 拒绝
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_zip_bomb_is_rejected(audit_log_calls):
    bomb_bytes = _build_zip_bomb_bytes()
    # 高压缩 zip 以 .zip 上传（MIME=application/zip 允许，但压缩比会被拦）
    file = _make_upload("bomb.zip", bomb_bytes, content_type="application/zip")

    with pytest.raises(HTTPException) as exc_info:
        await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    assert exc_info.value.status_code == 400

    reject_events = [c for c in audit_log_calls if c.get("action") == "upload_rejected"]
    assert len(reject_events) == 1
    assert reject_events[0]["details"]["reason"] == "zip_bomb_suspected"
    assert reject_events[0]["details"]["uncompressed_size"] > 0
    assert reject_events[0]["details"]["ratio"] > 100


# ---------------------------------------------------------------------------
# 3. xlsx 宏文件拒绝（vbaProject.bin）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_xlsx_with_macro_is_rejected(audit_log_calls):
    xlsx_bytes = _build_valid_xlsx_bytes(
        extra_entries={"xl/vbaProject.bin": b"fake-vba-binary-payload"}
    )
    file = _make_upload("with_macro.xlsx", xlsx_bytes, content_type=MIME_XLSX)

    with pytest.raises(HTTPException) as exc_info:
        await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    assert exc_info.value.status_code == 400

    reject_events = [c for c in audit_log_calls if c.get("action") == "upload_rejected"]
    assert len(reject_events) == 1
    details = reject_events[0]["details"]
    assert details["reason"] == "macro_detected"
    assert details["offending_entry"].lower() == "xl/vbaproject.bin"


@pytest.mark.asyncio
async def test_xlsx_with_external_links_is_rejected(audit_log_calls):
    xlsx_bytes = _build_valid_xlsx_bytes(
        extra_entries={"xl/externalLinks/externalLink1.xml": b"<externalLink/>"}
    )
    file = _make_upload("with_extlink.xlsx", xlsx_bytes, content_type=MIME_XLSX)

    with pytest.raises(HTTPException) as exc_info:
        await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    assert exc_info.value.status_code == 400

    reject_events = [c for c in audit_log_calls if c.get("action") == "upload_rejected"]
    assert len(reject_events) == 1
    assert reject_events[0]["details"]["reason"] == "external_links_detected"


# ---------------------------------------------------------------------------
# 4. 大小上限（413）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_oversized_xlsx_is_rejected(audit_log_calls):
    xlsx_bytes = _build_valid_xlsx_bytes()
    file = _make_upload("huge.xlsx", xlsx_bytes, content_type=MIME_XLSX)
    # 人为注入 size 超过 500MB
    file.size = MAX_SIZE_BY_MIME[MIME_XLSX] + 1

    with pytest.raises(HTTPException) as exc_info:
        await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    assert exc_info.value.status_code == 413

    reject_events = [c for c in audit_log_calls if c.get("action") == "upload_rejected"]
    assert len(reject_events) == 1
    assert reject_events[0]["details"]["reason"] == "file_too_large"


# ---------------------------------------------------------------------------
# 5. 合法文件通过
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_xlsx_is_accepted(audit_log_calls):
    xlsx_bytes = _build_valid_xlsx_bytes()
    file = _make_upload("clean.xlsx", xlsx_bytes, content_type=MIME_XLSX)

    # 不应抛异常
    await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    accept_events = [c for c in audit_log_calls if c.get("action") == "upload_accepted"]
    reject_events = [c for c in audit_log_calls if c.get("action") == "upload_rejected"]
    assert len(reject_events) == 0
    assert len(accept_events) == 1
    assert accept_events[0]["details"]["mime"] == MIME_XLSX


@pytest.mark.asyncio
async def test_valid_csv_is_accepted(audit_log_calls):
    csv_bytes = b"\xef\xbb\xbfcode,name\n1001,test\n1002,demo\n"
    file = _make_upload("clean.csv", csv_bytes, content_type=MIME_CSV)

    await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    accept_events = [c for c in audit_log_calls if c.get("action") == "upload_accepted"]
    assert len(accept_events) == 1
    assert accept_events[0]["details"]["mime"] == MIME_CSV


# ---------------------------------------------------------------------------
# 6. File pointer 复位（确保校验后后续流程仍能读取）
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_file_pointer_resets_after_validation(audit_log_calls):
    xlsx_bytes = _build_valid_xlsx_bytes()
    file = _make_upload("clean.xlsx", xlsx_bytes, content_type=MIME_XLSX)

    await validate_upload_safety(file, user_id=uuid.uuid4(), project_id=uuid.uuid4())

    # 校验后应能重新从头读
    content = await file.read()
    assert content.startswith(b"PK\x03\x04")
    assert len(content) == len(xlsx_bytes)


class _NoUnboundedUpload(UploadFile):
    def __init__(self, payload: bytes):
        from starlette.datastructures import Headers

        super().__init__(
            filename="clean.xlsx",
            file=io.BytesIO(payload),
            size=None,
            headers=Headers({"content-type": MIME_XLSX}),
        )
        self.read_sizes: list[int] = []

    async def read(self, size: int = -1) -> bytes:
        assert size >= 0, "ZIP 安全扫描不得调用 UploadFile.read() 复制完整正文"
        self.read_sizes.append(size)
        return await super().read(size)


@pytest.mark.asyncio
async def test_xlsx_security_scan_uses_seekable_spool_without_unbounded_read(
    audit_log_calls,
):
    xlsx_bytes = _build_valid_xlsx_bytes()
    file = _NoUnboundedUpload(xlsx_bytes)

    await validate_upload_safety(
        file,
        user_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
    )

    assert file.read_sizes == [8192]
    assert file.file.tell() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("magic_mime", [None, "application/zip", "application/vnd.ms-excel.sheet.macroenabled.12", MIME_XLSX])
async def test_macro_free_xlsm_is_accepted_and_readable(audit_log_calls, monkeypatch, magic_mime):
    import openpyxl
    from app.services.ledger_import import upload_security
    from app.services.ledger_import.detector import detect_file

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["科目编码", "科目名称", "期初余额"])
    ws.append(["1001", "库存现金", 100])
    output = io.BytesIO()
    wb.save(output)
    content = output.getvalue()
    monkeypatch.setattr(upload_security, "_try_magic", lambda _: magic_mime)
    upload = _make_upload("余额表.xlsm", content, "application/vnd.ms-excel.sheet.macroEnabled.12")
    await validate_upload_safety(upload)
    assert upload.file.tell() == 0
    result = detect_file(content, "余额表.xlsm")
    assert not result.errors
    assert result.sheets
    assert [c.value for c in openpyxl.load_workbook(io.BytesIO(content)).active[2]] == ["1001", "库存现金", 100]


@pytest.mark.asyncio
@pytest.mark.parametrize("entry,reason", [
    ("xl/EXTERNALLINKS/externalLink1.xml", "external_links_detected"),
])
async def test_xlsm_forbidden_parts_are_rejected(audit_log_calls, entry, reason):
    upload = _make_upload("unsafe.xlsm", _build_valid_xlsx_bytes({entry: b"payload"}))
    with pytest.raises(HTTPException) as exc:
        await validate_upload_safety(upload)
    assert exc.value.status_code == 400
    assert audit_log_calls[-1]["details"]["reason"] == reason


@pytest.mark.asyncio
@pytest.mark.parametrize("filename,body", [
    ("fake.xlsm", b"MZ\x90\x00" + b"x" * 64),
    ("fake.xlsx", b"MZ\x90\x00" + b"x" * 64),
    ("fake.zip", b"MZ\x90\x00" + b"x" * 64),
])
async def test_spoofed_mime_does_not_override_missing_zip_signature(audit_log_calls, filename, body):
    file = _make_upload(filename, body, MIME_XLSX)
    with pytest.raises(HTTPException) as exc:
        await validate_upload_safety(file)
    assert exc.value.status_code == 415


@pytest.mark.asyncio
async def test_xlsm_with_macro_under_zip_magic_is_accepted(audit_log_calls, monkeypatch):
    from app.services.ledger_import import upload_security

    monkeypatch.setattr(upload_security, "_try_magic", lambda _: "application/zip")
    file = _make_upload("with_macro.xlsm", _build_valid_xlsx_bytes({"xl/vbaProject.bin": b"x"}), "application/zip")
    await validate_upload_safety(file)
    assert file.file.tell() == 0
    assert audit_log_calls[-1]["action"] == "upload_accepted"
    assert audit_log_calls[-1]["details"]["mime"] == upload_security.MIME_XLSM


@pytest.mark.asyncio
async def test_existing_macro_enabled_workbook_is_accepted_without_execution(audit_log_calls):
    """真实含 VBA 部件的仓库模板可安全读取，且上传校验不修改原文件。"""
    from pathlib import Path
    import hashlib
    from app.services.ledger_import.detector import detect_file_from_path
    from app.services.ledger_import.upload_security import MIME_XLSM

    path = Path(__file__).resolve().parents[2] / "wp_templates" / "B" / (
        "B30-2A 组成部分重要性及审计范围（2021年6月）.xlsm"
    )
    original_digest = hashlib.sha256(path.read_bytes()).digest()
    with path.open("rb") as stream:
        upload = UploadFile(
            filename=path.name, file=stream, size=path.stat().st_size,
        )
        await validate_upload_safety(upload)
        assert stream.tell() == 0
    assert hashlib.sha256(path.read_bytes()).digest() == original_digest
    assert audit_log_calls[-1]["action"] == "upload_accepted"
    assert audit_log_calls[-1]["details"]["mime"] == MIME_XLSM
    detection = detect_file_from_path(str(path))
    assert detection.sheets and not detection.errors


@pytest.mark.asyncio
async def test_macro_xlsm_with_external_link_still_rejected(audit_log_calls):
    upload = _make_upload("unsafe.xlsm", _build_valid_xlsx_bytes({
        "xl/vbaProject.bin": b"macro",
        "xl/externalLinks/externalLink1.xml": b"<externalLink/>",
    }))
    with pytest.raises(HTTPException) as exc:
        await validate_upload_safety(upload)
    assert exc.value.status_code == 400
    assert audit_log_calls[-1]["details"]["reason"] == "external_links_detected"


@pytest.mark.asyncio
async def test_xlsm_zip_bomb_with_macro_still_rejected(audit_log_calls):
    upload = _make_upload("bomb.xlsm", _build_valid_xlsx_bytes({
        "xl/vbaProject.bin": b"macro",
        "xl/worksheets/sheet1.xml": b"0" * (2 * 1024 * 1024),
    }))
    with pytest.raises(HTTPException) as exc:
        await validate_upload_safety(upload)
    assert exc.value.status_code == 400
    assert audit_log_calls[-1]["details"]["reason"] == "zip_bomb_suspected"


@pytest.mark.asyncio
async def test_zip_renamed_xlsm_without_workbook_is_rejected(audit_log_calls):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as zf:
        zf.writestr("payload.txt", "not a workbook")
    file = _make_upload("fake.xlsm", output.getvalue(), MIME_XLSX)
    with pytest.raises(HTTPException) as exc:
        await validate_upload_safety(file)
    assert exc.value.status_code == 415
    assert audit_log_calls[-1]["details"]["reason"] == "unsupported_file_type"
