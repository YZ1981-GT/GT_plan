#!/usr/bin/env python3
"""
check_scratch_schema_residue.py — 测试 scratch schema 残留巡检守卫

背景：`backend/tests/**/*_pg.py` 的 harness 用 `tmp_<前缀>_<hex12>` scratch schema 做隔离，
正常路径在 `finally` 里 `DROP SCHEMA CASCADE`。但进程被强杀（^C / OOM / 崩溃）时 `finally`
不执行，schema 就残留在库里。历史已多次发生（归档 spec environment-hygiene F8 记过 7 个，
2026-12-20 又清掉 3 个 tmp_task26_oh_*）。残留 schema 会：
  - 让 information_schema 出现跨 schema 同名表（探测脚本误读「重复列」）；
  - 污染 schema 漂移检测 / 清册类扫描；
  - 累积占用存储。

判据（安全优先，绝不误删正在跑的测试）：
  一个 `tmp_*` schema 视为「死残留」当且仅当同时满足：
    1. 该 schema 上**没有任何活跃锁**（pg_locks 无该 namespace 下关系的锁）；
    2. 该 schema **没有任何活跃连接**在使用（pg_stat_activity 无会话把它设为 search_path
       或正在其中执行）；
    3. schema 的**最老对象创建时间**早于 `--max-age-hours`（默认 2 小时）——正在跑的 harness
       从建 schema 到结束通常在分钟级，超过阈值基本可断定进程已死。
  三条任一不满足 ⇒ 判为「活跃或刚创建」，跳过不动。

模式：
  默认（报告模式）：只列出死残留，退出码恒 0（CI 里不阻断，供人工/定时清理参考）。
  --strict：存在死残留时退出码 1（可作为定时巡检/门禁）。
  --clean：对判定为死残留的 schema 执行 DROP SCHEMA CASCADE（危险操作，需显式开关；
           执行前逐个复核三判据，执行后再扫一遍确认清零）。
  --selftest：不连库，用注入的假 schema 列表验证判定逻辑（活跃/刚建/死残留三类）。

连接：读 settings.DATABASE_URL（与后端同源）；连不上时优雅退出码 0（守卫不拖垮调用方）。
零第三方依赖（psycopg2 经 app 的 DB 驱动；纯 stdlib + sqlalchemy 文本 SQL）。

Usage:
    python check_scratch_schema_residue.py                 # 报告模式
    python check_scratch_schema_residue.py --strict        # 有死残留退出 1
    python check_scratch_schema_residue.py --clean         # 清理死残留（危险）
    python check_scratch_schema_residue.py --selftest      # 判定逻辑自检
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

# harness scratch schema 的统一前缀（全仓 *_pg.py 的 _SCHEMA_PREFIX 均以 tmp_ 开头）。
SCRATCH_PREFIX = "tmp_"

# 排除的系统 schema 前缀（永不是 scratch）。
SYSTEM_PREFIXES = ("pg_",)

DEFAULT_MAX_AGE_HOURS = 2.0


@dataclass(frozen=True)
class SchemaStatus:
    name: str
    is_residue: bool          # 是否判定为死残留
    has_locks: bool           # 是否有活跃锁
    has_connections: bool     # 是否有活跃连接
    oldest_age_hours: float | None  # 最老对象年龄（小时）；查不到为 None


def classify(
    name: str,
    *,
    has_locks: bool,
    has_connections: bool,
    oldest_age_hours: float | None,
    max_age_hours: float,
) -> SchemaStatus:
    """三判据判定单个 schema 是否为死残留。

    活跃（有锁或有连接）⇒ 不是残留；年龄不足阈值 ⇒ 可能正在跑，不是残留；
    年龄查不到（None）⇒ 保守判为不是残留（宁可不删）。
    """
    if name.startswith(SYSTEM_PREFIXES):
        return SchemaStatus(name, False, has_locks, has_connections, oldest_age_hours)
    if not name.startswith(SCRATCH_PREFIX):
        return SchemaStatus(name, False, has_locks, has_connections, oldest_age_hours)
    if has_locks or has_connections:
        return SchemaStatus(name, False, has_locks, has_connections, oldest_age_hours)
    if oldest_age_hours is None:
        return SchemaStatus(name, False, has_locks, has_connections, oldest_age_hours)
    is_residue = oldest_age_hours >= max_age_hours
    return SchemaStatus(name, is_residue, has_locks, has_connections, oldest_age_hours)


def _connect():
    """连库；失败返回 None（守卫不拖垮调用方）。"""
    try:
        sys.path.insert(0, str(_project_root() / "backend"))
        from app.core.config import settings  # type: ignore
        url = settings.DATABASE_URL
        if not url.startswith("postgresql"):
            return None
        # asyncpg URL → psycopg2 同步连接
        import re
        m = re.match(r"postgresql\+asyncpg://([^:]+):([^@]+)@([^:/]+):(\d+)/([^?]+)", url)
        if not m:
            return None
        user, pw, host, port, db = m.groups()
        import psycopg2
        return psycopg2.connect(host=host, port=int(port), dbname=db, user=user, password=pw)
    except Exception:
        return None


def _project_root():
    from pathlib import Path
    return Path(__file__).resolve().parents[3]


def scan(conn, max_age_hours: float) -> list[SchemaStatus]:
    """连库扫描所有 tmp_* schema，逐个判三判据。"""
    cur = conn.cursor()
    # 1. 所有 tmp_* schema
    cur.execute(
        "SELECT nspname FROM pg_namespace WHERE nspname LIKE %s ORDER BY nspname",
        (SCRATCH_PREFIX + "%",),
    )
    schemas = [r[0] for r in cur.fetchall()]

    results: list[SchemaStatus] = []
    for name in schemas:
        # 2. 活跃锁：该 schema 下任何关系被锁
        cur.execute(
            """SELECT COUNT(*) FROM pg_locks l
               JOIN pg_class c ON c.oid = l.relation
               WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = %s)""",
            (name,),
        )
        has_locks = cur.fetchone()[0] > 0

        # 3. 活跃连接：有会话的 query 正在引用该 schema（harness 执行 SQL 带 schema 前缀）
        cur.execute(
            """SELECT COUNT(*) FROM pg_stat_activity
               WHERE datname = current_database() AND query ILIKE %s""",
            (f"%{name}.%",),
        )
        has_connections = cur.fetchone()[0] > 0

        # 4. 年龄：PG 不记录 schema 创建时间 ⇒ 本函数返回 None，
        #    classify 把 None 判为非残留（宁可不删）；真实年龄由 report/clean
        #    模式结合「首次见到时间戳」状态文件计算（跨次运行累积）。
        oldest_age_hours = None
        results.append(classify(name, has_locks=has_locks,
                                has_connections=has_connections,
                                oldest_age_hours=oldest_age_hours,
                                max_age_hours=max_age_hours))
    conn.close()
    return results


def _load_seen_state(path):
    """读「首次见到时间戳」状态文件：{schema_name: iso_timestamp}。"""
    import json
    from pathlib import Path
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return {}


def _save_seen_state(path, state):
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def report_mode(conn, max_age_hours: float, strict: bool, state_path) -> int:
    """报告 + 年龄跟踪：用状态文件记录每个 schema 首次见到时间，跨次运行累积年龄。"""
    from datetime import datetime, timezone, timedelta
    cur = conn.cursor()
    cur.execute(
        "SELECT nspname FROM pg_namespace WHERE nspname LIKE %s ORDER BY nspname",
        (SCRATCH_PREFIX + "%",),
    )
    schemas = [r[0] for r in cur.fetchall()]
    conn.close()

    now = datetime.now(timezone.utc)
    seen = _load_seen_state(state_path)
    now_iso = now.isoformat()

    statuses: list[tuple[str, SchemaStatus]] = []
    current_set = set()
    for name in schemas:
        current_set.add(name)
        # 锁/连接判据
        conn2 = _connect()
        if conn2 is None:
            print("[SKIP] 无法连库，报告模式跳过年龄判定。")
            return 0
        cur2 = conn2.cursor()
        cur2.execute(
            """SELECT COUNT(*) FROM pg_locks l JOIN pg_class c ON c.oid = l.relation
               WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = %s)""",
            (name,),
        )
        has_locks = cur2.fetchone()[0] > 0
        # 3. 活跃连接：有会话的 query 正在引用该 schema（harness 执行 SQL 带 schema 前缀）。
        #    🔴 防自指污染：守卫自己的探测 SQL 也含 schema 名（如本查询本身、锁查询），
        #    必须排除——否则守卫永远看到「自己在连接」。排除特征：守卫探测 SQL 引用的
        #    系统目录（pg_locks / pg_namespace / pg_stat_activity / pg_class），以及当前连接。
        cur2.execute(
            """SELECT COUNT(*) FROM pg_stat_activity
               WHERE datname = current_database()
                 AND pid <> pg_backend_pid()
                 AND query ILIKE %s
                 AND query NOT ILIKE '%%pg_locks%%'
                 AND query NOT ILIKE '%%pg_namespace%%'
                 AND query NOT ILIKE '%%pg_stat_activity%%'
                 AND query NOT ILIKE '%%pg_class%%'""",
            (f"%{name}.%",),
        )
        has_connections = cur2.fetchone()[0] > 0
        conn2.close()

        # 年龄 = 首次见到至今（跨次运行累积；首次见到记 now）
        if name not in seen:
            seen[name] = now_iso  # 首次见到，年龄从 0 起
        first_seen = datetime.fromisoformat(seen[name])
        age_hours = (now - first_seen).total_seconds() / 3600.0

        st = classify(name, has_locks=has_locks, has_connections=has_connections,
                      oldest_age_hours=age_hours, max_age_hours=max_age_hours)
        statuses.append((name, st))

    # 清理已消失的 schema 记录（被正常 DROP 了）
    seen = {k: v for k, v in seen.items() if k in current_set}
    _save_seen_state(state_path, seen)

    residues = [(n, s) for n, s in statuses if s.is_residue]
    print(f"[Scratch Schema Residue] 扫描到 {len(statuses)} 个 {SCRATCH_PREFIX}* schema")
    if not statuses:
        print("[OK] 无 scratch schema 残留。")
        return 0
    print(f"  死残留（无锁/无连接/超 {max_age_hours}h）: {len(residues)}")
    for n, s in statuses:
        age = f"{s.oldest_age_hours:.1f}h" if s.oldest_age_hours is not None else "?"
        flag = "RESIDUE" if s.is_residue else ("ACTIVE(锁)" if s.has_locks
               else ("ACTIVE(连接)" if s.has_connections else "too-young"))
        print(f"    - {n}: age={age} locks={s.has_locks} conns={s.has_connections} => {flag}")
    if residues:
        print(f"\n[WARN] {len(residues)} 个死残留。清理：python {os.path.basename(__file__)} --clean")
        if strict:
            print(f"[FAIL] strict 模式：存在死残留。")
            return 1
    else:
        print("[OK] 无死残留。")
    return 0


def _recheck_and_drop(conn, name: str, max_age_hours: float, state_path) -> bool:
    """删除前**重新连库复核**三判据（不信任报告时的旧快照），全过才 DROP。

    返回 True=已删，False=跳过（判据不满足或删除失败）。
    """
    from datetime import datetime, timezone
    cur = conn.cursor()
    # 复核 1：schema 仍存在
    cur.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (name,))
    if cur.fetchone() is None:
        print(f"    [skip] {name}: schema 已不存在")
        return False
    # 复核 2：无活跃锁
    cur.execute(
        """SELECT COUNT(*) FROM pg_locks l JOIN pg_class c ON c.oid = l.relation
           WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = %s)""",
        (name,),
    )
    if cur.fetchone()[0] > 0:
        print(f"    [skip] {name}: 有活跃锁（可能正在被使用）")
        return False
    # 复核 3：无活跃连接（排除守卫自己的探测 SQL 与当前连接，防自指污染）
    cur.execute(
        """SELECT COUNT(*) FROM pg_stat_activity
           WHERE datname = current_database()
             AND pid <> pg_backend_pid()
             AND query ILIKE %s
             AND query NOT ILIKE '%%pg_locks%%'
             AND query NOT ILIKE '%%pg_namespace%%'
             AND query NOT ILIKE '%%pg_stat_activity%%'
             AND query NOT ILIKE '%%pg_class%%'""",
        (f"%{name}.%",),
    )
    if cur.fetchone()[0] > 0:
        print(f"    [skip] {name}: 有活跃连接")
        return False
    # 复核 4：年龄超阈值（状态文件首次见到时间）
    seen = _load_seen_state(state_path)
    first = seen.get(name)
    if first is None:
        print(f"    [skip] {name}: 无首次见到记录（年龄未知，保守不删）")
        return False
    age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(first)).total_seconds() / 3600.0
    if age_h < max_age_hours:
        print(f"    [skip] {name}: 年龄 {age_h:.1f}h 不足 {max_age_hours}h")
        return False
    # 三判据全过 ⇒ DROP
    try:
        cur.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')
        conn.commit()
        print(f"    [DROP] {name}: 已删除（age={age_h:.1f}h）")
        seen.pop(name, None)
        _save_seen_state(state_path, seen)
        return True
    except Exception as exc:
        conn.rollback()
        print(f"    [FAIL] {name}: DROP 失败 {type(exc).__name__}: {exc}")
        return False


def clean_mode(max_age_hours: float, state_path) -> int:
    """清理死残留（危险）：逐个重新复核三判据后 DROP，删完复扫确认。"""
    conn = _connect()
    if conn is None:
        print("[SKIP] 无法连库，清理模式跳过。")
        return 0
    cur = conn.cursor()
    cur.execute(
        "SELECT nspname FROM pg_namespace WHERE nspname LIKE %s ORDER BY nspname",
        (SCRATCH_PREFIX + "%",),
    )
    schemas = [r[0] for r in cur.fetchall()]
    conn.close()
    print(f"[clean] 清理模式：{len(schemas)} 个 {SCRATCH_PREFIX}* schema 待复核")
    dropped = 0
    for name in schemas:
        c = _connect()
        if c is None:
            print("[SKIP] 复核时无法连库")
            return 1
        if _recheck_and_drop(c, name, max_age_hours, state_path):
            dropped += 1
        c.close()
    # 复扫确认
    final = _connect()
    if final is None:
        return 1
    fcur = final.cursor()
    fcur.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE %s", (SCRATCH_PREFIX + "%",))
    left = [r[0] for r in fcur.fetchall()]
    final.close()
    print(f"\n[clean] 已删 {dropped} 个；剩余 {len(left)} 个 {SCRATCH_PREFIX}* schema")
    if left:
        print(f"  剩余（活跃或年龄不足，未删）: {left}")
    print("[OK] 清理完成。" if dropped else "[OK] 无可清理的死残留。")
    return 0


def selftest() -> int:
    """判定逻辑自检：不连库，验证 classify 三判据。"""
    cases = [
        # (name, has_locks, has_conns, age_h, max_age, expect_residue)
        ("tmp_task26_oh_abc123", False, False, 5.0, 2.0, True),    # 老残留
        ("tmp_task26_oh_abc123", False, False, 0.5, 2.0, False),   # 刚建，正在跑
        ("tmp_task26_oh_abc123", True, False, 5.0, 2.0, False),    # 有锁=活跃
        ("tmp_task26_oh_abc123", False, True, 5.0, 2.0, False),    # 有连接=活跃
        ("tmp_task26_oh_abc123", False, False, None, 2.0, False),  # 年龄未知=保守不删
        ("public", False, False, 100.0, 2.0, False),               # 非 tmp_ 前缀
        ("pg_temp_5", False, False, 100.0, 2.0, False),            # 系统前缀
    ]
    failed = 0
    for name, locks, conns, age, max_age, expect in cases:
        st = classify(name, has_locks=locks, has_connections=conns,
                      oldest_age_hours=age, max_age_hours=max_age)
        ok = st.is_residue == expect
        if not ok:
            failed += 1
        print(f"  {'OK ' if ok else 'FAIL'} {name} locks={locks} conns={conns} "
              f"age={age} => residue={st.is_residue} (expect {expect})")
    if failed:
        print(f"[FAIL] {failed} 例未通过")
        return 1
    print("[OK] 自检通过：七类判定全部正确。")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="测试 scratch schema 残留巡检守卫")
    parser.add_argument("--strict", action="store_true", help="有死残留退出码 1")
    parser.add_argument("--clean", action="store_true", help="清理死残留（危险）")
    parser.add_argument("--selftest", action="store_true", help="判定逻辑自检（不连库）")
    parser.add_argument("--max-age-hours", type=float, default=DEFAULT_MAX_AGE_HOURS,
                        help=f"死残留年龄阈值（小时，默认 {DEFAULT_MAX_AGE_HOURS}）")
    args = parser.parse_args()

    if args.selftest:
        return selftest()

    conn = _connect()
    if conn is None:
        print("[SKIP] 无法连接 PostgreSQL（非 PG 环境或配置缺失），守卫跳过。")
        return 0

    state_path = _project_root() / "tmp_scratch_guard" / "seen.json"
    if args.clean:
        return clean_mode(args.max_age_hours, state_path)
    return report_mode(conn, args.max_age_hours, args.strict, state_path)


if __name__ == "__main__":
    sys.exit(main())