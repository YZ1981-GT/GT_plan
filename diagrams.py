# -*- coding: utf-8 -*-
"""《数据处理分功能流程图》全部图示定义与渲染。
每章 = 业务级主干图 + 技术级细化图（个别章合并）。"""
import os
from fc_engine import Diagram, grid

OUT = r"D:\java\GT_plan\flowcharts"
os.makedirs(OUT, exist_ok=True)


def fig00_legend():
    d = Diagram()
    y = 90
    d.node("a", 100, y, "开始 / 结束", shape="start")
    d.node("b", 300, y, "处理步骤", shape="process")
    d.node("c", 520, y, "判断条件", shape="decision")
    d.node("d", 760, y, "输入 / 输出", shape="io")
    d.node("e", 990, y, "数据表 / 存储", shape="data")
    d.node("f", 1230, y, "技术细节说明（不出现在业务主流程中）", shape="note", max_w=170)
    return d


def fig01_overview():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("up", *grid(1, 1), "上传 Excel / CSV / ZIP 导入文件", shape="io")
    d.node("job", *grid(1, 2), "创建导入任务，后台 Worker 解析（图 1）")
    d.node("rec", *grid(1, 3), "sheet 类型识别、列映射（图 2、图 3）")
    d.node("conv", *grid(1, 4), "转换落库：余额表 / 序时账 / 辅助（图 4~6）")
    d.node("gate", *grid(1, 5), "校验与激活门\n通过？（图 7）", shape="decision")
    d.node("fail", *grid(3, 5), "数据集标记 failed\n删除数据行")
    d.node("e1", *grid(3, 6), "结束", shape="end")
    d.node("act", *grid(1, 6), "数据集激活：旧集 superseded → 新集 active")
    d.node("map", *grid(1, 7), "科目自动映射（图 8）")
    d.node("tb", *grid(1, 8), "试算表重算：未审数 → 调整 → 审定（图 9）")
    d.node("rp", *grid(1, 9), "报表生成（图 10）")
    d.node("qc", *grid(1, 10), "数据质检：资产 = 负债 + 所有者权益\n（容差 1 元）", max_w=210)
    d.node("e", *grid(1, 11), "结束", shape="end")
    for a, b in [("s", "up"), ("up", "job"), ("job", "rec"), ("rec", "conv"),
                 ("conv", "gate"), ("fail", "e1"), ("gate", "act"),
                 ("act", "map"), ("map", "tb"), ("tb", "rp"), ("rp", "qc"), ("qc", "e")]:
        d.edge(a, b)
    d.edge("gate", "fail", route="r", label="否")
    d.edge("gate", "act", label="是")
    return d


def fig11_pipeline_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("up", *grid(1, 1), "财务上传余额表 / 序时账等导入文件", shape="io")
    d.node("job", *grid(1, 2), "系统建后台任务排队执行；可随时取消（每 5 批检查一次）", max_w=235)
    d.node("parse", *grid(1, 3), "逐 sheet 解析、识别类型与列并转换")
    d.node("write", *grid(1, 4), "全部 sheet 完成，主表跨 sheet 去重后写入")
    d.node("gate", *grid(1, 5), "激活门校验通过？", shape="decision")
    d.node("fail", *grid(3, 5), "导入失败：提示原因\n数据不生效")
    d.node("ef", *grid(3, 6), "结束", shape="end")
    d.node("act", *grid(1, 6), "数据集生效，通知下游自动重算")
    d.node("down", *grid(1, 7), "科目映射 / 试算表 / 报表连锁更新")
    d.node("e", *grid(1, 8), "结束", shape="end")
    for a, b in [("s", "up"), ("up", "job"), ("job", "parse"), ("parse", "write"),
                 ("write", "gate"), ("fail", "ef"), ("act", "down"), ("down", "e")]:
        d.edge(a, b)
    d.edge("gate", "fail", route="r", label="否")
    d.edge("gate", "act", label="是")
    return d


def fig12_pipeline_tech():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（后台 Worker：import_job_runner._execute_v2）", max_w=250)
    d.node("det", *grid(1, 1), "detect_file_from_path 识别文件结构；zip 递归解包")
    d.node("stg", *grid(1, 2), "DatasetService.create_staged 建 staged 数据集\n（年度、金额单位写入 source_summary）", max_w=235)
    d.node("read", *grid(1, 3), "逐 sheet 流式读取：xlsx/xlsm 用 calamine 或\nopenpyxl；csv/tsv 按检测编码读", max_w=235)
    d.node("dec", *grid(1, 4), "sheet 类型？", shape="decision")
    d.node("imm", *grid(0, 5), "序时账 / 辅助明细：\n每批转换后立即写库")
    d.node("whole", *grid(2, 5), "余额表 / 辅助余额：整 sheet 读完后转换\n（要跨行去重）", max_w=235)
    d.node("xs", *grid(1, 6), "所有 sheet 处理完：主表行跨 sheet 去重后写入")
    d.node("gate", *grid(1, 7), "evaluate_activation 激活门评估")
    d.node("ok", *grid(1, 8), "校验通过？", shape="decision")
    d.node("act", *grid(1, 9), "activate_dataset 激活；发布\nLEDGER_DATASET_ACTIVATED", max_w=225)
    d.node("aux", *grid(1, 10), "重建辅助余额汇总")
    d.node("e", *grid(1, 11), "结束", shape="end")
    d.node("fail", *grid(3, 8), "数据集标 failed\n并删除数据行")
    d.node("ef", *grid(3, 9), "结束", shape="end")
    d.node("n1", *grid(3, 1), "内存占用 >80% 时：批 50000→10000 行\n并改用 openpyxl（pipeline.py:316-329）", shape="note", max_w=220)
    d.node("n2", *grid(3, 2), "写库：<10000 行用 INSERT（1000 行/批），\n否则 PG COPY；COPY 失败退回 INSERT（writer.py）", shape="note", max_w=225)
    d.node("n3", *grid(3, 3), "每批：列映射 → 未映射列放 raw_extra\n→ L1 校验（pipeline.py:565；每 5 批查取消）", shape="note", max_w=225)
    d.edge("s", "det"); d.edge("det", "stg"); d.edge("stg", "read")
    d.edge("read", "dec")
    d.edge("dec", "imm", route="ld"); d.edge("dec", "whole", route="rd")
    d.edge("imm", "xs", route="dr"); d.edge("whole", "xs", route="dl")
    d.edge("xs", "gate"); d.edge("gate", "ok")
    d.edge("ok", "fail", route="r", label="否")
    d.edge("fail", "ef")
    d.edge("ok", "act", label="是")
    d.edge("act", "aux"); d.edge("aux", "e")
    return d


