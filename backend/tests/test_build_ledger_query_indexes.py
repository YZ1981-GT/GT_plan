"""Contract for concurrent Ledger index operations, including V222 windows."""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "backend" / "migrations"
PATH = ROOT / "backend" / "scripts" / "ops" / "build_ledger_query_indexes.py"
spec = importlib.util.spec_from_file_location("build_ledger_query_indexes", PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)


def test_all_large_ledger_indexes_are_explicit_concurrent_partial_indexes() -> None:
    # 2026-11-12 加了 ledger-browse / aux-browse（V269）但没改这里 ⇒ 本例红了半个月；
    # 2026-12-02 加 V283 的两条 cover 索引
    assert set(mod.INDEXES) == {
        "aux-account-prefix", "ledger-window", "aux-window", "ledger-browse", "aux-browse",
        "ledger-window-cover", "aux-window-cover",
    }
    for key, index in mod.INDEXES.items():
        assert index.definition.startswith("CREATE INDEX CONCURRENTLY "), key
        assert " WHERE is_deleted = false" in index.definition, key
        assert "public." + index.table in index.definition, key


def test_window_indexes_share_the_server_keyset_order() -> None:
    keys = ("ledger-window", "aux-window", "ledger-window-cover", "aux-window-cover")
    for key in keys:
        definition = mod.INDEXES[key].definition
        assert "voucher_date ASC NULLS LAST, voucher_no ASC NULLS LAST, id ASC" in definition, key
        assert "project_id, year, dataset_id, account_code" in definition, key
    for key in ("aux-window", "aux-window-cover"):
        assert "aux_type, aux_code" in mod.INDEXES[key].definition, key


def _canon(sql: str) -> str:
    """SQL 文本规范化：拼接相邻字面量、小写、压空白，去掉 btree 默认的 ASC / NULLS LAST。"""
    s = re.sub(r"'\s*'", "", sql)
    s = re.sub(r"\s+", " ", s.lower()).replace("( ", "(").replace(" )", ")")
    s = re.sub(r" asc nulls last(?=[,)])", "", s)
    return re.sub(r" asc(?=[,)])", "", s)


def test_prebuilt_indexes_match_their_migration_definitions() -> None:
    """预建工具与迁移必须是同一条索引：名字相同而定义不同时，迁移的 ``IF NOT EXISTS`` 会
    直接跳过 ⇒ 预建过的库与新库索引从此分叉（且没有任何报错）。

    按文本比对：V269 用 ``format('%I')`` 动态拼索引名，正则提取不到名字。
    """
    texts = {p.name: _canon(p.read_text(encoding="utf-8-sig", errors="replace"))
             for p in MIGRATIONS.glob("V*.sql")}
    for key, spec in mod.INDEXES.items():
        body = _canon(spec.definition).split(f"on public.{spec.table} ", 1)[1].split(" where ", 1)[0]
        files = sorted(f for f, t in texts.items() if spec.name in t)
        assert files, f"{key}: 迁移里找不到 {spec.name}"
        # 带上右边界 " where "：只比子串时「少了 INCLUDE」的定义是迁移原文的前缀，照样命中
        assert any(f"{body} where " in texts[f] for f in files), (
            f"{key}: 迁移 {files} 里没有与预建工具一致的定义 {body!r}")


def test_canon_detects_a_changed_definition() -> None:
    """正对照：列序不同、少了 INCLUDE 都必须判为不一致（默认的 ASC NULLS LAST 写不写则一致）。"""
    base = _canon("CREATE INDEX x ON public.t (a, b ASC NULLS LAST, id ASC) INCLUDE (c) WHERE z")
    assert "(a, b, id) include (c) where " in base
    assert "(a, id, b)" not in base
    assert "(a, b, id) where " not in base, "少了 INCLUDE 的定义不能算一致"
    assert "(a, b, id) include (c) where " not in _canon("CREATE INDEX x ON public.t (a, b, id) WHERE z")


def test_apply_requires_explicit_matching_confirmation() -> None:
    parser = mod._parser()
    args = parser.parse_args(["--index", "ledger-window"])
    assert args.apply is False
    args = parser.parse_args(["--index", "ledger-window", "--apply", "--confirm", "BUILD_LEDGER_INDEXES"])
    assert args.apply is True and args.confirm == "BUILD_LEDGER_INDEXES"
