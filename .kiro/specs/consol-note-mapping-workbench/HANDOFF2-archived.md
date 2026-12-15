# 合并附注映射工作台交接归档（原 tmp_workbench/HANDOFF2.md，2026-12-15 tmp 清理时迁移）

> 本文件是 `tmp_workbench/HANDOFF2.md`（已删除）的**精简归档**：只保留 tasks.md 引用的
> 「右侧动态行」节 + 两项用户反馈收口结论。原始全文随 tmp 目录删除；实施记录的最终态
> 以 tasks.md 任务 12/13 为准（本归档不与其冲突处维护）。

## 任务 13 右侧动态行（已实施，详录见 tasks.md 任务 13）

- 两档规则：档①合并模板有骨架/已绑定 = 按模板行；档②无模板 = 按来源动态生成
  （同构自动、异构用户选结构组）。
- 四决策点用户已拍板：同构=单结构组；默认家数最多组；命名 `{section_id}（自动映射）`、
  created_by=操作人；同构也先预览（非阻断）后点「采用」落库。
- 实施：后端 `consol_note_workbench_generate.py`（preview/apply 两态、
  `group_entities_by_structure`、topn/无来源中文回报、同操作人追加版本、已绑定 409）
  + `POST /consol-note-workbench/generate-target`；前端 `templateBound` 树节点 +
  `WorkbenchGenerateDialog.vue`。2026-12-15 已端到端浏览器实测通过。
- 关键约束（保留备忘）：target_row_id 必须落进真实模板版本并绑定（confirm_mapping 的
  409 链路）；`suggest_detail_rows` 自带两档纯函数分支（skeleton 有/无），档②复用其
  无骨架路径；有绑定版本的表继续走 `_targets` 读 template_rows，不要动。

## 两项用户反馈收口（原「逐表匹配不遗漏」与「货币资金和受限合成一张表」）

- 后端 `consol_note_table_presets.py`：无预设命中产出 `match_type=unmatched` 条目、
  续表 `_continuation_` 处理已落盘。
- 前端 `workbenchTree.ts` 表身份改（归一化表名 + 列结构签名），「货币资金/受限制」
  分表用例已在 `workbenchKeyboardTree.spec.ts`。
- 左栏交错顺序修复：heading 与表共用一个 order 序号轴（items 流首次出现位置），
  输出统一按 at 排序、同序号标题在前 → 「标题→表→标题→表」交错；验证 workbench
  vitest 26/26 passed + 浏览器实测 11 组严格交错、控制台 0 error。
- 观察项（未修）：交错后第一个 heading 是「收回或转回的坏账准备」而非「（1）按账龄…」，
  是来源 table_data 的真实表序（非排序 bug）；用户要求按编号重排需另议。
