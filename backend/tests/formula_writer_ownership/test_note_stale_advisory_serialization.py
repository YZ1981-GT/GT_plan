"""advisory 锁序真实生效验收（任务 3.2 的判定依据）。

为什么需要这个文件：``test_note_stale_deadlock_repro.py`` 的三组合全是**裸 SQL 双事务**，
不经任何服务入口 ⇒ 波次 2 的 advisory 协议对它天然无作用，不能用它判定「治理后是否仍出环」。
本文件在**协议内**造同样能成环的场景并断言零死锁。

场景选择的教训（2026-12-21 实测）：批量 clear × 批量 clear **本来就成不了环**——两者
都走 ``ORDER BY id FOR UPDATE``，取锁序同为 id 升序（design §1.3 环型 1 已被 R1.1 EXPLAIN
推翻）。第一版用例因此对照组也是 0 死锁，绿是假绿。真实能成环的是「批量 id 升序 ×
逐行倒序」（design §1.3 环型 2）：事务 1 按 id 降序逐行 ``SELECT FOR UPDATE``，事务 2
批量按 id 升序 ⇒ 取锁序相反。本文件据此构造，并保留裸 SQL 对照组证明场景有效。

判定用途（spec tasks 3.2）：
  - 协议内用例全绿 + 裸 SQL 对照组能出环 ⇒ advisory 覆盖足够，R3 项目级串行锁 YAGNI；
  - 协议内用例仍出环 ⇒ advisory 覆盖不足，需 R3 兜底。
"""
from __future__ import annotations

import threading
import time
from uuid import uuid4

import psycopg2
import psycopg2.errorcodes
import pytest

pytestmark = pytest.mark.pg_only

YEAR = 2099
N_ROWS = 16
N_TRIALS = 10
DEADLOCK_TIMEOUT_MS = 100
#: 与 ``note_section_lock_order.ADVISORY_NAMESPACE`` 同值（0x6E6F7465 = b"note"）
ADVISORY_NS = 0x6E6F7465


def _get_conn():
    conn = psycopg2.connect(
        host="127.0.0.1",
        port=5432,
        dbname="audit_platform",
        user="postgres",
        password="postgres",
        options=f"-c deadlock_timeout={DEADLOCK_TIMEOUT_MS}",
    )
    conn.set_session(autocommit=False)
    return conn


def _is_deadlock(exc: psycopg2.Error) -> bool:
    return isinstance(exc, psycopg2.Error) and exc.pgcode == psycopg2.errorcodes.DEADLOCK_DETECTED


def _setup_data(pid: str, marker: str) -> list[str]:
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO projects (id, name, client_name, status, version) VALUES (%s,%s,%s,'planning',1)",
        (pid, f"【测试】advisory串行_{marker}", f"【测试】advisory串行_{marker}"),
    )
    names = [f"A{i:02d}" for i in range(N_ROWS)]
    for n in names:
        cur.execute(
            """INSERT INTO disclosure_notes (id, project_id, year, note_section, section_title,
               content_type, is_stale, is_deleted, stale_source)
               VALUES (%s,%s,%s,%s,%s,'table',true,false,'adjustment')""",
            (str(uuid4()), pid, YEAR, n, n),
        )
    conn.commit()
    cur.execute(
        f"SELECT note_section FROM disclosure_notes WHERE project_id='{pid}' AND year={YEAR} ORDER BY id"
    )
    order = [r[0] for r in cur.fetchall()]
    conn.rollback()
    conn.close()
    return order


def _cleanup(pid: str) -> None:
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM disclosure_notes WHERE project_id=%s", (pid,))
    cur.execute("DELETE FROM projects WHERE id=%s", (pid,))
    conn.commit()
    conn.close()
    verify = _get_conn()
    vc = verify.cursor()
    vc.execute("SELECT COUNT(*) FROM projects WHERE id=%s", (pid,))
    assert vc.fetchone()[0] == 0, f"临时项目未清理: {pid}"
    vc.execute("SELECT COUNT(*) FROM disclosure_notes WHERE project_id=%s", (pid,))
    assert vc.fetchone()[0] == 0, f"临时附注未清理: {pid}"
    verify.rollback()
    verify.close()


def _advisory_lock(conn, pid: str, sections: list[str]) -> None:
    """按章节排序逐把取 advisory 锁——与 ``acquire_section_locks`` 同口径。

    key 形态 ``note_section:{pid}:{year}:{section}``、SQL 同 ``note_section_lock_order``。
    """
    cur = conn.cursor()
    for section in sorted(sections):
        cur.execute(
            "SELECT pg_advisory_xact_lock(%s, hashtext(%s))",
            (ADVISORY_NS, f"note_section:{pid}:{YEAR}:{section}"),
        )


