# -*- coding: utf-8 -*-
"""代码梳理版流程图 A 部分：图例/总览/导入执行链/识别/转换落库。"""
import os
from fc_engine import Diagram, grid

OUT = r"D:\java\GT_plan\flowcharts_v2"
os.makedirs(OUT, exist_ok=True)


def d00_legend():
    d = Diagram()
    y = 90
    d.node("a", 100, y, "开始 / 结束", shape="start")
    d.node("b", 300, y, "处理步骤", shape="process")
    d.node("c", 520, y, "判断条件", shape="decision")
    d.node("d", 760, y, "输入 / 输出", shape="io")
    d.node("e", 990, y, "数据表 / 存储", shape="data")
    d.node("f", 1230, y, "未接线 / 死代码 / 注释说明", shape="note", max_w=170)
    return d


def d01_overview():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("det", *grid(1, 1), "detect：上传安全扫描 + 文件/sheet/列/年度识别\n（纯计算，不写业务数据；产出 upload_token）", shape="io", max_w=245)
    d.node("sub", *grid(1, 2), "submit：scale 警告门（有警告需 force_submit）\n→ 建导入任务 queued（同项目互斥）", max_w=245)
    d.node("wk", *grid(1, 3), "Worker 领取：全局并发槽 → claim CAS\nqueued→running → 特性分流 v2 / v1", max_w=245)
    d.node("pipe", *grid(1, 4), "execute_pipeline：建 staged → 逐 sheet/批解析\n→ validate_l1 → 转换 → 写四表（staged）", max_w=245)
    d.node("gate", *grid(1, 5), "激活门\nevaluate_activation 通过？", shape="decision")
    d.node("fail", *grid(3, 5), "mark_failed + 物理清理 staged 行\n+ 抛错（前 3 条消息）", max_w=215)
    d.node("ef", *grid(3, 6), "结束", shape="end")
    d.node("act", *grid(1, 6), "activate_dataset：幂等 → 完整性校验\n→ 旧集 superseded → ActivationRecord → outbox", max_w=245)
    d.node("pub", *grid(1, 7), "提交后内联发布 LEDGER_DATASET_ACTIVATED\n（失败由 outbox 重放）→ 重建辅助余额汇总", max_w=245)
    d.node("down", *grid(1, 8), "下游连锁：自动科目映射 → MAPPING_CHANGED\n→ 试算表重算 → TRIAL_BALANCE_UPDATED → 报表增量重算", max_w=250)
    d.node("e", *grid(1, 9), "结束", shape="end")
    d.node("n1", *grid(3, 3), "v1 旧引擎：smart_import_streaming\n（业务校验 + 第二套门禁），与 v2 互斥", shape="note", max_w=210)
    for a, b in [("s", "det"), ("det", "sub"), ("sub", "wk"), ("wk", "pipe"),
                 ("pipe", "gate"), ("fail", "ef"), ("gate", "act"),
                 ("act", "pub"), ("pub", "down"), ("down", "e")]:
        d.edge(a, b)
    d.edge("gate", "fail", route="r", label="否")
    d.edge("gate", "act", label="是")
    return d


