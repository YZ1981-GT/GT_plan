# -*- coding: utf-8 -*-
"""业务版流程图：面向产品/业务读者，全业务语言，14 张。"""
import os
from fc_engine import Diagram, grid

OUT = r"D:\java\GT_plan\flowcharts_biz"
os.makedirs(OUT, exist_ok=True)


def b00_overview():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("up", *grid(1, 1), "上传账套文件（余额表 / 序时账 / 辅助表；\n支持 Excel、CSV、ZIP）", shape="io", max_w=235)
    d.node("rec", *grid(1, 2), "系统自动识别：每张表是什么、每列是什么、\n账套是哪一年", max_w=235)
    d.node("d1", *grid(1, 3), "识别结果都明确吗？", shape="decision")
    d.node("cfm", *grid(3, 3), "请用户人工确认或补充\n「哪一列是什么」", max_w=195)
    d.node("sub", *grid(1, 4), "提交导入任务（进入队列等待）")
    d.node("parse", *grid(1, 5), "后台解析并写入「草稿区」\n（不影响现有正式数据，可随时取消）", max_w=235)
    d.node("chk", *grid(1, 6), "数据校验（逐行检查关键内容）")
    d.node("d2", *grid(1, 7), "有阻断级问题？", shape="decision")
    d.node("fail", *grid(3, 7), "导入失败：草稿作废，\n提示前几条原因，可修复后重传", max_w=210)
    d.node("e1", *grid(3, 8), "结束", shape="end")
    d.node("act", *grid(1, 8), "数据正式生效\n（同年度旧数据自动归档，可回退）", max_w=215)
    d.node("chain", *grid(1, 9), "系统自动连锁：科目对照 → 试算表 → 报表\n（全程无需操作）", max_w=235)
    d.node("view", *grid(1, 10), "用户查看报表、跑数据质量检查")
    d.node("e", *grid(1, 11), "结束", shape="end")
    for a, b in [("s", "up"), ("up", "rec"), ("rec", "d1"), ("cfm", "sub"),
                 ("sub", "parse"), ("parse", "chk"), ("chk", "d2"),
                 ("fail", "e1"), ("d2", "act"), ("act", "chain"),
                 ("chain", "view"), ("view", "e")]:
        d.edge(a, b)
    d.edge("d1", "cfm", route="r", label="有疑问")
    d.edge("d1", "sub", label="明确")
    d.edge("d2", "fail", route="r", label="有")
    d.edge("d2", "act", label="没有")
    return d


def b01_upload():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始", shape="start")
    d.node("sel", *grid(1, 1), "选择文件上传（xlsx / xlsm / csv / tsv / ZIP，\nZIP 自动展开里面的文件）", shape="io", max_w=240)
    d.node("sec", *grid(1, 2), "系统安全检查：文件大小上限、拦截宏与外部链接、\n损坏文件识别", max_w=235)
    d.node("d1", *grid(1, 3), "文件安全？", shape="decision")
    d.node("rej", *grid(3, 3), "提示不能上传的原因", max_w=185)
    d.node("e1", *grid(3, 4), "结束", shape="end")
    d.node("d2", *grid(1, 4), "必要的表都齐了吗？\n（至少需要：余额表 + 序时账）", shape="decision", max_w=225)
    d.node("miss", *grid(0, 5), "提示缺少哪类表，请补传", max_w=185)
    d.node("me", *grid(0, 6), "结束", shape="end")
    d.node("id", *grid(1, 5), "系统识别：每张工作表是哪类表（余额表/序时账/…）、\n每一列是什么、账套年度；识别不到的表自动跳过", max_w=250)
    d.node("d3", *grid(1, 6), "有识别不准或被跳过的表？", shape="decision")
    d.node("user", *grid(3, 6), "请用户人工确认「哪一列是什么」；\n确认过的对应关系，下次同一文件优先沿用", max_w=240)
    d.node("done", *grid(1, 7), "生成识别报告（含被跳过表的原因），\n允许提交导入", max_w=235)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "sel"); d.edge("sel", "sec"); d.edge("sec", "d1")
    d.edge("d1", "rej", route="r", label="不安全")
    d.edge("d1", "d2", label="安全")
    d.edge("rej", "e1")
    d.edge("d2", "miss", route="ld", label="不齐")
    d.edge("d2", "id", label="齐全")
    d.edge("miss", "me"); d.edge("id", "d3")
    d.edge("d3", "user", route="r", label="有")
    d.edge("d3", "done", label="没有")
    d.edge("user", "done", route="dl")
    d.edge("done", "e")
    return d


