# -*- coding: utf-8 -*-
"""技术版·函数级流程图（26 张）：每个核心函数一张图。全部依据源码规格书绘制。"""
import os
from fc_engine import Diagram, grid

OUT = r"D:\java\GT_plan\flowcharts_v2"
os.makedirs(OUT, exist_ok=True)

# ═══ 执行链 ═══


def f01_run_forever():
    d = Diagram()
    d.node("s", *grid(1, 0), "run_forever（import_job_runner.py:264-318）", max_w=225)
    d.node("hb", *grid(1, 1), "write_heartbeat(\"import_worker\")\n写心跳（供超时判定）")
    d.node("rec", *grid(1, 2), "recover_jobs 每轮巡检\n（超时 / stale / 中断恢复，见 f02）", max_w=220)
    d.node("pick", *grid(1, 3), "run_worker_once：捞取 queued 任务\n（批量 ≤ LEDGER_IMPORT_WORKER_BATCH_SIZE=3）", max_w=235)
    d.node("enq", *grid(1, 4), "逐任务 enqueue 触发执行\n（不等 30s 轮询）")
    d.node("d1", *grid(1, 5), "继续运行？", shape="decision")
    d.node("e", *grid(1, 6), "退出", shape="end")
    d.node("note", *grid(3, 3), "轮询间隔 30s（config.py:142-143）；\n进程内模式由 startup_registry 同样起 run_forever", shape="note", max_w=225)
    d.edge("s", "hb"); d.edge("hb", "rec"); d.edge("rec", "pick")
    d.edge("pick", "enq"); d.edge("enq", "d1")
    d.edge("d1", "hb", route="bypass", rx=590, label="是")
    d.edge("d1", "e", label="否")
    return d


def f02_recover_jobs():
    d = Diagram()
    d.node("s", *grid(1, 0), "recover_jobs（runner:101-261）", shape="start", max_w=205)
    d.node("t", *grid(1, 1), "① check_timed_out：心跳滞后 > job.timeout_seconds\n→ timed_out（本进程活跃 task 保护）", max_w=245)
    d.node("st", *grid(1, 2), "② running 类 stale：cutoff = DB now − 120 分钟\n（无心跳且超期 / 心跳过期 / 从未启动的僵尸）\n→ interrupted", max_w=250)
    d.node("rc", *grid(1, 3), "③ interrupted → decide_recovery（只读 attempt）：\nactivated → resume_finish；sealed + 五证据一致 →\nactivation_only；其余 → rebuild；判定异常 → rebuild", max_w=255)
    d.node("pq", *grid(1, 4), "④ pending → queued")
    d.node("orphan", *grid(1, 5), "⑤ canceled 遗留 staged 孤儿清理")
    d.node("enq", *grid(1, 6), "⑥ enqueue 全部 queued + pending")
    d.node("e", *grid(1, 7), "结束", shape="end")
    d.node("note", *grid(3, 3), "phase 路由表仅用于手动 /resume 与 takeover；\n自动恢复判定不读 current_phase", shape="note", max_w=225)
    for a, b in [("s", "t"), ("t", "st"), ("st", "rc"), ("rc", "pq"),
                 ("pq", "orphan"), ("orphan", "enq"), ("enq", "e")]:
        d.edge(a, b)
    return d


def f03_execute():
    d = Diagram()
    d.node("s", *grid(1, 0), "_execute(job)（runner:382-426）", shape="start", max_w=195)
    d.node("g", *grid(1, 1), "项目活跃作业守卫：active_project_job_exists\n→ 有则跳过本轮", max_w=225)
    d.node("d1", *grid(1, 2), "GLOBAL_CONCURRENCY.try_acquire\n拿到全局槽？", shape="decision", max_w=225)
    d.node("skip", *grid(3, 2), "本轮跳过（INCR 后 >上限立即 DECR 回滚；\nRedis 故障降级进程内锁）", max_w=220)
    d.node("claim", *grid(1, 3), "claim_queued_job：CAS queued → running\n（svc:163-187）", max_w=215)
    d.node("v2", *grid(1, 4), "is_enabled(\"ledger_import_v2\", project)？", shape="decision", max_w=230)
    d.node("new", *grid(0, 5), "v2：_execute_v2 → execute_pipeline", max_w=185)
    d.node("old", *grid(2, 5), "v1：smart_import_streaming（旧引擎）", max_w=205)
    d.node("rel", *grid(1, 6), "finally：release 全局槽\n（claim 失败 / 异常同样释放）", max_w=205)
    d.node("e", *grid(1, 7), "结束", shape="end")
    d.edge("s", "g"); d.edge("g", "d1")
    d.edge("d1", "skip", route="r", label="没拿到")
    d.edge("d1", "claim", label="拿到")
    d.edge("claim", "v2")
    d.edge("v2", "new", route="ld", label="开")
    d.edge("v2", "old", route="rd", label="关")
    d.edge("new", "rel", route="dr"); d.edge("old", "rel", route="dl")
    d.edge("rel", "e")
    return d


