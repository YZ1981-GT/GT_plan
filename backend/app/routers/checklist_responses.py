"""核对表填写响应 CRUD 端点

GET /api/workpapers/{wp_id}/checklist-responses — 获取已填写数据
PUT /api/workpapers/{wp_id}/checklist-responses — 批量保存（单次提交整章节）

章节适用性: 使用特殊 item_id 前缀 TOC-S01, TOC-S02 等存储章节级 applicable(Y/N)
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.deps import get_current_user, require_wp_edit_permission
from app.models.core import User
from app.routers._wp_gate import enforce_wp_gate
from app.services.checklist_response_cas import (
    lock_and_check_versions as _lock_and_check_versions,
)
from app.services.review_rbac_guard import check_rbac, check_sign_lock, extract_base_level

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/workpapers/{wp_id}/checklist-responses",
    tags=["checklist-responses"],
)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class ChecklistResponseItem(BaseModel):
    """单条核对表响应。if_match 缺省时保持兼容的 last-write-wins。"""
    item_id: str
    conclusion: Optional[str] = None  # 'Y'/'N'/'NA'/null
    remark: Optional[str] = None
    wp_ref: Optional[str] = None
    if_match: Optional[str] = None


class ChecklistResponseOut(BaseModel):
    """返回给前端的稳定响应，version 可用于下一次 if_match。"""
    id: uuid.UUID
    item_id: str
    conclusion: Optional[str] = None
    remark: Optional[str] = None
    wp_ref: Optional[str] = None
    updated_by: Optional[uuid.UUID] = None
    updated_at: Optional[str] = None
    version: Optional[str] = None
    overwritten: bool = False


class BatchSaveRequest(BaseModel):
    """批量保存请求体。

    ``require_if_match`` 是渐进迁移开关：新客户端固定为 True，既有行缺版本时
    fail-visible 428；旧客户端省略时暂时保留 LWW，待调用面清零后移除兼容。
    """
    project_id: Optional[uuid.UUID] = None
    items: list[ChecklistResponseItem]
    require_if_match: bool = False


# ---------------------------------------------------------------------------
# GET — 获取该底稿所有填写数据
# ---------------------------------------------------------------------------


def _version_of(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _collection_etag(items: list[ChecklistResponseOut]) -> str:
    material = "\n".join(f"{item.item_id}:{item.version or ''}" for item in items)
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return f'W/"{digest}"'


@router.get("", response_model=list[ChecklistResponseOut])
async def get_checklist_responses(
    wp_id: uuid.UUID,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取指定底稿的所有核对表填写响应（含稳定版本和集合 ETag）。"""
    # Wp_Bound_Gate：读取任何 checklist 正文之前完成授权判定（Req 8.1/8.5）。
    # 无 project_id → gate 从 wp_id 反查资源真实 project（Binding_Minimum）。
    await enforce_wp_gate(
        db, current_user,
        entrypoint="workpaper.checklist_read", action="read_checklist", method="GET",
        wp_id=wp_id, entry_family="checklist",
        route_name="/api/workpapers/{wp_id}/checklist-responses",
    )
    result = await db.execute(
        text("""
            SELECT id, item_id, conclusion, remark, wp_ref, updated_by, updated_at
            FROM checklist_responses
            WHERE wp_id = :wp_id
            ORDER BY item_id
        """),
        {"wp_id": str(wp_id)},
    )
    rows = result.fetchall()
    items = [
        ChecklistResponseOut(
            id=row.id,
            item_id=row.item_id,
            conclusion=row.conclusion,
            remark=row.remark,
            wp_ref=row.wp_ref,
            updated_by=row.updated_by,
            updated_at=_version_of(row.updated_at),
            version=_version_of(row.updated_at),
        )
        for row in rows
    ]
    response.headers["ETag"] = _collection_etag(items)
    return items


# ---------------------------------------------------------------------------
# PUT — 批量保存（UPSERT 整章节）
# ---------------------------------------------------------------------------


