"""账套大表索引冗余守卫（spec ``ledger-index-redundancy-guard``）。

## 为什么需要

`tb_ledger` / `tb_aux_ledger` 上存在两代「窗口」索引，**列定义逐字符相同**，
只有 `INCLUDE (debit_amount, credit_amount)` 差异：

| 索引 | 列 | INCLUDE | 大小（2026-12-02 实测） |
| --- | --- | --- | --- |
| `idx_tb_ledger_active_window` | project,year,dataset,account,date,no,id | 无 | 884 MB |
| `idx_tb_ledger_active_window_cover` | 同上 | debit,credit | 920 MB |
| `idx_tb_aux_ledger_active_window` | + aux_type,aux_code | 无 | **2285 MB** |
| `idx_tb_aux_ledger_active_window_cover` | 同上 | debit,credit | **2339 MB** |

cover 是 plain 的**严格超集**（键序逐列相同、多带两列，任何能用 plain 的计划都能改用 cover），
所以 plain 是纯冗余：两表合计 **3169 MB**；导入时每行多维护一条索引（各 7 条中的 1 条），
实测压测表已有 200 万行时 COPY 50 万行 11.3 s → 9.8 s（约 13%）。

注意它**不是「从未被使用」**：精确科目大科目翻页（要回表）优化器挑小的 plain
（2026-12-02 真表 EXPLAIN，`idx_scan` plain 1953 / cover 9）。删 plain 后该形态改走 cover，
代价差在索引大小的 4% 以内。

## 🔴 关键事实：这些索引不在 ORM 里

`idx_tb_*_active_window` / `_active_window_cover` / `_active_browse` /
`_active_account_prefix` **全部只在迁移 SQL 里定义**（V222 / V283），
`TbLedger.__table__.indexes` 里一个都没有。原因：它们是**部分索引**（`WHERE is_deleted=false`）
+ `INCLUDE` / `text_pattern_ops`，ORM 的 `Index()` 表达不便，且 V222 用 DO 块 + 动态 EXECUTE。

⇒ 守卫**必须解析迁移文件**，不能查 ORM（查 ORM 会得到「索引不存在」的假结论）。

## 守卫立场

**断言「冗余已登记、且冗余前提仍成立」**，不自动 DROP：
- 删索引是不可逆的生产操作；开发库 2 天的 `idx_scan` 不足以证明生产行为
- `tb_ledger` 的 plain 索引进 2 天被扫 1939 次 —— 可能真有活跃查询在用
- 生产的 DROP 由 DBA 按压测结论执行；本守卫只负责**不让这件事被遗忘**

判据：
1. 每对冗余必须在 ``KNOWN_REDUNDANT_PAIRS`` 登记，且写清 ``owner_decision``；
2. 登记的「列相同」必须**在迁移 SQL 里**真的成立（可伪证：改了列定义即红）；
3. 迁移 SQL 里若还有未登记的「列相同、只差 INCLUDE」对，必须登记（防静默膨胀）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


@dataclass(frozen=True)
class RedundantPair:
    """一对「列相同、只差 INCLUDE」的部分索引。"""

    table: str
    plain: str
    cover: str
    reason: str
    #: 谁 / 何时 / 怎么决定（空字符串即红）
    owner_decision: str = ""
    #: 实测大小（MB），仅用于 ROI 判断，不做断言
    plain_mb: int = 0
    cover_mb: int = 0


KNOWN_REDUNDANT_PAIRS: tuple[RedundantPair, ...] = (
    RedundantPair(
        table="tb_ledger",
        plain="idx_tb_ledger_active_window",
        cover="idx_tb_ledger_active_window_cover",
        reason=(
            "V222 建 plain（窗口 keyset 排序），V283 建 cover（同列 + INCLUDE debit/credit，"
            "锚点聚合走 index-only scan 实测 481→109 ms）。cover 严格超集 ⇒ plain 冗余。"
        ),
        owner_decision=(
            "2026-12-02 用户拍板：先写守卫钉住 + 出压测报告；2026-12-02 再拍板「该删就删」，由 V284 删除 plain。"
            "该表 plain 被扫 1953 次（开发库）：大科目翻页时优化器挑它（比 cover 小），"
            "删后改走 cover、能力不丢；收益是磁盘与导入写入，不是查询速度。"
        ),
        plain_mb=884,
        cover_mb=920,
    ),
    RedundantPair(
        table="tb_aux_ledger",
        plain="idx_tb_aux_ledger_active_window",
        cover="idx_tb_aux_ledger_active_window_cover",
        reason=(
            "同上：V222 plain / V283 cover。该表 1831 万行 / heap 22 GB，两索引各 2.2+ GB，"
            "是本仓库最大的单笔索引冗余。"
        ),
        owner_decision=(
            "2026-12-02 用户拍板「该删就删」，由 V284 删除 plain。该表两条窗口索引 2 天扫描均为 0（开发库），"
            "但 0 不代表无用——生产若按科目查辅助明细会命中；DROP 前须在生产或压测复现。"
        ),
        plain_mb=2285,
        cover_mb=2339,
    ),
)


# ─────────────────────── 迁移 SQL 解析（纯文件，不连库） ───────────────────────

_CREATE_INDEX = re.compile(
    r"CREATE\s+INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?P<name>[a-zA-Z_][\w]*)\s+ON\s+(?:public\.)?(?P<table>[a-zA-Z_][\w]*)"
    r"\s*(?:USING\s+\w+\s*)?\((?P<columns>.*?)\)"
    # 结尾既可能是 `;`（裸 SQL），也可能是 `'`（V222 把 DDL 放在 DO 块的字符串里，
    # 如 ``'CREATE INDEX ... WHERE is_deleted = false'``）—— 两种都要认。
    r"(?P<tail>[^;']*)(?:;|'|$)",
    re.IGNORECASE | re.DOTALL,
)


def _normalize_columns(cols: str) -> tuple[str, ...]:
    """列串 → 列名元组（去掉 ASC/NULLS LAST/text_pattern_ops 等修饰）。"""
    out: list[str] = []
    for raw in cols.split(","):
        part = raw.strip()
        if not part:
            continue
        # 只取首个标识符（列名），丢掉 ASC/NULLS/LAST/text_pattern_ops
        m = re.match(r"[a-zA-Z_][\w]*", part)
        if m:
            out.append(m.group(0).lower())
    return tuple(out)


def _parse_indexes_from_migrations() -> dict[str, dict]:
    """扫全部迁移 SQL，返回 {索引名: {table, columns, has_include, file}}。"""
    found: dict[str, dict] = {}
    for path in sorted(MIGRATIONS.glob("V*.sql")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in _CREATE_INDEX.finditer(text):
            tail = m.group("tail") or ""
            # 动态 EXECUTE 的句子在 DO 块里是字符串，也一并命中（引号不影响本正则）
            found[m.group("name")] = {
                "table": m.group("table").lower(),
                "columns": _normalize_columns(m.group("columns")),
                "has_include": "include" in tail.lower(),
                "file": path.name,
            }
    return found


INDEXES = _parse_indexes_from_migrations()


# ───────────────────────────────── 守卫 ─────────────────────────────────


def test_parser_finds_the_known_window_indexes() -> None:
    """防空转：解析器必须真的扫出这 4 条索引，否则后续断言全是假绿。"""
    expected = {
        "idx_tb_ledger_active_window",
        "idx_tb_ledger_active_window_cover",
        "idx_tb_aux_ledger_active_window",
        "idx_tb_aux_ledger_active_window_cover",
    }
    missing = expected - set(INDEXES)
    assert not missing, (
        f"迁移解析器没扫出这些索引：{missing}\n"
        f"（扫出 {len(INDEXES)} 条）—— 解析正则可能跟不上 SQL 写法变化，"
        "本守卫会因此失效（恒绿）"
    )
    # 额外断言：task 里那两条 plain 确实被识别为「无 INCLUDE」
    for name in ("idx_tb_ledger_active_window", "idx_tb_aux_ledger_active_window"):
        assert INDEXES[name]["has_include"] is False, f"{name} 被识别成有 INCLUDE"
    for name in ("idx_tb_ledger_active_window_cover", "idx_tb_aux_ledger_active_window_cover"):
        assert INDEXES[name]["has_include"] is True, f"{name} 被识别成无 INCLUDE"


@pytest.mark.parametrize("pair", KNOWN_REDUNDANT_PAIRS, ids=lambda p: p.plain)
def test_redundant_pair_registered_with_decision(pair: RedundantPair) -> None:
    """每对冗余必须写清决定（只登记名字等于没有决定）。"""
    assert pair.owner_decision.strip(), (
        f"{pair.plain} / {pair.cover} 没写 owner_decision —— "
        "必须写明谁何时怎么定的，否则下次没人知道该不该删"
    )
    assert pair.reason.strip(), f"{pair.plain} 没写 reason"
    assert pair.plain_mb + pair.cover_mb > 0, (
        f"{pair.plain} 没记实测大小 —— 没有 ROI 数字就无法判断值不值得动"
    )


@pytest.mark.parametrize("pair", KNOWN_REDUNDANT_PAIRS, ids=lambda p: p.plain)
def test_redundant_pair_prerequisite_still_holds(pair: RedundantPair) -> None:
    """可伪证：登记的「列相同」必须在迁移 SQL 里真的成立。

    防的是「登记了冗余，之后有人改了其中一个索引的列 ⇒ 冗余前提已不成立，
    守卫却按旧结论放行」——那种情况下 DROP plain 会真的丢能力。
    """
    assert pair.plain in INDEXES, (
        f"迁移 SQL 里找不到 {pair.plain} —— 可能已删除（该从 KNOWN_REDUNDANT_PAIRS 移除）"
        "或改名（须同步登记）"
    )
    assert pair.cover in INDEXES, (
        f"迁移 SQL 里找不到 {pair.cover} —— V283 的索引不在迁移里，本守卫失去可伪证性"
    )
    plain, cover = INDEXES[pair.plain], INDEXES[pair.cover]
    assert plain["table"] == pair.table, f"{pair.plain} 实际在 {plain['table']}"
    assert cover["table"] == pair.table, f"{pair.cover} 实际在 {cover['table']}"
    assert plain["columns"] == cover["columns"], (
        f"{pair.plain} 与 {pair.cover} 的列不再相同：\n"
        f"  plain = {plain['columns']}\n  cover = {cover['columns']}\n"
        "冗余前提已不成立 ⇒ 更新登记或移除，不能默认放行"
    )
    assert plain["has_include"] is False and cover["has_include"] is True, (
        f"{pair.plain}/{pair.cover} 的 INCLUDE 形态变了（plain 应无、cover 应有）"
    )


def test_no_unregistered_redundant_pairs_in_migrations() -> None:
    """反向断言：迁移里若还有「同表 + 同列 + 只差 INCLUDE」的对，必须登记。

    没有这条，新加一对冗余索引会静默膨胀，守卫照样绿。
    """
    registered = {(p.table, p.plain, p.cover) for p in KNOWN_REDUNDANT_PAIRS}

    by_table_cols: dict[tuple[str, tuple[str, ...]], dict[str, list[str]]] = {}
    for name, meta in INDEXES.items():
        key = (meta["table"], meta["columns"])
        slot = by_table_cols.setdefault(key, {"include": [], "plain": []})
        slot["include" if meta["has_include"] else "plain"].append(name)

    unregistered: list[str] = []
    for (table, cols), slot in by_table_cols.items():
        if not slot["include"] or not slot["plain"]:
            continue        # 该列组只缺一侧 ⇒ 不是冗余对
        for plain in slot["plain"]:
            for cover in slot["include"]:
                if (table, plain, cover) not in registered:
                    unregistered.append(f"{table} {cols}: {plain} ⊂ {cover}")

    assert not unregistered, (
        "迁移里发现未登记的索引冗余对（同表同列、只差 INCLUDE）：\n  "
        + "\n  ".join(unregistered)
        + "\n⇒ 在 KNOWN_REDUNDANT_PAIRS 登记 reason + owner_decision，或删掉冗余索引"
    )


def _index_occurrences(migrations_dir: Path) -> dict[str, list[tuple[str, tuple]]]:
    """{索引名: [(文件, 规范化定义), ...]}，**保留每一次出现**（``INDEXES`` 按名字覆盖，重复项在那里已丢失）。"""
    occ: dict[str, list[tuple[str, tuple]]] = {}
    for path in sorted(migrations_dir.glob("V*.sql")):
        for m in _CREATE_INDEX.finditer(path.read_text(encoding="utf-8", errors="replace")):
            definition = (
                m.group("table").lower(),
                _normalize_columns(m.group("columns")),
                re.sub(r"\s+", " ", (m.group("tail") or "").lower()).strip(),
            )
            occ.setdefault(m.group("name"), []).append((path.name, definition))
    return occ


def _divergent_redefinitions(migrations_dir: Path) -> list[str]:
    out = []
    for name, items in sorted(_index_occurrences(migrations_dir).items()):
        if len({d for _, d in items}) > 1:
            out.append(f"{name}: " + " | ".join(f"{f} → {d}" for f, d in items))
    return out


def test_same_index_name_has_identical_definition_across_migrations() -> None:
    """同名索引在多份迁移里出现时（修复迁移重建漏建的索引），定义必须逐项相同。

    ``CREATE INDEX IF NOT EXISTS`` 只按名字判断：库里已有同名索引时，后来的迁移哪怕
    改了列 / INCLUDE / WHERE 也会被**静默跳过** ⇒ 新库与老库索引定义从此分叉。

    🔴 原用例 ``test_index_names_unique_across_migrations`` 遍历的是按名字去重后的
    ``INDEXES``，永远找不到重复；找到了也只 skip ⇒ 恒绿（2026-12-02 复盘删除）。
    """
    multi = {n: v for n, v in _index_occurrences(MIGRATIONS).items() if len({f for f, _ in v}) > 1}
    assert multi, "防空转：迁移里应能扫出跨文件重复定义的索引（2026-12-02 现算 24 个）"
    divergent = _divergent_redefinitions(MIGRATIONS)
    assert not divergent, (
        "同名索引在不同迁移里定义不一致（IF NOT EXISTS 会让后者在老库上静默失效）：\n  "
        + "\n  ".join(divergent)
    )


def test_divergent_redefinition_detector_flags_conflicts(tmp_path: Path) -> None:
    """正对照：检测器必须能抓到「同名、列不同」的重复定义（否则上一条用例恒绿也看不出来）。"""
    (tmp_path / "V001__a.sql").write_text(
        "CREATE INDEX IF NOT EXISTS idx_x ON t (a, b) WHERE is_deleted = false;", encoding="utf-8")
    (tmp_path / "V002__b.sql").write_text(
        "CREATE INDEX IF NOT EXISTS idx_x ON t (a, b) INCLUDE (c) WHERE is_deleted = false;", encoding="utf-8")
    (tmp_path / "V003__c.sql").write_text(
        "CREATE INDEX IF NOT EXISTS idx_y ON t (a);\nCREATE INDEX IF NOT EXISTS idx_y ON t (a);", encoding="utf-8")
    found = _divergent_redefinitions(tmp_path)
    assert len(found) == 1 and found[0].startswith("idx_x:"), found


def test_every_registered_plain_index_is_dropped_by_a_migration() -> None:
    """登记的 plain 冗余索引必须有后续迁移 DROP（否则登记只是摆设）。"""
    sql = "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(MIGRATIONS.glob("V28[4-9]__*.sql")) + sorted(MIGRATIONS.glob("V29*__*.sql"))
    ).lower()
    for pair in KNOWN_REDUNDANT_PAIRS:
        assert f"drop index if exists public.{pair.plain}" in sql, f"没有迁移 DROP {pair.plain}"
        assert f"drop index if exists public.{pair.cover}" not in sql, f"误删了 cover {pair.cover}"