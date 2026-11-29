# -*- coding: utf-8 -*-
"""业务版细化流程图（第二层）：每章内部每一步一张。"""
import os
from fc_engine import Diagram, grid

OUT = r"D:\java\GT_plan\flowcharts_biz"
os.makedirs(OUT, exist_ok=True)

# ───────── 第 1 章 上传与识别 ─────────


def c1_1_sec():
    d = Diagram()
    d.node("s", *grid(1, 0), "选择文件上传（可一次多个文件）", shape="start", max_w=205)
    d.node("lim", *grid(1, 1), "大小检查：Excel 单个 ≤500MB\nCSV ≤1GB、ZIP ≤200MB", max_w=215)
    d.node("d1", *grid(1, 2), "超限？", shape="decision")
    d.node("r1", *grid(3, 2), "提示「文件过大，请拆分后上传」", max_w=195)
    d.node("scan", *grid(1, 3), "安全扫描：文件带宏？含外部链接？\nZIP 解压后暴增（炸弹）？文件损坏？", max_w=235)
    d.node("d2", *grid(1, 4), "有安全问题？", shape="decision")
    d.node("r2", *grid(3, 4), "拒绝上传并说明原因\n（安全事件留有日志）", max_w=195)
    d.node("re", *grid(3, 3), "结束", shape="end")
    d.node("save", *grid(1, 5), "文件保存成功，\n自动开始识别（下一环节）", max_w=200)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "lim"); d.edge("lim", "d1")
    d.edge("d1", "r1", route="r", label="超限")
    d.edge("d1", "scan", label="正常")
    d.edge("scan", "d2")
    d.edge("d2", "r2", route="r", label="有")
    d.edge("d2", "save", label="没有")
    d.edge("r1", "re", route="d")
    d.edge("r2", "re", route="u", label="有")
    d.edge("save", "e")
    return d


def c1_2_type():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始识别（只读每个表前 20 行判断）", max_w=215)
    d.node("d1", *grid(1, 1), "什么文件？", shape="decision")
    d.node("xl", *grid(0, 2), "Excel：直接解析（合并单元格\n自动兼容处理）", max_w=195)
    d.node("cs", *grid(1, 2), "CSV/文本：自动尝试常见编码\n（拿不准时提醒确认）；\n自动探测分隔符", max_w=210)
    d.node("zp", *grid(2, 2), "ZIP：自动展开，里面每个文件\n继续识别（文件名乱码自动修复）", max_w=215)
    d.node("rec", *grid(1, 3), "逐张工作表判断类型：\n① 看表名 → ② 看表头 → ③ 看内容特征", max_w=235)
    d.node("d2", *grid(1, 4), "能认出这张表是什么？", shape="decision")
    d.node("ok", *grid(0, 5), "记入结果\n（余额表/序时账/辅助表/科目表）", max_w=195)
    d.node("skip", *grid(2, 5), "跳过并记录原因：行数太少 /\n表头看不懂 / 内容对不上", max_w=200)
    d.node("e", *grid(1, 6), "结束（识别结果汇总到下一环节）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "xl", route="ld", label="Excel")
    d.edge("d1", "cs", label="CSV")
    d.edge("d1", "zp", route="rd", label="ZIP")
    d.edge("xl", "rec", route="dr"); d.edge("cs", "rec"); d.edge("zp", "rec", route="dl")
    d.edge("rec", "d2")
    d.edge("d2", "ok", route="ld", label="能")
    d.edge("d2", "skip", route="rd", label="不能")
    d.edge("ok", "e", route="dr"); d.edge("skip", "e", route="dl")
    return d


def c1_3_header():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（确定表头在哪一行、每列是什么）", max_w=230)
    d.node("ban", *grid(1, 1), "跳过横幅行：公司名、标题、\n「会计期间：2025 年」这类说明行", max_w=225)
    d.node("hdr", *grid(1, 2), "找到表头行：文字多、填写满、内容不重复的那行\n（表头允许出现在前 20 行内）", max_w=240)
    d.node("d1", *grid(1, 3), "表头分上下两行？\n（如「期末余额」下分「借方/贷方」）", shape="decision", max_w=225)
    d.node("mg", *grid(0, 4), "合并成完整列名：\n「期末余额.借方」「期末余额.贷方」", max_w=205)
    d.node("col", *grid(1, 4), "逐列判断是什么字段：先精确对照 →\n认不出再模糊对照 → 还不行按原始表头保留", max_w=235)
    d.node("key", *grid(1, 5), "标记关键列（科目编码、金额、日期）；\n科目编码 / 科目名称列的空白自动向下填充\n（处理合并单元格）", max_w=240)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "ban"); d.edge("ban", "hdr"); d.edge("hdr", "d1")
    d.edge("d1", "mg", route="ld", label="两行")
    d.edge("d1", "col", label="单行")
    d.edge("mg", "col", route="dr")
    d.edge("col", "key"); d.edge("key", "e")
    return d