def b02_submit():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（点击「提交导入」）", shape="start", max_w=200)
    d.node("d1", *grid(1, 1), "同项目同年度已有进行中的任务？", shape="decision", max_w=225)
    d.node("wait", *grid(3, 1), "提示：请等当前任务完成\n或取消后再试", max_w=180)
    d.node("e1", *grid(3, 2), "结束", shape="end")
    d.node("d2", *grid(1, 2), "本次数据量与历史相比\n明显异常？", shape="decision", max_w=210)
    d.node("cfm", *grid(0, 3), "弹窗请用户确认\n「仍然提交」", max_w=165)
    d.node("q", *grid(1, 3), "任务进入队列，页面显示排队位置", max_w=225)
    d.node("w", *grid(1, 4), "等待后台执行（进度条实时更新：\n识别 → 解析 → 校验 → 生效）", max_w=235)
    d.node("e", *grid(1, 5), "结束（任务进行中，可随时取消）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "wait", route="r", label="有")
    d.edge("d1", "d2", label="没有")
    d.edge("wait", "e1")
    d.edge("d2", "cfm", route="ld", label="是")
    d.edge("d2", "q", label="否")
    d.edge("cfm", "q", route="dr")
    d.edge("q", "w"); d.edge("w", "e")
    return d


def b03_parse():
    d = Diagram()
    d.node("s", *grid(1, 0), "后台解析开始（用户只需等待，可随时取消）", max_w=230)
    d.node("draft", *grid(1, 1), "先建一份「草稿数据区」：\n所有解析结果先进草稿，不影响现有正式数据", max_w=235)
    d.node("loop", *grid(1, 2), "逐个工作表解析\n（大文件自动按每 5 万行一段处理）", max_w=225)
    d.node("d1", *grid(1, 3), "表类型？", shape="decision")
    d.node("led", *grid(0, 4), "明细类（序时账 / 辅助明细）：\n边解析边入库，随时可见进度", max_w=215)
    d.node("bal", *grid(2, 4), "余额类（余额表 / 辅助余额）：\n整表读完、合并去重后一次性入库", max_w=225)
    d.node("all", *grid(1, 5), "全部工作表解析完成", shape="data")
    d.node("e", *grid(1, 6), "进入数据校验（下一环节）", shape="end")
    d.edge("s", "draft"); d.edge("draft", "loop"); d.edge("loop", "d1")
    d.edge("d1", "led", route="ld", label="明细类")
    d.edge("d1", "bal", route="rd", label="余额类")
    d.edge("led", "all", route="dr"); d.edge("bal", "all", route="dl")
    d.edge("all", "e")
    return d


def b04_validation():
    d = Diagram()
    d.node("s", *grid(1, 0), "数据校验开始（草稿数据上）", shape="start")
    d.node("chk", *grid(1, 1), "逐行检查关键内容：科目编码是否为空、\n金额与日期能否识别", max_w=230)
    d.node("d1", *grid(1, 2), "该行关键内容有问题？", shape="decision")
    d.node("bad", *grid(3, 2), "该行不入库，问题记录进报告", max_w=195)
    d.node("d2", *grid(1, 3), "问题属于「阻断级」\n（如金额无法识别）？", shape="decision", max_w=205)
    d.node("warn", *grid(3, 3), "仅提醒：该行照常入库，\n次要字段留空，问题记入详情", max_w=215)
    d.node("gate", *grid(1, 4), "汇总所有问题：存在阻断级问题？", shape="decision", max_w=225)
    d.node("force", *grid(0, 5), "用户确认「强制生效」\n（仅非致命问题可强制，\n系统留下放行记录）", max_w=190)
    d.node("fail", *grid(3, 5), "导入失败：草稿数据全部作废，\n提示前几条原因；修复文件后重新上传", max_w=225)
    d.node("e1", *grid(3, 6), "结束", shape="end")
    d.node("ok", *grid(1, 6), "校验通过，数据等待生效", max_w=190)
    d.node("e", *grid(1, 7), "结束（进入数据生效环节）", shape="end")
    d.edge("s", "chk"); d.edge("chk", "d1")
    d.edge("d1", "bad", route="r", label="有")
    d.edge("d1", "d2", label="没有")
    d.edge("d2", "warn", route="r", label="仅提醒级")
    d.edge("warn", "gate", route="dl")
    d.edge("d2", "gate", label="阻断级")
    d.edge("gate", "force", route="ld", label="有 + 用户强制")
    d.edge("gate", "fail", route="dr", label="有 + 不强制")
    d.edge("fail", "e1")
    d.edge("gate", "ok", label="没有")
    d.edge("force", "ok", route="dr")
    d.edge("ok", "e")
    return d


def b05_activate():
    d = Diagram()
    d.node("s", *grid(1, 0), "数据生效开始", shape="start")
    d.node("act", *grid(1, 1), "草稿数据正式生效")
    d.node("old", *grid(1, 2), "同年度的旧正式版自动变为「历史版」\n（数据保留，可整体回退）", max_w=235)
    d.node("log", *grid(1, 3), "系统记录操作痕迹：谁生效、什么时间、\n四类数据各多少行、耗时", max_w=235)
    d.node("d1", *grid(1, 4), "实际行数与预期一致？", shape="decision")
    d.node("err", *grid(3, 4), "生效被拦下（防止数据悄悄丢失），\n任务失败并提示", max_w=210)
    d.node("e1", *grid(3, 5), "结束", shape="end")
    d.node("ok", *grid(1, 5), "生效完成，通知各下游模块更新", max_w=205)
    d.node("e", *grid(1, 6), "结束（进入自动连锁，见下一章）", shape="end")
    d.edge("s", "act"); d.edge("act", "old"); d.edge("old", "log")
    d.edge("log", "d1")
    d.edge("d1", "err", route="r", label="不一致")
    d.edge("d1", "ok", label="一致")
    d.edge("err", "e1"); d.edge("ok", "e")
    return d


def b06_chain():
    d = Diagram()
    d.node("s", *grid(1, 0), "数据正式生效（系统发出内部通知）", shape="start", max_w=220)
    d.node("map", *grid(1, 1), "自动生成 / 更新科目对照关系\n（客户科目 ↔ 标准科目）", max_w=225)
    d.node("tb", *grid(1, 2), "自动汇总生成试算表")
    d.node("rp", *grid(1, 3), "报表自动重算（只重算受影响的行，\n不必整表重来）", max_w=225)
    d.node("st", *grid(1, 4), "其他模块同步标记「数据已更新，\n内容需刷新」：底稿、附注等", max_w=235)
    d.node("e", *grid(1, 5), "结束（全程用户无感知，几秒到几分钟）", shape="end")
    d.node("note", *grid(3, 4), "任一连锁步骤失败不影响导入结果，\n可在对应页面手动重试", shape="note", max_w=210)
    for a, b in [("s", "map"), ("map", "tb"), ("tb", "rp"), ("rp", "st"), ("st", "e")]:
        d.edge(a, b)
    return d


def b07_mapping():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（数据生效后自动触发）", max_w=205)
    d.node("get", *grid(1, 1), "取出账套里的全部客户科目")
    d.node("d1", *grid(1, 2), "系统还没有客户科目清单？", shape="decision")
    d.node("gen", *grid(3, 2), "从刚生效的余额表\n自动整理生成一份", max_w=185)
    d.node("d2", *grid(1, 3), "标准科目数量太少？\n（不足客户科目的 1/5）", shape="decision", max_w=210)
    d.node("gen2", *grid(3, 3), "按客户科目的一级编号\n自动补建标准科目", max_w=185)
    d.node("match", *grid(1, 4), "逐个科目自动寻找对应标准科目，顺序：\n坏账准备类 → 编码完全一致 → 编码前 4 位 →\n一级编号 → 名称相同 → 名称去后缀 → 名称相似", max_w=255)
    d.node("d3", *grid(1, 5), "找到对应的标准科目？", shape="decision")
    d.node("save", *grid(0, 6), "保存对照：很有把握标「精确」，\n其余标「待确认」", max_w=195)
    d.node("man", *grid(2, 6), "留给人工处理", max_w=140)
    d.node("rate", *grid(1, 7), "显示自动映射完成率（已映射 / 客户科目总数）", max_w=235)
    d.node("e", *grid(1, 8), "结束（未匹配科目在映射页可人工补充）", shape="end")
    d.edge("s", "get"); d.edge("get", "d1")
    d.edge("d1", "gen", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("gen", "d2", route="dl")
    d.edge("d2", "gen2", route="r", label="是")
    d.edge("d2", "match", label="否")
    d.edge("gen2", "match", route="dl")
    d.edge("match", "d3")
    d.edge("d3", "save", route="ld", label="是")
    d.edge("d3", "man", route="rd", label="否")
    d.edge("save", "rate", route="dr"); d.edge("man", "rate", route="dl")
    d.edge("rate", "e")
    return d


def b08_tb():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（生成试算表）", shape="start")
    d.node("src", *grid(1, 1), "取正式账套的余额数据", shape="data")
    d.node("leaf", *grid(1, 2), "只统计最明细级科目\n（防止父子科目重复累加）", max_w=215)
    d.node("mp", *grid(1, 3), "按对照关系归集到标准科目")
    d.node("dir", *grid(1, 4), "统一借贷方向：贷方类科目（负债/权益/收入）\n按正数保存，报表公式直接可用", max_w=235)
    d.node("d1", *grid(1, 5), "收入 / 成本类科目（5、6 开头）？", shape="decision", max_w=220)
    d.node("d2", *grid(0, 6), "本期有发生额？", shape="decision")
    d.node("pl", *grid(0, 7), "取本期发生额，期初为 0", max_w=175)
    d.node("fb", *grid(1, 7), "余额表里没有发生额：退回期末余额，\n并记录一条提示", max_w=220)
    d.node("bs", *grid(2, 6), "资产负债权益类：按方向取期末/期初金额", max_w=215)
    d.node("w", *grid(1, 8), "生成「未审数」写入试算表页面", max_w=210)
    d.node("adj", *grid(1, 9), "汇总已审批的调整分录 → 调整数", max_w=215)
    d.node("aud", *grid(1, 10), "审定数 = 未审数 + 调整数（底稿调整另计入）", max_w=240)
    d.node("e", *grid(1, 11), "结束（试算表页面可查，报表从这里取数）", shape="end")
    d.edge("s", "src"); d.edge("src", "leaf"); d.edge("leaf", "mp")
    d.edge("mp", "dir"); d.edge("dir", "d1")
    d.edge("d1", "d2", route="ld", label="是")
    d.edge("d2", "pl", route="ld", label="有")
    d.edge("d2", "fb", route="r", label="没有")
    d.edge("d1", "bs", route="rd", label="否")
    d.edge("pl", "w", route="dr"); d.edge("fb", "w"); d.edge("bs", "w", route="dl")
    d.edge("w", "adj"); d.edge("adj", "aud"); d.edge("aud", "e")
    return d


def b09_report():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（生成报表）", shape="start")
    d.node("tpl", *grid(1, 1), "选择适用模板：国企 / 上市 × 单体 / 合并\n（个别行可按项目单独调整公式）", max_w=235)
    d.node("chk", *grid(1, 2), "先确保试算表是最新\n（必要时自动重算，重算失败则不生成）", max_w=235)
    d.node("order", *grid(1, 3), "按报表行顺序逐行计算：\n先算被别的行引用的行；六张报表按固定顺序", max_w=240)
    d.node("d1", *grid(1, 4), "该行能算出来吗？", shape="decision")
    d.node("stale", *grid(3, 4), "保留上次数值并标记「已过期」，\n绝不显示错误的数字", max_w=210)
    d.node("ok", *grid(1, 5), "写入本期数值", max_w=150)
    d.node("cache", *grid(1, 6), "全部完成 → 结果缓存 10 分钟，页面秒开", max_w=225)
    d.node("e", *grid(1, 7), "结束（可查看/导出报表）", shape="end")
    d.node("note", *grid(3, 6), "生成报表不自动检查「资产 = 负债 + 权益」，\n请使用「数据质量检查」；审核里的逻辑检查\n当前一律显示通过（真校验待实现）", shape="note", max_w=235)
    d.edge("s", "tpl"); d.edge("tpl", "chk"); d.edge("chk", "order")
    d.edge("order", "d1")
    d.edge("d1", "stale", route="r", label="算不出")
    d.edge("d1", "ok", label="能")
    d.edge("stale", "cache", route="dl"); d.edge("ok", "cache")
    d.edge("cache", "e")
    return d


def b10_prior():
    d = Diagram()
    d.node("s", *grid(1, 0), "开始（计算报表的「上期数」列）", max_w=210)
    d.node("d1", *grid(1, 1), "资产负债表 / 减值准备表？", shape="decision")
    d.node("op", *grid(0, 2), "用本年期初余额按同样公式计算", max_w=185)
    d.node("d2", *grid(1, 2), "期间表（利润表等）：本系统有去年试算表？", shape="decision", max_w=230)
    d.node("same", *grid(1, 3), "按同样公式重算去年数", max_w=175)
    d.node("d3", *grid(1, 4), "有「上年项目」？", shape="decision")
    d.node("last", *grid(0, 5), "读上年项目的报表数\n（行名能对上才取值）", max_w=180)
    d.node("d4", *grid(1, 5), "上年项目有试算表？", shape="decision")
    d.node("calc", *grid(2, 5), "按公式在上年试算表上计算", max_w=185)
    d.node("none", *grid(1, 6), "都找不到 → 留空（不显示 0）", max_w=190)
    d.node("e", *grid(1, 7), "结束（单个格子算不出就留空，不影响其他行）", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "op", route="ld", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "same", label="有")
    d.edge("d2", "d3", route="d", label="没有")
    d.edge("same", "e", route="dr")
    d.edge("d3", "last", route="ld", label="有")
    d.edge("d3", "d4", label="没有")
    d.edge("d4", "calc", route="rd", label="有")
    d.edge("d4", "none", label="没有")
    d.edge("op", "e", route="dr"); d.edge("last", "e", route="dr")
    d.edge("calc", "e", route="dl"); d.edge("none", "e")
    return d


def b11_audit():
    d = Diagram()
    d.node("s", *grid(1, 0), "报表出数之后的两道检查", shape="start")
    d.node("audit", *grid(1, 1), "「报表审核」按钮：\n① 提示性检查——行里有数就算通过\n② 逻辑性检查——当前一律显示「通过」\n（真校验尚未实现，界面如实呈现）", max_w=245)
    d.node("dqc", *grid(1, 2), "「数据质量检查」按钮（5 项）：\n· 资产 = 负债 + 所有者权益（±1 元）\n· 借贷合计是否平衡\n· 期初 + 发生 = 期末\n· 科目映射完整率（≥80% 警告）\n· 利润勾稽提示（需人工确认）", max_w=255)
    d.node("d1", *grid(1, 3), "发现不平衡？", shape="decision")
    d.node("blk", *grid(3, 3), "标红提示（阻断级），\n点击差异可穿透到凭证", max_w=205)
    d.node("pass", *grid(0, 4), "绿色通过", max_w=120)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.node("note", *grid(3, 4), "生成报表的过程不做平衡校验，\n平衡问题只有手动跑检查才能发现", shape="note", max_w=215)
    d.edge("s", "audit"); d.edge("audit", "dqc"); d.edge("dqc", "d1")
    d.edge("d1", "blk", route="r", label="是")
    d.edge("d1", "pass", route="ld", label="否")
    d.edge("blk", "e", route="dl"); d.edge("pass", "e", route="dr")
    return d


def b12_fail_retry():
    d = Diagram()
    d.node("s", *grid(1, 0), "任务失败 / 超时", shape="start")
    d.node("judge", *grid(1, 1), "系统自动判断卡在哪一步", max_w=190)
    d.node("d1", *grid(1, 2), "已到收尾阶段（数据已生效）？", shape="decision", max_w=220)
    d.node("cont", *grid(3, 2), "从断点继续，只补完剩余步骤", max_w=195)
    d.node("d2", *grid(1, 3), "解析与校验已完成？", shape="decision")
    d.node("act2", *grid(3, 3), "只重做「生效」及之后", max_w=175)
    d.node("restart", *grid(1, 4), "清空草稿数据，整单重跑", max_w=190)
    d.node("user", *grid(1, 5), "用户看到：失败原因说明 + 「重试」按钮", max_w=225)
    d.node("d3", *grid(1, 6), "重试次数未超限？", shape="decision")
    d.node("retry", *grid(3, 6), "回到队列重新执行", max_w=165)
    d.node("admin", *grid(3, 7), "提示联系管理员；\n心跳长时间无响应时管理员可「接管」", max_w=220)
    d.node("e", *grid(1, 8), "结束", shape="end")
    d.edge("s", "judge"); d.edge("judge", "d1")
    d.edge("d1", "cont", route="r", label="是")
    d.edge("d1", "d2", label="否")
    d.edge("d2", "act2", route="r", label="是")
    d.edge("d2", "restart", label="否")
    d.edge("cont", "user", route="dl"); d.edge("act2", "user", route="dl")
    d.edge("restart", "user")
    d.edge("user", "d3")
    d.edge("d3", "retry", route="r", label="是")
    d.edge("d3", "admin", route="d", label="否")
    d.edge("retry", "e", route="dl"); d.edge("admin", "e", route="dl")
    return d


def b13_cancel():
    d = Diagram()
    d.node("s", *grid(1, 0), "用户点击「取消」", shape="start")
    d.node("d1", *grid(1, 1), "任务还在排队？", shape="decision")
    d.node("rm", *grid(0, 2), "直接移出队列", max_w=140)
    d.node("run", *grid(1, 2), "执行中：系统在下一个安全点停止\n（约每 5 批一次，最长等待约一两分钟）", max_w=235)
    d.node("clean", *grid(1, 3), "清除草稿数据\n（正式数据不受任何影响）", max_w=215)
    d.node("done", *grid(1, 4), "状态改为「已取消」，可重新上传提交", max_w=220)
    d.node("e", *grid(1, 5), "结束", shape="end")
    d.edge("s", "d1")
    d.edge("d1", "rm", route="ld", label="是")
    d.edge("d1", "run", label="否")
    d.edge("rm", "done", route="dr"); d.edge("run", "clean"); d.edge("clean", "done")
    d.edge("done", "e")
    return d


ALL = {
    "b00_overview": (b00_overview, "端到端总览"),
    "b01_upload": (b01_upload, "上传与识别"),
    "b02_submit": (b02_submit, "提交导入任务"),
    "b03_parse": (b03_parse, "后台解析入库"),
    "b04_validation": (b04_validation, "数据校验与强制生效"),
    "b05_activate": (b05_activate, "数据生效"),
    "b06_chain": (b06_chain, "生效后的自动连锁"),
    "b07_mapping": (b07_mapping, "科目自动映射"),
    "b08_tb": (b08_tb, "试算表生成"),
    "b09_report": (b09_report, "报表生成"),
    "b10_prior": (b10_prior, "上期数"),
    "b11_audit": (b11_audit, "报表审核与数据质检"),
    "b12_fail_retry": (b12_fail_retry, "失败与重试"),
    "b13_cancel": (b13_cancel, "取消任务"),
}

if __name__ == "__main__":
    for name, (fn, _label) in ALL.items():
        size = fn().save(os.path.join(OUT, name + ".png"))
        print(name, size)
