# -*- coding: utf-8 -*-
"""代码梳理版流程图 B 部分：校验激活/科目映射/试算表/报表生成。"""
import os
from fc_engine import Diagram, grid

OUT = r"D:\java\GT_plan\flowcharts_v2"
os.makedirs(OUT, exist_ok=True)


def d41_validate_main():
    d = Diagram()
    d.node("s", *grid(1, 0), "导入解析完成（findings 已随批累积）", max_w=220)
    d.node("l1", *grid(1, 1), "validate_l1：随每批流式执行\n（线上唯一接线的校验层）", max_w=220)
    d.node("apd", *grid(1, 2), "增量合并模式？（base_dataset_id 存在）", shape="decision")
    d.node("ap", *grid(3, 2), "DB 业务校验（BV-01/BV-04）\n+ 第二套门禁\nImportValidationService.evaluate_activation", max_w=225)
    d.node("apf", *grid(3, 3), "未过 → mark_failed\n+ 抛 RuntimeError", max_w=190)
    d.node("ape", *grid(3, 4), "结束", shape="end")
    d.node("gate", *grid(1, 3), "激活门 evaluate_activation\n(all_findings, force)", shape="decision", max_w=225)
    d.node("fail", *grid(0, 4), "mark_failed(cleanup_rows=True)\n物理清理 staged 数据 + 抛错", max_w=215)
    d.node("fe", *grid(0, 5), "结束", shape="end")
    d.node("act", *grid(1, 4), "activate_dataset → DatasetService.activate", max_w=225)
    d.node("e", *grid(1, 5), "结束（继续激活/事件/下游连锁）", shape="end")
    d.node("note", *grid(3, 5), "validate_l2 / validate_l3 已定义但全库零调用\n——线上导入链不执行 L2/L3", shape="note", max_w=225)
    d.edge("s", "l1"); d.edge("l1", "apd")
    d.edge("apd", "ap", route="r", label="是")
    d.edge("ap", "apf", label="未过"); d.edge("apf", "ape")
    d.edge("ap", "gate", route="dl", label="通过")
    d.edge("apd", "gate", label="否")
    d.edge("gate", "fail", route="ld", label="否")
    d.edge("fail", "fe")
    d.edge("gate", "act", label="是")
    d.edge("act", "e")
    return d


def d42_l1_rules():
    d = Diagram()
    d.node("s", *grid(1, 0), "validate_l1（逐行逐列，随 chunk 流式执行）", max_w=225)
    d.node("d1", *grid(1, 1), "整行全空？", shape="decision")
    d.node("skip", *grid(3, 1), "静默跳过，不产生 finding", max_w=190)
    d.node("d2", *grid(1, 2), "互斥组关键列为空、其余字段有值？\n（balance：12 个金额字段互斥组；\nledger：借贷只出现一侧）", shape="decision", max_w=235)
    d.node("skip2", *grid(3, 2), "ROW_SKIPPED_KEY_EMPTY（warning）\n整行不入库", max_w=210)
    d.node("d3", *grid(1, 3), "金额列（_AMOUNT_FIELDS，含年度列）\n或 voucher_date 解析失败？", shape="decision", max_w=230)
    d.node("bad", *grid(3, 3), "key 层 → blocking；recommended 层 → warning\n且 cleaned_row[field]=NULL（行仍入库）\n附 L1TypeErrorExplanation（值截断 128 字符）", max_w=245)
    d.node("ret", *grid(1, 4), "返回 (findings, cleaned_rows)\n（只含可入库行）", max_w=220)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "skip", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "skip2", route="r", label="是")
    d.edge("d2", "d3", label="否")
    d.edge("d3", "bad", route="r", label="是")
    d.edge("d3", "ret", label="否")
    d.edge("bad", "ret", route="dl")
    d.edge("ret", "e")
    return d


def d43_l2l3():
    d = Diagram()
    d.node("h1", *grid(0, 0), "L2 校验（validate_l2，查库聚合，async）", max_w=215)
    d.node("a1", *grid(0, 1), "BALANCE_UNBALANCED：tb_ledger 按 dataset_id\nΣ借 vs Σ贷，|差| > 0.01 → blocking\n（附差异最大前 10 凭证样本）", max_w=235)
    d.node("a2", *grid(0, 2), "L2_LEDGER_YEAR_OUT_OF_RANGE：凭证日期越出\n[year-01-01, year-12-31] 计数 >0 → blocking\n★ _NON_FORCEABLE：force 也不可跳过", max_w=235)
    d.node("a3", *grid(0, 3), "ACCOUNT_NOT_IN_CHART：前置条件——仅当该\ndataset 导入了科目表才检查；主表科目不在\naccount_chart → blocking（样本前 10）", max_w=240)
    d.node("h2", *grid(2, 0), "L3 校验（validate_l3，跨表）", max_w=200)
    d.node("b1", *grid(2, 1), "BALANCE_LEDGER_MISMATCH：净发生额 =\nv2 且期末贷 → Σ贷−Σ借，否则 Σ借−Σ贷；\nexpected = 期初 + 净发生额；diff >\nmin(1 + 量级×0.00001, 100) → blocking\n（量级 = max(|期初|,|期末|,|Σ借|,|Σ贷|,1)；\ndrill_down 带前 3 凭证）", max_w=250)
    d.node("b2", *grid(2, 2), "AUX_ACCOUNT_MISMATCH：辅助表有而主表无\n的科目并集 → warning（非阻断）", max_w=225)
    d.node("note", *grid(1, 4), "★ validate_l2 / validate_l3 全库零调用方\n（仅定义与测试直调）——线上导入链不执行 L2/L3；\n激活门实际只能被 L1 blocking 触发", shape="note", max_w=240)
    for a, b in [("h1", "a1"), ("a1", "a2"), ("a2", "a3"), ("h2", "b1"), ("b1", "b2")]:
        d.edge(a, b)
    return d