def fig21_sheet_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("up", *grid(1, 1), "选择导入文件", shape="io")
    d.node("ext", *grid(1, 2), "扩展名合法？\n（xlsx/xlsm/csv/tsv/zip）", shape="decision")
    d.node("err", *grid(3, 2), "报错：.xls → XLS_NOT_SUPPORTED\n其他 → UNSUPPORTED_FILE_TYPE", max_w=225)
    d.node("ee", *grid(3, 3), "结束", shape="end")
    d.node("zip", *grid(1, 3), "zip 递归解包；识别只读每个 sheet 前 20 行")
    d.node("ident", *grid(1, 4), "识别 sheet 类型（余额表/序时账/\n辅助余额/辅助明细/科目表）", max_w=225)
    d.node("unk", *grid(1, 5), "类型 = unknown？", shape="decision")
    d.node("skip", *grid(3, 5), "跳过该 sheet，不落库")
    d.node("se", *grid(3, 6), "结束", shape="end")
    d.node("head", *grid(1, 6), "表头行判定与处理：上行 2~4 分组名 + 下行\n≥3 子列名 → 合成「组.子列」；科目编码、\n科目名称向下填充（合并单元格）", max_w=235)
    d.node("next", *grid(1, 7), "进入列识别与映射（图 3）")
    d.node("e", *grid(1, 8), "结束", shape="end")
    for a, b in [("s", "up"), ("up", "ext"), ("err", "ee"), ("zip", "ident"),
                 ("ident", "unk"), ("skip", "se"), ("unk", "head"),
                 ("head", "next"), ("next", "e")]:
        d.edge(a, b)
    d.edge("ext", "err", route="r", label="不合法")
    d.edge("ext", "zip", label="合法")
    d.edge("unk", "skip", route="r", label="是")
    d.edge("unk", "head", label="否")
    return d


def fig22_sheet_tech():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（identifier.identify 三级打分）", max_w=210)
    d.node("l1", *grid(1, 1), "L1：sheet 名正则（权重 0.2）；无名信号看表头", max_w=225)
    d.node("l2", *grid(1, 2), "L2：表头别名命中的关键列（全部命中才算，推荐列加分，权重 0.5）", max_w=240)
    d.node("l3", *grid(1, 3), "L3：内容特征（权重 0.3）")
    d.node("sum", *grid(1, 4), "加权汇总各候选类型置信度")
    d.node("d1", *grid(1, 5), "L1 置信度 ≥ 85？", shape="decision")
    d.node("d2", *grid(3, 5), "L2 识别出辅助变体且 L2 ≥ 60？", shape="decision", max_w=200)
    d.node("useL2", *grid(3, 6), "采用 L2 结果（余额表→辅助余额、序时账→辅助明细）", max_w=225)
    d.node("lockL1", *grid(2, 6), "锁定 L1 结果")
    d.node("merge", *grid(1, 7), "确定 sheet 类型")
    d.node("d3", *grid(1, 8), "类型 = unknown？", shape="decision")
    d.node("skip", *grid(3, 8), "跳过该 sheet，不落库")
    d.node("se", *grid(3, 9), "结束", shape="end")
    d.node("hdr", *grid(1, 9), "表头行处理：上行 2~4 分组 + 下行 ≥3 子列 → 合成「组.子列」；科目编码/名称向下填充", max_w=240)
    d.node("e", *grid(1, 10), "结束", shape="end")
    d.edge("s", "l1"); d.edge("l1", "l2"); d.edge("l2", "l3"); d.edge("l3", "sum")
    d.edge("sum", "d1")
    d.edge("d1", "d2", route="r", label="是")
    d.edge("d1", "merge", route="bypass", rx=600, label="否")
    d.edge("d2", "useL2", label="是")
    d.edge("d2", "lockL1", route="ld", label="否")
    d.edge("useL2", "merge", route="od")
    d.edge("lockL1", "merge", route="od")
    d.edge("merge", "d3")
    d.edge("d3", "skip", route="r", label="是")
    d.edge("d3", "hdr", label="否")
    d.edge("skip", "se")
    d.edge("hdr", "e")
    return d


