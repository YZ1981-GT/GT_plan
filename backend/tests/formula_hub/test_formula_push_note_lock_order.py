"""公式推送写附注的章节锁序（spec formula-push-note-lock-and-diagnosability R1）。

真库实测：推送只持项目级 ``formula_push`` 锁、章节行直接 ``SELECT … FOR UPDATE``，与附注公式执行器
并发即 ShareLock 死锁（2026-12-22 重药安徽单日 14 张底稿整张回滚，死锁 SQL = ``SELECT disclosure_notes.*``）。
本守卫钉住三件事：①进 note 循环前整批取章节 advisory 锁 ②章节定位查询不得带行锁
③锁命名空间与附注侧同值（否则各锁各的，等于没锁）。
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path
from uuid import uuid4

import pytest

from app.services.formula_push import engine, note_locks

ENGINE_SRC = Path(engine.__file__).read_text(encoding="utf-8")


class _Rule:
    """最小 PushRule 替身：只有 stage 与 target.sections。"""

    def __init__(self, stage: str, sections: dict[str, str]):
        self.stage = stage
        self.target = type("T", (), {"sections": sections})()


class _Sources:
    def __init__(self, template_type: str | None):
        self.template_type = template_type


class _RecordingDb:
    """记录 execute 的 SQL 文本；按非 PG 方言处理（acquire_section_locks 会 no-op）。"""

    def __init__(self, pg: bool = False):
        self.sqls: list[str] = []
        self.bind = type("B", (), {"dialect": type("D", (), {"name": "postgresql" if pg else "sqlite"})()})()

    async def execute(self, stmt, params=None):  # noqa: ANN001
        self.sqls.append(str(stmt))
        return type("R", (), {"scalar_one_or_none": lambda self: None, "scalars": lambda self: self})()


# ── 取数：章节号收集 ───────────────────────────────────────────────────────────


def test_note_sections_only_from_note_stage_rules():
    rules = [_Rule("source", {"soe": "八、1"}), _Rule("note", {"soe": "八、5"}), _Rule("note", {"soe": "八、9"})]
    assert note_locks.note_sections_of(rules, "soe") == ["八、5", "八、9"]


def test_note_sections_skip_missing_template_and_blank():
    rules = [_Rule("note", {"listed": "五、5"}), _Rule("note", {"soe": ""})]
    assert note_locks.note_sections_of(rules, "soe") == [], "本模板没有对应章节 / 空章节号不取锁"
    assert note_locks.note_sections_of(rules, None) == [], "模板类型未设置 ⇒ 无从取锁"


@pytest.mark.asyncio
async def test_acquire_is_noop_without_note_rules():
    db = _RecordingDb(pg=True)
    got = await note_locks.acquire_for_rules(db, uuid4(), 2025, [_Rule("source", {"soe": "八、1"})], _Sources("soe"))
    assert got == 0 and db.sqls == [], "没有 note 阶段规则 ⇒ 一条 SQL 都不该发"


@pytest.mark.asyncio
async def test_acquire_takes_one_lock_per_section_sorted():
    db = _RecordingDb(pg=True)
    rules = [_Rule("note", {"soe": "八、9"}), _Rule("note", {"soe": "八、5"}), _Rule("note", {"soe": "八、9"})]
    got = await note_locks.acquire_for_rules(db, uuid4(), 2025, rules, _Sources("soe"))
    assert got == 2, "重复章节去重"
    assert len(db.sqls) == 2 and all("pg_advisory_xact_lock" in s for s in db.sqls)


@pytest.mark.asyncio
async def test_acquire_noop_on_sqlite():
    db = _RecordingDb(pg=False)
    got = await note_locks.acquire_for_rules(db, uuid4(), 2025, [_Rule("note", {"soe": "八、5"})], _Sources("soe"))
    assert got == 0 and db.sqls == [], "非 PG 方言 no-op（与 acquire_section_locks 既有语义一致）"


# ── 结构：锁序必须真的接在生产路径上 ───────────────────────────────────────────


def _func_src(name: str) -> str:
    node = next(n for n in ast.walk(ast.parse(ENGINE_SRC))
                if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name == name)
    return ast.get_source_segment(ENGINE_SRC, node) or ""


def _push_workpaper_node() -> ast.AsyncFunctionDef:
    return next(n for n in ast.walk(ast.parse(ENGINE_SRC))
                if isinstance(n, ast.AsyncFunctionDef) and n.name == "_push_workpaper")


def _calls(node: ast.AST, dotted: str) -> list[ast.Call]:
    want = dotted.split(".")
    out = []
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        parts: list[str] = []
        cur: ast.AST = sub.func
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        if list(reversed(parts)) == want:
            out.append(sub)
    return out


def test_note_loop_acquires_locks_before_writing():
    """写附注之前必须整批取锁，且取锁语句不得在任何循环体内（逐条取会退化成规则声明序，照样成环）。

    🔴 判据按 AST 不按字符串位置：``_push_workpaper`` 里有两处 ``stage == "note"`` 的循环 ——
    CAS 冲突分支那处只 ``ctx.skip`` 不写库、不需要锁，按首次出现的字符串位置判会误伤。
    """
    fn = _push_workpaper_node()
    acquires = _calls(fn, "note_locks.acquire_for_rules")
    pushes = _calls(fn, "_push_note")
    assert acquires, "note 阶段没有接章节 advisory 锁序"
    assert pushes, "判据失效：_push_workpaper 里找不到 _push_note 调用"
    assert min(a.lineno for a in acquires) < min(p.lineno for p in pushes), "取锁必须在写附注之前"
    in_loop = {id(sub) for node in ast.walk(fn) if isinstance(node, (ast.For, ast.AsyncFor))
               for sub in ast.walk(node) for sub in (sub,) if isinstance(sub, ast.Call)}
    assert not any(id(a) in in_loop for a in acquires), "取锁不能放在循环体内，必须进循环前整批取"


def test_push_note_locate_query_holds_no_row_lock():
    """按章节标题反查只为定位，带 ``with_for_update`` 会在未持 advisory 锁时锁住多行。"""
    src = _func_src("_push_note")
    head, _, tail = src.partition("fallback_rows")
    locate_block = tail[: tail.index("if len(fallback_rows)")]
    assert "with_for_update" not in locate_block, "章节定位查询不得取行锁"
    assert "note_locks.relock_section" in tail, "定位命中后必须补取 advisory 锁再取行锁"


def test_relock_takes_advisory_before_row_lock():
    """必须先 advisory 后行锁，少一个或顺序反了就还是裸行锁。

    🔴 判据按 AST 不按 ``src.index``：``acquire_section_locks`` 在函数里的 ``from … import`` 行上
    也出现一次，删掉真正的调用后按字符串位置判仍然成立（本守卫第一版因此放过了该变异）。
    """
    node = ast.parse(inspect.getsource(note_locks.relock_section).lstrip())
    advisory = [c.lineno for c in _calls(node, "acquire_section_locks")]
    row_lock = [c.lineno for c in _calls(node, "sa.select") or []] + [
        sub.lineno for sub in ast.walk(node)
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "with_for_update"
    ]
    assert advisory, "relock_section 里没有取 advisory 锁的调用"
    assert row_lock, "判据失效：找不到行锁查询"
    assert min(advisory) < min(row_lock), "advisory 锁必须先于行锁"


def test_lock_namespace_shared_with_note_side():
    """推送与附注侧必须同一命名空间，否则各锁各的、等于没锁（note-stale spec 的原始缺陷形态）。"""
    from app.services.disclosure import note_section_lock_order
    from app.services.disclosure.note_section_write_kernel import _ADVISORY_NAMESPACE

    assert note_section_lock_order.ADVISORY_NAMESPACE == _ADVISORY_NAMESPACE == 0x6E6F7465
