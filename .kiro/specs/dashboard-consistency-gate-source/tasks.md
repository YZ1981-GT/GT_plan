# 任务：项目看板「数据一致性」改用一致性门禁结果

- [ ] 1. 后端：`check_full_chain` 改为门禁结果 + 调整额一项
  - 删除五个假判定方法与异常「降级通过」；调整额一项改为五态同形字典（无试算表 ⇒ 未执行）
  - 汇总 `all_consistent` / `counts` / `total` 按全部项现算
  - _需求：R1.1–1.3、R2.1–2.3、R3.1_

- [ ] 2. 后端：路由鉴权与只读
  - `routers/consistency.py` 两端点改 `require_project_access("readonly")`，POST 去掉 commit
  - _需求：R5.1_

- [ ] 3. 后端测试
  - 改 `test_full_chain_still_has_all_six_checks`；新增门禁项异常 ⇒ error、调整额无试算表 ⇒ 未执行、非成员 403
  - 变异：error 计入通过 / 只看 passed 计数，测试须打红
  - _需求：R1、R3、R5_

- [ ] 4. 前端：共享状态文案 `utils/consistencyStatus.ts` + 单测
  - _需求：R1.2、R3.1、R4.4_

- [ ] 5. 前端：项目看板卡片
  - 计数行、失败/出错逐条（截断 + 悬停全文，最多 5 条）、未执行只计数、接口失败显示未执行 + 重试、「查看全部」
  - 在未提交的看板改版改动之上修改；补 `ProjectDashboard.refresh.spec`
  - _需求：R3.2、R4.1、R4.2_

- [ ] 6. 前端：`ConsistencyDashboard` 一致性页签改为按状态分组的表格
  - _需求：R4.3_

- [ ] 7. 验证
  - 后端相关测试 + 前端相关 vitest + 区域类型检查
  - 浏览器实测陕西华氏：看板显示失败 2（两条 K1），校验页列出全部项；控制台无报错
  - _需求：全部_