@router.put("")
async def batch_save_checklist_responses(
    wp_id: uuid.UUID,
    body: BatchSaveRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_wp_edit_permission()),
):
    """原子批量 UPSERT；可选 if_match 冲突保护，缺省保持 LWW 兼容。"""
    import time as _time
    from app.services.wp_metrics import wp_metrics

    if not body.items:
        return []

    _save_t0 = _time.perf_counter()
    _save_status = "success"

    # Wp_Bound_Gate：产生任何持久化副作用之前完成授权判定（Req 8.1/8.5）。
    # save_checklist 为内容写；assignee 仅在被委派 sheet 上允许、reviewer 禁止通用 checklist 写、
    # History_Only 写入统一 404（矩阵与 grant 已保证）。无 project_id → gate 反查。
    await enforce_wp_gate(
        db, current_user,
        entrypoint="workpaper.checklist_save", action="save_checklist", method="PUT",
        wp_id=wp_id, project_id=body.project_id, entry_family="checklist",
        route_name="/api/workpapers/{wp_id}/checklist-responses",
    )

    context_result = await db.execute(
        text("""
            SELECT wp.project_id, wi.wp_code, p.audit_year
            FROM working_paper wp
            LEFT JOIN wp_index wi ON wi.id = wp.wp_index_id
            LEFT JOIN projects p ON p.id = wp.project_id
            WHERE wp.id = :wp_id
            LIMIT 1
        """),
        {"wp_id": str(wp_id)},
    )
    context = context_result.fetchone()
    if context is None:
        raise HTTPException(status_code=404, detail="底稿不存在")

    resolved_project_id = context.project_id
    if body.project_id and str(body.project_id) != str(resolved_project_id):
        raise HTTPException(status_code=422, detail={
            "code": "project_mismatch",
            "message": "project_id 与目标底稿所属项目不一致",
            "atomic": True,
        })

    duplicate_ids = sorted({
        item.item_id for item in body.items
        if sum(candidate.item_id == item.item_id for candidate in body.items) > 1
    })
    if duplicate_ids:
        raise HTTPException(status_code=422, detail={
            "code": "duplicate_item",
            "item_id": duplicate_ids[0],
            "message": "同一批次不得重复提交相同 item_id",
            "atomic": True,
        })

    # 复核表继续叠加既有专项 RBAC/签字锁；通用编辑权已由依赖统一校验。
    wp_code_val = context.wp_code
    if wp_code_val and extract_base_level(wp_code_val):
        rbac_denied = await check_rbac(db, current_user.id, resolved_project_id, wp_code_val)
        if rbac_denied:
            raise HTTPException(status_code=403, detail="无权编辑此级别复核表")
        locked, _, _ = await check_sign_lock(db, resolved_project_id, wp_code_val)
        if locked:
            raise HTTPException(status_code=403, detail="复核表已锁定")

    # ── 公式推送独占键剔除（spec: formula-push-all-subjects-rollout · Task 12 · 需求 4.3）──
    # 已接入推送的底稿，item_id 属于独占集合的条目从本批剔除、不落库。
    # 推送引擎经 WorkpaperMutationAdapter 写入（不经本端点），不受影响。
    skipped_owned_keys: list[str] = []
    if wp_code_val and body.items:
        import re as _re

        _primary_match = _re.match(r"^([A-Z]\d+)", wp_code_val)
        if _primary_match:
            _primary_code = _primary_match.group(1)
            try:
                from app.services.formula_push.owned_keys import owned_item_ids

                _owned_for_code = owned_item_ids(_primary_code)
            except Exception:
                _owned_for_code = frozenset()
            if _owned_for_code:
                # 宽限期：该项目从未成功推送过 → 跳过独占键剔除，允许前端双写
                # spec: formula-push-all-subjects-rollout · design §5.3 风险缓解
                try:
                    from app.services.formula_push.owned_keys import has_any_push_run

                    _has_run = await has_any_push_run(db, resolved_project_id)
                except Exception:
                    _has_run = True  # 查询异常 → 安全侧，执行剔除
                if not _has_run:
                    logger.debug(
                        "checklist_save: 项目 %s 的 %s 尚未推送过，宽限独占键剔除",
                        resolved_project_id, _primary_code,
                    )
                    _owned_for_code = frozenset()  # 跳过剔除

                kept_items = []
                for item in body.items:
                    if item.item_id in _owned_for_code:
                        skipped_owned_keys.append(item.item_id)
                    else:
                        kept_items.append(item)
                if skipped_owned_keys:
                    logger.info(
                        "checklist_save: 剔除 %d 个公式推送独占键 wp_id=%s wp_code=%s keys=%s",
                        len(skipped_owned_keys), wp_id, wp_code_val, skipped_owned_keys[:5],
                    )
                    body.items = kept_items

    try:
        existing_versions = await _lock_and_check_versions(
            db,
            wp_id,
            body.items,
            require_if_match=body.require_if_match,
        )
        results = await _do_batch_save(
            db,
            wp_id,
            body,
            current_user,
            datetime.now(timezone.utc),
            resolved_project_id,
            existing_versions,
        )
        # G7 源变更后标记已联动的合并底稿过期，提示重新预览导入
        try:
            from app.services.g7_consol_linkage_service import (
                SOURCE_KEYS as _G7_LINK_KEYS,
                mark_consol_linkage_stale_from_g7,
            )
            touched = [item.item_id for item in body.items if item.item_id in _G7_LINK_KEYS]
            if touched and resolved_project_id:
                year_val = int(context.audit_year) if context.audit_year else None
                await mark_consol_linkage_stale_from_g7(
                    db,
                    resolved_project_id,
                    year=year_val,
                    touched_keys=touched,
                )
        except Exception:
            logger.exception(
                "标记 G7→合并联动过期失败 wp_id=%s project_id=%s",
                wp_id,
                resolved_project_id,
            )
        await db.commit()
    except HTTPException as exc:
        await db.rollback()
        _save_status = "conflict" if exc.status_code in (409, 428) else "error"
        _elapsed_ms = (_time.perf_counter() - _save_t0) * 1000
        wp_metrics.observe_save(_elapsed_ms, status=_save_status)
        if not isinstance(exc.detail, dict):
            exc.detail = {
                "code": "invalid_item" if exc.status_code == 422 else "save_failed",
                "item_id": _infer_error_item_id(body.items, str(exc.detail)),
                "message": str(exc.detail),
                "atomic": True,
            }
        raise
    except Exception as exc:
        await db.rollback()
        _save_status = "error"
        _elapsed_ms = (_time.perf_counter() - _save_t0) * 1000
        wp_metrics.observe_save(_elapsed_ms, status=_save_status)
        logger.error(
            "checklist_responses batch_save 未预期异常: wp_id=%s error=%s",
            wp_id,
            exc,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail={
            "code": "save_failed",
            "message": f"保存异常: {type(exc).__name__}",
            "atomic": True,
        }) from exc

    # 成功路径：记录指标
    _elapsed_ms = (_time.perf_counter() - _save_t0) * 1000
    wp_metrics.observe_save(_elapsed_ms, status="success")

    await _publish_checklist_saved(
        project_id=resolved_project_id,
        wp_id=wp_id,
        wp_code=wp_code_val,
        year=context.audit_year,
        item_ids=[item.item_id for item in body.items],
        user_id=current_user.id,
    )
    if skipped_owned_keys:
        return {"items": results, "skipped_owned_keys": skipped_owned_keys}
    return results