def d44_gate():
    d = Diagram()
    d.node("s", *grid(1, 0), "evaluate_activation(findings, force)\n（validator.py:1034）", max_w=230)
    d.node("split", *grid(1, 1), "按 finding.blocking 二分：blocking / warning\n（warning 永不阻塞）")
    d.node("d1", *grid(1, 2), "存在 blocking？", shape="decision")
    d.node("ok", *grid(3, 2), "allowed = True", max_w=150)
    d.node("d2", *grid(1, 3), "force = True？", shape="decision")
    d.node("d3", *grid(1, 4), "含不可跳过项？（所有 L1 blocking\n或 L2_LEDGER_YEAR_OUT_OF_RANGE）", shape="decision", max_w=230)
    d.node("unf", *grid(3, 4), "allowed = False\nblocking_findings 只装不可跳过子集", max_w=225)
    d.node("allow", *grid(1, 5), "allowed = True；记录被 force 跳过的\nblocking 数量作审计（force_skipped_findings）", max_w=240)
    d.node("deny", *grid(0, 3), "allowed = False\n→ mark_failed(cleanup_rows=True)\n→ 抛 RuntimeError（前 3 条消息）", max_w=225)
    d.node("fe", *grid(0, 4), "结束（失败）", shape="end")
    d.node("e", *grid(1, 6), "结束（放行，继续激活）", shape="end")
    d.node("note", *grid(3, 6), "隐患：EXTRA_TRUNCATED（raw_extra 截断）混入\nfindings 但无 blocking 属性 → evaluate_activation\n访问 f.blocking 可能 AttributeError", shape="note", max_w=235)
    d.edge("s", "split"); d.edge("split", "d1")
    d.edge("d1", "ok", route="r", label="否")
    d.edge("d1", "d2", label="是")
    d.edge("d2", "deny", route="ld", label="否")
    d.edge("d2", "d3", label="是")
    d.edge("d3", "unf", route="r", label="是")
    d.edge("d3", "allow", label="否")
    d.edge("deny", "fe")
    d.edge("ok", "e", route="dl"); d.edge("unf", "e", route="dl")
    d.edge("allow", "e")
    return d