def f05_detect():
    d = Diagram()
    d.node("s", *grid(1, 0), "detect_from_paths（orchestrator.py:95-149）", max_w=230)
    d.node("pool", *grid(1, 1), "ThreadPoolExecutor 逐文件 detect_file\n（max_workers = min(4, 文件数)）", max_w=225)
    d.node("fin", *grid(1, 2), "_finalize_detection（:152-231）", max_w=205)
    d.node("idn", *grid(1, 3), "逐 sheet identify → adapter hint\n（S7 起不再自动 detect_best）", max_w=220)
    d.node("yr", *grid(1, 4), "detect_year（用户 year_override → 置信 100）")
    d.node("mrg", *grid(1, 5), "merge_sheets(strategy=\"auto\")\n按 table_type + 置信 ≥60 字段签名聚类", max_w=235)
    d.node("d1", *grid(1, 6), "缺必需表？（balance / ledger）", shape="decision")
    d.node("d2", *grid(1, 7), "任一 sheet confidence\n∈ {low, manual_required}？", shape="decision", max_w=220)
    d.node("out", *grid(1, 8), "产出 LedgerDetectionResult：upload_token、\nmerged_tables、missing_tables、scale_warnings", max_w=245)
    d.node("e", *grid(1, 9), "结束（纯计算，不写业务数据）", shape="end")
    d.node("n1", *grid(3, 6), "missing_tables 记录缺失\n（提交前拦截）", shape="note", max_w=185)
    d.node("n2", *grid(3, 7), "requires_manual_confirm = True\n（提交后需人工确认）", shape="note", max_w=205)
    d.edge("s", "pool"); d.edge("pool", "fin"); d.edge("fin", "idn")
    d.edge("idn", "yr"); d.edge("yr", "mrg"); d.edge("mrg", "d1")
    d.edge("d1", "out", route="od", label="不缺")
    d.edge("d1", "n1", route="r", label="缺")
    d.edge("n1", "out", route="dl")
    d.edge("d2", "n2", route="r", label="有")
    d.edge("d2", "out", label="没有")
    d.edge("n2", "out", route="dl")
    d.edge("out", "e")
    return d


def f06_submit():
    d = Diagram()
    d.node("s", *grid(1, 0), "ImportOrchestrator.submit\n（orchestrator.py:234-359）", max_w=215)
    d.node("d1", *grid(1, 1), "同 project+year 有活跃作业？\n（pending…activating 六态）", shape="decision", max_w=225)
    d.node("r1", *grid(3, 1), "ValueError → HTTP 409", max_w=160)
    d.node("e1", *grid(3, 2), "结束", shape="end")
    d.node("art", *grid(1, 2), "artifact 不存在 → 兜底新建（:309-323）")
    d.node("frz", *grid(1, 3), "freeze_append_options：\n增量选项冻结进 options[\"append\"]", max_w=225)
    d.node("d2", *grid(1, 4), "scale_warnings 且未 force_submit？", shape="decision", max_w=225)
    d.node("r2", *grid(3, 4), "HTTP 400 SCALE_WARNING_BLOCKED", max_w=205)
    d.node("job", *grid(1, 5), "创建 ImportJob(status=queued)\noptions = {upload_token, adapter_id,\nforce_activate, append, unit_confirmation?}", max_w=245)
    d.node("enq", *grid(1, 6), "立即 ImportJobRunner.enqueue(job_id)", max_w=210)
    d.node("e", *grid(1, 7), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "r1", route="r", label="有")
    d.edge("r1", "e1")
    d.edge("d1", "art", label="没有")
    d.edge("art", "frz"); d.edge("frz", "d2")
    d.edge("d2", "r2", route="r", label="有")
    d.edge("d2", "job", label="没有")
    d.edge("r2", "e", route="dl")
    d.edge("job", "enq"); d.edge("enq", "e")
    return d


def f07_detect_file():
    d = Diagram()
    d.node("s", *grid(1, 0), "detect_file(content, filename)\n（detector.py:264，永不抛异常）", max_w=230)
    d.node("d1", *grid(1, 1), "扩展名？", shape="decision")
    d.node("xl", *grid(0, 2), "xlsx/xlsm：read_only 解析；\n某 sheet 预览 ≥3 行且最大行宽 ≤2\n→ 判定合并单元格未展开 →\n清空后 read_only=False 重解析", max_w=235)
    d.node("cs", *grid(1, 2), "csv/tsv：编码四级探测\n（见 f08）；分隔符 Sniffer\n探测前 4096 字符，失败兜底逗号", max_w=225)
    d.node("zp", *grid(2, 2), "zip：递归对内部文件调 detect_file\n（.xls 内部也报 fatal 上浮；\n条目名 CP437→GBK 修复；\n条目失败 → CORRUPTED_FILE continue）", max_w=240)
    d.node("bad", *grid(3, 1), ".xls → XLS_NOT_SUPPORTED\n未知 → UNSUPPORTED_FILE_TYPE\n（file_type 无 unknown，回退 csv）", max_w=225)
    d.node("err", *grid(3, 3), "单 sheet 解析失败\n→ CORRUPTED_FILE", max_w=190)
    d.node("out", *grid(1, 3), "errors 全部收敛进 FileDetection.errors\n（含 fatal 标记），函数返回", max_w=225)
    d.node("e", *grid(1, 4), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "xl", route="ld", label="xlsx")
    d.edge("d1", "cs", label="csv/tsv")
    d.edge("d1", "zp", route="rd", label="zip")
    d.edge("d1", "bad", route="r", label="xls/未知")
    d.edge("xl", "out", route="dr"); d.edge("cs", "out"); d.edge("zp", "out", route="dl")
    d.edge("bad", "out", route="dl")
    d.edge("err", "out", route="ld")
    d.edge("out", "e")
    return d