def d12_pipeline_main():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（worker._execute_v2 → execute_pipeline）", max_w=230)
    d.node("guard", *grid(1, 1), "入参守卫：file_sources 空 → ValueError；\nchunk 默认 50000 行", max_w=225)
    d.node("eng", *grid(1, 2), "calamine 可用？（flag 开 + 包已装\n+ 无内存降级 + sheet < 50 万行）", shape="decision", max_w=225)
    d.node("xl", *grid(3, 2), "用 openpyxl 流式：sheet ≥ 50 万行\n或内存 > 80%（chunk 降 10000）", max_w=225)
    d.node("stg", *grid(1, 3), "DatasetService.create_staged\n（year = 入参 or 2025；金额单位入 source_summary）", max_w=240)
    d.node("sheet", *grid(1, 4), "逐 sheet：unknown 跳过；列映射（用户确认优先，\n否则置信 ≥50）；ff 列 = 科目编码/科目名称", max_w=245)
    d.node("typ", *grid(1, 5), "sheet 类型分支", shape="decision")
    d.node("led", *grid(0, 6), "ledger / aux_ledger：每批转换后立即写\nTbLedger / TbAuxLedger（已有主序时账时\naux_ledger 只写辅助表防双份）", max_w=230)
    d.node("bal", *grid(2, 6), "balance / aux_balance：整 sheet 累积不落库\n（累积 ≥10 万行仅内存告警）", max_w=230)
    d.node("auxw", *grid(1, 7), "aux_balance sheet 读完：convert → 立即写\nTbAuxBalance；主表行暂存 pending_balance_rows", max_w=240)
    d.node("balw", *grid(1, 8), "全部 sheet 完成：跨 sheet 去重（真实汇总行\n> 虚拟行）→ 一次性写 TbBalance", max_w=240)
    d.node("app", *grid(1, 9), "append_stage（仅增量合并）：继承基准未覆盖月份\n→ 凭证差异报告 → DB 业务校验 + 第二套门禁", max_w=245)
    d.node("gate", *grid(1, 10), "激活门 evaluate_activation\n通过？", shape="decision")
    d.node("fail", *grid(3, 10), "mark_failed(cleanup_rows=True)\n抛错（前 10 条 finding）", max_w=215)
    d.node("ef", *grid(3, 11), "结束", shape="end")
    d.node("cas", *grid(1, 11), "attempt CAS（可选支路，v2 /submit 无 attempt\n则整段跳过）→ activate_dataset", max_w=240)
    d.node("fin", *grid(1, 12), "提交后：内联发布事件（失败 outbox 重放）\n→ rebuild_aux_balance_summary → completed", max_w=245)
    d.node("e", *grid(1, 13), "结束", shape="end")
    d.edge("s", "guard"); d.edge("guard", "eng")
    d.edge("eng", "xl", route="r", label="否")
    d.edge("xl", "stg", route="dl")
    d.edge("eng", "stg", label="是")
    d.edge("stg", "sheet"); d.edge("sheet", "typ")
    d.edge("typ", "led", route="ld"); d.edge("typ", "bal", route="rd")
    d.edge("led", "auxw", route="dr"); d.edge("bal", "auxw", route="dl")
    d.edge("auxw", "balw"); d.edge("balw", "app"); d.edge("app", "gate")
    d.edge("gate", "fail", route="r", label="否")
    d.edge("gate", "cas", label="是")
    d.edge("fail", "ef")
    d.edge("cas", "fin"); d.edge("fin", "e")
    return d


def d13_chunk_control():
    d = Diagram()
    d.node("s", *grid(1, 0), "批循环（sheet 内 while）", shape="start")
    d.node("get", *grid(1, 1), "next(解析迭代器) 取一批\n（StopIteration → sheet 结束）", max_w=225)
    d.node("dict", *grid(1, 2), "行→dict：表头为键，越界列键 col_{i}")
    d.node("prep", *grid(1, 3), "prepare_rows_with_raw_extra：标准化；\n未映射列进 raw_extra；产生 warnings", max_w=235)
    d.node("l1", *grid(1, 4), "validate_l1 逐批校验\n（findings 累积，返回 cleaned_rows）", max_w=225)
    d.node("cancel", *grid(1, 5), "chunk_count % 5 == 0 → 检查取消\n（stop_event / canceled / cancel_requested）", max_w=235)
    d.node("c2", *grid(1, 6), "被取消：清理链 cleanup_dataset_rows\n+ mark_failed + artifact mark_consumed → 抛错", max_w=240)
    d.node("ce", *grid(3, 6), "结束（取消）", shape="end")
    d.node("prog", *grid(1, 7), "进度上报：pct ≥5 或行数 ≥10000 触发\n（映射到 20~85 区间）", max_w=225)
    d.node("conc", *grid(1, 8), "并发：全局 Redis 槽 try_acquire（>上限立即回滚；\nRedis 故障降级进程内锁）；队列位置按 created_at 计数", max_w=250)
    d.node("mem", *grid(3, 2), "内存监控：psutil > 80%\n→ 强制 openpyxl + chunk 10000", shape="note", max_w=205)
    d.node("e", *grid(1, 9), "继续下一批 / sheet 结束", shape="end")
    d.edge("s", "get"); d.edge("get", "dict"); d.edge("dict", "prep")
    d.edge("prep", "l1"); d.edge("l1", "cancel"); d.edge("cancel", "c2", route="r", label="已取消")
    d.edge("cancel", "prog", label="未取消"); d.edge("c2", "ce")
    d.edge("prog", "conc"); d.edge("conc", "e")
    return d