def c1_4_year():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（识别账套年度）", shape="start")
    d.node("src", *grid(1, 1), "依次找年份：文件名 → 工作表名 →\n表内「会计期间」说明 → 内容里的日期", max_w=235)
    d.node("d1", *grid(1, 2), "几处年份不一致？", shape="decision")
    d.node("conf", *grid(3, 2), "标记冲突（以更可靠的来源为准），\n识别报告里注明", max_w=200)
    d.node("none", *grid(3, 3), "完全找不到 → 按「上一年度」处理\n（审计惯例做上年账套），可手动改", max_w=215)
    d.node("rep", *grid(1, 4), "生成识别报告：每张表是什么、\n跳过的表及原因、年度结论", max_w=225)
    d.node("d2", *grid(1, 5), "有不明确的表？", shape="decision")
    d.node("user", *grid(3, 5), "请用户逐表确认\n（确认结果下次优先沿用）", max_w=195)
    d.node("done", *grid(1, 6), "确认完成，允许提交导入", max_w=190)
    d.node("e", *grid(1, 7), "结束", shape="end")
    d.edge("s", "src"); d.edge("src", "d1")
    d.edge("d1", "conf", route="r", label="是")
    d.edge("d1", "rep", route="od", label="否")
    d.edge("conf", "rep", route="dl")
    d.edge("none", "rep", route="dl")
    d.edge("rep", "d2")
    d.edge("d2", "user", route="r", label="有")
    d.edge("d2", "done", label="没有")
    d.edge("user", "done", route="dl")
    d.edge("done", "e")
    return d


# ───────── 第 2 章 提交任务 ─────────


def c2_1_check():
    d = Diagram()
    d.node("s", *grid(1, 0), "点击「提交导入」", shape="start")
    d.node("c1", *grid(1, 1), "识别都完成了吗？\n（低置信的表是否已逐表确认）", max_w=220)
    d.node("c2", *grid(1, 2), "必需的表都在吗？\n（至少：余额表 + 序时账）", shape="decision", max_w=220)
    d.node("c3", *grid(1, 3), "同项目同年度\n有进行中的任务吗？", shape="decision", max_w=205)
    d.node("ok", *grid(1, 4), "全部通过 → 允许创建任务", max_w=195)
    d.node("e", *grid(1, 5), "结束（进入排队，见下张图）", shape="end")
    d.node("n1", *grid(3, 1), "任一项不通过：提示具体问题\n（缺哪张表 / 哪些表待确认 / 请等当前任务完成）", shape="note", max_w=235)
    d.edge("s", "c1"); d.edge("c1", "c2"); d.edge("c2", "c3"); d.edge("c3", "ok")
    d.edge("ok", "e")
    return d


def c2_2_queue():
    d = Diagram()
    d.node("s", *grid(1, 0), "允许创建任务", shape="start")
    d.node("sc", *grid(1, 1), "数据量与历史相比异常？\n（差 10 倍以上）", shape="decision", max_w=210)
    d.node("cfm", *grid(0, 2), "弹窗确认「仍然提交」", max_w=165)
    d.node("job", *grid(1, 2), "任务创建，进入队列\n（页面显示排队第几位）", max_w=210)
    d.node("run", *grid(1, 3), "有空位时开始执行\n（同时最多 3 个导入任务在跑）", max_w=220)
    d.node("prog", *grid(1, 4), "进度条：识别 10% → 解析写入 20~85%\n→ 生效 90% → 完成 100%", max_w=225)
    d.node("e", *grid(1, 5), "结束（任务进行中，可随时取消）", shape="end")
    d.edge("s", "sc")
    d.edge("sc", "cfm", route="ld", label="是")
    d.edge("sc", "job", label="否")
    d.edge("cfm", "job", route="dr")
    d.edge("job", "run"); d.edge("run", "prog"); d.edge("prog", "e")
    return d


# ───────── 第 3 章 后台解析 ─────────


def c3_1_draft():
    d = Diagram()
    d.node("s", *grid(1, 0), "解析开始", shape="start")
    d.node("draft", *grid(1, 1), "先建「草稿数据区」：所有解析结果先进草稿，\n正式数据完全不动", max_w=235)
    d.node("y", *grid(1, 2), "确定账套年度（任务指定的优先）\n和金额单位（元 / 万元）", max_w=220)
    d.node("d1", *grid(1, 3), "这张表是明细类还是余额类？", shape="decision")
    d.node("led", *grid(0, 4), "明细类：边解析边入库（图 3-2）", max_w=200)
    d.node("bal", *grid(2, 4), "余额类：整表读完合并去重（图 3-3）", max_w=210)
    d.node("e", *grid(1, 5), "全部表处理完 → 进入数据校验", shape="end")
    d.node("note", *grid(3, 3), "系统内存紧张时自动降速：\n换更稳的解析方式 + 每段降到 1 万行", shape="note", max_w=215)
    d.edge("s", "draft"); d.edge("draft", "y"); d.edge("y", "d1")
    d.edge("d1", "led", route="ld", label="明细类")
    d.edge("d1", "bal", route="rd", label="余额类")
    d.edge("led", "e", route="dr"); d.edge("bal", "e", route="dl")
    return d


