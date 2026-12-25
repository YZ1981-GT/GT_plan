"""对 XLSX 语义内容生成稳定哈希，忽略 ZIP 容器与导出时间噪声。"""
from __future__ import annotations

import hashlib
import io
import zipfile

# Office 每次导出都会改 created/modified；它不属于底稿 Tab 数据内容。
_VOLATILE_MEMBERS = frozenset({"docProps/core.xml"})


def xlsx_content_sha256(payload: bytes) -> str:
    """按成员名和解压后内容哈希；非 XLSX 保持原始字节哈希。"""
    raw_digest = hashlib.sha256(payload).hexdigest()
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            members = sorted(
                info.filename
                for info in archive.infolist()
                if not info.is_dir() and info.filename not in _VOLATILE_MEMBERS
            )
            if "[Content_Types].xml" not in members or not any(
                name.startswith("xl/") for name in members
            ):
                return raw_digest
            digest = hashlib.sha256()
            for name in members:
                name_bytes = name.encode("utf-8")
                content = archive.read(name)
                digest.update(len(name_bytes).to_bytes(4, "big"))
                digest.update(name_bytes)
                digest.update(len(content).to_bytes(8, "big"))
                digest.update(content)
            return digest.hexdigest()
    except (OSError, ValueError, zipfile.BadZipFile):
        return raw_digest