def f08_encoding():
    d = Diagram()
    d.node("s", *grid(1, 0), "detect_encoding（encoding_detector.py:66-121）", max_w=235)
    d.node("bom", *grid(1, 1), "① BOM 检查（置信 1.0）：\nutf-32-le → utf-32-be → utf-8-sig → utf-16-le/be\n（utf-32 必须先于 utf-16 判断）", max_w=245)
    d.node("d1", *grid(1, 2), "有 BOM？", shape="decision")
    d.node("try", *grid(1, 3), "② 试解码前 64KB（置信 0.85）：\nutf-8 → gb18030 → gbk → big5\n（gb18030 是 gbk 超集须在前）", max_w=240)
    d.node("d2", *grid(1, 4), "试解码成功？", shape="decision")
    d.node("chd", *grid(1, 5), "③ chardet 兜底：窗口 64KB；\nCJK 编码阈值 0.3 / 其他 0.7，采信才用", max_w=235)
    d.node("d3", *grid(1, 6), "chardet 置信达标？", shape="decision")
    d.node("lat", *grid(1, 7), "④ latin1 兜底（置信 0.3，永不失败）", max_w=215)
    d.node("e", *grid(1, 8), "返回 (编码, 置信度)\n置信 <0.5 建议前端提示确认", shape="end")
    d.edge("s", "bom"); d.edge("bom", "d1")
    d.edge("d1", "e", route="od", label="有")
    d.edge("d1", "try", label="无")
    d.edge("try", "d2"); d.edge("d2", "e", route="od", label="成功")
    d.edge("d2", "chd", label="失败")
    d.edge("chd", "d3"); d.edge("d3", "e", route="od", label="达标")
    d.edge("d3", "lat", label="不达标")
    d.edge("lat", "e")
    return d


def f11_match_header():
    d = Diagram()
    d.node("s", *grid(1, 0), "_match_header(header)\n（identifier.py:430-488）", max_w=210)
    d.node("d1", *grid(1, 1), "含「.」合并表头？", shape="decision")
    d.node("mh", *grid(0, 2), "_match_merged_header：group/sub\n先精确后归一化查 _MERGED_HEADER_MAPPING\n→ _default 兜底，置信 95", max_w=225)
    d.node("ex", *grid(1, 3), "归一化后查反查表精确匹配\n（置信 95，source=header_exact）", max_w=225)
    d.node("d2", *grid(1, 4), "命中？", shape="decision")
    d.node("fz", *grid(1, 5), "子串双向包含取最长别名\n（别名 len ≥3，置信 70）", max_w=225)
    d.node("d3", *grid(1, 6), "命中？", shape="decision")
    d.node("lv", *grid(1, 7), "Levenshtein 距离 1→2 逐级全别名扫描\n（归一化 len ≥4 且别名 ≥4，先近后远，\n置信 70）", max_w=240)
    d.node("none", *grid(3, 7), "返回 None → extra 列", max_w=165)
    d.node("e", *grid(1, 8), "返回 (standard_field, 置信, source)", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "mh", route="ld", label="是")
    d.edge("d1", "ex", label="否")
    d.edge("mh", "e", route="dr")
    d.edge("ex", "d2"); d.edge("d2", "e", route="od", label="命中")
    d.edge("d2", "fz", label="未命中")
    d.edge("fz", "d3"); d.edge("d3", "e", route="od", label="命中")
    d.edge("d3", "lv", label="未命中")
    d.edge("lv", "none", route="r", label="全未命中")
    d.edge("none", "e", route="dl")
    return d


# ═══ 转换 ═══


def f13_balance_rows():
    d = Diagram()
    d.node("s", *grid(1, 0), "convert_balance_rows\n（converter.py:405-592）", max_w=205)
    d.node("grp", *grid(1, 1), "按 (company_code, account_code) 分组，\n每组产出 1 条主表行", max_w=225)
    d.node("br", *grid(1, 2), "期初 / 期末各按三分支换算：\nA 借贷分列 net=借−贷（单借→借/单贷→贷/\n双正→看净额/双零→借）；B 净额+方向列\n（贷 token −|额|，借 token +|额|，未知→原值）；\nC 全缺 → NULL", max_w=260)
    d.node("mv", *grid(1, 3), "发生额 = _first_decimal(本年累计借, 本期借)\n（本年累计优先、本期兜底，0 算有值）", max_w=235)
    d.node("aux", *grid(1, 4), "辅助维度拆分：每个 aux_type 非空维度\n产出一条 aux 行（复制 base_row + 原串）；\nbase_row 记入 aux_base_rows", max_w=240)
    d.node("d1", *grid(1, 5), "组内有真实汇总行？", shape="decision")
    d.node("use", *grid(0, 6), "用它，丢弃 aux 行的主表重复写入", max_w=195)
    d.node("agg", *grid(2, 6), "只有明细 → _aggregate_aux_to_summary\n聚合虚拟行（_aggregated_from_aux=true）", max_w=225)
    d.node("multi", *grid(1, 7), "多类型视图去重：≥2 辅助类型且四度量\n汇总相等（容差 0.01）→ 只取行数最多者", max_w=240)
    d.node("e", *grid(1, 8), "输出（进入 _finalize_balance_sign，见 f14）", shape="end")
    d.edge("s", "grp"); d.edge("grp", "br"); d.edge("br", "mv")
    d.edge("mv", "aux"); d.edge("aux", "d1")
    d.edge("d1", "use", route="ld", label="有")
    d.edge("d1", "agg", route="rd", label="没有")
    d.edge("use", "multi", route="dr"); d.edge("agg", "multi", route="dl")
    d.edge("multi", "e")
    return d