def c3_2_ledger():
    d = Diagram()
    d.node("s", *grid(1, 0), "明细类表（序时账 / 辅助明细）", shape="start", max_w=215)
    d.node("rd", *grid(1, 1), "按段读取（每段 5 万行）")
    d.node("cl", *grid(1, 2), "逐行清洗：按确认好的列对应关系转换；\n认不出的列原样保存，信息不丢失", max_w=235)
    d.node("chk", *grid(1, 3), "逐行校验关键内容\n（缺凭证日期或凭证号的行整行跳过）", max_w=230)
    d.node("dd", *grid(1, 4), "重复凭证去重：同一「凭证号 + 日期 + 顺序号」\n只保留第一条", max_w=230)
    d.node("w", *grid(1, 5), "本段立即入库（随时可见进度）")
    d.node("d1", *grid(1, 6), "还有下一段？", shape="decision")
    d.node("done", *grid(3, 6), "本表完成", max_w=120)
    d.node("e", *grid(1, 7), "结束（回到上一张图的分派环节）", shape="end")
    d.edge("s", "rd"); d.edge("rd", "cl"); d.edge("cl", "chk")
    d.edge("chk", "dd"); d.edge("dd", "w"); d.edge("w", "d1")
    d.edge("d1", "rd", route="bypass", rx=590, label="有")
    d.edge("d1", "done", route="r", label="没有")
    d.edge("done", "e", route="dl")
    return d


def c3_3_balance():
    d = Diagram()
    d.node("s", *grid(1, 0), "余额类表（余额表 / 辅助余额）", shape="start", max_w=210)
    d.node("acc", *grid(1, 1), "整张表读入内存（不等逐段入库）")
    d.node("grp", *grid(1, 2), "同一科目合并：有汇总行用汇总行；\n只有带辅助项目的明细 → 自动加总成汇总行", max_w=235)
    d.node("d1", *grid(1, 3), "同一科目在多张表都出现了？", shape="decision")
    d.node("xs", *grid(0, 4), "跨表去重：真实汇总行优先于\n自动加总的行", max_w=185)
    d.node("d2", *grid(1, 4), "同一科目按多个辅助项目各列了一遍？", shape="decision", max_w=230)
    d.node("dup", *grid(2, 4), "只取其中一种，防止金额翻倍", max_w=185)
    d.node("w", *grid(1, 5), "合并结果一次性入库", max_w=170)
    d.node("e", *grid(1, 6), "结束（回到分派环节）", shape="end")
    d.edge("s", "acc"); d.edge("acc", "grp"); d.edge("grp", "d1")
    d.edge("d1", "xs", route="ld", label="是")
    d.edge("d1", "d2", label="没有")
    d.edge("xs", "w", route="dr")
    d.edge("d2", "dup", route="r", label="是")
    d.edge("d2", "w", label="没有")
    d.edge("dup", "w", route="dl")
    d.edge("w", "e")
    return d


# ───────── 第 4 章 校验 ─────────


def c4_1_rows():
    d = Diagram()
    d.node("s", *grid(1, 0), "每批数据的逐行检查", shape="start")
    d.node("blank", *grid(1, 1), "整行都是空的？", shape="decision")
    d.node("skip", *grid(3, 1), "直接跳过（不算问题）", max_w=170)
    d.node("key", *grid(1, 2), "检查关键内容：科目编码空？\n金额认不出？日期认不出？", max_w=220)
    d.node("d1", *grid(1, 3), "该行有关键内容问题？", shape="decision")
    d.node("tier", *grid(3, 3), "是关键列还是次要列？", shape="decision", max_w=185)
    d.node("blk", *grid(2, 4), "关键列 → 记为「阻断」问题", max_w=180)
    d.node("wrn", *grid(3, 4), "次要列 → 记为「提醒」问题，\n该格留空、行照常入库", max_w=200)
    d.node("nx", *grid(1, 5), "下一行 / 下一批", max_w=150)
    d.node("e", *grid(1, 6), "结束（问题清单进入汇总，见下张图）", shape="end")
    d.edge("s", "blank")
    d.edge("blank", "skip", route="r", label="是")
    d.edge("blank", "key", label="否")
    d.edge("key", "d1")
    d.edge("d1", "tier", route="r", label="有")
    d.edge("d1", "nx", label="没有")
    d.edge("tier", "blk", route="ld", label="关键列")
    d.edge("tier", "wrn", route="d", label="次要列")
    d.edge("skip", "nx", route="bypass", rx=590)
    d.edge("blk", "nx", route="dr"); d.edge("wrn", "nx", route="dl")
    d.edge("nx", "e")
    return d


def c4_2_summary():
    d = Diagram()
    d.node("s", *grid(1, 0), "全部批次校验完成", shape="start")
    d.node("sum", *grid(1, 1), "汇总问题清单：\n阻断问题 N 条、提醒问题 M 条", max_w=220)
    d.node("d1", *grid(1, 2), "存在阻断问题？", shape="decision")
    d.node("pass", *grid(0, 3), "校验通过 → 数据等待生效", max_w=190)
    d.node("d2", *grid(1, 4), "用户选择「强制生效」？", shape="decision")
    d.node("force", *grid(0, 5), "记录放行审计（谁强制、何时、\n跳过了哪些问题）→ 视同通过", max_w=205)
    d.node("fail", *grid(2, 5), "导入失败：草稿全部作废，\n展示前几条原因，可修复后重传", max_w=215)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "sum"); d.edge("sum", "d1")
    d.edge("d1", "pass", route="ld", label="没有")
    d.edge("d1", "d2", route="d", label="有")
    d.edge("d2", "force", route="ld", label="强制")
    d.edge("d2", "fail", route="rd", label="不强制")
    d.edge("force", "pass", route="dr")
    d.edge("pass", "e")
    return d