def d14_state_recover():
    d = Diagram()
    # 链1：Job 状态机
    d.node("j1", *grid(0, 0), "ImportJob 状态机（11 态）", max_w=200)
    d.node("j2", *grid(0, 1), "queued →running（claim CAS）\n→validating(10%) →writing(20%)", max_w=215)
    d.node("j3", *grid(0, 2), "→activating(96%) →completed(100%)", max_w=215)
    d.node("j4", *grid(0, 3), "failed / timed_out → pending（重试）；\ncanceled / completed 为终态", max_w=215)
    d.node("j5", *grid(0, 4), "interrupted：心跳停滞 / stale 120 分钟", max_w=215)
    # 链2：attempt CAS
    d.node("a1", *grid(1.0 + 0.0, 0) if False else (420, 70), "Attempt 状态机（可选支路）", max_w=200)
    d.node("a2", *grid(1, 1), "building →（seal CAS）sealed\n→（begin_activation CAS）activating", max_w=225)
    d.node("a3", *grid(1, 2), "→（finish_activation）activated\n→cleanup_pending →cleanup_done", max_w=225)
    d.node("a4", *grid(1, 3), "base_token 五证据一致才可 activation_only；\ncurrent_phase 仅显示不参与判定", shape="note", max_w=225)
    d.node("a5", *grid(1, 4), "v2 /submit 不建 attempt（CAS 整段跳过）；\n仅 account_chart / penetration 入口有", shape="note", max_w=230)
    # 链3：恢复
    d.node("r1", *grid(2, 0), "recover_jobs（每轮）", max_w=190)
    d.node("r2", *grid(2, 1), "check_timed_out：心跳滞后 > timeout\n→ timed_out；stale > 120 分钟 → interrupted", max_w=230)
    d.node("r3", *grid(2, 2), "decide_recovery（只读 attempt）：\nactivated→resume_finish；sealed+证据一致\n→activation_only；其余→rebuild", max_w=235)
    d.node("r4", *grid(2, 3), "手动 /resume 才用 phase 路由表：\n激活门后可续跑；writing 中途→清 staged 重跑", max_w=235)
    d.node("r5", *grid(2, 4), "canceled 孤儿 staged 清理；\nenqueue 全部 queued+pending", max_w=225)
    for a, b in [("j1", "j2"), ("j2", "j3"), ("j3", "j4"), ("j4", "j5"),
                 ("a1", "a2"), ("a2", "a3"), ("a3", "a4"), ("a4", "a5"),
                 ("r1", "r2"), ("r2", "r3"), ("r3", "r4"), ("r4", "r5")]:
        d.edge(a, b)
    return d


def d21_file_detect():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（detect_file_from_path，永不抛异常，\n错误收敛到 FileDetection.errors）", max_w=230)
    d.node("prev", *grid(1, 1), "只读前 20 行预览（CSV 路径探测读 64KB）")
    d.node("ext", *grid(1, 2), "文件类型？", shape="decision")
    d.node("xls", *grid(3, 2), ".xls → fatal XLS_NOT_SUPPORTED\n未知扩展名 → UNSUPPORTED_FILE_TYPE", max_w=220)
    d.node("xfe", *grid(3, 3), "结束（报错）", shape="end")
    d.node("xx", *grid(0, 3), "xlsx/xlsm：read_only 解析（窄行 ≥3 行且宽 ≤2\n→ 回退 full-load 重解析）；路径版优先 calamine，\n失败回退 openpyxl；单 sheet 失败 → CORRUPTED_FILE", max_w=250)
    d.node("cs", *grid(1, 3), "csv/tsv：编码四级探测——BOM(1.0) →\n试解码 utf-8/gb18030/gbk/big5(0.85) →\nchardet 兜底 → latin1(0.3)；分隔符 Sniffer 前 4096 字符", max_w=250)
    d.node("zp", *grid(2, 3), "zip：递归解包（内部 .xls 由 detect_file\n报 fatal 上浮）；条目名非 UTF-8 时\nCP437→GBK 解码；失败 → CORRUPTED_FILE", max_w=245)
    d.node("fin", *grid(1, 4), "_finalize_detection：逐 sheet identify → 年度探测\n→ sheet 合并（auto/by_month/manual）→ 缺表检查\n（必需 balance+ledger）→ requires_manual_confirm", max_w=250)
    d.node("e", *grid(1, 5), "结束（产出 upload_token / scale_warnings）", shape="end")
    d.edge("s", "prev"); d.edge("prev", "ext")
    d.edge("ext", "xx", route="ld", label="xlsx")
    d.edge("ext", "cs", label="csv/tsv")
    d.edge("ext", "zp", route="rd", label="zip")
    d.edge("ext", "xls", route="r", label="xls/未知")
    d.edge("xls", "xfe")
    d.edge("xx", "fin", route="dr"); d.edge("cs", "fin"); d.edge("zp", "fin", route="dl")
    d.edge("fin", "e")
    return d