def fig31_column_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("rd", *grid(1, 1), "读取 Excel 表头行", shape="io")
    d.node("auto", *grid(1, 2), "系统按别名词典自动识别各列含义")
    d.node("conf", *grid(1, 3), "识别结果置信度足够？", shape="decision")
    d.node("ok", *grid(1, 4), "自动采用映射；识别不到的列留原样（raw_extra）")
    d.node("ask", *grid(3, 3), "提示用户确认列映射\n（确认结果优先采用）")
    d.node("conv", *grid(1, 5), "按映射转换数据并落库")
    d.node("e", *grid(1, 6), "结束", shape="end")
    for a, b in [("s", "rd"), ("rd", "auto"), ("auto", "conf"), ("ok", "conv"),
                 ("ask", "conv"), ("conv", "e")]:
        d.edge(a, b)
    d.edge("conf", "ok", label="是")
    d.edge("conf", "ask", route="r", label="否")
    d.edge("ask", "conv", route="dl")
    return d


def fig32_column_tech():
    d = Diagram()
    d.node("s", *grid(0, 0), "开始：加载别名词典（ledger_recognition_rules.json\n优先，内置 _RAW_HEADER_ALIASES 兜底）", max_w=235)
    d.node("norm", *grid(0, 1), "表头归一化：去空白与标点、转小写")
    d.node("m1", *grid(0, 2), "① 合并表头「组.子列」→\n_MERGED_HEADER_MAPPING", max_w=200)
    d.node("d1", *grid(0, 3), "命中？", shape="decision")
    d.node("m2", *grid(0, 4), "② 归一化后精确匹配（置信度 95）")
    d.node("d2", *grid(0, 5), "命中？", shape="decision")
    d.node("m3", *grid(0, 6), "③ 子串包含，取最长别名（置信度 70）")
    d.node("d3", *grid(0, 7), "命中？", shape="decision")
    d.node("m4", *grid(0, 8), "④ 编辑距离 ≤2，取最近（置信度 70）")
    d.node("d4", *grid(0, 9), "命中？", shape="decision")
    d.node("hit", *grid(2, 5), "记录该列映射\n（用户确认过的优先）")
    d.node("hitend", *grid(2, 6), "该列识别完成", shape="end")
    d.node("raw", *grid(0, 10), "全部未命中 → 未映射列以「原表头: 原值」存 raw_extra（仅非空值；超 8KB 按列顺序截断并告警 EXTRA_TRUNCATED）", max_w=240)
    d.node("note", *grid(2, 8), "自动采用阈值：置信度 ≥50\n（pipeline.py:519-523）", shape="note", max_w=170)
    d.node("e", *grid(0, 11), "结束", shape="end")
    d.edge("s", "norm"); d.edge("norm", "m1"); d.edge("m1", "d1")
    d.edge("d1", "m2", label="否"); d.edge("m2", "d2")
    d.edge("d2", "m3", label="否"); d.edge("m3", "d3")
    d.edge("d3", "m4", label="否"); d.edge("m4", "d4")
    d.edge("d4", "raw", label="否")
    for dn in ("d1", "d2", "d3", "d4"):
        d.edge(dn, "hit", route="r", label="是")
    d.edge("hit", "hitend")
    d.edge("raw", "e")
    return d


def fig40_fields_tech():
    d = Diagram()
    cx = 110 + 1.5 * 310
    d.node("s", cx, 80, "逐批字段清洗与转换（ledger_import/converter.py）", max_w=250)
    y1 = 250
    d.node("amt", 110, y1, "金额列：去空白与英文逗号 → Decimal；\n括号负数 → 负值；无法解析 → NULL\n（中文逗号暂不识别）", max_w=225)
    d.node("bal", 420, y1, "取数优先级\n期初：年初借/贷 → 期初借/贷 → 期初单列余额\n发生额：本年累计借/贷 → 本期借/贷（0 算有值）", max_w=245)
    d.node("date", 730, y1, "日期 voucher_date：YYYY-MM-DD、YYYY/MM/DD、\nYYYYMMDD、YYYY.MM.DD 等；Excel 序列号\n（基准 1899-12-30）", max_w=245)
    d.node("period", 1040, y1, "期间 accounting_period：[N月] 或 1~12 整数，\n取不到用凭证日期月份\n年度 year：导入参数 → 文件名(95) → sheet 名(90)\n→ 元信息(85) → 内容众数 → 默认 2025", max_w=250)
    d.node("w", cx, 430, "写 staged 表：project_id / dataset_id / is_deleted\n统一填入；序时账缺凭证日期或凭证号的行跳过", max_w=250)
    d.node("e", cx, 560, "结束", shape="end")
    d.edge("s", "amt", route="ld"); d.edge("s", "bal", route="ld")
    d.edge("s", "date", route="rd"); d.edge("s", "period", route="rd")
    d.edge("amt", "w", route="dr"); d.edge("bal", "w", route="dr")
    d.edge("date", "w", route="dl"); d.edge("period", "w", route="dl")
    d.edge("w", "e")
    return d