def f14_sign_convention():
    d = Diagram()
    d.node("s", *grid(1, 0), "_apply_sign_convention\n（converter.py:206-282，逐主表/辅助行）", max_w=225)
    d.node("cat", *grid(1, 1), "cat_dir = resolve_account_direction(code, name)\n（备抵正则 → 库存股 → 类别推断）", max_w=230)
    d.node("d1", *grid(1, 2), "源文件方向存在？", shape="decision")
    d.node("src", *grid(0, 3), "dir = 源方向\n来源标 mode / \"source_data\"", max_w=190)
    d.node("catf", *grid(1, 3), "dir = 类别推断方向\n来源标 category_source", max_w=190)
    d.node("store", *grid(1, 4), "存储值 = dir 为借 ? 净额 : −净额\n（贷方类存正数）", max_w=210)
    d.node("act", *grid(1, 5), "实际方向 = 存储值 ≥0 ? dir : 相反方向", max_w=215)
    d.node("d2", *grid(1, 6), "存储值 < 0？", shape="decision")
    d.node("anom", *grid(3, 6), "保留负号不翻正；\nsign_anomaly_flags = {normal_direction, conflicts:[…]}行内记录", max_w=225)
    d.node("w", *grid(1, 7), "写 {period}_balance、{period}_direction、\n{period}_direction_source；\nsign_convention_version = v2_category_natural_positive", max_w=245)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "cat"); d.edge("cat", "d1")
    d.edge("d1", "src", route="ld", label="有")
    d.edge("d1", "catf", route="d", label="无")
    d.edge("src", "store", route="dr"); d.edge("catf", "store")
    d.edge("store", "act"); d.edge("act", "d2")
    d.edge("d2", "anom", route="r", label="是")
    d.edge("d2", "w", label="否")
    d.edge("anom", "w", route="dl")
    d.edge("w", "e")
    return d


def f18_raw_extra():
    d = Diagram()
    d.node("s", *grid(1, 0), "build_raw_extra\n（writer.py:31-103）", shape="start", max_w=185)
    d.node("loop", *grid(1, 1), "遍历原始表头列")
    d.node("d1", *grid(1, 2), "列已映射到 standard_field？", shape="decision")
    d.node("drop", *grid(3, 2), "剔除", max_w=110)
    d.node("d2", *grid(1, 3), "值非空？", shape="decision")
    d.node("keep", *grid(0, 4), "存 {原表头: 原值}", max_w=150)
    d.node("d3", *grid(1, 5), "全部为空 / 无未映射列？", shape="decision")
    d.node("n", *grid(0, 6), "返回 None（存 NULL 不存 {}）", max_w=185)
    d.node("size", *grid(1, 6), "按表头顺序累计字节数（起始 2 即 \"{}\"；\n每列估 len(json)-2，+1 逗号）", max_w=245)
    d.node("d4", *grid(1, 7), "超过 8192 字节？", shape="decision")
    d.node("trunc", *grid(3, 7), "停止：EXTRA_TRUNCATED warning\n（消息含保留前 N 列、丢弃 M 列）", max_w=215)
    d.node("e", *grid(1, 8), "结束（多对一映射多余值另存\n_discarded_mappings）", shape="end", max_w=225)
    d.edge("s", "loop"); d.edge("loop", "d1")
    d.edge("d1", "drop", route="r", label="已映射")
    d.edge("d1", "d2", label="未映射")
    d.edge("d2", "keep", route="ld", label="非空")
    d.edge("d2", "d3", label="空")
    d.edge("d3", "n", route="ld", label="是")
    d.edge("d3", "size", label="否")
    d.edge("size", "d4"); d.edge("d4", "trunc", route="r", label="超限")
    d.edge("d4", "e", label="未超")
    d.edge("trunc", "e", route="dl")
    return d


# ═══ 校验与激活 ═══


def f20_validate_l2():
    d = Diagram()
    d.node("s", *grid(1, 0), "validate_l2（validator.py:491-712，查库聚合）\n★ 全库零调用，线上不执行", max_w=235)
    d.node("r1", *grid(1, 1), "① BALANCE_UNBALANCED：Σ借 vs Σ贷\n（dataset 维度），|差| > 0.01 → blocking\n附 sample_voucher_ids（单凭证差降序前 10）", max_w=250)
    d.node("r2", *grid(1, 2), "② L2_LEDGER_YEAR_OUT_OF_RANGE：凭证日期\n越出 [year-01-01, year-12-31] 计数 >0 → blocking\n样本按日期升序前 10；★ 不可 force 跳过", max_w=250)
    d.node("d1", *grid(1, 3), "导入过科目表？（account_chart 计数 > 0）", shape="decision", max_w=235)
    d.node("r3", *grid(0, 4), "③ ACCOUNT_NOT_IN_CHART：主表科目\nLEFT JOIN account_chart 取缺失 DISTINCT\n→ blocking（样本前 10）", max_w=220)
    d.node("e", *grid(1, 5), "返回 findings", shape="end")
    d.node("note", *grid(3, 4), "三条默认 blocking=True；除年度越界外\n均可 force", shape="note", max_w=195)
    d.edge("s", "r1"); d.edge("r1", "r2"); d.edge("r2", "d1")
    d.edge("d1", "r3", route="ld", label="是")
    d.edge("d1", "e", route="d", label="否（跳过③）")
    d.edge("r3", "e", route="dr")
    return d


