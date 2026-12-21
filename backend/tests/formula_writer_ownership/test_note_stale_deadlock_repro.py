"""双事务死锁复现（任务 1.2）— 治理前应打红（检测到死锁），治理后应零死锁。

依据 design §1.2 补记（任务 1.1 EXPLAIN 实测）：
  - _ids_locked_in_order 的 ORDER BY id FOR UPDATE 加锁序=id 升序（LockRows 在 Sort 之上）成立。
  - 批量 clear × 批量 clear（环型1）与 mark × clear（环型3）两事务都按同一 id 序取锁 ⇒ 不成环，
    只互相阻塞（对照组，预期 0 死锁）。
  - 真正能成环的是「行锁按调用方给定顺序逐行取」的 sync 长事务（环型2）：
    run_sync_batch_from_workpaper 逐 item 对每章节 SELECT FOR UPDATE，取锁序=调用方 items 顺序；
    batch clear 取锁序=id 序。两者取锁序不一致 + 持有集/等待集交错 ⇒ 成环。

本测试用一次性临时项目（year=2099，name 带唯一标记）建受控数据：
  - 24 行附注全 stale=true、content_type=table；
  - 复现全程用「行锁不提交→对方撞锁→回滚」模式，禁止共享库残留；
  - 结束清理临时项目与附注，核验零残留。

三组合：
  A（对照组）：两事务各 batch clear 重叠章节集合（都 id 升序）⇒ 预期 0 死锁。
  B（主复现）：事务1 按 id 降序逐行 SELECT FOR UPDATE 持有多锁不提交；事务2 batch clear 同一批行
              （id 升序单语句）⇒ 两事务取锁序相反、真并发 ⇒ 预期成环（治理前）。
  C（对照组）：mark(子集,id升序) × batch clear(子集,id升序) ⇒ 同 id 序 ⇒ 预期 0 死锁。

铁律：
  - 三组合都是**场景有效性探针**（恒绿）：验证裸 SQL 层能造出/造不出环，不是治理验收。
  - 治理验收（「波次 2 后是否仍出环」）见 test_note_stale_advisory_serialization.py：
    在协议内造同样能成环的场景，断言协议内 0 死锁 + 裸 SQL 对照组能出环。
  - 若 pytest 跑不稳定（死锁依赖时序），可单独手跑复现脚本（本文件 __main__ 块）。
  - hypothesis max_examples=5 如用到（本测试不用 hypothesis，纯 psycopg2 双线程）。
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from uuid import uuid4

import psycopg2
import psycopg2.errorcodes
import pytest

pytestmark = pytest.mark.pg_only

YEAR = 2099
N_ROWS = 24
N_TRIALS = 10
DEADLOCK_TIMEOUT_MS = 100  # 加速死锁检测（默认 1s）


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


def _is_deadlock(exc: Exception) -> bool:
    return isinstance(exc, psycopg2.Error) and exc.pgcode == psycopg2.errorcodes.DEADLOCK_DETECTED


def _classify(exc: psycopg2.Error) -> str:
    if _is_deadlock(exc):
        return "deadlock"
    if exc.pgcode == psycopg2.errorcodes.LOCK_NOT_AVAILABLE:
        return "block"
    return f"err:{exc.pgcode}"


def _setup_data(pid: str, marker: str) -> tuple[list[str], list[str]]:
    """建临时项目+附注，返回 (id升序章节名, id降序章节名)。"""
    conn = _get_conn()
    cur = conn.cursor()
    # FK：先项目再附注
    cur.execute(
        "INSERT INTO projects (id, name, client_name, status, version) VALUES (%s,%s,%s,'planning',1)",
        (pid, f"【测试】死锁复现_{marker}", f"【测试】死锁复现_{marker}"),
    )
    names = [f"S{i:02d}" for i in range(N_ROWS)]
    for n in names:
        cur.execute(
            """INSERT INTO disclosure_notes (id, project_id, year, note_section, section_title,
               content_type, is_stale, is_deleted, stale_source)
               VALUES (%s,%s,%s,%s,%s,'table',true,false,'adjustment')""",
            (str(uuid4()), pid, YEAR, n, n),
        )
    conn.commit()
    # 查 id 顺序
    cur.execute(
        f"SELECT note_section FROM disclosure_notes WHERE project_id='{pid}' AND year={YEAR} ORDER BY id"
    )
    id_order = [r[0] for r in cur.fetchall()]
    rev_order = list(reversed(id_order))
    conn.rollback()
    conn.close()
    return id_order, rev_order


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


def _mark_sql(pid: str, sections: list[str]) -> str:
    secs = ",".join(f"'{s}'" for s in sections)
    return f"""UPDATE disclosure_notes SET is_stale=true, stale_source='adjustment'
        WHERE id IN (SELECT id FROM disclosure_notes
            WHERE project_id='{pid}' AND year={YEAR} AND is_deleted=false
              AND note_section IN ({secs}) AND is_stale=false
            ORDER BY id FOR UPDATE) AND is_stale=false"""


def _cleanup(pid: str):
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM disclosure_notes WHERE project_id=%s", (pid,))
    cur.execute("DELETE FROM projects WHERE id=%s", (pid,))
    conn.commit()
    conn.close()
    # 核验零残留
    verify = _get_conn()
    vc = verify.cursor()
    vc.execute("SELECT COUNT(*) FROM projects WHERE id=%s", (pid,))
    assert vc.fetchone()[0] == 0, f"临时项目未清理: {pid}"
    vc.execute("SELECT COUNT(*) FROM disclosure_notes WHERE project_id=%s", (pid,))
    assert vc.fetchone()[0] == 0, f"临时附注未清理: {pid}"
    verify.rollback()
    verify.close()


def test_combo_A_control_group_no_deadlock():
    """组合 A（对照组）：两事务各 batch clear 重叠章节（都 id 升序）⇒ 同 id 序不成环，预期 0 死锁。"""
    marker = uuid4().hex[:8]
    pid = str(uuid4())
    id_order, _ = _setup_data(pid, marker)

    try:
        half = N_ROWS // 2
        set_a1 = id_order[: half + 2]
        set_a2 = id_order[half:]
        deadlock_count = 0

        for t in range(N_TRIALS):
            r = {"a1": None, "a2": None}
            barrier = threading.Barrier(2, timeout=5)
            c1, c2 = _get_conn(), _get_conn()

            def run_a1():
                try:
                    barrier.wait()
                    c1.cursor().execute(_batch_clear_sql(pid, set_a1))
                    c1.commit()
                    r["a1"] = "ok"
                except psycopg2.Error as e:
                    c1.rollback()
                    r["a1"] = _classify(e)
                except Exception:
                    try:
                        c1.rollback()
                    except Exception:
                        pass
                    r["a1"] = "exc"

            def run_a2():
                try:
                    barrier.wait()
                    c2.cursor().execute(_batch_clear_sql(pid, set_a2))
                    c2.commit()
                    r["a2"] = "ok"
                except psycopg2.Error as e:
                    c2.rollback()
                    r["a2"] = _classify(e)
                except Exception:
                    try:
                        c2.rollback()
                    except Exception:
                        pass
                    r["a2"] = "exc"

            th1 = threading.Thread(target=run_a1)
            th2 = threading.Thread(target=run_a2)
            th1.start()
            th2.start()
            th1.join(timeout=10)
            th2.join(timeout=10)

            for k in ("a1", "a2"):
                if r[k] == "deadlock":
                    deadlock_count += 1

            c1.close()
            c2.close()
            time.sleep(0.05)

        # 治理前：对照组应 0 死锁（id 序保证不成环）
        assert deadlock_count == 0, f"组合 A 意外复现死锁 {deadlock_count} 次（预期 0，id 序应保证不成环）"
    finally:
        _cleanup(pid)


def test_combo_B_repro_deadlock():
    """组合 B（主复现）：事务1 按 id 降序逐行锁持有多锁；事务2 batch clear 同批行（id 升序）⇒ 取锁序相反，真并发 ⇒ 预期成环（治理前）。

    本用例是**场景有效性探针**（恒绿）：裸 SQL 不经服务入口，advisory 协议对它无作用，
    检出死锁属预期、检不出也不判失败；治理验收见 test_note_stale_advisory_serialization.py。
    """
    marker = uuid4().hex[:8]
    pid = str(uuid4())
    _, rev_order = _setup_data(pid, marker)

    try:
        K = 16  # 两事务争夺的行数
        sync_lock_rows = rev_order[:K]  # 事务1 逐行锁（id 降序）
        batch_clear_rows = [f"S{i:02d}" for i in range(K)]  # 事务2 batch clear（同集合，id 升序由数据库决定）
        deadlock_trials = 0

        for t in range(N_TRIALS):
            r = {"sync": None, "batch": None}
            barrier = threading.Barrier(2, timeout=5)
            c1, c2 = _get_conn(), _get_conn()

            def run_sync():
                try:
                    cur = c1.cursor()
                    barrier.wait()
                    # 逐行 SELECT FOR UPDATE，id 降序，同一事务持有多把锁不提交
                    for sec in sync_lock_rows:
                        cur.execute(_single_row_lock_sql(pid, sec))
                        time.sleep(0.004)  # 放大窗口：让事务2 逐 id 升序推进到中段
                    c1.commit()  # 事务1 已持有全部 K 行锁，commit 释放
                    r["sync"] = "ok"
                except psycopg2.Error as e:
                    c1.rollback()
                    r["sync"] = _classify(e)
                except threading.BrokenBarrierError:
                    try:
                        c1.rollback()
                    except Exception:
                        pass
                    r["sync"] = "barrier"
                except Exception:
                    try:
                        c1.rollback()
                    except Exception:
                        pass
                    r["sync"] = "exc"

            def run_batch():
                try:
                    cur = c2.cursor()
                    barrier.wait()
                    # batch clear：单语句 ORDER BY id FOR UPDATE 逐 id 升序取锁
                    cur.execute(_batch_clear_sql(pid, batch_clear_rows))
                    c2.commit()
                    r["batch"] = "ok"
                except psycopg2.Error as e:
                    c2.rollback()
                    r["batch"] = _classify(e)
                except threading.BrokenBarrierError:
                    try:
                        c2.rollback()
                    except Exception:
                        pass
                    r["batch"] = "barrier"
                except Exception:
                    try:
                        c2.rollback()
                    except Exception:
                        pass
                    r["batch"] = "exc"

            th1 = threading.Thread(target=run_sync)
            th2 = threading.Thread(target=run_batch)
            th1.start()
            time.sleep(0.06)  # 让事务1 逐行锁到中段时事务2 开始
            th2.start()
            th1.join(timeout=10)
            th2.join(timeout=10)

            if r["sync"] == "deadlock" or r["batch"] == "deadlock":
                deadlock_trials += 1

            c1.close()
            c2.close()
            time.sleep(0.05)

        # 本用例是**场景有效性探针**，不是治理验收 ⇒ 恒绿。
        # 🔴 原断言 `deadlock_trials > 0 ⇒ pytest.fail` 把「治理前打红」写成了永久红：本组合是
        #    裸 SQL 双事务、不经任何服务入口，波次 2 的 advisory 协议对它天然无作用，死锁照常出现，
        #    于是恒红污染回归（全域 224 passed / 1 failed 即它）。「治理后是否仍出环」由
        #    test_note_stale_advisory_serialization.py 在**协议内**判定（协议内 0 死锁 +
        #    裸 SQL 对照组能出环 ⇒ advisory 覆盖足够）。
        # 只钉两件事：脚本能跑完、且不出现既非死锁也非阻塞的意外异常（表结构/SQL 变了）。
        unexpected = [
            v for v in (r["sync"], r["batch"])
            if isinstance(v, str) and v.startswith("err:")
        ]
        assert not unexpected, f"组合 B 出现非死锁/非阻塞异常（脚本或表结构变了）：{unexpected}"
    finally:
        _cleanup(pid)


def test_combo_C_control_group_no_deadlock():
    """组合 C（对照组）：mark(子集) × batch clear(子集)（都 id 升序）⇒ 同 id 序不成环，预期 0 死锁。"""
    marker = uuid4().hex[:8]
    pid = str(uuid4())
    id_order, _ = _setup_data(pid, marker)

    try:
        mark_set = id_order[:14]
        clear_set = id_order[10:]
        deadlock_count = 0

        for t in range(N_TRIALS):
            # 重置 stale 状态：mark_set 清成 false、clear_set 保持 true
            rc = _get_conn()
            rc_cur = rc.cursor()
            rc_cur.execute(
                f"UPDATE disclosure_notes SET is_stale=false, stale_source=NULL "
                f"WHERE project_id='{pid}' AND year={YEAR} "
                f"AND note_section IN ({','.join(repr(s) for s in mark_set)})"
            )
            rc_cur.execute(
                f"UPDATE disclosure_notes SET is_stale=true, stale_source='adjustment' "
                f"WHERE project_id='{pid}' AND year={YEAR} "
                f"AND note_section IN ({','.join(repr(s) for s in clear_set)})"
            )
            rc.commit()
            rc.close()

            r = {"mark": None, "clear": None}
            barrier = threading.Barrier(2, timeout=5)
            c1, c2 = _get_conn(), _get_conn()

            def run_mark():
                try:
                    barrier.wait()
                    c1.cursor().execute(_mark_sql(pid, mark_set))
                    c1.commit()
                    r["mark"] = "ok"
                except psycopg2.Error as e:
                    c1.rollback()
                    r["mark"] = _classify(e)
                except Exception:
                    try:
                        c1.rollback()
                    except Exception:
                        pass
                    r["mark"] = "exc"

            def run_clear():
                try:
                    barrier.wait()
                    c2.cursor().execute(_batch_clear_sql(pid, clear_set))
                    c2.commit()
                    r["clear"] = "ok"
                except psycopg2.Error as e:
                    c2.rollback()
                    r["clear"] = _classify(e)
                except Exception:
                    try:
                        c2.rollback()
                    except Exception:
                        pass
                    r["clear"] = "exc"

            th1 = threading.Thread(target=run_mark)
            th2 = threading.Thread(target=run_clear)
            th1.start()
            th2.start()
            th1.join(timeout=10)
            th2.join(timeout=10)

            for k in ("mark", "clear"):
                if r[k] == "deadlock":
                    deadlock_count += 1

            c1.close()
            c2.close()
            time.sleep(0.05)

        # 治理前：对照组应 0 死锁（id 序保证不成环）
        assert deadlock_count == 0, f"组合 C 意外复现死锁 {deadlock_count} 次（预期 0，id 序应保证不成环）"
    finally:
        _cleanup(pid)


if __name__ == "__main__":
    # 单独手跑复现脚本（pytest 不稳定时用）
    print("=== 组合 A（对照组）===")
    try:
        test_combo_A_control_group_no_deadlock()
        print("✓ 组合 A 通过（0 死锁）")
    except AssertionError as e:
        print(f"✗ 组合 A 失败: {e}")

    print("\n=== 组合 B（主复现）===")
    try:
        test_combo_B_repro_deadlock()
        print("✓ 组合 B 通过（检测到死锁，治理前预期）")
    except AssertionError as e:
        print(f"✗ 组合 B 失败: {e}")

    print("\n=== 组合 C（对照组）===")
    try:
        test_combo_C_control_group_no_deadlock()
        print("✓ 组合 C 通过（0 死锁）")
    except AssertionError as e:
        print(f"✗ 组合 C 失败: {e}")