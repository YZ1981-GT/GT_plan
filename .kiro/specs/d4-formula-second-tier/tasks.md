# D4 公式管理第二档：后端勾稽伴生 + 截止日持久化（任务）

> 前置：第一档简单改进 7 文件（D4-4 借贷平衡）提交后开工；若用户要求合并交付则同批只挑各自文件。
> 现状事实与取舍依据见 design.md §1（2026-12-16 现扫）。

## 1. 勾稽伴生模块

- [x] 1.1 新建 `backend/app/services/formula_hub/d4_extra_checks.py`：4 条勾稽纯函数
  （`d4.tb_6001` / `d4.tb_6051` / `d4.main-cross` / `d4.other-cross`）+ `EXTRA_CHECK_IDS` +
  `subject_checks(entries, tb_rows)`；口径按 design C1 钉死，复用 `checklist_aggregates` 纯工具；
  D4-1 小计行定位实施时逐字段核对 `useD4Adjudication` 的 `subtotalRow` 取法
  - _Requirements: R1.1, R1.2_
- [x] 1.2 登记链：`formula_subjects.SUBJECTS["D4"].check_producer` + 注释；`d4_value_bindings.py`
  `CHECK_BINDINGS` 4 条 + REALTIME 删同 4 条 + `_DIFF` 注释修订；D4-17/18 两条 REALTIME 理由文本
  改准确表述（design C4）
  - _Requirements: R1.3, R2.3_

## 2. 守卫

- [x] 2.1 新建 `tests/formula_hub/test_d4_extra_checks.py`（照 `test_d5_extra_checks.py`）：
  CHECK_BINDINGS↔EXTRA_CHECK_IDS 双向相等 / REALTIME 无残留 / 4 条 × 三态 / 0.005 边界 /
  currentAudited 优先回落 / 引擎级分派 1 例（带 wp_code 进 `detail.checks`）
  - _Requirements: R1.4, 验收 3_
- [x] 2.2 `test_d4_surfaced_catalog_parity.py` / `subject_guard_suite` D4 相关断言同步
  （CHECK_BINDINGS 非空、REALTIME 43→39、已勾稽 id 不进 REALTIME）；跑 formula_management D4 全套 +
  `test_rollout_value_bindings[D4]` + `test_value_source_labels_chinese.py` 全绿
  - _Requirements: R3.1_

## 3. 截止日持久化（前端）

- [x] 3.1 `D4TabCutoffForward.vue` / `D4TabCutoffBackward.vue`：读回 `D4-17/18-cutoff-date`（合法才采纳）；
  `@change` 落库 + `flushSave` keys 补键；🔴 只在用户改动时写、初始/只读不写（design C3）；
  确认 `useD4FormData.saveBatch` 对新 item_id 无拦截
  - _Requirements: R2.1, R2.2_
- [x] 3.2 `d4CutoffReturnWriteback.spec.ts` 追加 2 条源码守卫（落库键存在 + 初始不写）+ 磁盘变异点名；
  vitest D4 相关文件全绿
  - _Requirements: R2.1, 验收 2_

## 4. 回归

- [x] 4.1 隔离库跑 formula_hub + formula_management 全量；HEAD 基线 worktree（`tmp_d4_formula_fixes/verify_wt`）
  对照失败集合差集，本批新增红 = 0（当前已知并发会话预存红：D1 域 11 + D5/G 系列，逐条归因不接手）；
  `checklist_value_sources.py` ≤ 800 行复查
  - _Requirements: R3.2, 验收 4_

## 5. 实测与收口

- [x] 5.1 【测试】安徽（`64a7549f`）实测：D4-17 设截止日 → 保存 → 统一刷新 → 值来源出现
  `D4-17-rows:{rowId}:crossPeriodDays` 记录；公式中心 D4 页签勾稽/带值显示正确、控制台 0 error；
  未设截止日的 D4-18 保持整表不记（宁缺勿造不回退）
  - _Requirements: R3.3, 验收 5_
  - ✅ 2026-12-16 9/9 PASS（证据 `tmp_d4_formula_fixes/TASK51_EVIDENCE.md`）：cutoff-date 键落库、
    统一刷新 job 63870a8c succeeded、fill-cf1 crossPeriodDays=8 / fill-cf2=2、D4-18 整表不记、
    勾稽四条进 detail.checks（warn=false 无新告警）、控制台 0 error；实测后数据已还原
- [x] 5.2 提交推送：只挑本 spec 文件（清单见 design §5，与第一档 7 文件分界写清）；INDEX 活跃表
  本行进度更新；tasks 收口
  - _Requirements: R4.1, R4.3_