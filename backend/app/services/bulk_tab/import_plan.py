"""批量导入的对齐计划与整包检查（纯函数，不访问数据库）。

从 ``bulk_import_service`` 拆出（该文件已超行数门），spec ``writer-bulk-m10-review-followups``：

* ``align``：写入目标以**当前项目**的导入拓扑为准；manifest 里的 ``wp_id`` 只用于一致性核对（R3）。
* ``is_unchanged``：文件与导出时一致 ⇒ 不写库。回填时没动过的表若照样导入，会用导出时的旧内容
  覆盖库里此后的修改；空白模板表还会写入 ``[]`` 清空明细（R2.3）。
* ``package_binding_failure``：包属于其他项目或导出后底稿已重建 ⇒ 整包拒绝的中文原因（R3.2）。
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.services.bulk_tab.xlsx_content_hash import xlsx_content_sha256

UNCHANGED_REASON = "自导出后未修改，已跳过（不会覆盖库中数据）"


@dataclass
class AlignedItem:
    """align() 对齐后的单个条目。"""

    sheet_code: str
    wp_id: str
    api_prefix: str
    zip_path: str
    status: str  # wp 当前工作流 status
    blocked: bool = False
    block_reason: str | None = None
    missing: bool = False  # manifest 中有但 ZIP 无文件
    unlisted: bool = False  # ZIP 中有但 manifest 中无
    import_order: int = 999
    unchanged: bool = False  # 与导出时一致：不写库、不建快照


@dataclass
class ImportPlan:
    """对齐后的导入计划。"""

    items: list[AlignedItem] = field(default_factory=list)
    unlisted_paths: list[str] = field(default_factory=list)
    #: manifest 给了与当前项目拓扑不同的 wp_id 的 sheet_code
    binding_conflicts: list[str] = field(default_factory=list)

    @property
    def writable_wp_ids(self) -> list[uuid.UUID]:
        """需要写入的底稿 ID 列表（去重）。"""
        seen: set[str] = set()
        result: list[uuid.UUID] = []
        for item in self.items:
            if item.blocked or item.missing or item.unchanged or not item.wp_id:
                continue
            if item.wp_id not in seen:
                seen.add(item.wp_id)
                result.append(uuid.UUID(item.wp_id))
        return result

    def topo_order(self) -> list[AlignedItem]:
        """按导入顺序返回条目（已由 list_import_sheets 排好拓扑序）。"""
        return self.items


def align(
    manifest_files: list[dict[str, Any]],
    topo_sheets: list[dict[str, Any]],
    zip_file_list: list[str],
) -> ImportPlan:
    """对齐 manifest 条目与 ZIP 实际文件列表。

    - manifest 中有但 ZIP 中无对应文件 → missing（Req 2.8）
    - ZIP 中有 xlsx 但 manifest 未登记 → unlisted（Req 2.9）
    - 返回的 items 按 topo_sheets 顺序排列（Req 2.2）
    - 写入目标 ``wp_id`` 取 topo_sheets（当前项目）；manifest 的 ``wp_id`` 与之不同记入
      ``binding_conflicts``，由调用方整包拒绝
    """
    manifest_by_code: dict[str, dict[str, Any]] = {}
    for mf in manifest_files:
        code = mf.get("sheet_code", "")
        if code:
            manifest_by_code[code] = mf

    # 导出时写的附加文件（`_底稿目录.xlsx`、`_报表/`、`_试算表/`）不是底稿 Tab，不算未登记
    zip_xlsx_set = {p for p in zip_file_list if p.endswith(".xlsx") and not p.startswith("_")}
    manifest_zip_paths: set[str] = set()
    plan = ImportPlan()

    for ts in topo_sheets:
        code = ts.get("sheet_code", "")
        mf = manifest_by_code.get(code)
        if not mf:
            continue  # 当前项目有、manifest 无 —— 不在本包范围
        zip_path = mf.get("zip_path", "")
        manifest_zip_paths.add(zip_path)
        wp_id = str(ts.get("wp_id") or "")
        # 写入目标改落科目主底稿之前导出的包，记的是页签解析到的子底稿 id（拓扑的 resolved_wp_id），同样算一致
        accepted = {wp_id, str(ts.get("resolved_wp_id") or "")} - {""}
        declared = str(mf.get("wp_id") or "")
        if declared and wp_id and declared not in accepted:
            plan.binding_conflicts.append(code)
        plan.items.append(
            AlignedItem(
                sheet_code=code,
                wp_id=wp_id,
                api_prefix=mf.get("api_prefix", "") or ts.get("api_prefix", ""),
                zip_path=zip_path,
                status="",  # 将由 WorkflowGate 填充
                missing=bool(zip_path and zip_path not in zip_xlsx_set),
                import_order=mf.get("import_order", 999),
            )
        )

    plan.unlisted_paths = [zp for zp in zip_xlsx_set if zp not in manifest_zip_paths]
    return plan


def is_unchanged(entry: dict[str, Any], payload: bytes) -> bool:
    """文件与导出时一致：原始字节摘要相同，或 XLSX 语义哈希相同（解压后原样重新打包时字节会变）。

    v1.0.678 的包把语义哈希写进了 ``sha256``、没有 ``content_sha256``，按语义哈希再比一次；更早的包
    ``sha256`` 是原始字节摘要，与语义哈希永不相等，不会被误判为未修改。
    """
    raw = str(entry.get("sha256") or "")
    if raw and hashlib.sha256(payload).hexdigest() == raw:
        return True
    content = str(entry.get("content_sha256") or "") or raw
    return bool(content) and xlsx_content_sha256(payload) == content


def _same_project(left: object, right: object) -> bool:
    try:
        return uuid.UUID(str(left)) == uuid.UUID(str(right))
    except (TypeError, ValueError):
        return str(left) == str(right)


def package_binding_failure(manifest: dict[str, Any], project_id: object, plan: ImportPlan) -> str | None:
    """ZIP 不属于当前项目时返回中文原因；属于则返回 None。"""
    declared = manifest.get("project_id")
    if declared and not _same_project(declared, project_id):
        return (
            "导入被拒绝：该 ZIP 导出自其他项目，不能导入到当前项目。"
            "请在当前项目重新导出后再填写、导入。"
        )
    if plan.binding_conflicts:
        sample = "、".join(plan.binding_conflicts[:5])
        return (
            f"导入被拒绝：ZIP 中 {len(plan.binding_conflicts)} 张表（{sample}）对应的底稿与当前项目不一致，"
            "可能是导出后重新生成过底稿。请重新导出后再填写、导入。"
        )
    return None