def d45_activate():
    d = Diagram()
    d.node("s", *grid(1, 0), "activate_dataset → DatasetService.activate\n（PG：REPEATABLE READ 隔离）", max_w=235)
    d.node("d1", *grid(1, 1), "数据集状态？", shape="decision")
    d.node("idem", *grid(3, 1), "已是 active → 幂等直接返回\n（checkpoint 重跑 / 并发 retry）", max_w=215)
    d.node("ve", *grid(3, 2), "非 staged → ValueError", max_w=170)
    d.node("lock", *grid(1, 2), "expected_active_dataset_id 传入 →\nFOR UPDATE 行锁校验基准未漂移（合并场景）", max_w=235)
    d.node("ic", *grid(1, 3), "激活前完整性检查：record_summary 四表预期行数\nvs 实际 COUNT(*)，不符 → DatasetIntegrityError\n（防静默数据损失）", max_w=245)
    d.node("snap", *grid(1, 4), "快照旧 active 四表行数 before_counts\n（严格同 project+year，防跨年误标）", max_w=235)
    d.node("sup", *grid(1, 5), "旧 active → superseded\n（物理行 is_deleted 不改，可见性由数据集状态控制）", max_w=245)
    d.node("act", *grid(1, 6), "staged → active；写 activated_by/at、\nrecord_summary、validation_summary；快照 after_counts", max_w=245)
    d.node("rec", *grid(1, 7), "写 ActivationRecord：action/previous_dataset_id/\nreason(默认「导入完成自动激活」)/ip/duration_ms/\nbefore/after_row_counts", max_w=245)
    d.node("ret", *grid(1, 8), "保留期分类 apply_retention_to_artifact\n（失败仅告警，不阻断）", max_w=230)
    d.node("out", *grid(1, 9), "outbox 入队 LEDGER_DATASET_ACTIVATED\npayload {dataset_id}", max_w=225)
    d.node("e", *grid(1, 10), "结束（事务由调用方提交）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "idem", route="r", label="已 active")
    d.edge("d1", "ve", route="d", label="非 staged")
    d.edge("d1", "lock", label="staged")
    d.edge("lock", "ic"); d.edge("ic", "snap"); d.edge("snap", "sup")
    d.edge("sup", "act"); d.edge("act", "rec"); d.edge("rec", "ret")
    d.edge("ret", "out"); d.edge("out", "e")
    return d


def d46_events():
    d = Diagram()
    d.node("s", *grid(1, 0), "事务提交后：publish_dataset_activated", max_w=235)
    d.node("d1", *grid(1, 1), "有 outbox id？", shape="decision")
    d.node("pub", *grid(1, 2), "publish_one：成功 → published；失败 →\nfailed + attempt_count+1 + last_error", max_w=235)
    d.node("direct", *grid(3, 1), "无 outbox id → event_bus 直发\n（异常吞掉）", max_w=195)
    d.node("replay", *grid(3, 2), "发布失败不阻断导入：outbox 行保留，\noutbox_replay_worker 重放；超限 → DLQ", shape="note", max_w=225)
    d.node("subs", *grid(1, 3), "LEDGER_DATASET_ACTIVATED 订阅扇出（10 个）：\n①试算表重算 ②自动科目映射 ③项目状态推进\n④底稿 stale ⑤程序表缓存 ⑥公式缓存\n⑦地址簿缓存 ⑧报表 Redis 失效 ⑨stale 引擎 ⑩附注 stale", max_w=255)
    d.node("am", *grid(1, 4), "自动科目映射 auto_match\n（映射失败不影响导入，可手动重试）", max_w=225)
    d.node("mc", *grid(1, 5), "发布 MAPPING_CHANGED（保存了新映射才发）")
    d.node("tbh", *grid(1, 6), "on_mapping_changed → 增量\nrecalc_unadjusted + recalc_audited", max_w=230)
    d.node("tbu", *grid(1, 7), "发布 TRIAL_BALANCE_UPDATED")
    d.node("rp", *grid(1, 8), "on_trial_balance_updated：报表增量重算\n（悬空引用探测）→ REPORT_ROW_CHANGED", max_w=235)
    d.node("e", *grid(1, 9), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "pub", label="是")
    d.edge("d1", "direct", route="r", label="否")
    d.edge("pub", "subs")
    d.edge("subs", "am"); d.edge("am", "mc"); d.edge("mc", "tbh")
    d.edge("tbh", "tbu"); d.edge("tbu", "rp"); d.edge("rp", "e")
    return d


def d47_biz_validation():
    d = Diagram()
    d.node("h1", *grid(0, 0), "内存版四件套（run_business_validation）\n★ 零调用方", max_w=225)
    d.node("a1", *grid(0, 1), "BV-01 借贷平衡：按凭证号分组，\n|Σ借−Σ贷| > 0.01 → error（样本 5 条）", max_w=225)
    d.node("a2", *grid(0, 2), "BV-02 重复凭证：五字段键重复 → warning", max_w=225)
    d.node("a3", *grid(0, 3), "BV-03 年度一致：不符占比 >10% → error\n否则 warning；无期望年份跳过", max_w=225)
    d.node("a4", *grid(0, 4), "BV-04 期初期末勾稽：\nmin(两种方向残差) > 0.01 → warning", max_w=225)
    d.node("h2", *grid(1.0, 0) if False else (420, 70), "DB 版 run_dataset_business_validation", max_w=225)
    d.node("c1", *grid(1, 1), "只实现 BV-01 / BV-04（LIMIT 20 样本）；\n★ WHERE is_deleted==true 与实际写入 false 矛盾\n→ 恒 0 行，疑似迁移遗留失效", max_w=235)
    d.node("c2", *grid(1, 2), "调用点：append_stage（仅增量合并时）\n+ 旧引擎 smart_import_engine（必跑）", max_w=230)
    d.node("c3", *grid(1, 3), "第二套门禁：fatal >0 → 恒拒绝（force 无效）；\n仅 error → allowed = force；\n仅 warning/info → 放行", max_w=235)
    d.node("h3", *grid(2, 0), "与 validator 版门禁差异", max_w=195)
    d.node("e1", *grid(2, 1), "validator 版：按 finding.blocking 属性、\n有不可 force 清单（L1 全部 + 年度越界）", max_w=225)
    d.node("e2", *grid(2, 2), "ImportValidationService 版：按 severity 计数、\n无不可 force 清单；BV-02/BV-04 为 warning 天然放行", max_w=235)
    d.node("e3", *grid(2, 3), "两套门禁互不通用：v2 主链用 validator 版，\n增量合并/旧引擎用 ImportValidationService 版", max_w=235)
    for a, b in [("h1", "a1"), ("a1", "a2"), ("a2", "a3"), ("a3", "a4"),
                 ("h2", "c1"), ("c1", "c2"), ("c2", "c3"),
                 ("h3", "e1"), ("e1", "e2"), ("e2", "e3")]:
        d.edge(a, b)
    return d


def d51_map_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（数据集激活事件触发 mapping_service.auto_match）", max_w=245)
    d.node("gen", *grid(1, 1), "客户科目集为空 → 从生效数据集 tb_balance\n提取去重科目生成 account_chart(client)", max_w=240)
    d.node("d1", *grid(1, 2), "标准科目数 < 客户科目数 × 1/5？", shape="decision", max_w=225)
    d.node("gen2", *grid(3, 2), "用客户科目一级编码补生成标准科目\n（名称取首个、方向按类别、不写 dataset_id）", max_w=235)
    d.node("sug", *grid(1, 3), "逐客户科目 auto_suggest 匹配标准科目")
    d.node("d2", *grid(1, 4), "匹配成功且项目级无既有映射？", shape="decision")
    d.node("cls", *grid(1, 5), "保存映射：置信度 ≥0.92 → auto_exact\n否则 → auto_fuzzy", max_w=220)
    d.node("man", *grid(3, 4), "跳过 / 留待人工", max_w=150)
    d.node("rate", *grid(1, 6), "完成率 = 已映射 / 客户科目总数 × 100（round 2）")
    d.node("pub", *grid(1, 7), "有新映射 → 发布 MAPPING_CHANGED\n→ 试算表重算", max_w=225)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "gen"); d.edge("gen", "d1")
    d.edge("d1", "gen2", route="r", label="是")
    d.edge("d1", "sug", label="否")
    d.edge("gen2", "sug", route="dl")
    d.edge("sug", "d2")
    d.edge("d2", "cls", label="是")
    d.edge("d2", "man", route="r", label="否")
    d.edge("man", "rate", route="dl")
    d.edge("cls", "rate"); d.edge("rate", "pub"); d.edge("pub", "e")
    return d


