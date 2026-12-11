# D5 / D6 / D7 接入公式管理 —— 任务

- [x] 1. 共用件：后端 `class_model.py` + 前端 `shared/classAdjudicationModel.ts`
  - 分类 SUMIF 行、手工回退、期末未审四态；纯函数单测

- [x] 2. D7 审定表单一模型 + 后端关联
  - `d7AdjudicationModel.ts` / `d7_adjudication.py` + 夹具
  - `d7_detail_seed` / `d7_adjustment_bringin` / `d7_value_sources` / `d7_note_main` / `linkage_d7`；D7-4 试算表借贷合计
  - 注册 HANDLERS / 注册表 / `ADJUSTMENT_LINKED` / `_HUB_NOTE_MAIN`；导入端点补借贷发生

- [x] 3. D7 页面
  - `useD7FormData` 改共享持久化；宿主接更新提示
  - `useD7Adjudication` / `useD7CrossSheet` 读模型，删 D7-3 调整来源
  - D7-4「从序时账导入」真路由 + 项目年度

- [x] 4. D5 审定表模型 + 后端关联 + 页面
  - 模型 + 夹具；seed / bringin / sources / linkage；导入端点补借贷
  - `useD5FormData` 共享持久化、宿主提示；`useD5Adjudication` 读模型，删 D5-3 调整与会话累加

- [x] 5. D6 审定表模型 + 后端关联 + 页面
  - 模型 + 夹具；D6-2 seed、1141 / 坏账两路 bringin、sources、`d6_note_main` 六列、linkage
  - 删 `adjudication_prefill`；`useD6FormData` 共享持久化、宿主提示（删 `adjustment:created`）；`useD6Adjudication` 读模型

- [x] 6. 回归与变异
  - 前后端相关测试；HEAD 基线 worktree 比失败集合（新增 0）；单区域 vue-tsc
  - 每处生产修复磁盘变异 RED；离屏执行器重建

- [x] 7. 真库回滚验证（重药安徽，【测试】数据插在回滚事务里）

- [x] 8. 收尾：design 实施记录、memory、INDEX / CATALOG；提交并用 `push_version.py` 推送

验证与登记见 design §8（2026-12-09）。