def d22_header():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（_detect_header_row，扫描前 20 行）", max_w=225)
    d.node("feat", *grid(1, 1), "逐行特征：unique_count（去重非空数）、\nfill_ratio（非空占比）、is_text（文本格 ≥30%）", max_w=240)
    d.node("ban", *grid(1, 2), "横幅/标题行？（unique ≤2 且含关键词：\n公司/年度/报表/会计期间/编制单位…）", shape="decision", max_w=235)
    d.node("skip", *grid(3, 2), "跳过该行，继续扫描\n（unique ≤2 但不像横幅 → 视作稀疏表头上行）", shape="note", max_w=225)
    d.node("hdr", *grid(1, 3), "表头行判定：fill ≥0.3 且 unique ≥3 且文本行；\n稀疏候选（unique ≥2 文本行）+ 下行密集也算", max_w=240)
    d.node("fb", *grid(0, 4), "兜底：skip 后第一个非空行整行作表头", max_w=210)
    d.node("mh", *grid(1, 4), "合并表头？（先数据行否决：均值长 >10 /\n长值 ≥3 / 纯整数序号 / 日期 / 金额；\n再三种确认条件）", shape="decision", max_w=240)
    d.node("merge", *grid(1, 5), "合成「组.子列」：上行按列 forward-fill；上下皆非空\n→ top.bottom；仅下非空 → 下值；两层都空 → 保留原值\n（不继承左邻标题，防备注列误判）", max_w=250)
    d.node("third", *grid(1, 6), "三层表头？第三行同为文本行且 fill ≥0.3", shape="decision")
    d.node("m2", *grid(0, 7), "两层结果再 forward-fill 后拼 mid.bottom\n数据起始 = 第三行+1", max_w=215)
    d.node("one", *grid(2, 7), "数据起始 = 子列行+1（单行表头 = 表头行+1）", max_w=225)
    d.node("unit", *grid(1, 8), "金额单位提取：表头前逐行正则\n「金额单位：万元/千元/百元/元」→ detection_evidence", max_w=235)
    d.node("e", *grid(1, 9), "结束", shape="end")
    d.edge("s", "feat"); d.edge("feat", "ban")
    d.edge("ban", "skip", route="r", label="是")
    d.edge("ban", "hdr", label="否")
    d.edge("hdr", "fb", route="ld", label="未命中")
    d.edge("hdr", "mh", label="命中")
    d.edge("mh", "merge", label="是")
    d.edge("mh", "one", route="rd", label="否")
    d.edge("merge", "third")
    d.edge("third", "m2", route="ld", label="是")
    d.edge("third", "one", route="rd", label="否")
    d.edge("fb", "unit", route="dr")
    d.edge("merge", "unit"); d.edge("m2", "unit", route="dr")
    d.edge("one", "unit", route="dl"); d.edge("unit", "e")
    return d


def d23_sheet_score():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（identifier.identify，配置读 JSON + 内置默认）", max_w=235)
    d.node("l1", *grid(1, 1), "L1 sheet 名正则：普通命中 90；「N月」拆分 75；\n通用名 → unknown；sheet 名不中 → 文件名回退\nmax(命中-10, 65)；detector hint 可补强", max_w=250)
    d.node("l2", *grid(1, 2), "L2 表头特征：四级匹配（合并表头 95 → 精确 95 →\n子串最长 70 → 编辑距离 ≤2 且 len ≥4 给 70）；\n关键列命中比 ×80 + 推荐加分(≤15)；负向命中 ×0.5", max_w=255)
    d.node("cv", *grid(1, 3), "内容验证器复核 winning_type：date 0.5 /\nnumeric 0.8 / code 0.5 / text 0.5；\n不达阈值得分 ×0.5；final = 0.7×表头 + 0.3×内容", max_w=250)
    d.node("l3", *grid(1, 4), "L3 内容样本（10 行）：日期列 +0.3 → ledger；\n方向列(借/贷/1/-1/d/c) +0.3 → ledger；数值列 ≥4\n+0.3 → balance；置信度封顶 59", max_w=250)
    d.node("vote", *grid(1, 5), "投票：votes[type] += score × weight / 100\n（sheet 名 0.2 / 表头 0.5 / 内容 0.3）", max_w=235)
    d.node("lock", *grid(1, 6), "L1 ≥85 且非 unknown？", shape="decision")
    d.node("exc", *grid(3, 6), "辅助变体例外：(balance,aux_balance) 或\n(ledger,aux_ledger) 且 L2 ≥60 → 用 L2", max_w=225)
    d.node("lock2", *grid(1, 7), "锁定 L1（conf = min(L1, 95)）")
    d.node("norm", *grid(1, 8), "按实际贡献权重归一：min(votes×100/权重, 95)；\n仅 L3 有信号 → cap 59；下限 20", max_w=240)
    d.node("unk", *grid(1, 9), "类型 = unknown？", shape="decision")
    d.node("sk", *grid(3, 9), "skip_reason：ROWS_TOO_FEW / HEADER_UNRECOGNIZABLE\n/ CONTENT_MISMATCH → 跳过该 sheet", max_w=235)
    d.node("ske", *grid(3, 10), "结束", shape="end")
    d.node("lvl", *grid(1, 10), "confidence_level：≥80 high / ≥60 medium /\n≥30 low / 否则 manual_required", max_w=240)
    d.node("e", *grid(1, 11), "结束（L1、L2 结论不同 → conflict=True）", shape="end")
    d.edge("s", "l1"); d.edge("l1", "l2"); d.edge("l2", "cv"); d.edge("cv", "l3")
    d.edge("l3", "vote"); d.edge("vote", "lock")
    d.edge("lock", "exc", route="r", label="是")
    d.edge("exc", "norm", route="dl", label="中例外")
    d.edge("lock", "lock2", label="是(无例外)")
    d.edge("lock", "norm", route="ld", label="否")
    d.edge("lock2", "unk")
    d.edge("exc", "unk", route="ld")
    d.edge("norm", "unk")
    d.edge("unk", "sk", route="r", label="是")
    d.edge("unk", "lvl", label="否")
    d.edge("sk", "ske")
    d.edge("lvl", "e")
    return d