def d52_map_chain():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（逐客户科目 _match_single）", max_w=200)
    d.node("d1", *grid(1, 1), "项目级已有映射？（不按年度）", shape="decision", max_w=205)
    d.node("a1", *grid(2, 1), "跳过", max_w=120)
    d.node("d2", *grid(1, 2), "P-1 前缀 1231 且名称命中坏账关键词表？\n（票据→1231-01 / 应收→02 / 其他应收→03 /\n预付→04 / 合同资产→05）", shape="decision", max_w=250)
    d.node("a2", *grid(3, 2), "bad_debt_sub_account\n置信 0.97", max_w=175)
    d.node("d3", *grid(1, 3), "P0 归一化编码精确命中标准码字典？", shape="decision", max_w=225)
    d.node("a3", *grid(2, 3), "exact_code 置信 1.0", max_w=175)
    d.node("d4", *grid(1, 4), "P1a 4 位前缀命中？", shape="decision")
    d.node("a4", *grid(3, 4), "prefix 置信 0.98", max_w=160)
    d.node("d5", *grid(1, 5), "P1b 一级编码命中？（按 . - / _ 空格取首段，\n纯数字取前 4 位，且 ≠ 前缀）", shape="decision", max_w=240)
    d.node("a5", *grid(2, 5), "level1_prefix 置信 0.96", max_w=185)
    d.node("d6", *grid(1, 6), "P2 名称完全相同？", shape="decision")
    d.node("a6", *grid(3, 6), "exact_name 置信 0.95", max_w=175)
    d.node("d7", *grid(1, 7), "P2b 名称切首段（剥离 -/— 后缀）命中？", shape="decision", max_w=225)
    d.node("a7", *grid(2, 7), "base_name 置信 0.92", max_w=175)
    d.node("d8", *grid(1, 8), "P3 模糊：max(Jaccard bigram, SequenceMatcher)\n≥ 0.7？", shape="decision", max_w=225)
    d.node("a8", *grid(3, 8), "fuzzy_name 置信 = round(分数,2)", max_w=195)
    d.node("done", *grid(1, 9), "记录建议映射 → 保存分档\n（≥0.92 auto_exact / 否则 auto_fuzzy）", max_w=225)
    d.node("none", *grid(2, 9), "全部未中 → 返回 None\n不进建议，留待人工", max_w=185)
    d.node("e", *grid(1, 10), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "a1", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "a2", route="r", label="是"); d.edge("d2", "d3", label="否")
    d.edge("d3", "a3", route="r", label="是"); d.edge("d3", "d4", label="否")
    d.edge("d4", "a4", route="r", label="是"); d.edge("d4", "d5", label="否")
    d.edge("d5", "a5", route="r", label="是"); d.edge("d5", "d6", label="否")
    d.edge("d6", "a6", route="r", label="是"); d.edge("d6", "d7", label="否")
    d.edge("d7", "a7", route="r", label="是"); d.edge("d7", "d8", label="否")
    d.edge("d8", "a8", route="r", label="是"); d.edge("d8", "none", route="rd", label="否")
    d.edge("a1", "done", route="bypass", rx=590)
    d.edge("a2", "d3", route="od"); d.edge("a3", "d4", route="od")
    d.edge("a4", "d5", route="od"); d.edge("a5", "d6", route="od")
    d.edge("a6", "d7", route="od"); d.edge("a7", "d8", route="od")
    d.edge("a8", "done", route="ld")
    d.edge("done", "e"); d.edge("none", "e", route="dl")
    return d