# ───────── 第 5 章 数据生效 ─────────


def c5_1_check():
    d = Diagram()
    d.node("s", *grid(1, 0), "生效前核对", shape="start")
    d.node("cnt", *grid(1, 1), "核对草稿四类数据（余额 / 序时账 /\n辅助余额 / 辅助明细）的实际行数\n与解析时记录的是否一致", max_w=245)
    d.node("d1", *grid(1, 2), "行数一致？", shape="decision")
    d.node("err", *grid(3, 2), "不一致 → 拦下生效（防止数据悄悄丢失），\n任务失败并提示", max_w=210)
    d.node("e1", *grid(3, 3), "结束", shape="end")
    d.node("snap", *grid(1, 3), "记录旧正式版当前的数据量\n（供生效记录对比审计）", max_w=210)
    d.node("e", *grid(1, 4), "结束（进入正式切换，见下张图）", shape="end")
    d.edge("s", "cnt"); d.edge("cnt", "d1")
    d.edge("d1", "err", route="r", label="不一致")
    d.edge("d1", "snap", label="一致")
    d.edge("err", "e1"); d.edge("snap", "e")
    return d


def c5_2_switch():
    d = Diagram()
    d.node("s", *grid(1, 0), "核对通过，正式切换", shape="start")
    d.node("sw", *grid(1, 1), "草稿数据 → 正式版；\n同年度旧正式版 → 历史版（可回退）", max_w=225)
    d.node("log", *grid(1, 2), "写操作记录：谁生效、何时、\n前后数据量、耗时", max_w=215)
    d.node("d1", *grid(1, 3), "重复触发？", shape="decision")
    d.node("idem", *grid(3, 3), "系统自动识别已生效，\n直接返回，不会产生两份正式数据", max_w=215)
    d.node("notify", *grid(1, 4), "通知下游模块更新\n（自动连锁，见第 6 章）", max_w=205)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.edge("s", "sw"); d.edge("sw", "log"); d.edge("log", "d1")
    d.edge("d1", "idem", route="r", label="是")
    d.edge("d1", "notify", label="否")
    d.edge("notify", "e")
    return d


# ───────── 第 6 章 自动连锁 ─────────


def c6_1_chain():
    d = Diagram()
    d.node("s", *grid(1, 0), "生效完成（系统发内部通知）", shape="start", max_w=205)
    d.node("fan", *grid(1, 1), "同时触发一串自动动作：\n科目对照 / 试算表 / 项目状态推进 /\n各类缓存刷新 / 底稿附注标「需刷新」", max_w=245)
    d.node("d1", *grid(1, 2), "科目对照生成成功？", shape="decision")
    d.node("tb", *grid(1, 3), "自动重算试算表", shape="data")
    d.node("d2", *grid(1, 4), "试算表成功？", shape="decision")
    d.node("rp", *grid(1, 5), "报表只重算受影响的行", shape="data")
    d.node("note", *grid(3, 5), "任一步失败：不影响导入结果，\n对应页面可手动重试", shape="note", max_w=205)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "fan"); d.edge("fan", "d1")
    d.edge("d1", "tb", label="成功")
    d.edge("d1", "e", route="rd", label="失败(可重试)")
    d.edge("tb", "d2"); d.edge("d2", "rp", label="成功")
    d.edge("d2", "e", route="rd", label="失败(可重试)")
    d.edge("rp", "e")
    return d


# ───────── 第 7 章 科目映射 ─────────