def d24_column_match():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（列→标准字段匹配 _match_header）")
    d.node("norm", *grid(1, 1), "表头归一化：剥 [XX]/【XX】壳 → 按 #|@ 拆复合表头\n→ strip/lower/去空白与标点", max_w=235)
    d.node("m", *grid(1, 2), "四级匹配：① 合并表头「组.子列」查 _MERGED_HEADER_MAPPING（95）\n② 归一化精确查反查表（95）③ 双向子串包含取最长别名（70）\n④ Levenshtein ≤2 且 len ≥4（70，由近及远防误判）", max_w=255)
    d.node("hit", *grid(1, 3), "命中？", shape="decision")
    d.node("extra", *grid(3, 3), "未映射 → extra 列：不校验、原样进 raw_extra", max_w=215)
    d.node("tier", *grid(1, 4), "分层 tier：KEY / RECOMMENDED / extra\n（自动映射门槛：key ≥80、recommended ≥50、extra 恒过）", max_w=245)
    d.node("cv", *grid(1, 5), "内容验证器：取该列前 10 个数据值验证；\n不达阈值得分 ×0.5", max_w=225)
    d.node("hist", *grid(1, 6), "历史映射复用：file_fingerprint = SHA1(sheet 名|表头前 20 格\n|软件指纹)；30 天内命中 → 覆盖字段 + 置信 ≥90\n+ source=history_reuse", max_w=250)
    d.node("user", *grid(1, 7), "用户确认映射（低置信/手动确认 sheet）：\nfile+sheet 精确 > 仅 sheet > default；命中则完全采用", max_w=245)
    d.node("note", *grid(3, 7), "SubmitGate.validate（sheet_key/低置信未确认/关键列缺失）\n已定义但全仓零调用 = 死代码，不参与链路", shape="note", max_w=225)
    d.node("auto", *grid(1, 8), "无用户映射：自动采用 standard_field 非空\n且 confidence ≥50 的列（pipeline.py:520-528）", max_w=235)
    d.node("e", *grid(1, 9), "结束", shape="end")
    d.edge("s", "norm"); d.edge("norm", "m"); d.edge("m", "hit")
    d.edge("hit", "extra", route="r", label="否")
    d.edge("hit", "tier", label="是")
    d.edge("tier", "cv"); d.edge("cv", "hist"); d.edge("hist", "user")
    d.edge("user", "auto"); d.edge("auto", "e")
    return d


def d25_year():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（year_detector.detect_year，首个命中即选）", max_w=235)
    d.node("p1", *grid(1, 1), "P1 文件名（置信 95，跨文件取众数）")
    d.node("p2", *grid(1, 2), "P2 sheet 名（90）")
    d.node("p3", *grid(1, 3), "P3 元信息（85）：前 10 行「会计期间：2025-01」等正则")
    d.node("p4", *grid(1, 4), "P4 内容众数（75）：数据区全部单元格 20xx 年计数")
    d.node("p5", *grid(1, 5), "P5 默认（30）：当前年 − 1（审计做上年账套）")
    d.node("user", *grid(3, 1), "用户 year_override → 置信 100\n（evidence.override=True）", shape="note", max_w=210)
    d.node("conf", *grid(1, 6), "同源多年份 → evidence.conflict=True\n（高优先级仍胜出；合法区间 2000~2100）", max_w=230)
    d.node("e", *grid(1, 7), "结束", shape="end")
    for a, b in [("s", "p1"), ("p1", "p2"), ("p2", "p3"), ("p3", "p4"),
                 ("p4", "p5"), ("p5", "conf"), ("conf", "e")]:
        d.edge(a, b)
    return d