def d53_map_main():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（auto_match 主流程）")
    d.node("cnt", *grid(1, 1), "统计客户科目（source=client、未删；\n有 active 数据集按 dataset_id 过滤）", max_w=235)
    d.node("d1", *grid(1, 2), "客户科目数 = 0？", shape="decision")
    d.node("gen", *grid(3, 2), "从 tb_balance 提取 distinct (编码,名称)：\n年度三级回退（显式→最新 active→审计年度，\n解析不到不猜）；level 按编码段数/位数", max_w=240)
    d.node("d2", *grid(1, 3), "标准科目数 < 客户科目数 // 5？", shape="decision", max_w=225)
    d.node("gen2", *grid(3, 3), "生成标准科目：一级编码 = split('.')[0][:4]\n（无点取前 4 位）；名称取该编码首个客户科目；\ndirection 按类别；已存在跳过", max_w=245)
    d.node("sug", *grid(1, 4), "逐科目 auto_suggest（见优先级链图）")
    d.node("save", *grid(1, 5), "保存：跳过项目级已有映射；\nconfidence ≥0.92 → auto_exact，否则 auto_fuzzy", max_w=235)
    d.node("pub", *grid(1, 6), "saved > 0 → flush + commit\n+ 发布 MAPPING_CHANGED（account_codes=None 全量）", max_w=245)
    d.node("rate", *grid(1, 7), "返回完成率 = round(已映射/客户科目总数×100, 2)\n附 unmapped（含未映射但有余额清单）", max_w=240)
    d.node("note", *grid(3, 6), "MAPPING_CHANGED 订阅 4 处：TB 增量重算 /\n公式缓存失效 / 底稿按科目 stale / stale 引擎", shape="note", max_w=235)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "cnt"); d.edge("cnt", "d1")
    d.edge("d1", "gen", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("gen", "d2", route="dl")
    d.edge("d2", "gen2", route="r", label="是")
    d.edge("d2", "sug", label="否")
    d.edge("gen2", "sug", route="dl")
    d.edge("sug", "save"); d.edge("save", "pub"); d.edge("pub", "rate")
    d.edge("rate", "e")
    return d


def d61_tb_triggers():
    d = Diagram()
    d.node("s", *grid(1, 0), "试算表重算触发", shape="start")
    d.node("d1", *grid(1, 1), "触发源？", shape="decision")
    d.node("t1", *grid(0, 2), "DATA_IMPORTED / 激活事件 → on_data_imported\n→ full_recalc 全量（unadjusted → adjustments\n→ audited 严格顺序）", max_w=240)
    d.node("t2", *grid(1, 2), "MAPPING_CHANGED → on_mapping_changed\n→ 增量 recalc_unadjusted + recalc_audited", max_w=235)
    d.node("t3", *grid(2, 2), "ADJUSTMENT_CREATED/UPDATED/DELETED/APPROVED\n→ on_adjustment_changed 增量", max_w=235)
    d.node("d2", *grid(1, 3), "事件缺年度且项目无审计年度？", shape="decision")
    d.node("skip", *grid(3, 3), "记 stale_degraded 后跳过重算", max_w=195)
    d.node("fl", *grid(1, 4), "重算异常直接上抛（事务整体不提交）；\n各 handler 末尾统一 flush", max_w=235)
    d.node("pub", *grid(1, 5), "发布 TRIAL_BALANCE_UPDATED", max_w=200)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "t1", route="ld", label="导入/激活")
    d.edge("d1", "t2", label="映射变更")
    d.edge("d1", "t3", route="rd", label="调整变更")
    d.edge("t1", "d2", route="dr"); d.edge("t2", "d2"); d.edge("t3", "d2", route="dl")
    d.edge("d2", "skip", route="r", label="是")
    d.edge("d2", "fl", label="否")
    d.edge("fl", "pub"); d.edge("pub", "e")
    return d


def d62_tb_unadjusted():
    d = Diagram()
    d.node("s", *grid(1, 0), "recalc_unadjusted\n（project, year, company_code='001', codes?）", max_w=235)
    d.node("f", *grid(1, 1), "生效数据集过滤：project+year+未删 + dataset_id=active\n（查数据集失败 fail-open 退化）", max_w=240)
    d.node("leaf", *grid(1, 2), "只取「叶子」科目：NOT EXISTS 子科目\n（同数据集，编码 LIKE 前缀）——防父子双计", max_w=240)
    d.node("sign", *grid(1, 3), "有符号期末/期初：方向 credit → −|额|；\ndebit → +|额|；无方向（旧数据）→ 原值", max_w=235)
    d.node("std", *grid(1, 4), "标准码 = account_mapping 最长前缀继承\n（自身或最近已映射祖先；无 → 该行丢弃）", max_w=235)
    d.node("sum", *grid(1, 5), "按标准码 GROUP BY SUM 有符号期末/期初；\n另汇总发生额 Σ借 / Σ贷", max_w=230)
    d.node("name", *grid(1, 6), "科目名称两级：余额表精确命中（'_'前段）→\n明细前缀最长 → 标准科目表（多行取最短名）", max_w=240)
    d.node("d1", *grid(1, 7), "标准码首位 ∈ {5,6}（损益类）？", shape="decision")
    d.node("d2", *grid(0, 8), "有发生额？", shape="decision")
    d.node("yes", *grid(0, 9), "按方向取值：credit → Σ贷，否则 Σ借\n（自然正数）；opening = 0", max_w=210)
    d.node("fb", *grid(1, 8), "无发生额：退期末（贷方 abs 转正）；\n非 0 → 记 fallback 告警（调用方返回）", max_w=225)
    d.node("nor", *grid(2, 8), "资产负债权益类：贷方类 abs 转正；\n借方类保持原值", max_w=210)
    d.node("w", *grid(1, 10), "写 trial_balance（键：project, year, '001', 标准码）：\n新行调整列 0、audited=未审；已有行更新金额\n+ 重算 audited（保留旧调整列）", max_w=250)
    d.node("zero", *grid(1, 11), "清零真相：已有行不在聚合结果 → 未审数置 0、\n调整列与 wp 保留、行不删除", max_w=240)
    d.node("e", *grid(1, 12), "结束（flush）", shape="end")
    d.edge("s", "f"); d.edge("f", "leaf"); d.edge("leaf", "sign")
    d.edge("sign", "std"); d.edge("std", "sum"); d.edge("sum", "name")
    d.edge("name", "d1")
    d.edge("d1", "d2", route="ld", label="是")
    d.edge("d2", "yes", route="ld", label="是")
    d.edge("d2", "fb", route="r", label="否")
    d.edge("d1", "nor", route="rd", label="否")
    d.edge("yes", "w", route="dr"); d.edge("fb", "w"); d.edge("nor", "w", route="dl")
    d.edge("w", "zero"); d.edge("zero", "e")
    return d


