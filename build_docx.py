# -*- coding: utf-8 -*-
"""组装《数据处理分功能流程图.docx》"""
import os
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from PIL import Image as PILImage

FC = r"D:\java\GT_plan\flowcharts"
OUT = r"D:\java\GT_plan\数据处理分功能流程图.docx"

CHAPTERS = [
    dict(no=0, title="总体数据流总览", src="原文档第 0 节",
         intro="总览图给出端到端主链路：导入 → 解析落库 → 激活 → 科目映射 → 试算表 → 报表 → 数据质检。总览中的每个环节都可在本篇后续章节找到对应的细化流程图。",
         figs=[("fig00_legend.png", "图 0-1　图例（各形状含义，全篇通用）"),
               ("fig01_overview.png", "图 0-2　总体数据流总览（业务级）")],
         bullets=["激活门不通过时数据集标 failed 并删除数据行，数据不生效；",
                  "激活成功后才触发科目映射、试算表、报表的连锁重算；",
                  "数据质检（资产 = 负债 + 所有者权益，容差 1 元）在试算表页手动触发，报表生成本身不校验平衡。"]),
    dict(no=1, title="导入流水线", src="原文档 1.1 节",
         intro="导入在后台 Worker 中异步执行（import_job_runner._execute_v2），不在 HTTP 请求里同步跑。业务级看用户视角的完整过程，技术级展开流水线每一步与分支。",
         figs=[("fig11_pipeline_biz.png", "图 1-1　导入流水线（业务级）"),
               ("fig12_pipeline_tech.png", "图 1-2　导入流水线（技术级）")],
         bullets=["解析批大小 50000 行；系统内存占用 >80% 时降为 10000 行并改用 openpyxl（pipeline.py:316-329）；",
                  "写库：<10000 行用 INSERT（1000 行/批），否则 PG COPY，COPY 失败退回 INSERT（writer.py）；",
                  "取消检查：每 5 批检查一次，取消时清理 staged 数据集（pipeline.py:361-373）；",
                  "余额表不分批写；累计超过 100000 行只告警（pipeline.py:565）。"]),
    dict(no=2, title="文件与 sheet 识别", src="原文档 1.2 节",
         intro="识别只读前 20 行。sheet 类型（余额表 / 序时账 / 辅助余额 / 辅助明细 / 科目表）由三级打分加权决定（identifier.identify）。",
         figs=[("fig21_sheet_biz.png", "图 2-1　文件与 sheet 识别（业务级）"),
               ("fig22_sheet_tech.png", "图 2-2　三级打分与类型判定（技术级）")],
         bullets=["支持 xlsx / xlsm / csv / tsv / zip（zip 递归解包）；.xls 直接报 XLS_NOT_SUPPORTED，其他扩展名报 UNSUPPORTED_FILE_TYPE；",
                  "三级权重：L1 sheet 名正则 0.2、L2 表头关键列 0.5、L3 内容特征 0.3；",
                  "L1 置信度 ≥85 锁定 L1 结果；例外是 L2 识别出辅助变体（余额表→辅助余额、序时账→辅助明细）且 L2 ≥60 时改用 L2；",
                  "判为 unknown 的 sheet 跳过，不落库；",
                  "表头行：上行 2~4 个分组名、下行 ≥3 个子列名时合成「组.子列」（如「期末余额.借方」）；科目编码、科目名称两列向下填充处理合并单元格。"]),
    dict(no=3, title="列识别与映射", src="原文档 1.3 节",
         intro="每个表头列按别名词典四级匹配顺序识别；用户确认过的列映射优先。",
         figs=[("fig31_column_biz.png", "图 3-1　列识别（业务级）"),
               ("fig32_column_tech.png", "图 3-2　四级匹配顺序（技术级）")],
         bullets=["别名词典：优先 backend/data/ledger_recognition_rules.json 的 column_aliases，缺失时用 identifier.py 内置 _RAW_HEADER_ALIASES；",
                  "匹配顺序与置信度：合并表头「组.子列」→ 归一化精确匹配（95）→ 子串包含最长别名（70）→ 编辑距离 ≤2 最近（70）；归一化 = 去空白和标点、转小写；",
                  "没有用户确认时自动采用置信度 ≥50 的列（pipeline.py:519-523）；",
                  "全部未命中的列以「原表头: 原值」存 raw_extra，仅留非空值，超 8KB 截断并告警。"]),
    dict(no=4, title="字段落库与金额解析", src="原文档 1.4 节",
         intro="本章规则以字段为单位，业务动作与技术规则一致，故只给一张技术级图。金额、日期、期间、年度各有独立解析链。",
         figs=[("fig40_fields_tech.png", "图 4-1　字段落库与金额解析（技术级）")],
         bullets=["金额：去空白和英文逗号后转 Decimal；括号负数取负；无法解析 → NULL（中文逗号暂不识别）；",
                  "期初取数优先级：年初借/贷 → 期初借/贷 → 期初单列余额；发生额：本年累计借/贷 → 本期借/贷，0 算有值不会跳到下一候选；",
                  "序时账缺凭证日期或凭证号的行跳过；",
                  "年度识别：导入参数 → year_detector（文件名 95 → sheet 名 90 → 元信息 85 → 内容众数），冲突标 conflict；未传时默认 2025（pipeline.py:422）。"]),
    dict(no=5, title="余额的借贷方向与符号", src="原文档 1.5 节",
         intro="余额表两种格式先换算成「借正贷负」净额，再按科目方向存成「自然正数」（v2 口径 v2_category_natural_positive）。",
         figs=[("fig51_direction_biz.png", "图 5-1　余额方向与符号（业务级）"),
               ("fig52_direction_tech.png", "图 5-2　净额换算与自然正数归一（技术级）"),
               ("fig53_direction_infer.png", "图 5-3　序时账分录方向与科目类别方向（技术级）")],
         bullets=["借贷分列格式：净额 = 借 − 贷；只有借 → 借、只有贷 → 贷、两边都有值 → 看净额、都为 0 或空 → 借；",
                  "单列 + 方向列：借/借方/D/debit → +净额，贷/贷方/C/credit → −净额，无法识别（如「平」）时为空；",
                  "方向列优先取 opening_direction / closing_direction，没有再用通用 direction；",
                  "存储值为负（如负债出现借方余额）保留负号，并在 sign_anomaly_flags 记冲突明细；",
                  "opening_debit / opening_credit / closing_debit / closing_credit / debit_amount / credit_amount 按源文件原值保存，不做归一。"]),
    dict(no=6, title="辅助核算拆分与去重", src="原文档 1.6 / 1.7 节",
         intro="辅助核算串先解析成多维，再逐维度落库；同一导入里的重复科目按场景去重。",
         figs=[("fig61_aux_biz.png", "图 6-1　辅助核算拆分（业务级）"),
               ("fig62_dedup_tech.png", "图 6-2　去重场景分流（技术级）")],
         bullets=["识别写法依次尝试：JSON → 类型:编码,名称 → 类型:编码 名称 → 类型/编码/名称 → 类型|编码|名称 → 类型: 名称 → 编码 名称 → 类型 -> 名称；",
                  "多维度：有 ; 或 ； 时按它切，否则只在「逗号后紧跟 xxx:」处切；支持类型/编码/名称三列拼接；",
                  "每个维度一行写 tb_aux_balance / tb_aux_ledger，带原串 aux_dimensions_raw；",
                  "序时账不去重；同一次导入已有序时账 sheet 时，辅助明细 sheet 不再写 tb_ledger 主表。"]),
    dict(no=7, title="校验与激活门", src="原文档 1.8 / 1.9 节",
         intro="三级校验（L1/L2/L3）在导入完成后统一评估；激活门决定数据是否生效并向下游发布事件。",
         figs=[("fig71_validate_biz.png", "图 7-1　校验与激活门（业务级）"),
               ("fig72_validate_tech.png", "图 7-2　L1/L2/L3 校验规则（技术级）")],
         bullets=["L1 阻断永远拦截；L2/L3 阻断可用 force_activate 跳过（L2_LEDGER_YEAR_OUT_OF_RANGE 除外）；警告不拦截；",
                  "被拦截时数据集标 failed 并删除数据行；",
                  "L3 净发生额：v2 口径且期末方向为贷时 = Σ贷 − Σ借，否则 = Σ借 − Σ贷；量级 = max(|期初|, |期末|, |Σ借|, |Σ贷|, 1)；",
                  "激活在项目锁内执行：同项目同年度旧 active → superseded、新 → active；写 activation_records；事件失败由 outbox 重放补发；",
                  "原文档梳理结论：管线代码能直接看到的只有 L1，L2/L3 的调用位置【未找到】。"]),
    dict(no=8, title="科目自动映射", src="原文档第 2 章",
         intro="mapping_service.auto_match 在数据集激活后触发：生成客户科目集，再逐科目按优先级建议标准科目。",
         figs=[("fig81_mapping_biz.png", "图 8-1　科目自动映射（业务级）"),
               ("fig82_mapping_tech.png", "图 8-2　匹配优先级链（技术级）")],
         bullets=["项目没有客户科目时，从生效数据集 tb_balance 提取去重编码和名称生成 account_chart(source='client')；年度解析不到就跳过；",
                  "标准科目数 < 客户科目数 × 1/5 时，用客户科目一级编码补生成标准科目；",
                  "匹配优先级：编码前 4 位 = 标准编码 → 名称完全相同 → 名称相似度 max(Jaccard, SequenceMatcher) ≥ 0.7；坏账准备按名称关键词映射 1231-01~05；",
                  "新映射置信度 ≥0.92 记 auto_exact，否则 auto_fuzzy；已有映射的科目跳过；",
                  "返回完成率 = 已映射数 / 客户科目数 × 100，发布 MAPPING_CHANGED 触发试算表重算。"]),
    dict(no=9, title="试算表计算", src="原文档第 3 章",
         intro="全量重算顺序固定：未审数 → 调整列 → 审定数（full_recalc）。",
         figs=[("fig91_tb_biz.png", "图 9-1　试算表计算（业务级）"),
               ("fig92_tb_tech.png", "图 9-2　未审数 / 调整 / 审定（技术级）")],
         bullets=["「叶子」科目 = 同项目同年度同数据集下没有以它为前缀的子科目，避免父子重复计算；",
                  "标准码 = 最长前缀匹配 account_mapping；有符号金额按 closing_direction 决定正负，旧数据无方向用原值；",
                  "发生额来自 tb_balance.debit_amount / credit_amount（导入时优先本年累计），不是 tb_ledger；",
                  "损益类按借贷方向取本期发生额，期初为 0；余额表无发生额的损益行退回期末并记告警清单；",
                  "调整列只汇总 approved 且非底稿来源的分录；wp_adjustment 只由底稿发布门 publish-to-tb 写入，重导入和调整重算时保留不清除；",
                  "全量重算时，汇总结果里没有、但试算表已有的科目被清零。"]),
    dict(no=10, title="报表生成", src="原文档第 4 章",
         intro="ReportEngine.generate_all_reports 按准则加载配置，拓扑排序后逐行计算并落库。",
         figs=[("fig101_report_biz.png", "图 10-1　报表生成（业务级）"),
               ("fig102_report_tech.png", "图 10-2　报表生成流程（技术级）")],
         bullets=["准则 = template_type + '_' + report_scope（默认 soe_standalone）；项目级配置只覆盖公式字段；",
                  "报表类型顺序：资产负债表 → 利润表 → 现金流量表 → 权益变动表 → 补充资料 → 减值准备表；ROW() 跨表引用共享行缓存；",
                  "写 financial_report（唯一键 project_id, year, report_type, row_code）：成功写金额并清 calc_error；失败保留旧金额、写 calc_error、is_stale=true，新行金额 NULL 不写 0；",
                  "上期数 PriorPeriodResolver：资产负债表/减值表用本年 opening_balance 同公式；期间报表用上年试算表或上年项目报表；单行失败留空不写 0；",
                  "写 Redis 缓存（10 分钟）与版本戳，发布 REPORT_ROW_CHANGED；mode='unadjusted' 时用未审数生成；",
                  "报表「逻辑审核」当前实现一律判通过（report_engine.py:2536-2548）；资产 = 负债 + 权益的平衡校验只在数据质量检查里（容差 1 元）。"]),
]