def d31_fields():
    d = Diagram()
    cx = 110 + 1.5 * 310
    d.node("s", cx, 80, "字段级转换（converter.py）", max_w=200)
    y1 = 260
    d.node("amt", 110, y1, "金额 safe_decimal：strip + 去半角逗号 → Decimal；\n失败 → NULL。不支持括号负数；全角逗号不处理；\n「NaN」字符串可漏过入库", max_w=235)
    d.node("date", 420, y1, "日期 parse_date_val：datetime 对象 → 6 种格式\n（- / 紧凑 / 点 / 带时分秒）→ Excel 序列号\n（1~100000，纪元 1899-12-30）→ None", max_w=235)
    d.node("per", 730, y1, "期间：「N期」正则 → 整数；或 1~12 整数；\n序时账缺省 = 凭证日期.month\nlevel：去点/横线后 ≤4→1 / ≤6→2 / ≤8→3 / ≤10→4 / >10→5", max_w=240)
    d.node("defv", 1040, y1, "缺省值：company_code=default、currency=CNY、\ntenant=default；year 由任务注入\n（job.year → pipeline `year or 2025`）", max_w=240)
    d.node("w", cx, 440, "写 staged 行（公共列：id/project_id/year/dataset_id/\nis_deleted=False 统一注入）", max_w=235)
    d.node("e", cx, 565, "结束", shape="end")
    d.edge("s", "amt", route="ld"); d.edge("s", "date", route="ld")
    d.edge("s", "per", route="rd"); d.edge("s", "defv", route="rd")
    d.edge("amt", "w", route="dr"); d.edge("date", "w", route="dr")
    d.edge("per", "w", route="dl"); d.edge("defv", "w", route="dl")
    d.edge("w", "e")
    return d


def d32_balance_two_step():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（convert_balance_rows，按 company+account 分组）", max_w=235)
    d.node("fmt", *grid(1, 1), "源格式？（期初/期末各判一次）", shape="decision")
    d.node("fa", *grid(0, 2), "A 借贷分列：净额 = 借 − 贷；方向：仅借 >0 → 借；\n仅贷 >0 → 贷；双正 → 净额符号；双零/空 → 借", max_w=225)
    d.node("fb", *grid(1, 2), "B 净额 + 方向列：贷 token → −|额|；借 token → +|额|；\n未知 token → 原值且方向为空（类别推断兜底）", max_w=235)
    d.node("fc", *grid(2, 2), "C 两者皆缺：balance = NULL，方向空", max_w=200)
    d.node("grp", *grid(1, 3), "组装配：有真实汇总行 → 用之；只有带维度明细 →\n聚合虚拟汇总行（_aggregated_from_aux=true）", max_w=240)
    d.node("multi", *grid(1, 4), "多类型视图去重：≥2 个辅助类型且四度量汇总相等\n（容差 0.01）→ 只取行数最多的一个类型，防翻倍", max_w=245)
    d.node("sign", *grid(1, 5), "_apply_sign_convention：方向 = 源方向 ??\nresolve_account_direction（名称备抵/类别推断）", max_w=240)
    d.node("store", *grid(1, 6), "存储值 = 借方向 ? 净额 : −净额（贷方类存正数）", max_w=235)
    d.node("neg", *grid(1, 7), "存储值 < 0？", shape="decision")
    d.node("anom", *grid(3, 7), "保留负值不翻正；sign_anomaly_flags\n记 {normal_direction, conflicts[]}", max_w=215)
    d.node("w", *grid(1, 8), "写 opening/closing_balance、*_direction、\n*_direction_source、sign_convention_version=\nv2_category_natural_positive", max_w=245)
    d.node("e", *grid(1, 9), "结束", shape="end")
    d.edge("s", "fmt")
    d.edge("fmt", "fa", route="ld", label="A")
    d.edge("fmt", "fb", label="B")
    d.edge("fmt", "fc", route="rd", label="C")
    d.edge("fa", "grp", route="dr"); d.edge("fb", "grp"); d.edge("fc", "grp", route="dl")
    d.edge("grp", "multi"); d.edge("multi", "sign"); d.edge("sign", "store")
    d.edge("store", "neg")
    d.edge("neg", "anom", route="r", label="是")
    d.edge("neg", "w", label="否")
    d.edge("anom", "w", route="dl")
    d.edge("w", "e")
    return d