def d63_tb_adjustments():
    d = Diagram()
    d.node("s", *grid(1, 0), "recalc_adjustments", shape="start")
    d.node("flt", *grid(1, 1), "筛选调整分录（五条件）：项目+年度+未删；\nreview_status=approved；origin ≠ workpaper\n（防与 wp_adjustment 双计）；排除有效「客户已入账」\n与「不予更正」组；增量按 codes 过滤", max_w=255)
    d.node("net", *grid(1, 2), "GROUP BY 标准码+类型：\nnet = COALESCE(Σ借,0) − COALESCE(Σ贷,0)")
    d.node("sign", *grid(1, 3), "符号归一到科目自然方向：\nsign = credit 方向 ? −1 : +1", max_w=225)
    d.node("w", *grid(1, 4), "rje_adjustment = sign × rje净额\naje_adjustment = sign × aje净额", max_w=225)
    d.node("clr", *grid(1, 5), "更新集合 = 有分录科目 ∪ account_codes\n（增量时传入科目无有效分录 → 两列清零，清撤销残留）", max_w=245)
    d.node("wp", *grid(1, 6), "wp_adjustment 本函数不写不碰\n（仅底稿发布门写入，审定公式中作第四分量）", max_w=240)
    d.node("e", *grid(1, 7), "结束（flush）", shape="end")
    for a, b in [("s", "flt"), ("flt", "net"), ("net", "sign"),
                 ("sign", "w"), ("w", "clr"), ("clr", "wp"), ("wp", "e")]:
        d.edge(a, b)
    return d


def d71_report_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "报表生成入口", shape="start")
    d.node("d1", *grid(1, 1), "入口类型？", shape="decision")
    d.node("full", *grid(0, 2), "手动 API / 全量：POST reports\n→ generate_all_reports(mode=audited/unadjusted)", max_w=230)
    d.node("inc", *grid(2, 2), "事件增量：TRIAL_BALANCE_UPDATED\n→ on_trial_balance_updated（受影响行重算，\n悬空引用探测）", max_w=235)
    d.node("gen", *grid(1, 2), "全量：skip_recalc 可选 → 准则解析\n→ 配置合并 → 拓扑排序 → 逐行计算", max_w=230)
    d.node("w", *grid(1, 3), "写 financial_report（成功/失败两分支）\n+ Redis 缓存 600s + 版本戳", max_w=235)
    d.node("ev", *grid(1, 4), "发布 REPORT_ROW_CHANGED（前 100 行码）", max_w=235)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "full", route="ld", label="全量")
    d.edge("d1", "inc", route="rd", label="增量")
    d.edge("full", "gen", route="dr"); d.edge("gen", "w"); d.edge("w", "ev")
    d.edge("ev", "e"); d.edge("inc", "e", route="dl")
    return d


def d72_generate():
    d = Diagram()
    d.node("s", *grid(1, 0), "generate_all_reports(project, year, standard,\nmode='audited', skip_recalc=False)", max_w=240)
    d.node("rc", *grid(1, 1), "skip_recalc=False → 先 TrialBalanceService.full_recalc\n（失败阻断生成）", max_w=235)
    d.node("std", *grid(1, 2), "准则 = template_type + '_' + report_scope；\n不在合法清单 → 降级 enterprise", max_w=230)
    d.node("cfg", *grid(1, 3), "加载有效配置：键 (report_type, row_code)；\n项目行仅覆盖 6 个公式字段（formula/aje/rje/\ncategory/description/source）；返回只读拷贝", max_w=250)
    d.node("topo", *grid(1, 4), "plan_for_configs：全部准则行拓扑排序\n（Kahn + Tarjan），标记循环引用", max_w=230)
    d.node("scope", *grid(1, 5), "RowScope：codes 全集 / 无公式行集 / 手工输入行 /\ncycles；全局行缓存 = 未过期且 calc_version=2 的行\n+ 无公式行预置 0", max_w=250)
    d.node("order", *grid(1, 6), "报表类型顺序：资产负债 → 利润 → 现金流量 →\n权益变动 → 补充资料 → 减值准备\n（ROW 跨表引用按此顺序可见）", max_w=245)
    d.node("row", *grid(1, 7), "逐行：order_within_type（拓扑位置优先，\n退回行号序）→ compute_row → write_row →\n上期数 prior_amount（异常吞掉留空）", max_w=245)
    d.node("warn", *grid(1, 8), "利润表附「试算表口径陈旧」提示（只提示不改数）")
    d.node("cache", *grid(1, 9), "每表生成完写 Redis：键 report:{pid}:{year}:{type}\nTTL 600s（读写失败静默跳过）", max_w=235)
    d.node("ver", *grid(1, 10), "版本戳：一次生成只写 1 条 version_line", max_w=220)
    d.node("ev", *grid(1, 11), "发布 REPORT_ROW_CHANGED\npayload = 前 100 个非零行码（异常吞掉）", max_w=235)
    d.node("e", *grid(1, 12), "结束（coverage 统计：总行/有数行/覆盖率/失败行）", shape="end")
    for a, b in [("s", "rc"), ("rc", "std"), ("std", "cfg"), ("cfg", "topo"),
                 ("topo", "scope"), ("scope", "order"), ("order", "row"),
                 ("row", "warn"), ("warn", "cache"), ("cache", "ver"),
                 ("ver", "ev"), ("ev", "e")]:
        d.edge(a, b)
    return d