def fig51_direction_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("rd", *grid(1, 1), "读取余额表数据", shape="io")
    d.node("fmt", *grid(1, 2), "源文件格式？", shape="decision")
    d.node("f1", *grid(0, 3), "借贷分列（期初借/贷、期末借/贷）\n净额 = 借 − 贷", max_w=210)
    d.node("f2", *grid(1, 3), "单列余额 + 方向列\n借方 +净额；贷方 −净额；无法识别 → 空")
    d.node("f3", *grid(2, 3), "单列余额、无方向列\n原值，方向为空")
    d.node("merge", *grid(1, 4), "统一换算为「借正贷负」净额")
    d.node("nat", *grid(1, 5), "按科目类别方向存成「自然正数」\n（v2 口径）")
    d.node("neg", *grid(1, 6), "存储值为负？（如负债出现借方余额）", shape="decision")
    d.node("flag", *grid(3, 6), "保留负号，记入\nsign_anomaly_flags 异常清单")
    d.node("w", *grid(1, 7), "写入余额、实际方向与取值来源")
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "rd"); d.edge("rd", "fmt")
    d.edge("fmt", "f1", route="ld", label="格式一")
    d.edge("fmt", "f2", label="格式二")
    d.edge("fmt", "f3", route="rd", label="格式三")
    d.edge("f1", "merge", route="dr"); d.edge("f2", "merge"); d.edge("f3", "merge", route="dl")
    d.edge("merge", "nat"); d.edge("nat", "neg")
    d.edge("neg", "flag", route="r", label="是")
    d.edge("neg", "w", label="否")
    d.edge("flag", "w", route="dl")
    d.edge("w", "e")
    return d


def fig52_direction_tech():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（convert_balance_rows）", max_w=200)
    d.node("p1", *grid(1, 1), "第一步：换算净额与源文件方向")
    d.node("fmt", *grid(1, 2), "源格式？", shape="decision")
    d.node("f1", *grid(0, 3), "借贷分列：净额 = 借 − 贷；只有借 → 借、\n只有贷 → 贷、两边有值 → 看净额、\n都为 0 或空 → 借", max_w=230)
    d.node("f2", *grid(1, 3), "单列 + 方向列：借/借方/D/debit → +净额；\n贷/贷方/C/credit → −净额；\n无法识别（如「平」）→ 空", max_w=230)
    d.node("f3", *grid(2, 3), "单列无方向列：\n净额 = 原值，方向空", max_w=180)
    d.node("prio", *grid(1, 4), "方向列优先取 opening_direction / closing_direction，\n没有再用通用的 direction", max_w=240)
    d.node("p2", *grid(1, 5), "第二步：_apply_sign_convention 归一自然正数")
    d.node("dir", *grid(1, 6), "方向 = 源文件方向 ?? 科目类别方向\n（resolve_account_direction）")
    d.node("val", *grid(1, 7), "存储值 = 方向为贷 ? −净额 : +净额")
    d.node("real", *grid(1, 8), "实际方向 = 存储值 ≥ 0 ? 方向 : 相反方向")
    d.node("wr", *grid(1, 9), "写 opening/closing_balance（存储值）、\n*_direction（实际方向）、*_direction_source、\nsign_convention_version='v2_category_natural_positive'", max_w=245)
    d.node("e", *grid(1, 10), "结束", shape="end")
    d.edge("s", "p1"); d.edge("p1", "fmt")
    d.edge("fmt", "f1", route="ld"); d.edge("fmt", "f2"); d.edge("fmt", "f3", route="rd")
    d.edge("f1", "prio", route="dr"); d.edge("f2", "prio"); d.edge("f3", "prio", route="dl")
    d.edge("prio", "p2"); d.edge("p2", "dir"); d.edge("dir", "val")
    d.edge("val", "real"); d.edge("real", "wr"); d.edge("wr", "e")
    return d


def fig53_direction_infer():
    d = Diagram()
    d.node("s1", *grid(0, 0), "序时账分录方向\n（_resolve_entry_direction）", max_w=190)
    d.node("a1", *grid(0, 1), "1. 显式方向列", max_w=180)
    d.node("a2", *grid(0, 2), "2. 借贷哪边非零", max_w=180)
    d.node("a3", *grid(0, 3), "3. 两边都非零或都为空\n→ 按科目类别推断", max_w=190)
    d.node("a4", *grid(0, 4), "分录金额不归一，\n借贷金额原样存", shape="note", max_w=180)
    d.node("e1", *grid(0, 5), "结束", shape="end")
    d.node("s2", *grid(2, 0), "科目类别方向\n（direction_resolver.resolve_account_direction）", max_w=225)
    d.node("b1", *grid(2, 1), "1. 名称含累计折旧 / 累计摊销 / 坏账准备 /\n减值准备 / 跌价准备 / 折耗 / 未实现融资收益\n→ 贷方（备抵）", max_w=235)
    d.node("b2", *grid(2, 2), "2. 名称含「库存股」→ 借方", max_w=215)
    d.node("b3", *grid(2, 3), "3. 否则 _infer_category（名称关键词优先，\n编码兜底）：资产、费用 → 借；负债、权益、\n收入 → 贷；其余 → 借", max_w=235)
    d.node("b4", *grid(2, 4), "4. 备抵只按名称判断；名称为空时只靠编码，\n来源标低置信度", shape="note", max_w=225)
    d.node("e2", *grid(2, 5), "结束", shape="end")
    for a, b in [("s1", "a1"), ("a1", "a2"), ("a2", "a3"), ("a3", "a4"),
                 ("a4", "e1"), ("s2", "b1"), ("b1", "b2"), ("b2", "b3"),
                 ("b3", "b4"), ("b4", "e2")]:
        d.edge(a, b)
    return d