def set_east_asia(style_or_run, ea_font):
    rpr = style_or_run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), ea_font)


def add_image(doc, path):
    with PILImage.open(path) as im:
        w_px, h_px = im.size
    max_w_cm, max_h_cm = 16.0, 20.3
    w_cm = max_w_cm
    h_cm = w_cm * h_px / w_px
    if h_cm > max_h_cm:
        h_cm = max_h_cm
        w_cm = h_cm * w_px / h_px
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run()
    run.add_picture(path, width=Cm(w_cm))


def add_caption(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(10)
    r = p.add_run(text)
    r.font.bold = True
    r.font.size = Pt(10)
    r.font.color.rgb = RGBColor(0x40, 0x40, 0x40)
    set_east_asia(r, "等线")


def add_bullets(doc, items):
    p = doc.add_paragraph()
    r = p.add_run("关键规则与分支要点")
    r.font.bold = True
    r.font.size = Pt(10.5)
    set_east_asia(r, "等线")
    for it in items:
        bp = doc.add_paragraph(style="List Bullet")
        br = bp.add_run(it)
        br.font.size = Pt(10.5)
        set_east_asia(br, "等线")


doc = Document()
# 页边距
for sec in doc.sections:
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)

# Normal 样式
normal = doc.styles["Normal"]
normal.font.name = "Calibri"
normal.font.size = Pt(10.5)
set_east_asia(normal, "等线")