def d73_compute_row():
    d = Diagram()
    d.node("s", *grid(1, 0), "compute_row（strict=True）", shape="start")
    d.node("d1", *grid(1, 1), "循环引用行？", shape="decision")
    d.node("cyc", *grid(3, 1), "state=cycle：不求值；写 stale + calc_error\n「循环引用：…」", max_w=210)
    d.node("d2", *grid(1, 2), "无公式？", shape="decision")
    d.node("zero", *grid(0, 3), "value = 0（手工输入行同此）", max_w=185)
    d.node("ex", *grid(1, 3), "execute_with_status →\nL2 引用物化 → L1 求值", max_w=210)
    d.node("d3", *grid(1, 4), "技术异常？（非 Formula*Error）", shape="decision", max_w=220)
    d.node("tech", *grid(3, 4), "先写 attempt 再整体上抛\n——生成中断，不伪装成逐行失败", max_w=220)
    d.node("d4", *grid(1, 5), "业务失败？error/damaged/blocked/not_ready", shape="decision", max_w=225)
    d.node("fail", *grid(0, 6), "失败行：旧值保留（新行 NULL 不写 0）、\ncalc_error ≤500 字、is_stale=true；\n从缓存删除 → 引用行报「引用行未就绪」", max_w=245)
    d.node("ok", *grid(1, 6), "成功：写金额 + formula_used + source_accounts\n+ calc_version → 入行缓存", max_w=235)
    d.node("warn", *grid(1, 7), "附加检查：ROW 引用手工行/无公式行 → 组成行告警；\nTB 缺科目（含下级）按 0；结果 0 且首个余额列\n科目本级 ≠0 → 追加「请核对公式」告警", max_w=250)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "cyc", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "zero", route="ld", label="是")
    d.edge("d2", "ex", label="否")
    d.edge("ex", "d3")
    d.edge("d3", "tech", route="r", label="是")
    d.edge("d3", "d4", label="否")
    d.edge("d4", "fail", route="ld", label="是")
    d.edge("d4", "ok", label="否")
    d.edge("cyc", "warn", route="dl"); d.edge("zero", "warn", route="dr")
    d.edge("tech", "warn", route="dl"); d.edge("fail", "warn", route="dr")
    d.edge("ok", "warn"); d.edge("warn", "e")
    return d


def d74_formula():
    d = Diagram()
    d.node("s", *grid(1, 0), "公式求值（L2 包装 + L1 引擎）", shape="start")
    d.node("blk", *grid(1, 1), "白名单外 / eval / exec / URL / 外链？", shape="decision")
    d.node("b1", *grid(3, 1), "state=blocked：\n「公式含非白名单内容，已拦截」", max_w=200)
    d.node("p", *grid(1, 2), "AST 解析失败？", shape="decision")
    d.node("b2", *grid(3, 2), "state=damaged：\n「报表公式解析失败：…」", max_w=190)
    d.node("mat", *grid(1, 3), "L2 逐引用物化真实来源（同引用 loaded 缓存；\nIF 惰性只物化被选分支；ABS/ROUND/MAX/MIN 递归）", max_w=250)
    d.node("d1", *grid(1, 4), "列名未注册？", shape="decision")
    d.node("b3", *grid(3, 4), "FormulaBusinessError：\n「TB：列名「X」未注册」", max_w=195)
    d.node("eval", *grid(1, 5), "L1 AST 求值（除数 0 报错；比较返回 Decimal 1/0）", max_w=235)
    d.node("ok", *grid(1, 6), "返回数值结果", shape="end")
    d.node("note", *grid(3, 5), "取数口径：TB LIKE '码%' 宽集合仅累加叶子；\nSUM_TB 止码前缀并入；发生额列走四表聚合；\nADJ = 实时净额（approved、排除 workpaper）≠ TB 快照列；\nROUND HALF_UP 默认 2 位；报表域禁用 PREV/AUX", shape="note", max_w=255)
    d.edge("s", "blk")
    d.edge("blk", "b1", route="r", label="是")
    d.edge("blk", "p", label="否")
    d.edge("p", "b2", route="r", label="是")
    d.edge("p", "mat", label="否")
    d.edge("mat", "d1"); d.edge("d1", "b3", route="r", label="是")
    d.edge("d1", "eval", label="否"); d.edge("eval", "ok")
    return d