def fig61_aux_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("rd", *grid(1, 1), "读取辅助核算列（单列串，或类型/编码/名称三列）", shape="io", max_w=240)
    d.node("three", *grid(1, 2), "分三列？", shape="decision")
    d.node("join", *grid(0, 3), "先拼成\n「类型:编码 名称」", max_w=170)
    d.node("try", *grid(1, 4), "依次尝试识别写法：JSON → 类型:编码,名称 →\n类型:编码 名称 → 类型/编码/名称 →\n类型|编码|名称 → 类型: 名称 → 编码 名称\n→ 类型 -> 名称", max_w=250)
    d.node("multi", *grid(1, 5), "含多维度？", shape="decision")
    d.node("semi", *grid(0, 6), "按「; / ；」切分", max_w=170)
    d.node("comma", *grid(2, 6), "在「逗号后紧跟 xxx:」处切分", max_w=200)
    d.node("w", *grid(1, 7), "每个维度一行写入 tb_aux_balance / tb_aux_ledger\n（保留原串 aux_dimensions_raw）", max_w=245)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "rd"); d.edge("rd", "three")
    d.edge("three", "join", route="ld", label="是")
    d.edge("three", "try", label="否")
    d.edge("join", "try", route="dr")
    d.edge("try", "multi")
    d.edge("multi", "semi", route="ld", label="是")
    d.edge("multi", "comma", route="rd", label="否")
    d.edge("semi", "w", route="dr"); d.edge("comma", "w", route="dl")
    d.edge("w", "e")
    return d


def fig62_dedup_tech():
    d = Diagram()
    d.node("s", *grid(0, 0), "开始（导入去重分流）", max_w=180)
    d.node("d1", *grid(0, 1), "同一 (company_code, account_code)\n已有一条不带维度的汇总行？", shape="decision", max_w=225)
    d.node("a1", *grid(2, 1), "主表用第一条汇总行", max_w=180)
    d.node("d2", *grid(0, 2), "只有带维度的明细行？", shape="decision")
    d.node("a2", *grid(3, 2), "聚合出一条虚拟汇总行\n（raw_extra_.aggregated_from_aux=true）", max_w=225)
    d.node("d3", *grid(0, 3), "同一余额按多个辅助类型各列一遍？（各类型四项合计相等，容差 0.01）", shape="decision", max_w=235)
    d.node("a3", *grid(2, 3), "只取一个类型的行，避免借贷翻倍", max_w=215)
    d.node("d4", *grid(0, 4), "「科目余额表」与「辅助余额表」两个 sheet 都出同一科目？", shape="decision", max_w=225)
    d.node("a4", *grid(3, 4), "跨 sheet 去重：真实汇总行优先于虚拟行", max_w=225)
    d.node("d5", *grid(0, 5), "同一次导入已存在序时账 sheet？", shape="decision")
    d.node("a5", *grid(2, 5), "辅助明细 sheet 不再写 tb_ledger 主表", max_w=225)
    d.node("last", *grid(0, 6), "序时账：不去重")
    d.node("e", *grid(0, 7), "结束", shape="end")
    d.edge("s", "d1")
    for dn, an in (("d1", "a1"), ("d2", "a2"), ("d3", "a3"), ("d4", "a4"), ("d5", "a5")):
        d.edge(dn, an, route="r", label="是")
    d.edge("d1", "d2", label="否"); d.edge("d2", "d3", label="否")
    d.edge("d3", "d4", label="否"); d.edge("d4", "d5", label="否")
    d.edge("d5", "last", label="否")
    d.edge("a1", "d2", route="od"); d.edge("a2", "d3", route="od")
    d.edge("a3", "d4", route="od"); d.edge("a4", "d5", route="od")
    d.edge("a5", "last", route="od")
    d.edge("last", "e")
    return d


def fig71_validate_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（导入完成，触发校验评估）")
    d.node("sum", *grid(1, 1), "汇总本次导入的警告与阻断项")
    d.node("d1", *grid(1, 2), "存在阻断项？", shape="decision")
    d.node("d2", *grid(1, 3), "能强制跳过？（L1 永远拦截；\n年度越界不可强制）", shape="decision", max_w=225)
    d.node("force", *grid(0, 4), "用户确认强制激活\n（force_activate）", max_w=180)
    d.node("fail", *grid(3, 3), "导入失败：数据集 failed，\n删除数据行", max_w=200)
    d.node("ef", *grid(3, 4), "结束", shape="end")
    d.node("act", *grid(1, 5), "数据集激活生效")
    d.node("down", *grid(1, 6), "通知下游：科目映射 → 试算表 → 报表；\n底稿 / 附注 / 地址库标记过期", max_w=235)
    d.node("e", *grid(1, 7), "结束", shape="end")
    d.edge("s", "sum"); d.edge("sum", "d1")
    d.edge("d1", "d2", label="是")
    d.edge("d1", "act", route="bypass", rx=600, label="否（仅警告）")
    d.edge("d2", "force", route="ld", label="能")
    d.edge("d2", "fail", route="r", label="不能")
    d.edge("fail", "ef")
    d.edge("force", "act", route="dr")
    d.edge("act", "down"); d.edge("down", "e")
    return d