def _infer_error_item_id(items: list[ChecklistResponseItem], detail: str) -> str | None:
    for item in items:
        if item.conclusion is not None and repr(item.conclusion) in detail:
            return item.item_id
    return items[0].item_id if items else None


async def _publish_checklist_saved(
    *,
    project_id: uuid.UUID,
    wp_id: uuid.UUID,
    wp_code: str | None,
    year: int | None,
    item_ids: list[str],
    user_id: uuid.UUID | None = None,
) -> None:
    """提交成功后接入既有 WORKPAPER_SAVED；失败不回滚已提交数据。

    带上保存人：附注刷新等下游据此记 `updated_by`（R7.2），缺了只能记成系统重算。
    """
    try:
        e1_sources_synced = False
        if str(wp_code or "").split("-")[0].strip().upper() == "E1" and year is not None:
            from app.services.formula_hub.linkage_e1 import on_e1_saved

            # T1 已提交；这里用独立事务同步来源。失败不破坏业务保存，后面的事件会再试一次。
            e1_sources_synced = await on_e1_saved(project_id, int(year), wp_id, user_id) is not None
        from app.models.audit_platform_schemas import EventPayload, EventType
        from app.services.event_bus import event_bus

        await event_bus.publish(EventPayload(
            event_type=EventType.WORKPAPER_SAVED,
            project_id=project_id,
            year=year,
            extra={
                "wp_id": str(wp_id),
                "wp_code": wp_code,
                "trigger": "checklist_response_save",
                "item_ids": item_ids,
                "atomic": True,
                **({"e1_sources_synced": True} if e1_sources_synced else {}),
                **({"user_id": str(user_id)} if user_id else {}),
            },
        ))
    except Exception as exc:  # 事件是提交后副作用，不得反向破坏持久化
        logger.warning(
            "checklist save event publish failed wp=%s items=%d: %s",
            wp_id,
            len(item_ids),
            exc,
        )