def d75_prior():
    d = Diagram()
    d.node("s", *grid(1, 0), "PriorPeriodResolver.prior_amount", shape="start")
    d.node("d1", *grid(1, 1), "时点表？（balance_sheet / impairment_provision）", shape="decision", max_w=235)
    d.node("op", *grid(0, 2), "本年 TB opening_balance 有非 NULL 且 ≠0？", max_w=215)
    d.node("opn", *grid(0, 3), "有：opening parser（期末/未审列改读 opening、\nADJ 记 0）按同一公式求值，row_code 缓存", max_w=230)
    d.node("opnone", *grid(0, 4), "无 → None（留空）", max_w=160)
    d.node("d2", *grid(1, 2), "期间表：同项目有 year−1 试算表？", shape="decision", max_w=225)
    d.node("same", *grid(1, 3), "用 year−1 TB 按同一公式重算\n（unadjusted 模式会传递）", max_w=215)
    d.node("d3", *grid(1, 4), "有上年项目？（同 company + audit_year−1\n+ 同 scope，唯一才认）", shape="decision", max_w=235)
    d.node("match", *grid(1, 5), "读上年项目同 report_type 报表行：\nrow_code 相同且行名归一一致 → 取值；\n行名归一唯一匹配 → 取值；否则 None", max_w=245)
    d.node("tb2", *grid(2, 5), "上年项目只有 TB → 本年公式在其\nyear−1 试算表上求值（不置 unadjusted）", max_w=225)
    d.node("none", *grid(1, 6), "都没有 → None（留空，不写 0）", max_w=190)
    d.node("e", *grid(1, 7), "结束（调用侧异常 → warning + prior=None）", shape="end", max_w=235)
    d.edge("s", "d1")
    d.edge("d1", "op", route="ld", label="时点表")
    d.edge("op", "opn", route="d", label="有")
    d.edge("op", "opnone", route="r", label="无")
    d.edge("d1", "d2", label="期间表")
    d.edge("d2", "same", label="有")
    d.edge("d2", "d3", route="d", label="无")
    d.edge("same", "e", route="dr")
    d.edge("d3", "match", label="有")
    d.edge("d3", "none", route="rd", label="无")
    d.edge("match", "e"); d.edge("tb2", "e", route="dl")
    d.edge("none", "e")
    return d


def d76_audit_cache():
    d = Diagram()
    d.node("s", *grid(1, 0), "run_audit_checks（报表审核）", shape="start")
    d.node("b", *grid(1, 1), "内置真校验 4 条：①BS 资产合计 vs 负债权益总计\n（BS-039/021 vs BS-099/057）②负债+权益=总计\n③跨表净利润（informational 恒过）\n④CFS 期末现金 vs BS 货币资金", max_w=255)
    d.node("d1", *grid(1, 2), "配置行 formula_category？", shape="decision")
    d.node("r1", *grid(0, 3), "reasonability：有值且 ≠0 → passed\n（不执行公式）", max_w=195)
    d.node("r2", *grid(2, 3), "logic_check：一律 passed=True\n（:2544 注释「简化处理」，diff 恒 '0'）", max_w=225)
    d.node("sum", *grid(1, 4), "汇总结果（未按 report_type 过滤实际值）", max_w=215)
    d.node("cache", *grid(1, 5), "Redis 缓存：键 report:{pid}:{year}:{type} TTL 600s；\n失效 = SCAN report:{pid}:* 全删；miss 回填\n（回填把 NULL 金额写成 \"0\"）", max_w=250)
    d.node("e", *grid(1, 6), "结束（资债平衡不在生成时校验，\n只在独立审核/数据质检发生）", shape="end", max_w=235)
    d.edge("s", "b"); d.edge("b", "d1")
    d.edge("d1", "r1", route="ld", label="reasonability")
    d.edge("d1", "r2", route="rd", label="logic_check")
    d.edge("r1", "sum", route="dr"); d.edge("r2", "sum", route="dl")
    d.edge("sum", "cache"); d.edge("cache", "e")
    return d


ALL_B = {
    "d41_validate_main": (d41_validate_main, "校验与激活主链"),
    "d42_l1_rules": (d42_l1_rules, "L1 行级校验规则"),
    "d43_l2l3": (d43_l2l3, "L2/L3 校验规则（未接线）"),
    "d44_gate": (d44_gate, "激活门 evaluate_activation"),
    "d45_activate": (d45_activate, "数据集激活完整流程"),
    "d46_events": (d46_events, "事件发布与下游连锁"),
    "d47_biz_validation": (d47_biz_validation, "业务校验两套实现"),
    "d51_map_biz": (d51_map_biz, "科目映射（业务级）"),
    "d52_map_chain": (d52_map_chain, "映射匹配优先级链"),
    "d53_map_main": (d53_map_main, "auto_match 主流程"),
    "d61_tb_triggers": (d61_tb_triggers, "试算表重算触发"),
    "d62_tb_unadjusted": (d62_tb_unadjusted, "recalc_unadjusted 细节"),
    "d63_tb_adjustments": (d63_tb_adjustments, "recalc_adjustments"),
    "d71_report_biz": (d71_report_biz, "报表生成（业务级）"),
    "d72_generate": (d72_generate, "generate_all_reports 主流程"),
    "d73_compute_row": (d73_compute_row, "compute_row 分支"),
    "d74_formula": (d74_formula, "公式求值与拦截"),
    "d75_prior": (d75_prior, "上期数取数顺序"),
    "d76_audit_cache": (d76_audit_cache, "报表审核与缓存"),
}

if __name__ == "__main__":
    for name, (fn, _label) in ALL_B.items():
        size = fn().save(os.path.join(OUT, name + ".png"))
        print(name, size)