def f21_validate_l3():
    d = Diagram()
    d.node("s", *grid(1, 0), "validate_l3（validator.py:720-1026，跨表）\n★ 全库零调用，线上不执行", max_w=235)
    d.node("j", *grid(1, 1), "tb_balance 逐科目 LEFT JOIN tb_ledger\n聚合（sum_debit / sum_credit）")
    d.node("d1", *grid(1, 2), "v2 口径且 closing_direction = credit？", shape="decision", max_w=230)
    d.node("n1", *grid(0, 3), "净发生额 = Σ贷 − Σ借", max_w=165)
    d.node("n2", *grid(1, 3), "否则 = Σ借 − Σ贷", max_w=155)
    d.node("tol", *grid(1, 4), "expected = 期初 + 净发生额；\n容差 = min(1 + 量级×0.00001, 100)\n量级 = max(|期初|, |期末|, |Σ借|, |Σ贷|, 1)", max_w=250)
    d.node("d2", *grid(1, 5), "diff > 容差？", shape="decision")
    d.node("mm", *grid(3, 5), "BALANCE_LEDGER_MISMATCH（blocking）：\nexplanation 取 diff 最大科目 + diff_breakdown 四条；\ndrill_down = tb_ledger 前 3 凭证", max_w=245)
    d.node("aux", *grid(1, 6), "AUX_ACCOUNT_MISMATCH：辅助表有而主表无科目\n（余额 ∪ 明细两方向），warning + drill_down", max_w=245)
    d.node("e", *grid(1, 7), "返回 findings", shape="end")
    d.edge("s", "j"); d.edge("j", "d1")
    d.edge("d1", "n1", route="ld", label="是")
    d.edge("d1", "n2", route="d", label="否")
    d.edge("n1", "tol", route="dr"); d.edge("n2", "tol")
    d.edge("tol", "d2")
    d.edge("d2", "mm", route="r", label="超")
    d.edge("d2", "aux", label="未超")
    d.edge("mm", "aux", route="dl")
    d.edge("aux", "e")
    return d


def f24_gate2():
    d = Diagram()
    d.node("s", *grid(1, 0), "ActivationGate.evaluate\n（import_validation_service.py:240-288，第二套门禁）", max_w=245)
    d.node("cnt", *grid(1, 1), "统计 severity 计数：fatal / error / warning / info")
    d.node("d1", *grid(1, 2), "fatal > 0？", shape="decision")
    d.node("r1", *grid(3, 2), "恒拒绝（force 无效）", max_w=165)
    d.node("d2", *grid(1, 3), "存在 error？", shape="decision")
    d.node("r2", *grid(0, 4), "allowed = force", max_w=140)
    d.node("ok", *grid(1, 4), "allowed = True", max_w=140)
    d.node("out", *grid(1, 5), "返回 {allowed, blocking_findings,\nsummary, force_applied}", max_w=225)
    d.node("e", *grid(1, 6), "结束（调用方：append_stage / 旧引擎）", shape="end")
    d.edge("s", "cnt"); d.edge("cnt", "d1")
    d.edge("d1", "r1", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "r2", route="ld", label="是")
    d.edge("d2", "ok", label="否")
    d.edge("r1", "out", route="dl"); d.edge("r2", "out", route="dr")
    d.edge("ok", "out")
    d.edge("out", "e")
    return d


def f25_bizval():
    d = Diagram()
    d.node("s", *grid(1, 0), "run_dataset_business_validation\n（import_validation_service.py:314-401，DB 版）", max_w=245)
    d.node("bv1", *grid(1, 1), "BV-01 借贷平衡：按凭证 GROUP BY +\nHAVING |Σ借−Σ贷| > 0.01（LIMIT 20 样本）\n→ severity=error（blocking）", max_w=245)
    d.node("bv4", *grid(1, 2), "BV-04 期初期末勾稽：\n|期初 + 借 − 贷 − 期末| > 0.01（LIMIT 20）\n→ warning", max_w=235)
    d.node("gate", *grid(1, 3), "ImportValidationService.evaluate_activation\n（第二套门禁，见 f24）", max_w=225)
    d.node("e", *grid(1, 4), "结束", shape="end")
    d.node("note", *grid(3, 2), "★ 两处 WHERE is_deleted == true，\n与写入 false 矛盾 → 恒 0 行，疑似失效\n（:337、:372；调用点仅 append 增量合并 + 旧引擎）", shape="note", max_w=240)
    d.edge("s", "bv1"); d.edge("bv1", "bv4"); d.edge("bv4", "gate"); d.edge("gate", "e")
    return d


# ═══ 试算表 / 映射 / 质检 ═══


def f30_summary_adj():
    d = Diagram()
    d.node("s", *grid(1, 0), "get_summary_with_adjustments\n（trial_balance_service.py:753-974，试算平衡表行级视图）", max_w=250)
    d.node("src", *grid(1, 1), "adj_net_batch：approved、排除 workpaper、\n排除已终处理组；每科目 6 键\n（aje/rje 借贷原始 + 方向归一净额）", max_w=245)
    d.node("d1", *grid(1, 2), "行配了主公式 formula？", shape="decision")
    d.node("pa", *grid(0, 3), "路径 A：未审 = 公式结果；aje/rje_formula\n配了 → 公式净额为准（异常 fail-open 退默认）；\n展示列：净额>0 借方 / <0 贷方；\n审定 = 未审 + 净额 + wp（必须归一净额）", max_w=255)
    d.node("pb", *grid(2, 3), "路径 B：is_total 无公式 →\n向前汇总子行六列 + audited", max_w=215)
    d.node("pc", *grid(1, 4), "路径 C：无公式非合计 →\nunadj = Σ account_sign × unadj_map；\n调整列默认 = 每科目先乘 account_sign\n再取方向归一净额（两维度正交）", max_w=250)
    d.node("warn", *grid(1, 5), "行公式 unadj = 0 → 向前累加子行兜底\n（至 is_category / is_total 边界）", max_w=230)
    d.node("out", *grid(1, 6), "输出 row_values（供 ROW/SUM_ROW 引用）；\n六列与 audited 为 0 时输出 None", max_w=235)
    d.node("e", *grid(1, 7), "结束（report_config 无数据 → 降级 _get_summary_from_mapping，同口径）", shape="end", max_w=260)
    d.edge("s", "src"); d.edge("src", "d1")
    d.edge("d1", "pa", route="ld", label="有")
    d.edge("d1", "pc", label="无")
    d.edge("d1", "pb", route="rd", label="is_total")
    d.edge("pa", "warn", route="dr"); d.edge("pc", "warn"); d.edge("pb", "warn", route="dl")
    d.edge("warn", "out"); d.edge("out", "e")
    return d


