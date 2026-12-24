"""V297 / R297 静态守卫：明细行科目公式落在模板对应行、明细之和与合计种子同口径、回滚清单与写入清单一致。

spec consol-note-d1-refresh-integrity R6.5（design「差额户合计落位」第 1 条）。合计种子引用的报表行口径取自共享库
2026-12-24 只读现查（soe / listed 合并口径相同）：BS-009 = 1221 + 1131 + 1132 − 1231-03，BS-050 = 2241 + 2231 + 2232，
BS-064 = 2701 + 2711。仓库 ``report_config_seed.json`` 的行次与运行库不是同一套版式，不能拿来核。
迁移在 PG 上的幂等与回滚另在一次性库实跑（tasks.md 任务 15 记录）。
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from app.core.migration_sql_split import split_sql_statements
from app.services.consol_note_formula_service import _first_cell, find_table

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
V297 = next(MIGRATIONS.glob("V297__*.sql"))
R297 = next(MIGRATIONS.glob("R297__*.sql"))
MARKER = "V297 明细行科目公式"

#: (模板, 章节) → (合计行号, 合计种子引用的报表行, 报表行口径 {科目: 符号})
TOTALS = {
    ("soe", "五-9-1"): (3, "BS-009", {"1221": 1, "1131": 1, "1132": 1, "1231-03": -1}),
    ("soe", "五-42-1"): (3, "BS-050", {"2241": 1, "2231": 1, "2232": 1}),
    ("soe", "五-53-1"): (2, "BS-064", {"2701": 1, "2711": 1}),
    ("listed", "五-8-1"): (3, "BS-009", {"1221": 1, "1131": 1, "1132": 1, "1231-03": -1}),
    ("listed", "五-42-1"): (3, "BS-050", {"2241": 1, "2231": 1, "2232": 1}),
    ("listed", "五-48-1"): (2, "BS-064", {"2701": 1, "2711": 1}),
}
#: V297 之前已有的明细行自动种子（不重复写）
EXISTING_DETAIL_SEEDS = {("listed", "五-42-1", 2, 1): "TB('2241','期末余额')"}

_TUPLE = re.compile(
    r"\('(soe|listed)',\s*'([^']+)',\s*(\d+),\s*(\d+),\s*'((?:[^']|'')*)'(?:,\s*'((?:[^']|'')*)')?\)", re.S)
_TERM = re.compile(r"([+-]?)\s*TB\('([^']+)','期末余额'\)")


def _tuples(path: Path) -> list[tuple]:
    sql = path.read_text(encoding="utf-8")
    body = sql[sql.index("VALUES"):]
    return [(tt, sid, int(r), int(c), formula.replace("''", "'"), (desc or "").replace("''", "'"))
            for tt, sid, r, c, formula, desc in _TUPLE.findall(body)]


def _terms(formula: str) -> Counter:
    terms = _TERM.findall(formula)
    assert terms and re.sub(r"\s", "", formula) == "".join(f"{s}TB('{a}','期末余额')" for s, a in terms), formula
    return Counter({account: -1 if sign == "-" else 1 for sign, account in terms})


def test_each_file_is_a_single_statement() -> None:
    assert len(split_sql_statements(V297.read_text(encoding="utf-8"))) == 1
    assert len(split_sql_statements(R297.read_text(encoding="utf-8"))) == 1


def test_written_cells_are_detail_rows_of_the_template() -> None:
    written = _tuples(V297)
    assert len(written) == 15
    for tt, sid, row, col, _formula, desc in written:
        table = find_table(tt, sid)
        assert table is not None, (tt, sid)
        labels = ["".join(_first_cell(r).split()) for r in table["rows"]]
        total_row, _code, _acc = TOTALS[(tt, sid)]
        assert labels[total_row] == "合计" and row < total_row, (tt, sid, row)
        assert desc.startswith(MARKER) and f"「{labels[row]}」" in desc, (tt, sid, row, desc)
        header = table["headers"][col]
        assert "期末" in "".join(str(header.get("name") if isinstance(header, dict) else header).split())


def test_detail_formulas_sum_to_total_seed_composition() -> None:
    by_section: dict[tuple, Counter] = {}
    cells = {(tt, sid, r, c): f for tt, sid, r, c, f, _d in _tuples(V297)}
    assert not set(cells) & set(EXISTING_DETAIL_SEEDS)
    for (tt, sid, _r, _c), formula in {**cells, **EXISTING_DETAIL_SEEDS}.items():
        by_section.setdefault((tt, sid), Counter()).update(_terms(formula))
    assert set(by_section) == set(TOTALS)
    for key, (_row, _code, composition) in TOTALS.items():
        assert dict(by_section[key]) == composition, key


def test_rollback_deletes_exactly_what_v297_writes() -> None:
    written = {t[:5] for t in _tuples(V297)}
    removed = {t[:5] for t in _tuples(R297)}
    assert written == removed
    sql = R297.read_text(encoding="utf-8")
    for guard in ("f.source = 'manual'", "f.version = 1", f"f.description LIKE '{MARKER}%'", "f.formula = v.formula"):
        assert guard in sql, guard


@pytest.mark.parametrize("path", [V297, R297], ids=["V297", "R297"])
def test_no_explicit_transaction_control(path: Path) -> None:
    """MigrationRunner 整个文件包在一个事务里执行；文件里再写 BEGIN / COMMIT 会提前提交。"""
    sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8")).upper()
    assert "BEGIN;" not in sql and "COMMIT;" not in sql
