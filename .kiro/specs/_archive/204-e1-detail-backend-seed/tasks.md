# 任务

- [x] 1. 新增 `e1_detail_seed.py`：六个构造函数 + `seed_e1_details`（persist-first，`ON CONFLICT DO NOTHING`）
- [x] 2. `seed_empty_details` 接 E1（可选 year，写入后提交）；调用方：一键生成 `PUSH_FORMULAS`、附注取数、推送耐久任务、同步推送（试跑不归集）
- [x] 3. vitest 生成对拍夹具 `backend/tests/fixtures/e1_detail_seed_parity.json`；pytest 逐值 + 字段顺序对拍
- [x] 4. 单测：rmb/multi、外币、账户级兜底叶子、id 去重（三重复）、幂等、不覆盖、空键算已存在、无底稿、无数据、fail-open
- [x] 5. 变异测试：字段值 / 字段顺序 / persist-first / variant 缺省 / 去重 / 账户级优先 / 外币汇率 / unassigned，8/8 RED
- [x] 6. 真库：重药安徽写入现金 / 银行 / 账户清单三键（数字货币无源数据）；push dry-run E1 跳过 0（117 项：113 不变、4 写），全项目跳过 97→65；浏览器 E1-3 显示 22+7 个账户行，console 无错
- [x] 7. INDEX.md 登记；提交并经 `push_version.py` 推送

顺带：`test_formula_push_endpoints` 端点清单补上前次新增的 `active_push_job`（上次推送漏改的预存红）。