def f32_report_balance():
    d = Diagram()
    d.node("s", *grid(1, 0), "_check_report_balance\n（data_quality_service.py:299-402）", max_w=225)
    d.node("code", *grid(1, 1), "首选 row_code 精确：资产总计候选\nBS-039/BS-021；负债权益总计候选\nBS-099/BS-057（金额 DESC LIMIT 1）", max_w=245)
    d.node("d1", *grid(1, 2), "两值都取到？", shape="decision")
    d.node("cmp", *grid(1, 3), "|资产 − 负债权益| ≤ 1 → passed\n否则 blocking", max_w=200)
    d.node("fb", *grid(3, 2), "fallback row_name 模糊：六组关键词\n（资产合计/负债合计/所有者权益合计…）\n无行 → warning「报表未生成」", max_w=235)
    d.node("cls", *grid(1, 4), "归类：含「资产总计」或「资产合计」且不含\n「流动/负债」→ asset_total；含「负债和(所有者|股东)\n权益」→ liability_equity_total", max_w=250)
    d.node("d2", *grid(1, 5), "两合计均为 0？", shape="decision")
    d.node("w0", *grid(3, 5), "warning「可能报表未生成」", max_w=185)
    d.node("cmp2", *grid(1, 6), "diff ≤ 1 → passed / 否则 blocking", max_w=200)
    d.node("e", *grid(1, 7), "结束（服务纯只读，不落库）", shape="end")
    d.edge("s", "code"); d.edge("code", "d1")
    d.edge("d1", "cmp", route="ld", label="都取到")
    d.edge("d1", "fb", route="r", label="没有")
    d.edge("cmp", "e", route="dr")
    d.edge("fb", "cls", route="dl")
    d.edge("cls", "d2"); d.edge("d2", "w0", route="r", label="是")
    d.edge("d2", "cmp2", label="否")
    d.edge("w0", "e", route="dl"); d.edge("cmp2", "e")
    return d


def f33_materiality():
    d = Diagram()
    d.node("s", *grid(1, 0), "materiality_service.calculate\n（materiality_service.py:66-151）", max_w=225)
    d.node("f", *grid(1, 1), "整体 = 基准金额 × 整体百分比 / 100\n实际执行 = 整体 × 执行比例 / 100\n明显微小 = 整体 × 微小比例 / 100", max_w=235)
    d.node("q", *grid(1, 2), "全部 Decimal quantize 0.01\n（默认 ROUND_HALF_EVEN）", max_w=215)
    d.node("d1", *grid(1, 3), "已有现行记录？（project+year+未删）", shape="decision", max_w=230)
    d.node("upd", *grid(0, 4), "原位更新 8 字段，并重置覆盖标记\n（is_override=False、override_reason=None）", max_w=225)
    d.node("ins", *grid(1, 4), "新建记录", max_w=130)
    d.node("his", *grid(1, 5), "旧值快照 8 字段对比新值，差异项以 {old,new}\n追加进 notes 尾部 __HISTORY__ 后的 JSON 数组", max_w=245)
    d.node("e", *grid(1, 6), "返回 MaterialityResult", shape="end")
    d.edge("s", "f"); d.edge("f", "q"); d.edge("q", "d1")
    d.edge("d1", "upd", route="ld", label="有")
    d.edge("d1", "ins", label="无")
    d.edge("upd", "his", route="dr"); d.edge("ins", "his")
    d.edge("his", "e")
    return d


# ═══ 报表 ═══


def f35_gen_report():
    d = Diagram()
    d.node("s", *grid(1, 0), "_generate_report(report_type)\n（report_engine.py:1497-1709）", max_w=225)
    d.node("p", *grid(1, 1), "建 ReportFormulaParser；mode='unadjusted' →\nparser._use_unadjusted=True；缺省自建 PriorPeriodResolver", max_w=245)
    d.node("ex", *grid(1, 2), "读库已有行（project+year+report_type+未删）", max_w=230)
    d.node("loop", *grid(1, 3), "按 order_within_type 逐行（拓扑位置优先，\n退回行号序）", max_w=225)
    d.node("calc", *grid(1, 4), "compute_row(strict=True, on_technical_failure=\n先写 attempt 再原样上抛)", max_w=225)
    d.node("prior", *grid(1, 5), "prior_amount（异常吞掉 → prior=None 留空）")
    d.node("acnr", *grid(1, 6), "ROW 引用经 ACNR resolve_ref 规范化\n（fail-open；miss 记悬空告警）", max_w=225)
    d.node("w", *grid(1, 7), "write_row 落库 + prior_period_amount\n+ summary.record + debug/failed 收集", max_w=225)
    d.node("e", *grid(1, 8), "flush → 按 row_number 重排 → coverage 统计", shape="end")
    for a, b in [("s", "p"), ("p", "ex"), ("ex", "loop"), ("loop", "calc"),
                 ("calc", "prior"), ("prior", "acnr"), ("acnr", "w"), ("w", "e")]:
        d.edge(a, b)
    return d


