# 文档索引

按用途分类，统一查阅入口。最后更新：**2026-12-01**

## 目录概览

| 子目录 | 文件数 | 用途 | 说明 |
|--------|--------|------|------|
| [`acnr/`](./acnr/) | 4 | ACNR 地址坐标名称库 | 规则冻结、贡献指南、fixtures/schemas |
| [`adr/`](./adr/) | 56 | 架构决策记录（ADR） | 通用 32 + 合并 13 + 公式 2 + 报表 1 等，含 INDEX.md |
| [`analysis/`](./analysis/) | 15 | 数据规则盘点 | `data-rules-inventory/` 子目录：表关系、规则、发现、API 清单、图表 |
| [`architecture/`](./architecture/) | 12 | 系统架构 | 服务依赖图、规模快照、穿透图、审计项目流程（含可视化 HTML）、全局联动提案 |
| [`contracts/`](./contracts/) | 21 | 接口与数据契约 | 程序链 JSON Schema、共享用例、OpenAPI 子集，供 Java 版复用 |
| [`database/`](./database/) | 6 | 数据库文档 | 表结构、字段明细、表关联分析、外键约束、表使用情况、懒建表清单 |
| [`deployment/`](./deployment/) | 13 | 部署与运维 | K8s 映射、零停机、启动手册、冒烟清单（简版 + 三层环境版） |
| [`frontend/`](./frontend/) | 5 | 前端规范 | 组件用法、CSS 变量审计、显示偏好、加载空态、侧面板 |
| [`manuals/`](./manuals/) | 4 | 用户手册与功能清单 | 操作手册（.docx）、功能点清单（原版/修订版/税务平台） |
| [`operations/`](./operations/) | 145 | 运维剧本与证据 | 依赖恢复、事件级联、Git 工作流、容量规划、双分支环境、底稿回写管控 |
| [`proposals/`](./proposals/) | 32 | 设计建议书 | 合伙人复盘、模块状态评估、改进提案（含历史版本） |
| [`reference/`](./reference/) | 24 | 参考手册 | API 变更日志、契约、配置、DSL、数据语义、业务术语表、功能规则、数据处理规则、底稿开发指南、新端点模板 |
| [`report-templates/`](./report-templates/) | 5 | 报告与附注模板 | 上市公司年审报表及附注（2026.01）、国企财务决算审计报告（2026.01.06） |
| [`runbooks/`](./runbooks/) | 2 | 操作手册 | 附件底稿关联、start-dev 启动器说明 |
| [`testing/`](./testing/) | 4 | 测试指南 | 审计链 E2E 测试指南、公式 E2E、流程图 |
| [`uat/`](./uat/) | 5 | UAT 验收 | D1/D2 技术与业务回路、附注模块验收报告 |

## 使用说明

- **新建 ADR**：按 `ADR-{序号}-{kebab-slug}.md` 命名，写入 `adr/`，更新 `adr/INDEX.md`
- **新建提案**：写入 `proposals/`，标注日期和基线分支
- **新建运维剧本**：写入 `operations/`
- **数据库文档**：表结构与字段变更同步更新 `database/` 下对应文件
- **发布前**：执行 `deployment/platform-smoke-checklist.md` 三层检查