def c7_1_list():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（准备科目清单）", shape="start")
    d.node("cnt", *grid(1, 1), "统计系统里客户科目清单的数量")
    d.node("d1", *grid(1, 2), "清单是空的？", shape="decision")
    d.node("gen", *grid(3, 2), "从刚生效的余额表提取科目编码 + 名称\n（去重后生成客户科目清单）", max_w=215)
    d.node("d2", *grid(1, 3), "标准科目数量太少？\n（不足客户科目的 1/5）", shape="decision", max_w=210)
    d.node("gen2", *grid(3, 3), "按客户科目的一级编号\n自动补建标准科目", max_w=185)
    d.node("e", *grid(1, 4), "结束（清单就绪，进入逐个匹配）", shape="end")
    d.edge("s", "cnt"); d.edge("cnt", "d1")
    d.edge("d1", "gen", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("gen", "d2", route="dl")
    d.edge("d2", "gen2", route="r", label="是")
    d.edge("d2", "e", label="否")
    d.edge("gen2", "e", route="dl")
    return d


def c7_2_match():
    d = Diagram()
    d.node("s", *grid(1, 0), "逐个客户科目，按顺序尝试", shape="start", max_w=205)
    d.node("d1", *grid(1, 1), "① 坏账准备类？\n（按名称对应到 1231-01~05）", shape="decision", max_w=215)
    d.node("a1", *grid(3, 1), "特殊对应（最有把握，优先处理）", max_w=205)
    d.node("d2", *grid(1, 2), "② 去掉符号后的编码完全一致？", shape="decision", max_w=220)
    d.node("a2", *grid(2, 2), "采用该标准科目", max_w=150)
    d.node("d3", *grid(1, 3), "③ 编码前 4 位一致？", shape="decision")
    d.node("a3", *grid(3, 3), "采用该标准科目", max_w=150)
    d.node("d4", *grid(1, 4), "④ 一级编号一致？", shape="decision")
    d.node("a4", *grid(2, 4), "采用该标准科目", max_w=150)
    d.node("d5", *grid(1, 5), "⑤ 名称完全相同？", shape="decision")
    d.node("a5", *grid(3, 5), "采用该标准科目", max_w=150)
    d.node("d6", *grid(1, 6), "⑥ 名称去掉「-后缀」后一致？", shape="decision", max_w=215)
    d.node("a6", *grid(2, 6), "采用该标准科目", max_w=150)
    d.node("d7", *grid(1, 7), "⑦ 名称相似度高？（≥ 七成相似）", shape="decision", max_w=215)
    d.node("a7", *grid(3, 7), "采用该标准科目", max_w=150)
    d.node("none", *grid(2, 8), "都不中 → 不自动配，留给人工", max_w=185)
    d.node("e", *grid(1, 9), "结束（下一个科目）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "a1", route="r", label="是"); d.edge("d1", "d2", label="否")
    d.edge("d2", "a2", route="r", label="是"); d.edge("d2", "d3", label="否")
    d.edge("d3", "a3", route="r", label="是"); d.edge("d3", "d4", label="否")
    d.edge("d4", "a4", route="r", label="是"); d.edge("d4", "d5", label="否")
    d.edge("d5", "a5", route="r", label="是"); d.edge("d5", "d6", label="否")
    d.edge("d6", "a6", route="r", label="是"); d.edge("d6", "d7", label="否")
    d.edge("d7", "a7", route="r", label="是"); d.edge("d7", "none", route="rd", label="否")
    d.edge("a1", "e", route="bypass", rx=590)
    d.edge("a2", "d3", route="od"); d.edge("a3", "d4", route="od")
    d.edge("a4", "d5", route="od"); d.edge("a5", "d6", route="od")
    d.edge("a6", "d7", route="od")
    d.edge("a7", "e", route="dl"); d.edge("none", "e", route="dl")
    return d


def c7_3_save():
    d = Diagram()
    d.node("s", *grid(1, 0), "匹配结束，保存结果", shape="start")
    d.node("d1", *grid(1, 1), "把握程度？", shape="decision")
    d.node("ex", *grid(0, 2), "很有把握 → 标「精确」\n（置信 ≥ 0.92）", max_w=185)
    d.node("fz", *grid(2, 2), "其余 → 标「待确认」", max_w=160)
    d.node("skip", *grid(1, 3), "项目里已有对照的科目跳过\n（不按年度重复建）", max_w=200)
    d.node("d2", *grid(1, 4), "有新保存的对照？", shape="decision")
    d.node("pub", *grid(3, 4), "通知试算表自动重算", max_w=165)
    d.node("rate", *grid(1, 5), "显示完成率 = 已映射 / 客户科目总数\n（未匹配清单留给人工补充）", max_w=230)
    d.node("e", *grid(1, 6), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "ex", route="ld", label="高")
    d.edge("d1", "fz", route="rd", label="一般")
    d.edge("ex", "skip", route="dr"); d.edge("fz", "skip", route="dl")
    d.edge("skip", "d2")
    d.edge("d2", "pub", route="r", label="有")
    d.edge("d2", "rate", label="没有")
    d.edge("pub", "rate", route="dl")
    d.edge("rate", "e")
    return d


# ───────── 第 8 章 试算表 ─────────


def c8_1_agg():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（明细归集）", shape="start")
    d.node("src", *grid(1, 1), "取正式账套的余额数据", shape="data")
    d.node("leaf", *grid(1, 2), "只统计「最明细」的科目\n（下面没有更细科目的那级），防止父子重复累加", max_w=240)
    d.node("mp", *grid(1, 3), "按对照关系归集到标准科目；\n明细科目自己没配对照的，继承最近一级已配的父科目", max_w=245)
    d.node("sum", *grid(1, 4), "按标准科目汇总（期末、期初、本期借方、本期贷方）", max_w=235)
    d.node("e", *grid(1, 5), "结束（进入方向统一）", shape="end")
    for a, b in [("s", "src"), ("src", "leaf"), ("leaf", "mp"), ("mp", "sum"), ("sum", "e")]:
        d.edge(a, b)
    return d


def c8_2_dir():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（借贷方向统一）", shape="start")
    d.node("d1", *grid(1, 1), "源数据是什么样式？", shape="decision")
    d.node("f1", *grid(0, 2), "借贷分两列：金额 = 借 − 贷", max_w=175)
    d.node("f2", *grid(1, 2), "一列金额 + 方向列：按方向\n加正负号", max_w=180)
    d.node("f3", *grid(2, 2), "只有一列金额：按原值", max_w=165)
    d.node("cat", *grid(1, 3), "系统判断科目应属什么方向：\n备抵科目（累计折旧等）→ 贷方；库存股 → 借方；\n其余按类别（负债权益收入 → 贷方）", max_w=245)
    d.node("store", *grid(1, 4), "贷方类按正数保存，借方类按净额保存\n（报表公式直接可用）", max_w=225)
    d.node("d2", *grid(1, 5), "算出来是负数？", shape="decision")
    d.node("anom", *grid(3, 5), "保留负数并标记异常\n（提示方向与常规相反，供人工核对）", max_w=220)
    d.node("ok", *grid(1, 6), "方向统一完成", max_w=150)
    d.node("e", *grid(1, 7), "结束（进入分类写入）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "f1", route="ld", label="借贷两列")
    d.edge("d1", "f2", label="金额+方向")
    d.edge("d1", "f3", route="rd", label="只有金额")
    d.edge("f1", "cat", route="dr"); d.edge("f2", "cat"); d.edge("f3", "cat", route="dl")
    d.edge("cat", "store"); d.edge("store", "d2")
    d.edge("d2", "anom", route="r", label="是")
    d.edge("d2", "ok", label="否")
    d.edge("anom", "ok", route="dl")
    d.edge("ok", "e")
    return d


def c8_3_write():
    d = Diagram()
    d.node("s", *grid(1, 0), "汇总完成，分类写入", shape="start")
    d.node("d1", *grid(1, 1), "收入 / 成本类科目（5、6 开头）？", shape="decision", max_w=225)
    d.node("d2", *grid(0, 2), "本期有发生额？", shape="decision")
    d.node("pl", *grid(0, 3), "取本期发生额（期初为 0）", max_w=175)
    d.node("fb", *grid(1, 3), "没有发生额 → 退回期末余额，\n并记录一条提示清单", max_w=205)
    d.node("bs", *grid(2, 2), "资产负债权益类：按方向取期末 / 期初金额", max_w=215)
    d.node("w", *grid(1, 4), "写入「未审数」到试算表页面\n（同口径科目只留一行，不重不漏）", max_w=235)
    d.node("e", *grid(1, 5), "结束（进入调整与审定）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "d2", route="ld", label="是")
    d.edge("d2", "pl", route="ld", label="有")
    d.edge("d2", "fb", route="r", label="没有")
    d.edge("d1", "bs", route="rd", label="否")
    d.edge("pl", "w", route="dr"); d.edge("fb", "w"); d.edge("bs", "w", route="dl")
    d.edge("w", "e")
    return d


def c8_4_adj():
    d = Diagram()
    d.node("s", *grid(1, 0), "未审数完成", shape="start")
    d.node("adj", *grid(1, 1), "取「已审批」的调整分录\n（草稿 / 已驳回的不算；底稿出的调整单独计）", max_w=235)
    d.node("sign", *grid(1, 2), "把分录借贷差额转成科目方向一致的符号\n（贷方类科目取反）", max_w=225)
    d.node("w", *grid(1, 3), "调整数写入试算表的调整列", max_w=195)
    d.node("aud", *grid(1, 4), "审定数 = 未审数 + 调整数 + 底稿调整", max_w=225)
    d.node("e", *grid(1, 5), "结束（试算表页面三个数都可见）", shape="end")
    for a, b in [("s", "adj"), ("adj", "sign"), ("sign", "w"), ("w", "aud"), ("aud", "e")]:
        d.edge(a, b)
    return d


# ───────── 第 9 章 报表 ─────────


def c9_1_prep():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（报表准备）", shape="start")
    d.node("tpl", *grid(1, 1), "确定适用模板：国企 / 上市 × 单体 / 合并；\n项目可在模板上单独覆盖个别行的公式", max_w=240)
    d.node("d1", *grid(1, 2), "试算表是最新的？", shape="decision")
    d.node("rc", *grid(3, 2), "先自动重算试算表\n（重算失败 → 本次不生成）", max_w=195)
    d.node("cfg", *grid(1, 3), "加载模板全部行 + 项目覆盖的公式", max_w=210)
    d.node("e", *grid(1, 4), "结束（进入逐行计算）", shape="end")
    d.edge("s", "tpl"); d.edge("tpl", "d1")
    d.edge("d1", "rc", route="r", label="不是")
    d.edge("d1", "cfg", label="是")
    d.edge("rc", "cfg", route="dl")
    d.edge("cfg", "e")
    return d


def c9_2_rows():
    d = Diagram()
    d.node("s", *grid(1, 0), "全部报表行准备计算", shape="start")
    d.node("order", *grid(1, 1), "自动排计算顺序：先算被别的行引用的行；\n互相引用的行直接标记失败（不会死循环）", max_w=245)
    d.node("d1", *grid(1, 2), "这一行有公式？", shape="decision")
    d.node("fe", *grid(0, 3), "按公式从试算表取数计算\n（支持跨行、跨表引用）", max_w=195)
    d.node("fix", *grid(2, 3), "人工维护行：取填写的固定值", max_w=185)
    d.node("d2", *grid(1, 4), "算出来了？", shape="decision")
    d.node("stale", *grid(3, 4), "保留上次数值 + 标记「已过期」\n（新行留空），绝不显示错数", max_w=215)
    d.node("ok", *grid(1, 5), "写入本期数值", max_w=150)
    d.node("e", *grid(1, 6), "结束（下一行，直到全部算完）", shape="end")
    d.edge("s", "order"); d.edge("order", "d1")
    d.edge("d1", "fe", route="ld", label="有")
    d.edge("d1", "fix", route="rd", label="没有")
    d.edge("fe", "d2", route="dr"); d.edge("fix", "d2")
    d.edge("d2", "stale", route="r", label="算不出")
    d.edge("d2", "ok", label="能")
    d.edge("stale", "e", route="dl"); d.edge("ok", "e")
    return d


def c9_3_cache():
    d = Diagram()
    d.node("s", *grid(1, 0), "六张报表全部算完", shape="start")
    d.node("cache", *grid(1, 1), "每张报表结果缓存 10 分钟\n（期间打开页面秒开）", max_w=210)
    d.node("ver", *grid(1, 2), "打上「哪一次生成」的版本标记", max_w=205)
    d.node("notify", *grid(1, 3), "通知前端刷新：本次变动的行清单", max_w=210)
    d.node("view", *grid(1, 4), "用户查看 / 导出报表", max_w=170)
    d.node("e", *grid(1, 5), "结束", shape="end")
    for a, b in [("s", "cache"), ("cache", "ver"), ("ver", "notify"),
                 ("notify", "view"), ("view", "e")]:
        d.edge(a, b)
    return d


# ───────── 第 10 章 上期数 ─────────


def c10_1_bs():
    d = Diagram()
    d.node("s", *grid(1, 0), "资产负债表 / 减值准备表的上期数", shape="start", max_w=225)
    d.node("d1", *grid(1, 1), "本年试算表里有期初余额？", shape="decision")
    d.node("op", *grid(1, 2), "有：用期初余额按同样公式计算\n（调整按 0 计），结果缓存供别的行引用", max_w=235)
    d.node("none", *grid(3, 2), "没有 → 留空（不显示 0）", max_w=180)
    d.node("e", *grid(1, 3), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "op", label="有")
    d.edge("d1", "none", route="r", label="没有")
    d.edge("op", "e"); d.edge("none", "e", route="dl")
    return d


def c10_2_is():
    d = Diagram()
    d.node("s", *grid(1, 0), "利润表等期间表的上期数（依次找）", shape="start", max_w=225)
    d.node("d1", *grid(1, 1), "本系统有去年的试算表？", shape="decision")
    d.node("same", *grid(0, 2), "按同样公式重算去年数", max_w=165)
    d.node("d2", *grid(1, 2), "有「上年项目」？（同公司、相邻年度）", shape="decision", max_w=225)
    d.node("last", *grid(0, 3), "读上年项目的报表数\n（行码和行名都对上才取值）", max_w=190)
    d.node("d3", *grid(1, 3), "上年项目有试算表？", shape="decision")
    d.node("calc", *grid(2, 3), "按公式在上年试算表上计算", max_w=180)
    d.node("none", *grid(1, 4), "都没有 → 留空（不显示 0）", max_w=185)
    d.node("e", *grid(1, 5), "结束（一格失败只空一格，不影响其他行）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "same", route="ld", label="有")
    d.edge("d1", "d2", label="没有")
    d.edge("d2", "last", route="ld", label="有")
    d.edge("d2", "d3", label="没有")
    d.edge("d3", "calc", route="r", label="有")
    d.edge("d3", "none", label="没有")
    d.edge("same", "e", route="bypass", rx=255); d.edge("last", "e", route="dr")
    d.edge("calc", "e", route="dl"); d.edge("none", "e")
    return d


# ───────── 第 11 章 审核与质检 ─────────


def c11_1_audit():
    d = Diagram()
    d.node("s", *grid(1, 0), "点击「报表审核」", shape="start")
    d.node("c1", *grid(1, 1), "提示性检查：行里有数且不为 0 → 通过", max_w=225)
    d.node("c2", *grid(1, 2), "逻辑性检查：当前一律显示「通过」\n（真正的逻辑校验尚未实现，界面如实呈现）", max_w=245)
    d.node("sum", *grid(1, 3), "汇总展示检查结果", max_w=170)
    d.node("e", *grid(1, 4), "结束", shape="end")
    d.node("note", *grid(3, 2), "系统里另有 4 条「真」平衡校验：\n资产合计 vs 负债权益总计、负债+权益=总计、\n净利润跨表提示、现金流量表 vs 资产负债表现金", shape="note", max_w=240)
    for a, b in [("s", "c1"), ("c1", "c2"), ("c2", "sum"), ("sum", "e")]:
        d.edge(a, b)
    return d


def c11_2_dqc():
    d = Diagram()
    d.node("s", *grid(1, 0), "点击「数据质量检查」（5 项）", shape="start", max_w=200)
    d.node("five", *grid(1, 1), "① 资产 = 负债 + 权益（±1 元）\n② 借贷合计平衡\n③ 期初 + 发生 = 期末\n④ 科目映射完整率（≥80% 警告，否则阻断）\n⑤ 利润勾稽提示（需人工确认）", max_w=250)
    d.node("d1", *grid(1, 2), "发现不平衡？", shape="decision")
    d.node("blk", *grid(3, 2), "标红提示（阻断级），\n点击差异可穿透到具体凭证", max_w=210)
    d.node("pass", *grid(0, 3), "绿色通过", max_w=120)
    d.node("e", *grid(1, 4), "结束", shape="end")
    d.edge("s", "five"); d.edge("five", "d1")
    d.edge("d1", "blk", route="r", label="是")
    d.edge("d1", "pass", route="ld", label="否")
    d.edge("blk", "e", route="dl"); d.edge("pass", "e", route="dr")
    return d


# ───────── 第 12 章 失败重试与取消 ─────────


def c12_1_auto():
    d = Diagram()
    d.node("s", *grid(1, 0), "系统每轮自动巡检", shape="start")
    d.node("d1", *grid(1, 1), "任务心跳超时 / 停滞超 2 小时？", shape="decision", max_w=220)
    d.node("mark", *grid(3, 1), "标记为「超时 / 中断」", max_w=160)
    d.node("rec", *grid(1, 2), "中断任务自动判定恢复方式：\n已生效 → 只补收尾；校验已过 → 只做生效；\n否则 → 清草稿整单重跑", max_w=245)
    d.node("orphan", *grid(1, 3), "被取消任务遗留的草稿自动清理", max_w=210)
    d.node("q", *grid(1, 4), "把所有待执行任务重新拉起", max_w=190)
    d.node("e", *grid(1, 5), "结束（下一轮巡检）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "mark", route="r", label="是")
    d.edge("d1", "rec", label="否")
    d.edge("mark", "rec", route="dl")
    d.edge("rec", "orphan"); d.edge("orphan", "q"); d.edge("q", "e")
    return d


def c12_2_user():
    d = Diagram()
    d.node("s", *grid(1, 0), "用户看到失败提示", shape="start")
    d.node("info", *grid(1, 1), "展示失败原因 + 「重试」按钮", max_w=205)
    d.node("d1", *grid(1, 2), "重试次数未超限？", shape="decision")
    d.node("retry", *grid(0, 3), "回到队列重新执行", max_w=160)
    d.node("admin", *grid(2, 3), "提示联系管理员；管理员可接管\n（任务无响应超 5 分钟、需管理角色）", max_w=230)
    d.node("resume", *grid(1, 4), "管理员可手动指定从哪一步续跑", max_w=215)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.edge("s", "info"); d.edge("info", "d1")
    d.edge("d1", "retry", route="ld", label="未超限")
    d.edge("d1", "admin", route="rd", label="已超限")
    d.edge("retry", "e", route="dr")
    d.edge("admin", "resume", route="ld"); d.edge("resume", "e")
    return d


ALL = {
    "c1_1_sec": (c1_1_sec, "上传与安全检查"),
    "c1_2_type": (c1_2_type, "文件与表类型识别"),
    "c1_3_header": (c1_3_header, "表头与列识别"),
    "c1_4_year": (c1_4_year, "年度识别与确认"),
    "c2_1_check": (c2_1_check, "提交前检查"),
    "c2_2_queue": (c2_2_queue, "排队与进度"),
    "c3_1_draft": (c3_1_draft, "草稿区与分派"),
    "c3_2_ledger": (c3_2_ledger, "明细类入库节奏"),
    "c3_3_balance": (c3_3_balance, "余额类合并去重"),
    "c4_1_rows": (c4_1_rows, "逐行检查"),
    "c4_2_summary": (c4_2_summary, "问题汇总与结论"),
    "c5_1_check": (c5_1_check, "生效前核对"),
    "c5_2_switch": (c5_2_switch, "正式切换与留痕"),
    "c6_1_chain": (c6_1_chain, "连锁触发与容错"),
    "c7_1_list": (c7_1_list, "科目清单准备"),
    "c7_2_match": (c7_2_match, "匹配尝试顺序"),
    "c7_3_save": (c7_3_save, "结果保存与完成率"),
    "c8_1_agg": (c8_1_agg, "明细归集"),
    "c8_2_dir": (c8_2_dir, "借贷方向统一"),
    "c8_3_write": (c8_3_write, "分类写入未审数"),
    "c8_4_adj": (c8_4_adj, "调整数与审定数"),
    "c9_1_prep": (c9_1_prep, "报表准备"),
    "c9_2_rows": (c9_2_rows, "逐行计算"),
    "c9_3_cache": (c9_3_cache, "缓存与查看"),
    "c10_1_bs": (c10_1_bs, "时点表上期数"),
    "c10_2_is": (c10_2_is, "期间表上期数"),
    "c11_1_audit": (c11_1_audit, "报表审核"),
    "c11_2_dqc": (c11_2_dqc, "数据质量检查"),
    "c12_1_auto": (c12_1_auto, "系统自动恢复"),
    "c12_2_user": (c12_2_user, "用户重试与接管"),
}

if __name__ == "__main__":
    for name, (fn, _label) in ALL.items():
        size = fn().save(os.path.join(OUT, name + ".png"))
        print(name, size)