def f37_eval_formula():
    d = Diagram()
    d.node("s", *grid(1, 0), "evaluate_formula_result（L2 包装）\n（report_engine.py:937-1098）", max_w=225)
    d.node("ast", *grid(1, 1), "AST 识别引用（arity / 预算校验）；\n报表域 PREV/AUX 解析即报错", max_w=225)
    d.node("mat", *grid(1, 2), "逐引用物化真实来源（同引用 loaded 缓存键\n(名称, *参数)）", max_w=225)
    d.node("d1", *grid(1, 3), "IF？", shape="decision")
    d.node("lazy", *grid(0, 4), "惰性：只物化被选中分支", max_w=170)
    d.node("math", *grid(2, 4), "ABS/ROUND/MAX/MIN：参数递归物化", max_w=195)
    d.node("sub", *grid(1, 5), "引用替换为 ASTNumber → L1 execute 纯求值", max_w=225)
    d.node("st", *grid(1, 6), "state 分类：含「解析失败」→ damaged；\nblocked / not_ready / error；成功 → ok", max_w=235)
    d.node("e", *grid(1, 7), "返回 FormulaResult", shape="end")
    d.edge("s", "ast"); d.edge("ast", "mat"); d.edge("mat", "d1")
    d.edge("d1", "lazy", route="ld", label="是")
    d.edge("d1", "math", route="rd", label="否")
    d.edge("lazy", "sub", route="dr"); d.edge("math", "sub", route="dl")
    d.edge("sub", "st"); d.edge("st", "e")
    return d


def f38_resolve_tb():
    d = Diagram()
    d.node("s", *grid(1, 0), "_resolve_tb / _resolve_sum_tb\n（report_engine.py:644-733）", max_w=215)
    d.node("d1", *grid(1, 1), "列名已注册？", shape="decision")
    d.node("err", *grid(3, 1), "FormulaBusinessError：\n「TB：列名「X」未注册」（不回退期末）", max_w=215)
    d.node("wide", *grid(1, 2), "宽集合：standard_account_code LIKE '码%'\n（本级 + 全部后代）", max_w=215)
    d.node("leaf", *grid(1, 3), "仅累加叶子行（tb_leaf_codes；\n父子金额差 >0.005 追加告警）", max_w=225)
    d.node("d2", *grid(1, 4), "发生额列（本期借方/贷方）？", shape="decision", max_w=220)
    d.node("agg", *grid(0, 5), "四表 aggregate_occurrence：\nactive 余额表 + AccountMapping 归集 + 叶子筛选", max_w=225)
    d.node("tb", *grid(1, 5), "试算表列：audited / unadjusted / opening；\n「本期发生额」= 本期 − 期初", max_w=225)
    d.node("sumtb", *grid(1, 6), "SUM_TB：code ≥ start AND (≤ end OR LIKE 'end%')\n→ 同样叶子过滤后求和", max_w=235)
    d.node("e", *grid(1, 7), "返回数值", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "err", route="r", label="未注册")
    d.edge("d1", "wide", label="已注册")
    d.edge("wide", "leaf"); d.edge("leaf", "d2")
    d.edge("d2", "agg", route="ld", label="是")
    d.edge("d2", "tb", label="否")
    d.edge("agg", "sumtb", route="dr"); d.edge("tb", "sumtb")
    d.edge("sumtb", "e")
    return d


def f39_adj():
    d = Diagram()
    d.node("s", *grid(1, 0), "_handle_adj('科目','类型')\n（formula_engine.py:846-881 + loader :823-881）", max_w=235)
    d.node("norm", *grid(1, 1), "类型归一 normalize_adj_type：aje/aje_net/审计调整\n→ aje；rje/重分类 → rje；aje_dr/aje_cr 类\n归一失败 → strict 报 FormulaBusinessError", max_w=245)
    d.node("get", *grid(1, 2), "取 ctx.adj_data[科目][\"{type}_net\"]\n（实时汇总：approved、排除 workpaper 来源）", max_w=235)
    d.node("d1", *grid(1, 3), "取数失败？", shape="decision")
    d.node("strict", *grid(3, 3), "strict → 重抛错误", max_w=145)
    d.node("open", *grid(3, 4), "非 strict → fail-open：ADJ = 0 + warning", max_w=205)
    d.node("ok", *grid(1, 5), "返回净额（★ 与 TB 快照列口径不同，可不等）", max_w=235)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "norm"); d.edge("norm", "get"); d.edge("get", "d1")
    d.edge("d1", "strict", route="r", label="strict")
    d.edge("d1", "open", route="d", label="非 strict")
    d.edge("strict", "e", route="dl"); d.edge("open", "ok", route="dl")
    d.edge("get", "ok"); d.edge("ok", "e")
    return d


def f41_tb_updated():
    d = Diagram()
    d.node("s", *grid(1, 0), "on_trial_balance_updated\n（report_engine.py:2639-…，事件增量重算）", max_w=235)
    d.node("d1", *grid(1, 1), "payload 缺 year 且项目无审计年度？", shape="decision", max_w=230)
    d.node("skip", *grid(3, 1), "warning 跳过", max_w=130)
    d.node("std", *grid(1, 2), "确定适用准则")
    d.node("det", *grid(1, 3), "增量探测受影响行集合\n（发布过零行重算日志；悬空引用计数告警）", max_w=230)
    d.node("calc", *grid(1, 4), "逐行重算受影响行（复用 compute_row）", max_w=215)
    d.node("w", *grid(1, 5), "写库 + 后续事件", max_w=165)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "skip", route="r", label="是")
    d.edge("d1", "std", label="否")
    d.edge("std", "det"); d.edge("det", "calc"); d.edge("calc", "w"); d.edge("w", "e")
    return d