def d33_direction():
    d = Diagram()
    d.node("s1", *grid(0, 0), "resolve_account_direction\n（方向判定权威源）", max_w=195)
    d.node("a1", *grid(0, 1), "1. 名称备抵正则：累计折旧/累计摊销/坏账准备/\n减值准备/跌价准备/折耗/减值损失准备/\n未实现融资收益 → credit（contra_account）", max_w=240)
    d.node("a2", *grid(0, 2), "2. 名称含库存股 → debit（contra_account）", max_w=215)
    d.node("a3", *grid(0, 3), "3. 否则 _infer_category：负债/权益/收入 → credit；\n资产/费用及兜底 → debit", max_w=225)
    d.node("a4", *grid(0, 4), "来源标记：有名称 → account_category_inferred；\n名称为空仅编码 → ..._low_confidence", shape="note", max_w=225)
    d.node("s2", *grid(2, 0), "_infer_category（类别判定）", max_w=200)
    d.node("b1", *grid(2, 1), "0. 首位 1/2 → asset/liability（不再看名称，\n防「其他权益工具投资」被误伤）", max_w=225)
    d.node("b2", *grid(2, 2), "1. 名称关键词：权益 12 个 / 收入 7 个 / 费用 18 个\n（实收资本、营业收入、管理费用等）", max_w=230)
    d.node("b3", *grid(2, 3), "2. 无编码 → asset；3. 5xxx：码前两位 ≥54 → expense\n否则 revenue；6xxx：≥64 → expense 否则 revenue\n4xxx：前四位 ∈ {4001,4101,4301,4401,4403} → expense\n否则 equity", max_w=250)
    d.node("b4", *grid(2, 4), "4. 首位兜底 1→asset 2→liability 3→equity\n4→equity 5→revenue 6→revenue；未知 → asset", max_w=225)
    for a, b in [("s1", "a1"), ("a1", "a2"), ("a2", "a3"), ("a3", "a4"),
                 ("s2", "b1"), ("b1", "b2"), ("b2", "b3"), ("b3", "b4")]:
        d.edge(a, b)
    return d


def d34_entry_direction():
    d = Diagram()
    d.node("s", *grid(1, 0), "序时账分录方向（_resolve_entry_direction）\n金额不归一，借贷原样存", max_w=235)
    d.node("d1", *grid(1, 1), "显式方向列？（direction / entry_direction）", shape="decision")
    d.node("ex", *grid(3, 1), "借/借方/D/d/debit → debit；贷/贷方/C/c/credit\n→ credit（explicit_direction）", max_w=225)
    d.node("d2", *grid(1, 2), "借贷单边非零？", shape="decision")
    d.node("sp", *grid(3, 2), "仅借 → debit；仅贷 → credit（split_columns）", max_w=225)
    d.node("cat", *grid(1, 3), "两侧皆非零（小计行）或皆空\n→ resolve_account_direction 按科目类别", max_w=230)
    d.node("w", *grid(1, 4), "写 entry_direction / entry_direction_source", max_w=225)
    d.node("skip", *grid(3, 4), "整行丢弃：account_code 为空 / voucher_date 解析失败 /\nvoucher_no 为空 → 不落库", shape="note", max_w=225)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "ex", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "sp", route="r", label="是")
    d.edge("d2", "cat", label="否")
    d.edge("ex", "w", route="dl"); d.edge("sp", "w", route="dl")
    d.edge("cat", "w"); d.edge("w", "e")
    return d


def d35_aux():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（parse_aux_dimension）")
    d.node("js", *grid(1, 1), "整体形如 JSON 对象？", shape="decision")
    d.node("jl", *grid(0, 2), "整体 json.loads：每个 key 一个维度\n（aux_code=None）；非法 JSON 落回分隔逻辑", max_w=215)
    d.node("semi", *grid(1, 2), "含 ; / ； → 按强分隔符切多维")
    d.node("smart", *grid(2, 2), "否则智能逗号切分：仅当逗号后紧跟「非冒号串+冒号」\n（新维度开始）才切", max_w=230)
    d.node("pat", *grid(1, 3), "每段按 8 种模式依次尝试：JSON → 类型:编码,名称 →\n类型:编码 名称 → 类型/编码/名称 → 类型|编码|名称\n→ 类型: 名称 → 编码 名称 → 类型 -> 名称", max_w=250)
    d.node("none", *grid(1, 4), "全部不中 → aux_type=None、aux_name=原段", max_w=215)
    d.node("three", *grid(1, 5), "三列格式（aux_type+aux_code+aux_name）→\n先拼「类型:编码 名称」再解析", max_w=225)
    d.node("w", *grid(1, 6), "每维度一行：复制 base_row 全部字段 + aux_type/aux_code/\naux_name + 原串 aux_dimensions_raw → 写辅助表", max_w=245)
    d.node("e", *grid(1, 7), "结束", shape="end")
    d.edge("s", "js")
    d.edge("js", "jl", route="ld", label="是")
    d.edge("js", "semi", label="否")
    d.edge("jl", "pat", route="dr")
    d.edge("semi", "pat"); d.edge("smart", "pat", route="dl")
    d.edge("pat", "none"); d.edge("none", "three")
    d.edge("three", "w"); d.edge("w", "e")
    return d