def fig72_validate_tech():
    d = Diagram()
    d.node("s", *grid(0, 0), "开始（evaluate_activation）", max_w=185)
    d.node("l1", *grid(0, 1), "L1 校验：关键列为空 → 警告跳过；金额 / 日期\n无法解析 → 阻断；次关键列失败 → 警告置 NULL", max_w=250)
    d.node("d1", *grid(0, 2), "存在 L1 阻断？", shape="decision")
    d.node("f1", *grid(2, 2), "导入失败：数据集 failed，删除数据行", max_w=210)
    d.node("l2", *grid(0, 3), "L2 校验：借贷合计不平（容差 0.01）→ 阻断\n可强制；凭证日期超年度 → 阻断不可强制；\n科目不在数据集科目表 → 阻断可强制", max_w=255)
    d.node("d2", *grid(0, 4), "存在 L2 阻断且未强制？", shape="decision", max_w=200)
    d.node("f2", *grid(2, 4), "同上：导入失败", max_w=170)
    d.node("l3", *grid(0, 5), "L3 校验：期初 + 净发生 ≠ 期末（容差\nmin(1+量级×0.00001, 100)，量级 = max(|期初|,\n|期末|, |Σ借|, |Σ贷|, 1)）→ 阻断可强制；\n辅助科目不在主表 → 警告", max_w=255)
    d.node("d3", *grid(0, 6), "存在 L3 阻断且未强制？", shape="decision", max_w=200)
    d.node("f3", *grid(2, 6), "同上：导入失败", max_w=170)
    d.node("ok", *grid(0, 7), "通过：activate_dataset 执行激活\n（项目锁内；旧 active → superseded，新 → active；\n写 activation_records；四表物理行不改 is_deleted）", max_w=255)
    d.node("pub", *grid(0, 8), "发布 LEDGER_DATASET_ACTIVATED\n（入队并内联，失败由 outbox 重放补发）；\n重建辅助余额汇总", max_w=250)
    d.node("down", *grid(0, 9), "下游订阅连锁：科目自动映射 → 试算表未审数\n→ 报表；底稿 / 附注 / 地址库标记过期", max_w=250)
    d.node("e", *grid(0, 10), "结束", shape="end")
    d.node("note", *grid(2, 8), "注：管线代码里能直接看到的只有 L1；\nL2 / L3 的调用位置【未找到】", shape="note", max_w=210)
    d.edge("s", "l1"); d.edge("l1", "d1")
    d.edge("d1", "l2", label="否")
    d.edge("l2", "d2"); d.edge("d2", "l3", label="否")
    d.edge("l3", "d3"); d.edge("d3", "ok", label="否")
    d.edge("d1", "f1", route="r", label="是")
    d.edge("d2", "f2", route="r", label="是")
    d.edge("d3", "f3", route="r", label="是")
    d.edge("f1", "f2"); d.edge("f2", "f3")
    d.edge("ok", "pub"); d.edge("pub", "down"); d.edge("down", "e")
    return d


def fig81_mapping_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（数据集激活后触发 mapping_service.auto_match）", max_w=240)
    d.node("ext", *grid(1, 1), "从生效数据集 tb_balance 提取去重科目，\n生成客户科目集 account_chart(source='client')\n（年度解析不到就跳过）", max_w=240)
    d.node("d1", *grid(1, 2), "标准科目数 < 客户科目数 × 1/5？", shape="decision", max_w=225)
    d.node("gen", *grid(3, 2), "用客户科目一级编码\n补生成标准科目")
    d.node("auto", *grid(1, 3), "逐个客户科目自动建议标准科目（auto_suggest）")
    d.node("d2", *grid(1, 4), "匹配到标准科目？", shape="decision")
    d.node("cls", *grid(1, 5), "按置信度分档保存：\n≥0.92 记 auto_exact，否则 auto_fuzzy", max_w=225)
    d.node("manual", *grid(3, 4), "留待人工映射", max_w=160)
    d.node("rate", *grid(1, 6), "计算映射完成率 = 已映射 / 客户科目数 × 100")
    d.node("pub", *grid(1, 7), "发布 MAPPING_CHANGED，触发试算表重算")
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "ext"); d.edge("ext", "d1")
    d.edge("d1", "gen", route="r", label="是")
    d.edge("d1", "auto", label="否")
    d.edge("gen", "auto", route="dl")
    d.edge("auto", "d2")
    d.edge("d2", "cls", label="是")
    d.edge("d2", "manual", route="r", label="否")
    d.edge("manual", "rate", route="dl")
    d.edge("cls", "rate"); d.edge("rate", "pub"); d.edge("pub", "e")
    return d


