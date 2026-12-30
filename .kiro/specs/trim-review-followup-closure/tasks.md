# 任务：C 类裁剪收口后的遗留问题修复

- [x] 1. 权限世界与交付件生成鉴权测试（R1.1/1.2/1.3）
  - `tests/authz_world.py` 登记流式当前用户替换点与流式门禁；`test_authz_world.py` 七张表 + 钉死清单；`test_permission_cache_removed.py` 钉死集合
  - `test_deliverable_generation_membership_auth.py`：一致性桩、trio 放行 + 旧入口退役组、D1 两步下载、`_send` 超时
  - 6 处审计日志实例级打桩改类级 + AST 守卫
- [x] 2. 交付中心测试（R1.1/1.4）
  - 6 个 SQLite 夹具补 `AuditChainHead`；Property 55 补临时存储目录
  - OnlyOffice 两例按 D1 重写；`deliverable.py` 未配置地址提示文案
  - `test_deliverable_version_file_integrity_pg.py` 两例改一次性库自造数据
- [x] 3. 其余测试（R1.1/1.3）
  - route_body 子进程编码 + 同型 5 处；cutoff 断言；K2 金丝雀库名检查前移
  - `test_trim_subject_scope_pg.py` 数据前提 + `project_by_name(include_deleted=)`
  - batch_wiring 四例 `async def` + 同型 12 个文件 80 处
- [x] 4. K1 附注试算表保护（R2.1/2.2）
  - 新增 `formula_hub/k1_note_main.py`；`K1Binding.note_rows` / `entry_warnings` 接入；更新 `test_formula_push_k1_note_rows.py` 并加新用例
- [x] 5. K1-4 调整分录模块同步口径（R2.3）
  - 只取已审批分录组、1231-03 单独成组也同步、坏账净额排除 1231-01/02/04/05；vitest
- [x] 6. 回收站永久删除连带清理（R3）
  - 新增 `services/adjustment_group_purge.py`；`_purge_adjustment_group` 接入错报引用 409、清理、审计日志；四个入口测试
- [x] 7. 子底稿归一：根因与判定（R4.1/4.2）
  - `host_workpaper_id`；`on_workpaper_saved` 统一用主底稿 id；`_blank` 认空数组 / 对象；在线编辑内容算分叉；测试
- [x] 8. 子底稿归一工具（R4.3/4.4）
  - `services/wp_sub_merge.py` 纯函数 + `scripts/fix/merge_sub_workpaper_data.py`；单元测试 + 一次性 PG 库集成测试
- [x] 9. 存量清理脚本（R3、R5.1）
  - `scripts/fix/purge_orphan_adjustment_group_records.py`；测试
- [x] 10. 存量数据执行（R5）
  - 孤立复核记录清理、三个项目业务分类 C、子底稿归一，各自备份后执行并复查；华氏统一刷新核对 K1 附注
- [x] 11. 回归、变异、浏览器（R6）
  - 对 HEAD 基线求差；R2/R3/R4 变异；前端测试与区域类型检查；华氏浏览器实测
- [x] 12. 文档与提交推送
  - tasks 验收记录、design 实施后更新、INDEX / CATALOG、memory；分组提交，`push_version.py` 推 dev1.0

## 验收记录

2026-12-31，证据在 `tmp_followup/`（一次性目录，gitignore）。

- **回归差集**：323 个测试文件（K1 / 回收站 / 子底稿三批相关文件 ∪ 工作区改动或新增的测试 ∪ 引用本批生产模块的测试），对当前 HEAD `c9b05f02a` 的干净 worktree 同条件（不连库）跑。基线 579 failed / 7752 passed，工作区 448 failed / 7953 passed；修复 130 例，新增红 0。差集里显示的 2 例新增（`test_trim_subject_scope_pg.py`）是原用例拆成两例并改名，基线原用例不连库同样红，真库只读跑 2 passed。工作区仍红的都在基线里红（主要是要连 PG 的用例）；其中本批相关的 4 例在一次性库 / 共享库上跑通过（共享库跑前后 schema 数一致，一次性库已删）。
- **变异**：本会话 11 组全部打红（K1 附注 2、K1-4 前端 2、回收站 1、清理服务 3（含通知「涉及的组都已不存在才删」2 组）、表间联动主底稿 id 1、子底稿判定 1、子底稿合并 1）；T1~T3 子代理各 2 组、T8 抽凭改挂 1 组另记在各自目录。
- **前端**：K1 相关 66 个测试文件 949 例通过；本批两个前端文件区域类型检查无报错。
- **存量数据**（每项先备份，备份在 `backend/backups/`）：
  - 孤立复核记录：两轮 `--apply`（`orphan_adjustment_group_records_20261231_010030.jsonl` / `_010341.jsonl`），复核任务、处理事件、客户入账、协作、编辑锁、通知六类孤立数全部为 0。
  - 业务分类：医疗器械、和平物流、宜宾临港店经向导保存为 C（`project_business_category_20261231_010508.jsonl`），其余列零变化；除「请勿动」的合成测试项目外，真实项目分类全部有值。
  - 子底稿归一：两次演练逐行一致后提交（`sub_wp_merge_20261231_010538.jsonl`），9 张子底稿 0 失败；对账脚本只剩四川 D3-1 / D3-2、安徽 B60-1 三张在线编辑内容（按 D6 不并）。
  - 陕西华氏统一刷新（五步 36 秒）：附注八、9「其他应收款项」期末 266,477,730.68 = 试算表 1221 − 1231-03，期初 232,230,714.41；推送告警含「K1：K1-1 坏账准备审定合计 0.00 与试算表 1231-03 256,991.24 差 -256,991.24……附注主表按试算表列示」。其余 6 个项目的 K1 附注下次统一刷新时生效（未替用户刷新）。
- **浏览器**（无头脚本 `tmp_followup/t11_e2e.mjs` / `t11_note.mjs`，`127.0.0.1:3030`）：回收站永久删除两笔【测试】调整分录（安徽 AJE-028 提交复核后撤回再删，带 1 条复核任务与 1 条通知；华氏 AJE-001 草稿），两次请求 200，删除后复核任务、通知、分录行均为 0，各有 1 条 `adjustment_group_purged` 审计记录；华氏附注「其他应收款」页签显示净额、无毛额；打开 D2-6 转到主底稿 D2 并定位「应收账款检查表D2-7」页签；控制台错误 0、接口 4xx/5xx 0；两个项目的试算表与附注未被连带改动。