# 封面标题
tp = doc.add_paragraph()
tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
tr = tp.add_run("数据处理分功能细化流程图")
tr.font.size = Pt(22)
tr.font.bold = True
set_east_asia(tr, "等线")

sp = doc.add_paragraph()
sp.alignment = WD_ALIGN_PARAGRAPH.CENTER
sr = sp.add_run("依据《数据处理规则（导入 → 试算表 → 报表）》梳理　·　2026-11-28")
sr.font.size = Pt(10.5)
sr.font.color.rgb = RGBColor(0x60, 0x60, 0x60)
set_east_asia(sr, "等线")

for line in [
    "本篇将原文档中的总体流程图按功能拆分为 10 个功能模块、共 22 张独立流程图。每个模块先给「业务级」主干流程（面向业务沟通与评审），再给「技术级」细化流程（保留函数名、字段名与阈值，供开发对照代码）。",
    "原文档第 0 节的总体数据流图保留为总览（第 0 章），总览图中的每个环节都能在后续章节找到对应的细化图。",
    "技术级图中沿用原文档的【未找到】标注，表示对应实现在代码梳理中未定位到，画图时按规则文档表达。",
]:
    p = doc.add_paragraph()
    r = p.add_run(line)
    r.font.size = Pt(10.5)
    set_east_asia(r, "等线")