def fig82_mapping_tech():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（逐个客户科目）", max_w=170)
    d.node("d1", *grid(1, 1), "已有映射？", shape="decision")
    d.node("a1", *grid(2, 1), "跳过，处理下一个科目", max_w=185)
    d.node("d2", *grid(1, 2), "客户编码前 4 位 = 标准编码？", shape="decision", max_w=200)
    d.node("a2", *grid(3, 2), "建议该标准科目", max_w=160)
    d.node("d3", *grid(1, 3), "名称完全相同？", shape="decision")
    d.node("a3", *grid(2, 3), "建议该标准科目", max_w=160)
    d.node("d4", *grid(1, 4), "名称相似度 max(Jaccard, SequenceMatcher) ≥ 0.7？", shape="decision", max_w=210)
    d.node("a4", *grid(3, 4), "建议该标准科目", max_w=160)
    d.node("d5", *grid(1, 5), "坏账准备类科目？", shape="decision")
    d.node("a5", *grid(2, 5), "按名称关键词映射\n1231-01 ~ 05", max_w=165)
    d.node("d6", *grid(1, 6), "匹配置信度 ≥ 0.92？", shape="decision")
    d.node("a6", *grid(3, 6), "记 auto_exact", max_w=150)
    d.node("a7", *grid(1, 7), "记 auto_fuzzy", max_w=150)
    d.node("done", *grid(1, 8), "保存映射，处理下一科目；一级编码：按 . - / _ \\ 空格取第一段，纯数字取前 4 位", max_w=230)
    d.node("e", *grid(1, 9), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "a1", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "a2", route="r", label="是")
    d.edge("d2", "d3", label="否")
    d.edge("d3", "a3", route="r", label="是")
    d.edge("d3", "d4", label="否")
    d.edge("d4", "a4", route="r", label="是")
    d.edge("d4", "d5", label="否")
    d.edge("d5", "a5", route="r", label="是")
    d.edge("d5", "d6", label="否")
    d.edge("d6", "a6", route="r", label="是")
    d.edge("d6", "a7", label="否")
    d.edge("a2", "d3", route="od"); d.edge("a3", "d4", route="od")
    d.edge("a4", "d5", route="od"); d.edge("a5", "d6", route="od")
    d.edge("a6", "done", route="dl")
    d.edge("a7", "done")
    d.edge("a1", "done", route="bypass", rx=590)
    d.edge("done", "e")
    return d


def fig91_tb_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("src", *grid(1, 1), "取生效数据集（余额表等四表）", shape="data")
    d.node("u", *grid(1, 2), "重算未审数：余额表 → 试算表")
    d.node("adj", *grid(1, 3), "汇总已审批调整分录 → 调整列")
    d.node("aud", *grid(1, 4), "审定数 = 未审数 + 调整数")
    d.node("clr", *grid(1, 5), "全量重算时：汇总里没有、试算表已有的科目清零")
    d.node("w", *grid(1, 6), "写入试算表（供报表取数）")
    d.node("e", *grid(1, 7), "结束", shape="end")
    for a, b in [("s", "src"), ("src", "u"), ("u", "adj"), ("adj", "aud"),
                 ("aud", "clr"), ("clr", "w"), ("w", "e")]:
        d.edge(a, b)
    return d


def fig92_tb_tech():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（full_recalc：未审数 → 调整列 → 审定数）", max_w=240)
    d.node("leaf", *grid(1, 1), "recalc_unadjusted：取生效数据集「叶子」科目\n（同项目同年度同数据集下无以它为前缀的子科目，\ntb_balance_rollup.leaf_condition）", max_w=250)
    d.node("map", *grid(1, 2), "标准码 = 最长前缀匹配 account_mapping\n（自身有映射用自身；都没有则原生）", max_w=235)
    d.node("sign", *grid(1, 3), "有符号期末 / 期初：closing_direction='credit' →\n−|期末|；'debit' → +|期末|；旧数据无方向用原值", max_w=245)
    d.node("sum", *grid(1, 4), "按标准码 SUM（有符号期末、期初）")
    d.node("typ", *grid(1, 5), "科目类型？", shape="decision")
    d.node("t1", *grid(0, 6), "资产、费用等借方类：\n未审数 = 有符号合计", max_w=200)
    d.node("t2", *grid(1, 6), "损益类（首位 5/6）：贷方类取本期贷方\n发生额、借方类取本期借方发生额，期初 0", max_w=225)
    d.node("t3", *grid(2, 6), "负债、权益等贷方类：\n未审数 = |有符号合计|", max_w=200)
    d.node("w", *grid(1, 7), "写 trial_balance（键：project_id, year,\ncompany_code='001', standard_account_code）；\n全量重算时多余科目清零", max_w=240)
    d.node("adj", *grid(1, 8), "recalc_adjustments：净额 = Σ借 − Σ贷\n（approved、非底稿来源）；符号 = 借方类 ? +1 : −1\n→ aje_adjustment / rje_adjustment", max_w=245)
    d.node("aud", *grid(1, 9), "recalc_audited：审定数 = 未审数 + rje + aje +\nwp_adjustment（wp 仅由底稿发布门 publish-to-tb\n写入，重导入和调整重算时保留不清除）", max_w=250)
    d.node("e", *grid(1, 10), "结束", shape="end")
    d.node("note", *grid(3, 5), "余额表无发生额的损益行：退回期末\n（贷方类取期末、借方类取原值），\n记入告警清单", shape="note", max_w=210)
    d.edge("s", "leaf"); d.edge("leaf", "map"); d.edge("map", "sign")
    d.edge("sign", "sum"); d.edge("sum", "typ")
    d.edge("typ", "t1", route="ld"); d.edge("typ", "t2"); d.edge("typ", "t3", route="rd")
    d.edge("t1", "w", route="dr"); d.edge("t2", "w"); d.edge("t3", "w", route="dl")
    d.edge("w", "adj"); d.edge("adj", "aud"); d.edge("aud", "e")
    return d


def fig101_report_biz():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("sel", *grid(1, 1), "选择报表：资产负债表 / 利润表 / 现金流量表 /\n权益变动表 / 补充资料 / 减值准备表", shape="io", max_w=235)
    d.node("d1", *grid(1, 2), "试算表重算成功？", shape="decision")
    d.node("blk", *grid(3, 2), "阻断生成，提示先修复试算数据", max_w=195)
    d.node("ef", *grid(3, 3), "结束", shape="end")
    d.node("cfg", *grid(1, 3), "按项目准则加载报表配置\n（国企 / 上市 × 单体 / 合并）", max_w=215)
    d.node("calc", *grid(1, 4), "逐行计算报表金额")
    d.node("w", *grid(1, 5), "写报表、上期数与缓存，页面刷新可读")
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "sel"); d.edge("sel", "d1")
    d.edge("d1", "blk", route="r", label="否")
    d.edge("blk", "ef")
    d.edge("d1", "cfg", label="是")
    d.edge("cfg", "calc"); d.edge("calc", "w"); d.edge("w", "e")
    return d


