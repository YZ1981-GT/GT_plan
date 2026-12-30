"""公式推送运行结果（纯数据，不引用 ORM 对象：dry_run 回滚保存点后仍可安全读取）。

spec: chain-closure-phase2-formula-push-engine · 任务 10（由 engine.py 拆出，行数门禁 ≤800）
"""
from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.services.formula_push.skip_classification import SKIP_LIKE_ACTIONS, classify_push_item

logger = logging.getLogger(__name__)

#: 判定动作之外的两种结果
SKIPPED = "skipped"
CONFLICT = "conflict"
FALLBACK_TO_TOTAL = "fallback_to_total"  # spec: formula-push-note-row-matching · 需求 1.1
#: 写入归属矩阵拒写（spec formula-writer-ownership-and-stale design §13）：该格不归公式推送，未写
BLOCKED = "blocked"


def record_entry_checks(result: "RunResult", binding: Any, overlay: Any, wp_code: str) -> None:
    """取绑定的结构化勾稽结果记入运行结果（绑定没有 ``entry_checks`` 视为无勾稽）。

    与 ``entry_warnings`` 同级调用；勾稽只是留痕，异常只记日志、不影响本底稿写入。
    """
    try:
        for check in getattr(binding, "entry_checks", lambda _o: [])(overlay):
            result.add_check(wp_code, check)
    except Exception:  # noqa: BLE001 — 勾稽留痕失败不阻断推送
        logger.warning("公式推送：%s 勾稽结果产出失败，本次运行记录不含该底稿勾稽", wp_code, exc_info=True)


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _jsonable(value: Any) -> Any:
    """JSONB 可存的值（Decimal → float；非有限数 → None）。"""
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


@dataclass
class PushItem:
    """运行明细里的一项（一个目标的判定结果，或一个跳过原因）。"""

    rule_id: str
    stage: str
    domain: str
    addr_id: str | None
    action: str
    state: str | None = None
    formula: Any = None
    current: Any = None
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = {k: _jsonable(v) for k, v in asdict(self).items()}
        # 逐项分类写进运行明细，同一批次可与回执 skip_categories / review_reasons 逐条核对
        if self.action in SKIP_LIKE_ACTIONS:
            data["category"] = classify_push_item(self.action, self.reason)
        return data


@dataclass
class RunResult:
    """一次推送的结果（纯数据，不引用 ORM 对象：dry_run 回滚保存点后仍可安全读取）。"""

    project_id: UUID
    year: int
    trigger: str
    dry_run: bool = False
    run_id: UUID | None = None
    status: str = "succeeded"
    items: list[PushItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    workpapers: list[dict[str, Any]] = field(default_factory=list)
    #: 实际写入的底稿条目 id（SSE 给前端提示条用）
    changed_items: list[str] = field(default_factory=list)
    #: 实际写入的附注章节
    note_sections: list[str] = field(default_factory=list)
    #: 有写入的底稿
    wp_ids: list[str] = field(default_factory=list)
    forced: list[str] = field(default_factory=list)
    #: 写入归属矩阵拒写的附注格 ``[{section, table, field, writer_id, owner_id, reason_code, reason, row, ...}]``
    blocked_writes: list[dict[str, Any]] = field(default_factory=list)
    #: 结构化勾稽结果 ``[{wp_code, check_id, ok, diff, message[, warn]}]``（只进运行记录 detail，不进 SSE / 接口摘要）
    checks: list[dict[str, Any]] = field(default_factory=list)
    #: 写进已裁剪页签的格（提交后由 after_commit 标注，前 50 条；总数见 trimmed_write_count）
    trimmed_writes: list[dict[str, Any]] = field(default_factory=list)
    trimmed_write_count: int = 0

    def count(self, *actions: str) -> int:
        return sum(1 for i in self.items if i.action in actions)

    @property
    def written_count(self) -> int:
        return self.count("write")

    @property
    def unchanged_count(self) -> int:
        return self.count("unchanged")

    @property
    def kept_count(self) -> int:
        return self.count("keep_locked", "keep_manual", "keep_pending")

    @property
    def skipped_count(self) -> int:
        """跳过（含归属拒写：该格没写，与跳过同计入运行记录）。"""
        return self.count(SKIPPED, CONFLICT, BLOCKED)

    @property
    def blocked_count(self) -> int:
        return self.count(BLOCKED)

    def blocked_payload(self) -> list[dict[str, Any]]:
        return [{k: _jsonable(v) for k, v in item.items()} for item in self.blocked_writes]

    @property
    def stages(self) -> list[str]:
        """有实际写入的阶段（前端据此判断：只有源值阶段有写入才弹提示条）。"""
        return sorted({i.stage for i in self.items if i.action == "write"})

    def add_warning(self, text: str) -> None:
        if text and text not in self.warnings:
            self.warnings.append(text)

    def add_check(self, wp_code: str, check: dict[str, Any]) -> None:
        """记一项勾稽结果；旧布尔形状不变，显式 ``not_executed`` 保留数据不足原因。"""
        status = check.get("status")
        if status not in (None, "not_executed"):
            raise ValueError(f"未知勾稽状态: {status!r}")
        entry = {"wp_code": wp_code, "check_id": str(check["check_id"]),
                 "diff": _jsonable(check.get("diff")), "message": str(check.get("message") or "")}
        if status == "not_executed":
            if check.get("ok") is not None or check.get("diff") is not None:
                raise ValueError("not_executed 勾稽不得带布尔结论或差额")
            reason_code = str(check.get("reason_code") or "").strip()
            reason = str(check.get("reason") or "").strip()
            if not reason_code or not reason:
                raise ValueError("not_executed 勾稽必须带 reason_code / reason")
            entry.update(status=status, ok=None, diff=None, reason_code=reason_code, reason=reason)
        else:
            if not isinstance(check.get("ok"), bool):
                raise ValueError("已执行勾稽的 ok 必须是 bool")
            entry["ok"] = check["ok"]
        if "warn" in check:
            entry["warn"] = bool(check["warn"])
        if all((c["wp_code"], c["check_id"]) != (wp_code, entry["check_id"]) for c in self.checks):
            self.checks.append(entry)

    def summary(self) -> dict[str, Any]:
        """接口 / SSE 用的摘要（不含逐项明细）。"""
        return {
            "project_id": str(self.project_id),
            "year": self.year,
            "run_id": str(self.run_id) if self.run_id else None,
            "trigger": self.trigger,
            "dry_run": self.dry_run,
            "status": self.status,
            "written_count": self.written_count,
            "unchanged_count": self.unchanged_count,
            "kept_count": self.kept_count,
            "skipped_count": self.skipped_count,
            "blocked_count": self.blocked_count,
            "stages": self.stages,
            "wp_ids": list(self.wp_ids),
            "changed_items": list(self.changed_items),
            "note_sections": list(self.note_sections),
            "warnings": list(self.warnings),
            "blocked_writes": self.blocked_payload(),
            "trimmed_write_count": self.trimmed_write_count,
            "trimmed_writes": [dict(t) for t in self.trimmed_writes],
        }

    def detail(self) -> dict[str, Any]:
        """运行记录 ``formula_push_run.detail``。"""
        return {
            "wp": list(self.workpapers),
            "items": [i.as_dict() for i in self.items],
            "warnings": list(self.warnings),
            "changed_items": list(self.changed_items),
            "note_sections": list(self.note_sections),
            "stages": self.stages,
            "forced": list(self.forced),
            "blocked_writes": self.blocked_payload(),
            "checks": [dict(c) for c in self.checks],
        }