async def _do_batch_save(
    db,
    wp_id,
    body,
    current_user,
    now,
    resolved_project_id,
    existing_versions: dict[str, str],
):
    """实际执行批量保存；只写/flush，不 commit，由路由统一控制原子事务。"""

    # UPSERT: INSERT ... ON CONFLICT (wp_id, item_id) DO UPDATE
    upsert_sql = text("""
        INSERT INTO checklist_responses (project_id, wp_id, item_id, conclusion, remark, wp_ref, updated_by, created_at, updated_at)
        VALUES (:project_id, :wp_id, :item_id, :conclusion, :remark, :wp_ref, :updated_by, :now, :now)
        ON CONFLICT (wp_id, item_id) DO UPDATE SET
            conclusion = EXCLUDED.conclusion,
            remark = EXCLUDED.remark,
            -- 缺省字段是局部编辑，不得把既有交叉引用静默清空；显式 null 才清除。
            wp_ref = CASE
                WHEN :wp_ref_provided THEN EXCLUDED.wp_ref
                ELSE checklist_responses.wp_ref
            END,
            updated_by = EXCLUDED.updated_by,
            updated_at = EXCLUDED.updated_at
        RETURNING id, item_id, conclusion, remark, wp_ref, updated_by, updated_at
    """)

    # 写入前先完整校验 E1 银行行身份，避免坏项排在批次后部时产生局部写入。
    for item in body.items:
        if item.item_id == "E1-bank-detail-rows" and item.remark not in (None, ""):
            from app.services.formula_hub.e1_bank_identity import bank_row_identity_issues

            issues = bank_row_identity_issues(item.remark)
            if issues:
                raise HTTPException(status_code=422, detail={
                    "code": "invalid_e1_bank_row_identity", "item_id": item.item_id,
                    "message": "E1-3 银行明细存在缺失、重复或无效的行 id，请重新打开底稿后保存",
                    "issues": issues, "atomic": True,
                })

    results = []
    for item in body.items:
        # Validate conclusion value
        if item.conclusion is not None:
            # TOC-前缀 = 章节适用性，用 Y/N
            if item.item_id.startswith("TOC-"):
                if item.conclusion not in ("Y", "N"):
                    raise HTTPException(
                        status_code=422,
                        detail=f"章节适用性 conclusion 值必须为 'Y'/'N' 或 null，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("A1-11-"):
                # A1-11 签发流转控制表：签字Y, 首次承接Y/N, 不适用NA, 业务分类A/B/C
                allowed = ("Y", "N", "NA", "A", "B", "C")
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"A1-11 conclusion 值必须为 Y/N/NA/A/B/C 或 null，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("B50-"):
                # 须覆盖 B50 页面写进 conclusion 的全部下拉值（守卫 test_checklist_conclusion_options_whitelisted）
                allowed = (
                    "H", "M", "L",
                    "Y", "N", "NA",
                    "B22A", "B23", "confirmation", "industry", "discussion",
                    "prior_audit", "management_interview", "other", "b2_predecessor",
                    "control_env", "management_integrity",
                    "economic_env", "industry_factor",
                    "D", "E", "F", "G", "I", "J", "K", "pervasive", "scot", "amount_only",
                    "high", "medium", "low", "none", "substantive", "combined",
                    "fraud", "error", "going_concern", "fs", "assertion", "both",
                )
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"B50 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("B22A-"):
                allowed = (
                    "设计有效", "设计无效", "已实施", "未实施", "不适用",
                    "Y", "N", "NA",
                    "是", "否",
                    "有效", "部分有效", "无效",
                    "高", "中", "低",
                )
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"B22A conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("B22C-"):
                # B22C 评价设计有效性缺陷汇总：两级缺陷判断（控制缺陷/值得关注的缺陷）+ 要素结论 +
                # 结构化 JSON（缺陷明细存 remark），conclusion 存判断标记或恒 null，跳过严格白名单。
                pass
            elif item.item_id.startswith("B22B-"):
                allowed = (
                    "重大缺陷", "重要缺陷", "一般缺陷",
                    "设计缺陷", "运行缺陷",
                    "Y", "N",
                    "存在重大缺陷", "存在重要缺陷", "仅存在一般缺陷", "未发现控制缺陷",
                )
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"B22B conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("B23-"):
                # B23 业务层面控制（14 循环重做）：流程/循环结论 + 穿行/控制测试结论 +
                # 控制矩阵枚举（认定/预防检查/控制类型/频率/是否类）+ 缺陷分级 + 签字/适用性。
                allowed = (
                    # 流程/循环级结论
                    "设计有效且已实施", "设计有效但未有效实施", "设计无效", "不适用",
                    # 穿行测试结论（旧）+ 穿行是否按设计执行（新）
                    "控制有效运行", "控制未有效运行", "未执行穿行",
                    # 控制测试运行有效性结论
                    "有效", "无效",
                    # 控制频率
                    "每笔", "每日", "每周", "每月", "每季", "每年", "不定期", "定期",
                    # 认定
                    "存在", "发生", "完整性", "准确性", "计价分摊", "权利义务", "列报",
                    # 预防性/检查性
                    "预防性", "检查性",
                    # 控制类型（一级/二级常见值）
                    "授权和审批", "监督控制", "信息处理", "实物控制", "职责分离", "绩效评价复核",
                    "有权人员批准", "安全访问控制", "复核其他控制的执行情况",
                    # 缺陷类型 + 严重程度（A14-4）
                    "缺乏控制", "设计不合理", "未执行",
                    "重大缺陷", "重要缺陷", "一般缺陷",
                    # 是否类通用值 + 签字/适用性标记
                    "是", "否", "Y", "N",
                )
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"B23 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("B30-"):
                # B30 集团审计范围确定：分类 + 范围类型 + 组成部分类型 + 独立性 + 胜任能力 + 签字标记
                allowed = (
                    "重要组成部分", "非重要组成部分", "不重要组成部分",
                    "全面审计", "特定项目审计", "分析性程序", "不执行程序",
                    "子公司", "分公司", "合营企业", "联营企业", "分部",
                    "已确认", "未确认", "不适用",
                    "充分", "需补充", "不充分",
                    "Y", "N",
                )
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"B30 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("B2-"):
                # B2 前任-后任 CPA 沟通：前任基础信息/适用性/B2-12 评价(9步+7点判断矩阵)/
                # B2-5 决策向导等均自由格式（JSON 或文本存 remark，conclusion 常为 null 或
                # 是/否/不适用等判断值），跳过白名单校验。注：不匹配 B22A-/B23-/B30-/B50- 等。
                pass
            elif item.item_id.startswith("a171-"):
                # A17-1 重大事项概要汇总：签字=任意字符串(姓名/日期)，章节=null(存remark)
                pass  # no validation — conclusion is freeform (name/date for signature, null for chapters)
            elif any(item.item_id.startswith(p) for p in (
                "a101-", "a121-", "a1721-", "a271-", "a91-", "a92-",
                "a117-", "a176-", "a181-", "a182-", "a81-", "a111-",
                "a173-", "a1731-", "a174-", "a177-", "a51-",
                "b14-", "b1risk-", "b1eval-", "b1kaa-", "wt-",
                "b19u-",
            )):
                # 专属组件自由格式：签字/日期/长文本均存 conclusion，跳过白名单校验
                # b19u- = B19-1 识别未披露关联方关系及异常关联交易扫描（存在=是/否/不适用，来源/程序存 remark）
                pass
            elif item.item_id.startswith("C1-"):
                # C1 企业层面控制测试：适用性 Y/N + 段/整体结论 + 测试方法 + 控制频率 + 段裁剪
                allowed = (
                    "Y", "N", "NA",
                    "有效", "部分有效", "无效",
                    "控制有效运行", "控制存在偏差但可接受", "控制无效",
                    "询问", "观察", "检查", "重新执行", "抽样", "询问和观察",
                    "每笔", "每日", "每周", "每月", "每季", "每年",
                    "每月一次", "每季一次", "每年一次", "根据需要", "不定期",
                    "已执行", "尚未执行",
                )
                if item.conclusion and item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"C1 企业层面控制 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif any(item.item_id.startswith(f"C{n}-") for n in range(2, 16)):
                # C2~C15 控制测试：控制点结论 + 样本结果 + 循环结论 + 测试方法 + 偏差性质 + 决策树 + 签字标记
                allowed = (
                    "控制有效运行", "控制存在偏差但可接受", "控制无效",
                    "控制有效", "控制部分有效", "构成控制缺陷",
                    "有效", "偏差", "不适用",
                    "全部有效", "部分偏差", "控制失效",
                    "询问", "观察", "检查", "重新执行",
                    "系统性偏差", "人为偏差", "随机性偏差",
                    "扩大样本量", "直接认定为偏差",
                    "是", "否",
                    "Y", "N",
                    # 偏差决策树步骤五（是否进 A14）：前端按推导结果落 'true' / 'false'（useCControlTestData CC-65）。
                    # 原先不在白名单 ⇒ 整批保存 422，C2~C15 控制测试在真实项目上从未保存成功（2026-12-30 逐张巡检发现）
                    "true", "false",
                )
                if item.conclusion and item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"C控制测试 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith(("C23A-", "C23-", "C24A-", "C24-", "C25-", "C26-", "C22.")):
                # C23~C26 专属组件：自由格式（步骤结论/分析文本/类别/要素/人员等均存 conclusion）
                # 数据模式多样（freeform text / comma-separated / null），跳过白名单校验
                pass
            elif item.item_id.startswith(("K6-", "K6A-")):
                # K6 持有待售资产和负债：自由格式（审定数/减值/分类结论等均存 remark，conclusion 偶有 Y/N/分类状态）
                pass
            elif item.item_id.startswith("G5-"):
                # G5 长期应收款：审计说明/审计结论等自由格式（remark 存文本，conclusion 恒为 null）
                pass
            elif item.item_id.startswith(("G7-", "G7A-")):
                # G7 长期股权投资（main / 权益法组）：明细行、基本信息、测算表等结构化 JSON
                # 存 conclusion（如 G7-2-rows / G7-4-rows），审计说明存 remark，跳过白名单校验
                pass
            elif item.item_id.startswith(("G6-", "G6A-")):
                # G6 其他债权投资（main / SPPI / ECL）：明细行、问卷 JSON、审定数、审计说明等自由格式
                # （如 G6-7-business-model-data / G6-8-sppi-test-data 将结构化 JSON 存 conclusion），
                # 跳过白名单校验
                pass
            elif item.item_id.startswith(("G1-", "G1A-")):
                # G1 交易性金融资产：问卷结论/明细 JSON/审计说明等自由格式
                # （如 G1-8-model-result 存业务模式中文标签，G1-*-rows 存 JSON），跳过白名单校验
                pass
            elif item.item_id.startswith(("G2-", "G2A-", "G3-", "G3A-", "G4-", "G4A-")):
                # G2/G3/G4 投资循环：明细/调整/测算等结构化 JSON 存 conclusion，跳过白名单校验
                pass
            elif item.item_id.startswith("G8-"):
                # G8 其他权益工具投资：审计说明/审计结论/明细行/审定数等自由格式
                # （remark 存文本或 JSON，conclusion 恒为 null 或审定数字符串），跳过白名单校验
                pass
            elif item.item_id.startswith(("G9-", "G9A-")):
                # G9 其他非流动金融资产：审定数/明细行/审计结论/G9A 回填标记等自由格式
                # （如 G9-1-adjudicated-amount 存数字串、G9A-fv-complete 存 completed），跳过白名单
                pass
            elif item.item_id.startswith(("checkbox-", "input-", "select-", "textarea-", "date-")):
                # 历史 Excel/HTML 控件 ID（如 checkbox-3c2），conclusion 常为 '0'/'1' 或自由文本
                pass
            elif item.item_id.startswith(("B60-", "B60A", "B60B", "B60C", "B60D")):
                # B60 总体审计策略（主底稿章节 B60-CH-* + 适用性矩阵 B60-applicability +
                # 结构化子底稿 B60-2-1-*/B60-3-*/B60A-*/B60B-*/B60C-*/B60D-* 等）：
                # 结构化数据（问卷/表格/字段）按 section 打包为 JSON 存 remark，conclusion 恒为 null，
                # 跳过白名单校验。
                pass
            elif item.item_id.startswith(("G10-", "G10-adj")):
                # G10 交易性金融负债：审计说明/审计结论/明细行/审定数/分类/衍生等自由格式
                # （审定表 composable 将说明/结论/审定数存入 conclusion 字段[item_id 如
                #  G10-adj-note/G10-adj-conclusion/G10-1-adjudicated-amount]，其余存 remark，
                #  conclusion 为自由文本或审定数字符串），跳过白名单校验
                pass
            elif item.item_id.startswith("G11-"):
                # G11 投资收益：审计说明/审计结论/明细行/审定数/收益率/凭证检查等自由格式
                # （remark 存文本或 JSON，审计说明/结论 conclusion 恒为 null，审定数 composable
                #  可能存审定数/文本字符串到 conclusion），跳过白名单校验
                pass
            elif item.item_id.startswith("G12-"):
                # G12 净敞口套期收益：审计说明/审计结论/明细行/审定数等自由格式
                # （remark 存文本或 JSON，conclusion 恒为 null 或审定数/文本字符串），跳过白名单校验
                pass
            elif item.item_id.startswith("G13-"):
                # G13 公允价值变动损益：审计说明/审计结论/明细行/审定数/披露等自由格式
                # （remark 存文本或 JSON，审计说明/结论 conclusion 恒为 null 或自由文本，审定表
                #  composable 将说明/结论/审定数存入 conclusion 字段[如 G13-adj-note/
                #  G13-adj-conclusion/G13-1-adjudicated-amount]），跳过白名单校验
                pass
            elif item.item_id.startswith("G14-"):
                # G14 信用减值损失：审计说明/审计结论/明细行/审定数等自由格式
                # （审定表 composable 将说明/结论/审定数存入 conclusion 字段[如 G14-adj-note/
                #  G14-adj-conclusion/G14-1-adjudicated-amount]；逐 sheet 打磨的审计说明/结论
                #  存 remark、conclusion 恒为 null），跳过白名单校验
                pass
            elif item.item_id.startswith("D1-"):
                # D1 应收票据：程序表状态 + 业务模式 + 终止确认 + 披露结论 + 检查结论 + ECL方法 + 标记
                allowed = (
                    "未开始", "执行中", "已完成", "不适用",
                    "符合", "不符合",
                    "以摊余成本计量", "以公允价值计量且变动计入其他综合收益",
                    "以公允价值计量且变动计入当期损益",
                    "终止确认", "不终止确认",
                    "已披露且准确", "已披露但需修改", "未披露需补充",
                    "组合评估", "个别认定",
                    "AJE", "RJE",
                    "listed", "soe", "general",
                    "Y", "N", "是", "否",
                    "合理", "基本合理但需关注", "不合理",
                    # D1-10 监盘核对区结论（D1TabInventoryCount.vue CONCLUSION_OPTIONS，全角逗号原样）
                    "无差异，监盘结果与账面一致", "存在差异，已获合理解释",
                    "存在差异，需进一步追查", "存在重大差异",
                )
                if item.conclusion and item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"D1 应收票据 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith("D2-"):
                # D2 应收账款：程序表状态 + 坏账方式 + 终止确认 + 披露结论 + 检查结论 + 标记
                allowed = (
                    "未开始", "执行中", "已完成", "不适用",
                    "符合", "不符合",
                    "单项计提", "账龄组合", "客户类型组合",
                    "终止确认", "不终止确认",
                    "已披露且准确", "已披露但需修改", "未披露需补充",
                    "组合评估", "个别认定",
                    "AJE", "RJE",
                    "Y", "N", "是", "否",
                    "跨期", "未跨期",
                )
                if item.conclusion and item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"D2 应收账款 conclusion 值无效，收到: '{item.conclusion}'",
                    )
            elif item.item_id.startswith(("S12-", "S13-", "S14-", "S15-", "S20-", "S21-")):
                # S12/S13/S14/S15/S20/S21 专项底稿子表：自由格式（评价行/明细行/结论
                # JSON 打包进 remark，conclusion 通常为 null；偶有评价结果字符串），
                # 跳过白名单校验
                pass
            elif item.item_id.startswith((
                "L1-", "L2-", "L3-", "L4-", "L5-", "L6-", "L7-", "L8-",
                "M1-", "M2-", "M3-", "M4-", "M5-", "M6-", "M7-", "M8-", "M9-", "M10-",
                "N1-", "N2-", "N3-", "N4-", "N5-",
            )):
                # L 筹资/负债循环（短期借款/应付利息/长期借款/应付债券/长期应付款/专项应付款/
                # 其他非流动负债/财务费用）、M 权益循环（应付股利/实收资本/库存股/资本公积/盈余
                # 公积/未分配利润/专项储备/一般风险准备/其他综合收益/其他权益工具）、N 税金循环
                # （递延所得税资产/应交税费/递延所得税负债/税金及附加/所得税费用）专属组件：
                # 审定数/明细行/测算表/审计说明/审计结论/检查项等均以自由文本或 JSON 存入
                # conclusion 或 remark，跳过白名单校验（与 G/K/S 循环同范式）。
                pass
            elif item.item_id.startswith((
                "H1-", "H2-", "H3-", "H4-", "H5-", "H6-", "H7-", "H8-", "H9-", "H10-",
                "H1A-", "H2A-", "H3A-", "H8A-", "H9A-", "H10A-",
            )):
                # H 固定资产循环（含 H8 使用权资产 / H9 租赁负债）：明细/审定/披露 JSON 与
                # 审计说明均存 remark，conclusion 常为 null 或审定数字符串，跳过白名单。
                pass
            elif item.item_id.startswith(("A30-", "A17-5-")):
                # 是 / 否 / 不适用 的核对表（A30 归档检查表、A17-5；A17-5 兼容旧值）：原先落到下方默认白名单 ⇒ 恒 422
                allowed = ("是", "否", "不适用") + (("Y", "N", "X/I", "X/W", "N/A") if item.item_id.startswith("A17-5-") else ())
                if item.conclusion not in allowed:
                    raise HTTPException(status_code=422, detail=f"conclusion 值必须为 是/否/不适用，收到: '{item.conclusion}'")
            else:
                allowed = ("Y", "N", "X/I", "X/W", "N/A")
                if item.item_id.endswith("-sign-status"):
                    allowed = ("pending", "sent", "signed")
                elif item.item_id.startswith(("A17-1-ch", "A18-2")):
                    allowed = ("Y", "N", "done", "pending")
                elif item.item_id.endswith("-sign") and item.item_id.startswith(("A21-", "A22-", "A23-", "A24-", "A25-")):
                    allowed = ("pass", "reject")
                elif item.item_id.endswith("-record") and item.item_id.startswith(("A21-", "A22-", "A23-", "A24-", "A25-")):
                    allowed = ("done",)
                elif "-chk-" in item.item_id and item.item_id.startswith(("A21-", "A22-", "A23-", "A24-", "A25-")):
                    allowed = ("Y", "N", "NA")
                if item.conclusion not in allowed:
                    raise HTTPException(
                        status_code=422,
                        detail=f"conclusion 值无效，收到: '{item.conclusion}'",
                    )

        try:
            row = await db.execute(
                upsert_sql,
                {
                    "project_id": str(resolved_project_id),
                    "wp_id": str(wp_id),
                    "item_id": item.item_id,
                    "conclusion": item.conclusion,
                    "remark": item.remark,
                    "wp_ref": item.wp_ref,
                    "wp_ref_provided": "wp_ref" in item.model_fields_set,
                    "updated_by": str(current_user.id),
                    "now": now,
                },
            )
        except Exception as e:
            logger.error(
                "checklist_responses UPSERT 失败 wp_id=%s item_id=%s: %s",
                wp_id, item.item_id, e,
            )
            raise HTTPException(status_code=500, detail=f"保存失败: {item.item_id}: {str(e)[:200]}")
        r = row.fetchone()
        version = _version_of(r.updated_at)
        results.append(
            ChecklistResponseOut(
                id=r.id,
                item_id=r.item_id,
                conclusion=r.conclusion,
                remark=r.remark,
                wp_ref=r.wp_ref,
                updated_by=r.updated_by,
                updated_at=version,
                version=version,
                overwritten=(
                    item.if_match is None and item.item_id in existing_versions
                ),
            )
        )

    await db.flush()
    return results