def fig102_report_tech():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（ReportEngine.generate_all_reports）", max_w=225)
    d.node("rc", *grid(1, 1), "full_recalc 重算试算表（失败则阻断生成）")
    d.node("cfg", *grid(1, 2), "准则 = template_type + '_' + report_scope；\n加载标准配置 + 项目覆盖（仅覆盖公式字段）", max_w=240)
    d.node("topo", *grid(1, 3), "全部报表行依赖拓扑排序，标记循环引用；\n类型顺序：资产负债 → 利润 → 现金流量 →\n权益变动 → 补充资料 → 减值准备表", max_w=245)
    d.node("d1", *grid(1, 4), "循环引用行？", shape="decision")
    d.node("fA", *grid(3, 4), "行判失败", max_w=130)
    d.node("d2", *grid(1, 5), "行配有公式？", shape="decision")
    d.node("fx", *grid(0, 6), "按公式计算（TB / SUM_TB / ROW /\nADJ / ROUND / IF…）；结果 0 而\n本级科目有余额 → 追加告警", max_w=225)
    d.node("fix", *grid(1, 6), "取固定值（人工维护行）")
    d.node("d3", *grid(1, 7), "计算成功？", shape="decision")
    d.node("ok", *grid(0, 8), "写行缓存；写 financial_report：金额、\nformula_used、source_accounts，清 calc_error、\nis_stale=false", max_w=235)
    d.node("bad", *grid(2, 8), "删行缓存；保留旧金额，写 calc_error、\nis_stale=true（新行金额 NULL，不写 0）；\n引用它的行报「引用行未就绪」", max_w=235)
    d.node("prior", *grid(1, 9), "写上期数 PriorPeriodResolver：资产负债表 /\n减值表用本年 opening_balance；期间报表用上年\n试算表或上年项目报表（失败留空，不写 0）", max_w=250)
    d.node("cache", *grid(1, 10), "写 Redis 缓存（10 分钟）与版本戳，\n发布 REPORT_ROW_CHANGED；mode='unadjusted'\n时用未审数生成", max_w=240)
    d.node("e", *grid(1, 11), "结束", shape="end")
    d.edge("s", "rc"); d.edge("rc", "cfg"); d.edge("cfg", "topo"); d.edge("topo", "d1")
    d.edge("d1", "fA", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "fx", route="ld", label="有")
    d.edge("d2", "fix", label="无")
    d.edge("fx", "d3", route="dr"); d.edge("fix", "d3")
    d.edge("d3", "ok", route="ld", label="成功")
    d.edge("d3", "bad", route="rd", label="失败")
    d.edge("fA", "bad", route="dl")
    d.edge("ok", "prior", route="dr"); d.edge("bad", "prior", route="dl")
    d.edge("prior", "cache"); d.edge("cache", "e")
    return d


ALL = {
    "fig00_legend": (fig00_legend, "图例"),
    "fig01_overview": (fig01_overview, "总体数据流总览"),
    "fig11_pipeline_biz": (fig11_pipeline_biz, "导入流水线·业务级"),
    "fig12_pipeline_tech": (fig12_pipeline_tech, "导入流水线·技术级"),
    "fig21_sheet_biz": (fig21_sheet_biz, "文件与sheet识别·业务级"),
    "fig22_sheet_tech": (fig22_sheet_tech, "文件与sheet识别·技术级"),
    "fig31_column_biz": (fig31_column_biz, "列识别·业务级"),
    "fig32_column_tech": (fig32_column_tech, "列识别·技术级"),
    "fig40_fields_tech": (fig40_fields_tech, "字段落库·技术级"),
    "fig51_direction_biz": (fig51_direction_biz, "余额方向·业务级"),
    "fig52_direction_tech": (fig52_direction_tech, "余额方向·技术级"),
    "fig53_direction_infer": (fig53_direction_infer, "方向推断·技术级"),
    "fig61_aux_biz": (fig61_aux_biz, "辅助核算·业务级"),
    "fig62_dedup_tech": (fig62_dedup_tech, "去重规则·技术级"),
    "fig71_validate_biz": (fig71_validate_biz, "校验与激活门·业务级"),
    "fig72_validate_tech": (fig72_validate_tech, "校验与激活门·技术级"),
    "fig81_mapping_biz": (fig81_mapping_biz, "科目映射·业务级"),
    "fig82_mapping_tech": (fig82_mapping_tech, "科目映射·技术级"),
    "fig91_tb_biz": (fig91_tb_biz, "试算表·业务级"),
    "fig92_tb_tech": (fig92_tb_tech, "试算表·技术级"),
    "fig101_report_biz": (fig101_report_biz, "报表生成·业务级"),
    "fig102_report_tech": (fig102_report_tech, "报表生成·技术级"),
}

if __name__ == "__main__":
    for name, (fn, _label) in ALL.items():
        path = os.path.join(OUT, name + ".png")
        size = fn().save(path)
        print(f"{name}.png  {size[0]}x{size[1]}")