def d36_dedup():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（三层余额去重 + 序时账去重）", max_w=220)
    d.node("l1", *grid(1, 1), "① 组内：同 (company, account) 有真实汇总行 → 用之；\n只有带维度明细 → 聚合虚拟汇总行", max_w=240)
    d.node("l2", *grid(1, 2), "② 多类型视图：≥2 辅助类型且各自四度量汇总相等\n（容差 0.01）→ 只取一个类型（行数最多）", max_w=240)
    d.node("l3", *grid(1, 3), "③ 跨 sheet：按 (company, account) 去重；\n真实汇总行 > _aggregated_from_aux 虚拟行；\n同优先级保留先出现", max_w=240)
    d.node("w", *grid(1, 4), "主表行一次性写 TbBalance\n（全部 sheet 处理完后，pipeline.py:690-699）", max_w=235)
    d.node("ld", *grid(1, 5), "序时账 dedup_rows：键 = (voucher_date, voucher_no,\nentry_seq)，保留首条、维持出现顺序", max_w=235)
    d.node("note", *grid(3, 5), "sheet 合并策略：auto（按 table_type+置信 ≥60 字段\n签名聚类）/ by_month（「N月」名归组）/ manual", shape="note", max_w=225)
    d.node("e", *grid(1, 6), "结束", shape="end")
    for a, b in [("s", "l1"), ("l1", "l2"), ("l2", "l3"), ("l3", "w"),
                 ("w", "ld"), ("ld", "e")]:
        d.edge(a, b)
    return d


def d37_writer():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（bulk_write_staged 派发器）")
    d.node("big", *grid(1, 1), "行数 ≥ 10000？", shape="decision")
    d.node("copy", *grid(3, 1), "PG COPY：asyncpg copy_records_to_table\n（timeout 300s；JSONB 列 json 编码；注入 created_at/updated_at）", max_w=250)
    d.node("ok", *grid(3, 2), "COPY 成功 → 完成", shape="end")
    d.node("ins", *grid(1, 2), "INSERT 分批（1000 行/批；work_mem 128MB；\n按模型列过滤行字段；注入公共列与\ncompany/currency/tenant 兜底）", max_w=245)
    d.node("fall", *grid(3, 3), "COPY 异常 → 自动降级 INSERT 整批重写\n（warning 日志）", max_w=225)
    d.node("done", *grid(1, 4), "提交事务 → 完成", shape="end")
    d.node("note", *grid(3, 4), "raw_extra：已映射列剔除，剩余非空列保存；\n超 8192 字节按表头顺序截断 → EXTRA_TRUNCATED；\n多对一映射多余值存 _discarded_mappings", shape="note", max_w=235)
    d.edge("s", "big")
    d.edge("big", "copy", route="r", label="是")
    d.edge("big", "ins", label="否")
    d.edge("copy", "ok", label="成功")
    d.edge("copy", "fall", label="异常")
    d.edge("fall", "ins", route="ld")
    d.edge("ins", "done")
    return d


ALL_A = {
    "d00_legend": (d00_legend, "图例"),
    "d01_overview": (d01_overview, "总体数据流总览（业务级）"),
    "d12_pipeline_main": (d12_pipeline_main, "execute_pipeline 主流程"),
    "d13_chunk_control": (d13_chunk_control, "批循环与运行时控制"),
    "d14_state_recover": (d14_state_recover, "Job/Attempt 状态机与恢复"),
    "d21_file_detect": (d21_file_detect, "文件检测与识别收尾"),
    "d22_header": (d22_header, "表头行判定与合并表头"),
    "d23_sheet_score": (d23_sheet_score, "sheet 类型三级打分"),
    "d24_column_match": (d24_column_match, "列识别与用户确认"),
    "d25_year": (d25_year, "年度识别"),
    "d31_fields": (d31_fields, "字段级转换"),
    "d32_balance_two_step": (d32_balance_two_step, "余额方向两步换算"),
    "d33_direction": (d33_direction, "科目类别与方向判定"),
    "d34_entry_direction": (d34_entry_direction, "序时账分录方向"),
    "d35_aux": (d35_aux, "辅助核算解析"),
    "d36_dedup": (d36_dedup, "三层去重"),
    "d37_writer": (d37_writer, "批量写库路径"),
}

if __name__ == "__main__":
    for name, (fn, _label) in ALL_A.items():
        size = fn().save(os.path.join(OUT, name + ".png"))
        print(name, size)
