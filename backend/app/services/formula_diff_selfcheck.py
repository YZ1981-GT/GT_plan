"""公式「差异自检」服务（tmp_formula_review2/HANDOFF_3TASKS.md 任务 2，#8）。

回答审计员/维护者一个问题：**元数据声明的公式条目，是否都有值来源 / 勾稽 / 前端实时计算的登记？**
即「元数据声明 vs 实际可取数」的登记完整性对拍。

🔴 务实范围裁决（HANDOFF 任务 2 既定）：运行时只报**不依赖前端源码**的三类判据——
1. 登记完备性（binding_completeness）：每条元数据要么有值绑定、要么有勾稽绑定、要么登记在
   REALTIME（写明只在前端算的理由）；另查 REALTIME 过期/无效登记。
2. REALTIME 理由措辞（realtime_reason）：理由不得含英文标识符 / 空理由（value_hint 悬浮给审计员）。
3. 说明措辞（source_identifier）：说明正文不得露英文标识符（公式中心「说明」列直接可见）。

PIN 片段比对（页面实算 vs 元数据）依赖前端源码 AST，运行时做不了全量 ⇒ 留开发侧
``backend/tests/formula_management/meta_parity_skeleton.py``，本服务不重复实现。

判据函数**复用**测试骨架 :mod:`tests.formula_management.meta_parity_skeleton`（单一真源，
避免服务与守卫双实现漂移）；骨架是纯函数、不连库，可在请求路径安全调用。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from app.services.formula_hub import formula_instance, formula_subjects, formula_value_bindings

# 骨架在 backend/tests/ 下（非包模块路径），把 backend 根加入 sys.path 后按 tests.* import。
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from tests.formula_management import meta_parity_skeleton as _sk  # noqa: E402


def _load_subject_meta(code: str) -> list[dict[str, Any]]:
    """科目元数据条目（生成物 json；formula_instance.load_meta 按 mtime 缓存）。"""
    try:
        return formula_instance.load_meta(formula_subjects.meta_path(code))
    except (FileNotFoundError, KeyError):
        return []


def selfcheck_subject(code: str) -> dict[str, Any]:
    """单科目差异自检：返回 {code, meta_count, issues:[{kind, id, detail}]}。

    issues 为空 = 该科目登记完备且措辞合规。kind ∈ {binding_missing, realtime_stale,
    realtime_reason, source_identifier}。"""
    meta = _load_subject_meta(code)
    issues: list[dict[str, str]] = []
    if not meta:
        return {"code": code, "meta_count": 0, "issues": issues}

    bindings = formula_value_bindings.subject_bindings(code)
    realtime = dict(bindings.realtime)

    # 判据 1：登记完备性（含 REALTIME 过期/无效登记三类子问题）
    for problem in _sk.binding_completeness_problems(code, meta, realtime, bindings=bindings):
        kind = _classify_binding_problem(problem)
        issues.append({"kind": kind, "id": _extract_id(problem), "detail": problem})

    # 判据 2：REALTIME 理由措辞
    for problem in _sk.realtime_reason_problems(realtime):
        issues.append({"kind": "realtime_reason", "id": _extract_id(problem), "detail": problem})

    # 判据 3：说明措辞
    for problem in _sk.source_identifier_problems(meta):
        issues.append({"kind": "source_identifier", "id": _extract_id(problem), "detail": problem})

    return {"code": code, "meta_count": len(meta), "issues": issues}


def _classify_binding_problem(problem: str) -> str:
    """把 binding_completeness 的问题文本归类（守卫侧文案是中文，按关键词分类）。"""
    if "既无值绑定" in problem or "也无勾稽绑定" in problem:
        return "binding_missing"
    if "已有" in problem and "绑定（过期登记" in problem:
        return "realtime_stale"
    if "不在" in problem and "元数据里" in problem:
        return "realtime_stale"
    if "没写理由" in problem:
        return "realtime_reason"
    return "binding_missing"


def _extract_id(problem: str) -> str:
    """从问题文本里提取条目 id。骨架文案两种形态：``{id}：...``（开头）或 ``... {id} ...``（句中，
    如「Realtime_Registry 的 {id} 已有…」「D1 的 {id}：既无值绑定」）。id 形如 ``k1-1.triangle`` /
    ``D1-4.xxx``（大小写混合、可带点/冒号/连字符）。优先取「：」前整段；取不出再扫首个形如 id 的词。"""
    import re
    head = problem.split("：", 1)[0].strip()
    # 「X 的 {id}：」或「{id}：」——取末段 token
    if head:
        token = head.split()[-1] if " " in head else head
        token = token.lstrip("的 ").strip()
        if token and re.search(r"[A-Za-z0-9]", token):
            return token
    m = re.search(r"\b([A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*\.[A-Za-z0-9_.:-]+)\b", problem)
    return m.group(1) if m else ""


def selfcheck_all(subjects: list[str] | None = None) -> dict[str, Any]:
    """全科目（或指定科目）差异自检汇总。

    返回 {total_subjects, subjects_with_issues, total_issues, by_kind:{kind:count}, subjects:[...]}。
    subjects 缺省 = formula_subjects.SUBJECTS 全部键。"""
    codes = subjects if subjects is not None else sorted(formula_subjects.SUBJECTS)
    per_subject: list[dict[str, Any]] = []
    by_kind: dict[str, int] = {}
    total_issues = 0
    for code in codes:
        result = selfcheck_subject(code)
        if result["issues"]:
            per_subject.append(result)
            total_issues += len(result["issues"])
            for it in result["issues"]:
                by_kind[it["kind"]] = by_kind.get(it["kind"], 0) + 1
    return {
        "total_subjects": len(codes),
        "subjects_with_issues": len(per_subject),
        "total_issues": total_issues,
        "by_kind": by_kind,
        "subjects": per_subject,
    }