# 图目录表
doc.add_paragraph()
hp = doc.add_paragraph()
hr = hp.add_run("图目录")
hr.font.bold = True
hr.font.size = Pt(12)
set_east_asia(hr, "等线")

table = doc.add_table(rows=1, cols=4)
table.style = "Table Grid"
hdr = table.rows[0].cells
for i, t in enumerate(["章", "功能模块", "图号", "对应原文档章节"]):
    hdr[i].text = ""
    r = hdr[i].paragraphs[0].add_run(t)
    r.font.bold = True
    r.font.size = Pt(10)
    set_east_asia(r, "等线")
rows = [
    ("0", "总体数据流总览", "图 0-1 ~ 0-2", "第 0 节"),
    ("1", "导入流水线", "图 1-1 ~ 1-2", "1.1"),
    ("2", "文件与 sheet 识别", "图 2-1 ~ 2-2", "1.2"),
    ("3", "列识别与映射", "图 3-1 ~ 3-2", "1.3"),
    ("4", "字段落库与金额解析", "图 4-1", "1.4"),
    ("5", "余额的借贷方向与符号", "图 5-1 ~ 5-3", "1.5"),
    ("6", "辅助核算拆分与去重", "图 6-1 ~ 6-2", "1.6 / 1.7"),
    ("7", "校验与激活门", "图 7-1 ~ 7-2", "1.8 / 1.9"),
    ("8", "科目自动映射", "图 8-1 ~ 8-2", "第 2 章"),
    ("9", "试算表计算", "图 9-1 ~ 9-2", "第 3 章"),
    ("10", "报表生成", "图 10-1 ~ 10-2", "第 4 章"),
]
for row in rows:
    cells = table.add_row().cells
    for i, t in enumerate(row):
        r = cells[i].paragraphs[0].add_run(t)
        r.font.size = Pt(10)
        set_east_asia(r, "等线")

# 章节
for ch in CHAPTERS:
    h = doc.add_heading(f"第 {ch['no']} 章　{ch['title']}", level=1)
    set_east_asia(h.runs[0], "等线")
    srcp = doc.add_paragraph()
    srcr = srcp.add_run(f"对应原文档：{ch['src']}")
    srcr.font.size = Pt(9.5)
    srcr.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
    set_east_asia(srcr, "等线")
    ip = doc.add_paragraph()
    ir = ip.add_run(ch["intro"])
    ir.font.size = Pt(10.5)
    set_east_asia(ir, "等线")
    for png, cap in ch["figs"]:
        add_image(doc, os.path.join(FC, png))
        add_caption(doc, cap)
    add_bullets(doc, ch["bullets"])

doc.save(OUT)
print("saved", OUT)

# 校验
d2 = Document(OUT)
imgs = len(d2.inline_shapes)
paras = len(d2.paragraphs)
print("inline images:", imgs, "paragraphs:", paras)
assert imgs == 22, imgs
print("check ok")