def f42_audit_checks():
    d = Diagram()
    d.node("s", *grid(1, 0), "run_audit_checks（report_engine.py:2478-2552）", max_w=235)
    d.node("bal", *grid(1, 1), "先跑内置 check_balance 4 条真校验：\n① BS-039/021 vs BS-099/057\n② BS-070/044 + BS-091/056 = 总计\n③ 净利润跨表（informational 恒过）\n④ CFS-053/CF-042 vs BS-002", max_w=250)
    d.node("loop", *grid(1, 2), "遍历 [\"logic_check\", \"reasonability\"]\n加载 formula_category 匹配且公式非空的行；\n按 project+year+row_code 查实际值（未按 report_type 过滤）", max_w=255)
    d.node("d1", *grid(1, 3), "category？", shape="decision")
    d.node("rea", *grid(0, 4), "reasonability：\npassed = 值非空且 ≠0", max_w=175)
    d.node("log", *grid(2, 4), "logic_check：passed = True\n（:2544「简化处理」，diff 恒 '0'）", max_w=215)
    d.node("sum", *grid(1, 5), "汇总输出", max_w=130)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "bal"); d.edge("bal", "loop"); d.edge("loop", "d1")
    d.edge("d1", "rea", route="ld", label="reasonability")
    d.edge("d1", "log", route="rd", label="logic_check")
    d.edge("rea", "sum", route="dr"); d.edge("log", "sum", route="dl")
    d.edge("sum", "e")
    return d


def f43_publish():
    d = Diagram()
    d.node("s", *grid(1, 0), "publish_dataset_activated\n（dataset_service.py:495-523，事务提交后调用）", max_w=240)
    d.node("d1", *grid(1, 1), "有 _activation_outbox_id？", shape="decision")
    d.node("pub", *grid(1, 2), "新 session publish_one：成功 → published；\n失败 → failed + attempt_count+1 + last_error", max_w=240)
    d.node("replay", *grid(3, 2), "outbox_replay_worker 重放 pending/failed；\n超 max_attempts → EventOutboxDLQ", shape="note", max_w=225)
    d.node("direct", *grid(1, 3), "无 outbox id → event_bus.publish 直发\n（异常吞掉）", max_w=210)
    d.node("e", *grid(1, 4), "结束（发布失败不阻断导入）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "pub", label="有")
    d.edge("d1", "direct", route="rd", label="无")
    d.edge("pub", "e"); d.edge("direct", "e")
    return d


def f44_append():
    d = Diagram()
    d.node("s", *grid(1, 0), "prepare_staged_append\n（append_stage.py:32-102，pipeline.py:721-727）", max_w=245)
    d.node("d1", *grid(1, 1), "base_dataset_id 存在？", shape="decision")
    d.node("mg", *grid(0, 2), "merge_into_staged：继承基准未覆盖月份\n（进度 82%）；四表计数 = 合并后 actual_rows；\nmark_phase(append_merge_done)", max_w=235)
    d.node("opt", *grid(1, 2), "仅把 append options 记入 append_report", max_w=210)
    d.node("diff", *grid(1, 3), "build_and_store_voucher_diff 凭证差异报告\n（无条件生成；base 或 previous_dataset_id）", max_w=240)
    d.node("d2", *grid(1, 4), "增量合并（base 存在）？", shape="decision")
    d.node("bv", *grid(0, 5), "DB 业务校验 + 第二套门禁\n→ 未过：mark_failed + RuntimeError", max_w=215)
    d.node("e", *grid(1, 5), "结束（进入激活门）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "mg", route="ld", label="有")
    d.edge("d1", "opt", label="无")
    d.edge("mg", "diff", route="dr"); d.edge("opt", "diff")
    d.edge("diff", "d2")
    d.edge("d2", "bv", route="ld", label="是")
    d.edge("d2", "e", label="否")
    d.edge("bv", "e", route="dr")
    return d


ALL = {
    "f01_run_forever": (f01_run_forever, "run_forever"),
    "f02_recover_jobs": (f02_recover_jobs, "recover_jobs"),
    "f03_execute": (f03_execute, "_execute（领取与分流）"),
    "f05_detect": (f05_detect, "detect_from_paths/_finalize_detection"),
    "f06_submit": (f06_submit, "ImportOrchestrator.submit"),
    "f07_detect_file": (f07_detect_file, "detect_file"),
    "f08_encoding": (f08_encoding, "detect_encoding"),
    "f11_match_header": (f11_match_header, "_match_header"),
    "f13_balance_rows": (f13_balance_rows, "convert_balance_rows"),
    "f14_sign_convention": (f14_sign_convention, "_apply_sign_convention"),
    "f18_raw_extra": (f18_raw_extra, "build_raw_extra"),
    "f20_validate_l2": (f20_validate_l2, "validate_l2"),
    "f21_validate_l3": (f21_validate_l3, "validate_l3"),
    "f24_gate2": (f24_gate2, "ActivationGate.evaluate（第二套门禁）"),
    "f25_bizval": (f25_bizval, "run_dataset_business_validation"),
    "f30_summary_adj": (f30_summary_adj, "get_summary_with_adjustments"),
    "f32_report_balance": (f32_report_balance, "_check_report_balance"),
    "f33_materiality": (f33_materiality, "materiality_service.calculate"),
    "f35_gen_report": (f35_gen_report, "_generate_report"),
    "f37_eval_formula": (f37_eval_formula, "evaluate_formula_result（L2）"),
    "f38_resolve_tb": (f38_resolve_tb, "_resolve_tb / _resolve_sum_tb"),
    "f39_adj": (f39_adj, "_handle_adj"),
    "f41_tb_updated": (f41_tb_updated, "on_trial_balance_updated"),
    "f42_audit_checks": (f42_audit_checks, "run_audit_checks"),
    "f43_publish": (f43_publish, "publish_dataset_activated"),
    "f44_append": (f44_append, "prepare_staged_append"),
}

if __name__ == "__main__":
    for name, (fn, _label) in ALL.items():
        size = fn().save(os.path.join(OUT, name + ".png"))
        print(name, size)