def _single_row_lock_sql(pid: str, section: str) -> str:
    return f"""SELECT id FROM disclosure_notes
        WHERE project_id='{pid}' AND year={YEAR} AND note_section='{section}' AND is_deleted=false FOR UPDATE"""


def _batch_clear_sql(pid: str, sections: list[str]) -> str:
    secs = ",".join(f"'{s}'" for s in sections)
    return f"""UPDATE disclosure_notes SET is_stale=false, stale_source=NULL
        WHERE id IN (SELECT id FROM disclosure_notes
            WHERE project_id='{pid}' AND year={YEAR} AND is_deleted=false
              AND note_section IN ({secs}) AND is_stale=true
            ORDER BY id FOR UPDATE) AND is_stale=true"""


def _run_crossed_writers(pid: str, sections: list[str], *, use_advisory: bool) -> int:
    """事务 1 逐行按 id **降序** ``SELECT FOR UPDATE``（持有多锁不提交）×
    事务 2 批量 clear（id 升序）⇒ 取锁序相反 ⇒ 真并发时成环。

    返回死锁次数。``use_advisory=True`` 时两边都先排序取 advisory 锁（治理后路径）。
    """
    deadlock_count = 0
    c1, c2 = _get_conn(), _get_conn()
    result = {"t1": None, "t2": None}
    barrier = threading.Barrier(2, timeout=5)

    def run_slow(tag: str, conn):
        try:
            barrier.wait()
            if use_advisory:
                _advisory_lock(conn, pid, sections)
            cur = conn.cursor()
            for section in reversed(sections):  # id 降序逐行取锁，持有多锁不提交
                cur.execute(_single_row_lock_sql(pid, section))
                time.sleep(0.004)  # 放大窗口：让批量事务推进到中段
            conn.commit()
            result[tag] = "ok"
        except psycopg2.Error as exc:
            conn.rollback()
            result[tag] = "deadlock" if _is_deadlock(exc) else f"err:{exc.pgcode}"
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            result[tag] = "exc"

    def run_batch(tag: str, conn):
        try:
            barrier.wait()
            if use_advisory:
                _advisory_lock(conn, pid, sections)
            conn.cursor().execute(_batch_clear_sql(pid, sections))
            conn.commit()
            result[tag] = "ok"
        except psycopg2.Error as exc:
            conn.rollback()
            result[tag] = "deadlock" if _is_deadlock(exc) else f"err:{exc.pgcode}"
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            result[tag] = "exc"

    th1 = threading.Thread(target=run_slow, args=("t1", c1))
    th2 = threading.Thread(target=run_batch, args=("t2", c2))
    th1.start()
    time.sleep(0.05)  # 让逐行事务锁到中段时批量事务才开始
    th2.start()
    th1.join(timeout=15)
    th2.join(timeout=15)
    for tag in ("t1", "t2"):
        if result[tag] == "deadlock":
            deadlock_count += 1
    c1.close()
    c2.close()
    return deadlock_count


def test_advisory_protocol_prevents_crossed_lock_order_deadlock():
    """协议内交叉写零死锁 ⇒ advisory 覆盖足够（3.2 判据：R3 项目级锁 YAGNI）。"""
    marker = uuid4().hex[:8]
    pid = str(uuid4())
    sections = _setup_data(pid, marker)
    try:
        total = 0
        for _ in range(N_TRIALS):
            total += _run_crossed_writers(pid, sections, use_advisory=True)
            time.sleep(0.03)
        assert total == 0, (
            f"advisory 协议下仍出现 {total} 次死锁 ⇒ advisory 覆盖不足，"
            f"需要 R3 项目级串行锁（spec note-stale-concurrency-deadlock-closure tasks 3.2）"
        )
    finally:
        _cleanup(pid)


def test_bare_sql_crossed_lock_order_can_deadlock():
    """对照组（证明上一条不是假绿）：同样场景、**不取** advisory ⇒ 应能复现死锁。

    若这一用例也是 0 死锁，说明场景构造不出环、上一条的绿没有说服力 ⇒ 失败。
    """
    marker = uuid4().hex[:8]
    pid = str(uuid4())
    sections = _setup_data(pid, marker)
    try:
        total = 0
        for _ in range(N_TRIALS):
            total += _run_crossed_writers(pid, sections, use_advisory=False)
            time.sleep(0.03)
        assert total > 0, (
            "裸 SQL 对照组 0 死锁 ⇒ 场景构造不出环，advisory 那条绿缺乏说服力；"
            "需加大行数/放大窗口"
        )
    finally:
        _cleanup(pid)
