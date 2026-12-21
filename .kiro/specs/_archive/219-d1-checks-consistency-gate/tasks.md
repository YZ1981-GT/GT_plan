# Tasks: D1 金额型勾稽接入 consistency_gate

## 任务 1：伴生模块 `_d1_checks.py`
- [x] 1.1 新建 `backend/app/services/consistency_gate/_d1_checks.py`：`D1_BLOCKING_CHECK_IDS`（4 条金额型）+ `build_d1_check(db, project_id, year)`（定位 D1 底稿 → entries 叠加层 → tb_rows → `subject_checks` → 映射 CheckItem；无底稿=not_applicable、空产出=not_executed）
- [x] 1.2 单测：无 D1 / 全过 / blocking 失败 / 非白名单失败 / 空产出 / db 异常兜底 / 白名单成员守卫（id ⊆ subject_checks 产出全集）

## 任务 2：consistency_gate 接线
- [x] 2.1 `_impl.py::run_all_checks` 追加 D1 检查项（N 循环后）；`dashboard_aggregator_service._infer_cycle_from_check` 补 D1 → D 循环映射
- [x] 2.2 回归：`backend/tests/test_consistency_gate*.py` + `tests/formula_hub/test_consistency_gate*.py` 全绿；dashboard 相关守卫全绿

## 任务 3：验证与收口
- [x] 3.1 pg 端点用例：sign-readiness / consistency-check 返回含 D1 项（按 `test_consistency_gate_endpoints_pg.py` 样板；实测连真实 PG 10 passed——该文件现有用例经 `pg_tx_session` 回滚事务自动覆盖 D1 项，无需新增用例）
- [x] 3.2 真库只读演练：对【测试】安徽跑一次 build_d1_check，核对 blocking 项与其公式中心勾稽显示一致（12-14 已知 4 项不通过 ⇒ 应复现 fail）——15 项勾稽与推送运行记录逐项一致（8 过 8 不过，差异金额精确复现）；⚠️ 演练发现「warn=True 判据」下 blocking 恒 0（见 design.md 实施修正记录第 1 条），已回退金额型白名单判据，最终真库 blocking 失败 = 2（tb_check_current/prior）；证据 `tmp_d1_review_probe/db_out6.txt` / `db_out7.txt`
- [x] 3.3 tasks/INDEX/memory 收口 + 提交（工作区混并发会话脏文件，只挑本 spec 文件；推送按提交规范）
  - 收口说明：✅ 本文件 + design.md 修正记录 + memory 已更新；✅ 已提交（5086938e9，14 文件）并经分离头 worktree 推送 `HEAD:dev1.0` + 标签 v1.0.565（2026-12-16 22:0x，含 pre-push 自动补的 INDEX 统计行提交 9d6144828）
  - ⚠️ `_impl.py` 2048 行超 2000 软限系 HEAD 预存超限 2015 + 本次 +33（并发会话所致），AST 守卫要求 @_guarded 方法留在 _impl.py，拆分另议，详见 `tmp_d1_review_probe/CLOSURE_REPORT.md`