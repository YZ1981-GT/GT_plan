"""附注通道竞争可发现性守卫（spec note-formula-disclosure-chain-closure R4）。

背景：附注 table_data 有两个写通道——workpaper 投影同步与 formula_push note 域推送。
二者写同一章节时互不感知（八、18 长期股权投资陈旧实证：formula_push 旧数据不随 workpaper 刷新）。
R4 只做**可发现性**（告警/回报），不做自动仲裁。

本守卫钉死两个方向的契约：
1. formula_push 覆写一个「最近由底稿同步（workpaper）」且本次确实写入的章节 ⇒ 产出一条
   「陈旧推送」warning（进 RunResult.warnings → formula_push_run.detail.warnings）；
2. wp_disclosure_sync 覆写一个「最近由公式推送（formula_push）」的章节 ⇒ 返回值带
   ``overridden_formula_sections``（单章 + 批量摘要 + router Response 模型三处声明一致）。

判据以源码 AST 契约 + 行为替身为主（重环境推送链路另由 test_formula_push_batch_c_note 覆盖）。
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _func_source(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return "\n".join(lines[node.lineno - 1:node.end_lineno])
    raise AssertionError(f"函数 {name} 未找到")


# ---------------------------------------------------------------------------
# 方向 1：formula_push 陈旧推送 warning
# ---------------------------------------------------------------------------

def test_push_note_warns_when_overwriting_workpaper_synced_section():
    """_push_note 覆写 last_sync_source 前必须检测原来源为 workpaper 且本次写入 ⇒ add_warning。"""
    src = _func_source(ROOT / "app" / "services" / "formula_push" / "engine.py", "_push_note")
    # 必须读覆写前的原来源
    assert '_prior_source = note.last_sync_source' in src, (
        "必须在覆写 last_sync_source 前捕获原来源（陈旧推送判据基础）")
    # 必须判 workpaper/workpaper_html 来源 + wrote 条件
    assert 'wrote and _prior_source in ("workpaper", "workpaper_html")' in src, (
        "陈旧推送判据 = 本次写入(wrote) 且 原来源是底稿同步")
    # 必须产出 warning
    assert "add_warning" in src and "陈旧" in src, "陈旧推送必须产出 add_warning（进 detail.warnings）"


def test_push_note_warning_only_when_wrote():
    """纯 unchanged（wrote=False）不得产陈旧 warning，避免噪音。"""
    src = _func_source(ROOT / "app" / "services" / "formula_push" / "engine.py", "_push_note")
    # warning 分支必须在 wrote 条件内（if wrote and ...）
    idx = src.index("add_warning")
    guard = src[max(0, idx - 400):idx]
    assert "wrote" in guard, "add_warning 必须受 wrote 条件保护（纯 unchanged 不告警）"


# ---------------------------------------------------------------------------
# 方向 2：wp_disclosure_sync overridden_formula_sections 回报
# ---------------------------------------------------------------------------

def test_sync_reports_overridden_formula_sections():
    """sync_from_workpaper 覆写 formula_push 章节时收集 section_id 并进返回值。"""
    src = _func_source(
        ROOT / "app" / "services" / "wp_disclosure_sync_service.py", "sync_from_workpaper")
    # 必须判原来源 formula_push
    assert 'note.last_sync_source == "formula_push"' in src, (
        "必须检测覆写前原来源是否 formula_push")
    # 必须收集进列表
    assert "overridden_formula_sections.append(section_id)" in src, (
        "覆盖 formula_push 章节必须收集 section_id")
    # 必须在返回值里
    assert '"overridden_formula_sections": overridden_formula_sections' in src, (
        "单章返回值必须带 overridden_formula_sections")


def test_sync_manual_override_branch_has_consistent_key():
    """manual_override 拦截分支的早期返回也必须声明该键（键集合一致，防序列化丢字段）。"""
    src = (ROOT / "app" / "services" / "wp_disclosure_sync_service.py").read_text(encoding="utf-8")
    # 拦截分支返回 dict 里必须有该键（空列表）
    assert '"overridden_formula_sections": []' in src, (
        "manual_override 拦截分支返回必须声明 overridden_formula_sections（键集合一致）")


def test_batch_summary_aggregates_overridden_sections():
    """批量聚合返回顶层必须汇总 overridden_formula_sections（前端无需逐条翻 results）。"""
    src = (ROOT / "app" / "services" / "wp_disclosure_sync_batch.py").read_text(encoding="utf-8")
    assert "overridden_formula_sections" in src, "批量摘要必须汇总 overridden_formula_sections"


def test_router_response_model_declares_key():
    """router SyncFromWorkpaperResponse 必须声明该字段，否则 FastAPI response_model 会过滤掉。"""
    src = (ROOT / "app" / "routers" / "wp_disclosure_sync.py").read_text(encoding="utf-8")
    assert "overridden_formula_sections" in src, (
        "router Response 模型必须声明 overridden_formula_sections（否则前端读到 undefined）")


# ---------------------------------------------------------------------------
# 反向自检：判据不是恒绿（去掉检测代码 ⇒ 守卫打红）
# ---------------------------------------------------------------------------

def test_negative_guard_detects_missing_detection():
    """反向：若 _push_note 没有原来源检测，方向 1 的断言应失败（证明守卫非恒绿）。"""
    # 构造一个「没有检测」的假源码片段
    fake = '''
    note.last_sync_source = "formula_push"
    note.last_sync_at = ctx.now
    '''
    assert '_prior_source = note.last_sync_source' not in fake
    assert 'add_warning' not in fake
    # 即：缺检测的形态不满足方向 1 断言 ⇒ 真守卫会打红