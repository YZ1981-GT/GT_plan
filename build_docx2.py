# -*- coding: utf-8 -*-
"""组装《数据处理流程图（代码梳理版）.docx》——基于源码精读的完整逻辑文档。"""
import os
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from PIL import Image as PILImage

FC = r"D:\java\GT_plan\flowcharts_v2"
OUT = r"D:\java\GT_plan\数据处理流程图（代码梳理版）.docx"


def set_ea(el, ea="等线"):
    rpr = el._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), ea)


def add_image(doc, path):
    with PILImage.open(path) as im:
        w_px, h_px = im.size
    max_w, max_h = 16.0, 20.3
    w_cm = max_w
    h_cm = w_cm * h_px / w_px
    if h_cm > max_h:
        h_cm = max_h
        w_cm = h_cm * w_px / h_px
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(4)
    p.add_run().add_picture(path, width=Cm(w_cm))


def caption(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(10)
    r = p.add_run(text)
    r.font.bold = True
    r.font.size = Pt(10)
    r.font.color.rgb = RGBColor(0x40, 0x40, 0x40)
    set_ea(r)


def figs(doc, items):
    for png, cap in items:
        add_image(doc, os.path.join(FC, png))
        caption(doc, cap)


def para(doc, text, bold=False, size=10.5, color=None):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.font.bold = bold
    if color:
        r.font.color.rgb = color
    set_ea(r)
    return p


def bullets(doc, items, style="List Bullet"):
    for it in items:
        p = doc.add_paragraph(style=style)
        r = p.add_run(it)
        r.font.size = Pt(10.5)
        set_ea(r)


def h2(doc, text):
    h = doc.add_heading(text, level=2)
    set_ea(h.runs[0])


def h3(doc, text):
    h = doc.add_heading(text, level=3)
    set_ea(h.runs[0])


def table(doc, header, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    for i, txt in enumerate(header):
        c = t.rows[0].cells[i]
        r = c.paragraphs[0].add_run(txt)
        r.font.bold = True
        r.font.size = Pt(9.5)
        set_ea(r)
    for row in rows:
        cells = t.add_row().cells
        for i, txt in enumerate(row):
            r = cells[i].paragraphs[0].add_run(txt)
            r.font.size = Pt(9.5)
            set_ea(r)
    return t


doc = Document()
for sec in doc.sections:
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
normal = doc.styles["Normal"]
normal.font.name = "Calibri"
normal.font.size = Pt(10.5)
set_ea(normal)

# ───────── 封面 ─────────
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("数据处理流程图（代码梳理版）")
r.font.size = Pt(22)
r.font.bold = True
set_ea(r)
para(doc, "基于 backend/app 源码逐模块精读 · 导入 → 试算表 → 报表全链路 · 2026-11-28",
     size=10.5, color=RGBColor(0x60, 0x60, 0x60))
for line in [
    "本篇不再以任何二手文档为依据，全部结论直接来自对以下核心代码的逐文件精读：ledger_import 全模块（pipeline / orchestrator / detector / identifier / converter / validator / writer 等 40+ 文件）、dataset_service、import_validation_service、trial_balance_service、mapping_service、report_engine、formula_engine、report_prior_period、data_quality_service、materiality_service 及事件中枢 event_handlers。文中行号均为当前工作区代码的真实行号，可逐条核验。",
    "结构：第 0 章为端到端总览；第 1~7 章按功能模块展开，每章先给「代码内部逻辑说明」（函数级、含阈值与分支），再配流程图（36 张），最后列关键规则要点。图例见第 0 章。",
    "与早期《数据处理规则》文档相比，本次精读修正/补充了大量事实（如：金额解析不支持括号负数、L2/L3 确认零调用、科目映射实为 8 级优先链、aje/rje_formula 只作用于试算平衡表视图等），完整差异见附录 A；同时发现若干疑似缺陷与死代码，见附录 B。",
]:
    para(doc, line)

doc.add_paragraph()
h2(doc, "图目录")
table(doc, ["章", "模块", "图号", "图名"], [
    ("0", "总览", "图 0-1~0-2", "图例 / 端到端总览（业务级）"),
    ("1", "导入执行链（v2）", "图 1-1~1-4", "execute_pipeline 主流程 / 批循环与运行时控制 / 状态机与恢复 / ——"),
    ("2", "文件与识别", "图 2-1~2-5", "文件检测 / 表头行判定 / 三级打分 / 列识别 / 年度识别"),
    ("3", "转换与落库", "图 3-1~3-7", "字段转换 / 余额两步换算 / 方向判定 / 分录方向 / 辅助核算 / 三层去重 / 写库路径"),
    ("4", "校验与激活", "图 4-1~4-7", "主链 / L1 规则 / L2L3 规则 / 激活门 / 数据集激活 / 事件连锁 / 业务校验两套"),
    ("5", "科目映射", "图 5-1~5-3", "业务级 / 优先级链 / auto_match 主流程"),
    ("6", "试算表", "图 6-1~6-3", "触发源 / 未审数 / 调整列"),
    ("7", "报表生成", "图 7-1~7-6", "业务级 / 主流程 / compute_row / 公式求值 / 上期数 / 审核与缓存"),
    ("8", "核心函数逐一流程图", "图 8-01~8-26", "全链路 26 个核心函数，一函数一图"),
])

# ───────── 第 0 章 ─────────
h2(doc, "第 0 章　端到端总览")
para(doc, "导入数据从上传到报表的完整链路为：detect（识别）→ submit（建任务）→ Worker 领取 → execute_pipeline（解析落库 staged）→ 激活门 → DatasetService.activate（staged→active）→ 内联发布 LEDGER_DATASET_ACTIVATED → 事件订阅连锁（自动科目映射 → MAPPING_CHANGED → 试算表重算 → TRIAL_BALANCE_UPDATED → 报表增量重算）→ 重建辅助余额汇总。任一环节失败按各自的状态机恢复或清理。")
para(doc, "存在两套互斥的导入引擎：特性开关 ledger_import_v2 开启走 v2 pipeline（本文主线）；关闭则走旧引擎 smart_import_streaming（其业务校验与第二套激活门仅在旧链执行）。两引擎唯一共享的函数是 rebuild_aux_balance_summary。")
add_image(doc, os.path.join(FC, "d00_legend.png")); caption(doc, "图 0-1　图例（各形状含义，全篇通用）")
add_image(doc, os.path.join(FC, "d01_overview.png")); caption(doc, "图 0-2　端到端总览（业务级）")
bullets(doc, [
    "全局并发：Redis 信号量 ledger_import:active_count，默认上限 3（env 每次动态读取），TTL 7200s；Redis 故障自动降级进程内锁。",
    "Worker：独立进程 python -m app.workers.import_worker，轮询间隔 30s、批量 3，每轮先写心跳。",
    "解析批大小 50000 行；内存 >80% 强制 openpyxl + chunk 10000；单 sheet ≥50 万行强制 openpyxl。",
    "取消检查点唯一：chunk_count % 5 == 0；取消时清理 staged 行并标记 artifact 已消费。",
])

# ───────── 第 1 章 ─────────
h2(doc, "第 1 章　导入执行链（v2 pipeline）")
h3(doc, "1.1 入口与分流")
bullets(doc, [
    "入口组 A：POST /api/projects/{id}/ledger-import/detect 与 /submit（routers/ledger_import_v2.py）。detect 逐文件过 upload_security（xlsx ≤500MB、csv ≤1GB、zip ≤200MB；禁宏 xl/vbaProject.bin、禁外部链接、zip 解压比 >100 拒绝；拒绝写 audit_log），再由 ImportOrchestrator.detect_from_paths 线程池（≤4 并发）识别并 _finalize_detection（缺表检查：必需 balance+ledger；任一 sheet 低置信 → requires_manual_confirm）。detect 是纯计算，不写业务数据。",
    "入口组 B：account-chart/import-async 与 ledger_penetration → LedgerImportApplicationService.submit_import_job：先过金额单位确认门（直传文件缺确认合同 → 428 SOURCE_UNIT_CONFIRMATION_REQUIRED，fail-closed），再「先建 attempt 再建 job」。",
    "两组入口的关键差异：组 B 的 options 带 attempt_id（激活期四次 CAS 生效）；v2 /submit 的 options 不带 attempt_id → pipeline 中 CAS 段整段跳过。SubmitGate（sheet_key/低置信未确认/关键列缺失校验）全仓零调用，为死代码。",
    "submit 护栏：同 project+year 存在 pending/queued/running/validating/writing/activating 作业即拒绝（409）；scale_warnings 存在且未 force_submit → 400。提交后立即 enqueue，不等 30s 轮询。",
])
h3(doc, "1.2 execute_pipeline 内部（pipeline.py:222-930）")
bullets(doc, [
    "引擎选择四条件全满足才用 calamine：flag 开、python_calamine 已装、无内存降级、该 sheet 估算 <50 万行；否则 openpyxl 流式。CSV/TSV 按探测编码读；其余扩展名 sheet 跳过。",
    "create_staged：import_year = year or 2025（pipeline.py:422）；金额单位取 detection_evidence.amount_unit 写入 source_summary；staged dataset 先占位供取消清理。",
    "逐 sheet：unknown 跳过；列映射 resolve_sheet_mapping（精确 file+sheet > 仅 sheet > default），命中用户映射则完全采用，否则取自动识别中 standard_field 非空且 confidence ≥50 的列；forward-fill 仅科目编码/名称两列且仅 xlsx。",
    "每批顺序固定：取批 → 行转 dict（越界列键 col_{i}）→ prepare_rows_with_raw_extra → validate_l1（findings 累积）→ 按类型分支处理 → 进度上报（pct≥5 或行数≥10000，映射 20~85 区间）→ 每 5 批查取消。",
    "写库时机（关键）：tb_ledger/tb_aux_ledger 每 chunk 立即写（aux_ledger 且已有主序时账 sheet 时只写辅助表防双份）；tb_aux_balance 该 sheet 读完即写；tb_balance 全部 sheet 完成后跨 sheet 去重一次性写。",
    "append_stage（仅增量合并）：merge_into_staged 继承基准未覆盖月份；build_and_store_voucher_diff 总是生成；仅 base_id 存在时跑 DB 业务校验 + 第二套门禁，不过则 mark_failed + 抛错。",
    "激活门 evaluate_activation(all_findings, force)：不通过 → mark_failed(cleanup_rows=True) + 抛错（异常文本取前 3 条 finding）。通过 → attempt CAS（可选）→ activate_dataset(expected_base_id)。",
    "提交后：publish_dataset_activated 内联发布（失败仅告警，outbox 重放兜底）→ rebuild_aux_balance_summary（先 DELETE 旧汇总再按 active dataset SQL 聚合插入）→ job completed → artifact mark_consumed → 释放队列锁 → 清 Redis 缓存 ledger:*:{pid}:{year}:*。",
])
h3(doc, "1.3 状态机与恢复")
bullets(doc, [
    "ImportJob 11 态；合法迁移表见 import_job_service.py:41-52；v2 实际路径 queued→running（claim CAS）→validating(10%)→writing(20%)→activating(96%)→completed(100%)。",
    "LedgerImportAttempt 6 态，唯一合法边见 attempt_service.py:34-41；四次流转：create_attempt(building)、seal CAS（四表行数证据）、begin_activation CAS（最后一次拦 active 漂移）、finish_activation；base_token 五证据一致才可 activation_only。设计铁律：current_phase 仅显示不参与判定。",
    "Phase 检查点 7 个：start / detect_identify_done / create_staged_done / parse_write_streaming_done / activation_gate_done / activate_dataset_done / rebuild_aux_summary_done；RESUME_FROM_PHASE 路由表仅用于手动 /resume 与 takeover：激活门之后可续跑，writing 中途 → 清 staged 全量重跑。",
    "recover_jobs 每轮：① 心跳滞后 > timeout → timed_out；② running 类 stale 判定 cutoff = DB now − 120 分钟 → interrupted；③ interrupted 走 decide_recovery（只读 attempt）：activated→resume_finish、sealed+证据一致→activation_only、其余→rebuild；④ pending→queued；⑤ canceled 孤儿 staged 清理；⑥ enqueue 全部排队作业。",
    "手动重试两条路：orchestrator.resume（仅 failed，超 max_retries 拒绝）与 ImportJobService.retry（failed/timed_out → pending）。takeover 需心跳过期 >5 分钟 + manager 及以上角色。",
])
add_image(doc, os.path.join(FC, "d12_pipeline_main.png")); caption(doc, "图 1-1　execute_pipeline 主流程（技术级）")
add_image(doc, os.path.join(FC, "d13_chunk_control.png")); caption(doc, "图 1-2　批循环与运行时控制（技术级）")
add_image(doc, os.path.join(FC, "d14_state_recover.png")); caption(doc, "图 1-3　Job / Attempt 状态机与恢复（技术级）")
bullets(doc, [
    "进度百分比刻度：worker 5→10→20→96→100；pipeline 10（识别）→20（建集）→20~85（流式）→82（增量继承）→85（激活门）→90（激活）→93（辅助汇总）。_persist_progress 会按 pct<90 覆写 current_phase=writing，否则 activating，与 phase marker 交错。",
])

# ───────── 第 2 章 ─────────
h2(doc, "第 2 章　文件与识别（detector / identifier / year_detector）")
h3(doc, "2.1 文件检测")
bullets(doc, [
    "只读前 20 行（PREVIEW_ROW_LIMIT=20）；detect_file 永不抛异常，错误收敛到 FileDetection.errors。",
    "xlsx：read_only 解析，若 sheet 预览 ≥3 行且最大行宽 ≤2 判定合并单元格未展开 → 清空后 full-load 重解析；路径版优先 python_calamine（30MB 约 0.5~3s），失败回退 openpyxl；单 sheet 失败 → CORRUPTED_FILE。",
    "csv/tsv：编码四级探测——BOM（置信 1.0，utf-32 先于 utf-16）→ 试解码 utf-8/gb18030/gbk/big5 前 64KB（0.85，gb18030 是 gbk 超集须在前）→ chardet 兜底（CJK 阈值 0.3 / 其他 0.7）→ latin1（0.3，永不失败）；置信 <0.5 建议前端确认。分隔符 Sniffer 探测前 4096 字符（, \\t ; |），失败兜底逗号。",
    "zip：递归解包（内部 .xls 由 detect_file 报 fatal 上浮）；条目名无 UTF-8 flag 时 CP437 重编码 → GBK 解码；目录跳过、条目失败 → CORRUPTED_FILE continue。",
    ".xls → fatal XLS_NOT_SUPPORTED；未知扩展名 → UNSUPPORTED_FILE_TYPE（file_type 无 unknown 枚举，回退 csv）。",
    "_finalize_detection：逐 sheet identify → 年度探测/覆盖 → sheet 合并（auto=按 table_type+置信 ≥60 字段签名聚类 / by_month=「N月」名归组 / manual）→ 缺表检查（必需 balance+ledger）→ requires_manual_confirm（confidence ∈ {low, manual_required}）。",
])
h3(doc, "2.2 表头行判定与合并表头（_detect_header_row:756-1050）")
bullets(doc, [
    "每行特征：unique_count / fill_ratio（非空占比）/ is_text（非纯数字格 ≥max(1, 非空×30%)）；扫描上限 20 行（支持表头在第 11~20 行）。",
    "横幅行跳过：unique ≤2 且 joined 文本含关键词（公司/年度/报表/科目余额表/会计期间/编制单位等）；unique ≤2 但不像横幅 → break 视作稀疏表头上行。",
    "表头行 = skip 后第一个满足 fill ≥0.3 且 unique ≥3 且文本行的行；稀疏候选（unique ≥2 文本行）+ 下行密集也算；全不中 → 第一个非空行整行兜底。",
    "合并表头先过「数据行否决」（均值长 >10 / 长值 ≥3 / 首格纯整数 / 日期 / 两位小数金额），再三种确认条件：①上行稀疏 ≤4 且下行 ≥3；②两行都像表头且上行有重复值或位置互补；③子列重复（借方/贷方 ×N）。",
    "合成：上行按列 forward-fill；上下皆非空且不等 → top.bottom；仅下非空 → 下值；两层都空 → 保留原上格（不继承左邻标题，防无标题备注列误判）。三层表头再拼 mid.bottom。",
    "金额单位：表头前逐行正则「（金额）单位：万元/千元/百元/元」→ detection_evidence.amount_unit。",
])
h3(doc, "2.3 sheet 类型三级打分（identifier.identify:919-1127）")
bullets(doc, [
    "配置：JSON ledger_recognition_rules.json（v2.1）+ 内置默认；当前 JSON 无 column_aliases 键 → 实际生效的是内置 _RAW_HEADER_ALIASES（约 30 个字段的中英文别名）。weights = sheet 名 0.2 / 表头 0.5 / 内容 0.3；l1_lock_threshold 默认 85。",
    "L1：sheet 名正则普通命中 90、「N月」拆分 75；通用名（sheet1/数据/工作表…）→ unknown；sheet 名不中 → 文件名主体重跑（置信 max(命中−10, 65)）；detector 的文件名 hint 可在 L1<60 时补强。",
    "L2：四级匹配（合并表头「组.子列」95 → 归一化精确 95 → 双向子串最长别名 70 → Levenshtein ≤2 且 len ≥4 由近及远 70）；按 KEY_COLUMNS 命中比 ×80 + 推荐列加分（≤15）；负向列命中 ×0.5；conf = min(round(80×score+bonus), 95)；<0.5 → unknown。内容验证器复核（date 0.5 / numeric 0.8 / code 0.5 / text 0.5，不达阈值 ×0.5），final = 0.7×表头 + 0.3×内容。",
    "L3 内容样本（10 行）：日期列 +0.3、方向列（借/贷/1/−1/d/c）+0.3 → ledger；数值列 ≥4 +0.3 → balance；置信封顶 59、下限 30。",
    "聚合：投票 votes += score×weight/100；L1 ≥85 且非 unknown → 锁定，例外是辅助变体（balance↔aux_balance、ledger↔aux_ledger）且 L2 ≥60 时改用 L2；否则按实际贡献权重归一（仅 L3 有信号 → cap 59；下限 20）。L1、L2 结论不同 → conflict=True。",
    "unknown 处理（F9）：skip_reason 按序 ROWS_TOO_FEW（估算 <5 行或数据 <2 行）→ HEADER_UNRECOGNIZABLE（非空表头 <3）→ CONTENT_MISMATCH。",
])
h3(doc, "2.4 列识别、用户确认与历史复用")
bullets(doc, [
    "列匹配四级同 L2 的 _match_header；合并表头查 _MERGED_HEADER_MAPPING 六组（年初/期初/期末/本期发生额/本年累计/累计发生额 × 借/贷/默认），最先执行。",
    "分层 tier：KEY / RECOMMENDED / extra（detection_types.py 单一真源）；自动采用门槛 key ≥80、recommended ≥50、extra 恒过；account_code/account_name 单值字段只认最左列。",
    "用户确认：ConfirmedMappingDTO（sheet_key=file:sheet；重复表头加 #列索引 后缀）；运行时优先级 精确 file+sheet > 仅 sheet > default_mappings，命中则完全采用；无用户映射时自动采用 confidence ≥50 的列（pipeline.py:520-528）。",
    "历史映射复用：file_fingerprint = SHA1(sheet 名小写 | 表头前 20 格 | 软件指纹)，30 天窗口内命中 → 覆盖字段 + 置信 max(conf,90) + source=history_reuse；跨项目复用要求 requires_user_confirmation，禁止静默覆盖。",
])
h3(doc, "2.5 年度识别（year_detector）")
bullets(doc, [
    "优先级首个命中即选：P1 文件名（95，跨文件众数）→ P2 sheet 名（90）→ P3 元信息（85，前 10 行「会计期间：2025-01」类正则）→ P4 内容众数（75）→ P5 默认 当前年−1（30，审计做上年账套）；用户 year_override → 100。同源多年份 → conflict=True（高优先级仍胜）。合法区间 2000~2100。",
])
add_image(doc, os.path.join(FC, "d21_file_detect.png")); caption(doc, "图 2-1　文件检测与识别收尾（技术级）")
add_image(doc, os.path.join(FC, "d22_header.png")); caption(doc, "图 2-2　表头行判定与合并表头（技术级）")
add_image(doc, os.path.join(FC, "d23_sheet_score.png")); caption(doc, "图 2-3　sheet 类型三级打分（技术级）")
add_image(doc, os.path.join(FC, "d24_column_match.png")); caption(doc, "图 2-4　列识别与用户确认（技术级）")
add_image(doc, os.path.join(FC, "d25_year.png")); caption(doc, "图 2-5　年度识别（技术级）")

# ───────── 第 3 章 ─────────
h2(doc, "第 3 章　字段转换与落库（converter / writer / aux_dimension）")
h3(doc, "3.1 字段级转换（converter.py）")
bullets(doc, [
    "金额 safe_decimal：strip + 去半角逗号 → Decimal，失败 → NULL。实测：不支持括号负数（(123) → NULL）；全角逗号不处理；未校验 is_finite，「NaN」字符串可入库（隐患）。取数 _first_decimal 按序取首个可解析值，显式不用 or 短路——0 是合法余额。",
    "日期 parse_date_val：datetime/date 对象 → 6 种字符串格式 → Excel 序列号（1~100000，纪元 1899-12-30 补偿 1900 闰年 bug）→ None。中文「2025年1月15日」解不出（content_validators 能识别它，converter 解不出）。",
    "期间：正则「N期」→ 整数（无 1~12 校验）；否则 1~12 整数；序时账缺省 = 凭证日期.month。level：去点/横线后按长度 ≤4→1 / ≤6→2 / ≤8→3 / ≤10→4 / >10→5。",
    "缺省：company_code=default、currency=CNY、tenant=default；year 由任务注入（job.year → pipeline `year or 2025`），与 year_detector 的默认（当前年−1）是两条不同链路。",
    "raw_extra：已映射列剔除，剩余非空列 {原表头: 原值}；上限 8192 字节，按表头顺序截断 → EXTRA_TRUNCATED warning；多对一映射的多余非空值收进 _discarded_mappings 防静默丢失；B3-D 快路径：全部映射且无冲突 → None。",
])
h3(doc, "3.2 余额方向两步换算")
bullets(doc, [
    "第一步 convert_balance_rows（按 company+account 分组）：A 借贷分列（净额=借−贷；单借→借、单贷→贷、双正→看净额、双零→借）；B 净额+方向列（贷 token −|额|、借 token +|额|、未知 token 原值且方向空）；C 全缺（NULL）。发生额 = 本年累计优先、本期兜底。",
    "组装配：有真实汇总行用它；只有带维度明细 → 聚合虚拟行（_aggregated_from_aux=true、_aux_row_count）。多类型视图去重：≥2 辅助类型且各自四度量汇总相等（容差 0.01）→ 只取行数最多的一个类型。",
    "第二步 _apply_sign_convention（v2_category_natural_positive）：方向回退链 = 源文件方向 → resolve_account_direction 类别推断；存储值 = 借方向 ? 净额 : −净额；实际方向 = 存储值 ≥0 ? 方向 : 相反；归一后为负（反向余额）保留负号不翻正，行内记 sign_anomaly_flags。",
    "独立的 sign_anomaly_detector（v1 口径批式检测）与 sign_convention_guard（查旧口径残留数据集，仅返回 warning 不阻断，建议跑迁移脚本）是另外两套机制。",
])
h3(doc, "3.3 方向与类别判定（direction_resolver + _infer_category）")
bullets(doc, [
    "resolve_account_direction 优先级：① 名称备抵正则（累计折旧/摊销、坏账/减值/跌价准备、折耗、减值损失准备、未实现融资收益）→ credit；② 库存股 → debit；③ _infer_category：负债/权益/收入 → credit，其余 → debit。有名称标 account_category_inferred，仅编码标 low_confidence。",
    "_infer_category：首位 1/2 直接 asset/liability（不看名称，防「其他权益工具投资」误伤）→ 名称关键词（权益 12 / 收入 7 / 费用 18）→ 无编码 asset → 5xxx 码前两位 ≥54 为 expense 否则 revenue；6xxx ≥64 同理；4xxx 前四位 ∈ {4001,4101,4301,4401,4403} 为 expense 否则 equity → 首位兜底映射，未知 → asset。",
])
h3(doc, "3.4 序时账与辅助核算")
bullets(doc, [
    "分录方向：显式方向列 → 借贷单边非零 → 两侧皆非零（小计行）或皆空按科目类别推断；金额不归一原样存。整行丢弃三情形：account_code 空、voucher_date 解析失败、voucher_no 空。",
    "辅助核算 parse_aux_dimension：整体 JSON 优先（每 key 一维）；含 ; / ； 按强分隔切；否则智能逗号切分（仅当逗号后紧跟「非冒号串+冒号」才切）；每段按 8 种模式依次尝试，全不中 → aux_type=None；三列格式先拼「类型:编码 名称」。每维度一行落库并保留原串 aux_dimensions_raw。",
])
h3(doc, "3.5 去重与写库（merge_strategy / writer）")
bullets(doc, [
    "三层余额去重：①组内（汇总行优先，明细聚合虚拟行）→ ②多类型视图（容差 0.01）→ ③跨 sheet（真实汇总行 > 虚拟行，同级保留先出现）。序时账 dedup_rows：键 (voucher_date, voucher_no, entry_seq) 保首条。",
    "写库：行数 <10000 → INSERT（1000 行/批，work_mem 128MB，注入公共列 id/project/year/dataset_id/is_deleted=False）；≥10000 → PG COPY（asyncpg，timeout 300s），COPY 任意异常自动降级 INSERT 整批重写。",
    "account_chart 在 v2 pipeline 只识别不落库（仅参与 L1 校验联查）；写科目表是旧引擎能力。",
])
add_image(doc, os.path.join(FC, "d31_fields.png")); caption(doc, "图 3-1　字段级转换（技术级）")
add_image(doc, os.path.join(FC, "d32_balance_two_step.png")); caption(doc, "图 3-2　余额方向两步换算（技术级）")
add_image(doc, os.path.join(FC, "d33_direction.png")); caption(doc, "图 3-3　科目类别与方向判定（技术级）")
add_image(doc, os.path.join(FC, "d34_entry_direction.png")); caption(doc, "图 3-4　序时账分录方向（技术级）")
add_image(doc, os.path.join(FC, "d35_aux.png")); caption(doc, "图 3-5　辅助核算解析（技术级）")
add_image(doc, os.path.join(FC, "d36_dedup.png")); caption(doc, "图 3-6　三层去重（技术级）")
add_image(doc, os.path.join(FC, "d37_writer.png")); caption(doc, "图 3-7　批量写库路径（技术级）")

# ───────── 第 4 章 ─────────
h2(doc, "第 4 章　校验与数据集激活（validator / dataset_service）")
h3(doc, "4.1 实际执行 vs 只定义未接线（重要）")
bullets(doc, [
    "线上 v2 链实际执行的校验：detect 阶段 fatal/规模警告 → L1（唯一接线的 validator 函数）→ converter warnings → 激活门 evaluate_activation → 激活期完整性校验；增量合并模式另有 DB 业务校验 + 第二套门禁。",
    "★ validate_l2 / validate_l3 全库零生产调用（仅测试直调）——借贷合计、年度越界、科目表比对、余额-序时账勾稽、辅助科目比对五条规则线上不执行；相应 force 跳过、诊断转换均为死路径。当前能触发激活门的只有 L1 blocking（关键列金额/日期解析失败）。",
    "★ run_business_validation（内存版四件套）零调用；run_dataset_business_validation（DB 版）已接线但 WHERE is_deleted==true 与实际写入 false 矛盾 → 恒 0 行，疑似 B′ 架构迁移遗留失效（import_validation_service.py:337、372）。",
    "其他死路径：SubmitGate（零调用）、DatasetService._set_dataset_visibility（no-op）、clear_project_year（零调用）。疑似缺陷：EXTRA_TRUNCATED 混入 findings 缺 blocking 属性可能 AttributeError（validator.py:1051）；诊断服务以 dict 读 list 形态的 diff_breakdown（diagnostics_service.py:100-104 vs validator.py:851-872）。",
])
h3(doc, "4.2 L1 / L2 / L3 规则（以代码为准完整列出）")
bullets(doc, [
    "L1（随 chunk 流式）：整行全空静默跳过；非互斥组关键列空且他列有值 → ROW_SKIPPED_KEY_EMPTY（warning）整行不入库（互斥组：balance 12 个金额字段允许零余额全空，ledger 借贷只出现一侧）；金额/日期解析失败按 tier 分层——key → blocking，recommended → warning 且该字段置 NULL 行仍入库（附解释结构，值截断 128 字符）。",
    "L2（查库聚合，未接线）：BALANCE_UNBALANCED（|Σ借−Σ贷|>0.01，附差异前 10 凭证）；L2_LEDGER_YEAR_OUT_OF_RANGE（凭证越出年度区间，★ 不可 force）；ACCOUNT_NOT_IN_CHART（仅当 dataset 导入了科目表才检查）。",
    "L3（跨表，未接线）：BALANCE_LEDGER_MISMATCH——净发生额 v2 且期末贷 → Σ贷−Σ借 否则 Σ借−Σ贷；expected = 期初 + 净发生额；容差 = min(1 + 量级×0.00001, 100)，量级 = max(|期初|,|期末|,|Σ借|,|Σ贷|,1)；explanation 取 diff 最大科目，drill_down 带 tb_ledger 前 3 凭证。AUX_ACCOUNT_MISMATCH：辅助表有而主表无科目并集 → warning。",
])
h3(doc, "4.3 激活门与数据集激活")
bullets(doc, [
    "evaluate_activation（validator 版）：按 finding.blocking 二分；无 blocking → 放行；有 blocking 且非 force → 拒绝；force 时不可跳过清单 = 全部 L1 blocking + L2_LEDGER_YEAR_OUT_OF_RANGE，含不可跳过项 → 拒绝（blocking_findings 只装该子集），全可跳过 → 放行并记录 force_skipped_findings 审计。",
    "第二套门禁（ImportValidationService 版）：fatal >0 恒拒（force 无效）；仅 error → allowed=force；仅 warning/info → 放行。与 validator 版语义不同、互不通用。",
    "DatasetService.activate 十步：REPEATABLE READ（PG）→ 加载（已 active 幂等返回 / 非 staged ValueError）→ expected_active_dataset_id 行锁校验基准 → 完整性校验（四表实际行数 vs record_summary，不符抛 DatasetIntegrityError）→ 快照 before_counts（严格同 project+year）→ 旧 active → superseded → staged → active（写审计字段）→ ActivationRecord（前后行数、duration、ip、reason 默认「导入完成自动激活」）→ 保留期分类（失败不阻断）→ outbox 入队事件。物理行 is_deleted 不改，可见性完全由数据集状态控制（B′ 架构）。",
    "事件发布在事务提交后：有 outbox id → publish_one（失败 → failed + attempt_count+1，由 outbox_replay_worker 重放，超 max_attempts 进 DLQ）；无 → event_bus 直发且异常吞掉。发布失败不阻断导入；pipeline 中发布在重建辅助汇总之前（试算表重算只依赖 tb_balance）。",
    "LEDGER_DATASET_ACTIVATED 共 10 类订阅者：试算表重算、自动科目映射、项目状态推进→执行中、底稿全量 stale、程序表缓存、公式缓存、地址簿缓存、报表 Redis 失效、stale 引擎、附注 stale。失败均不影响导入（可手动重试）。",
])
add_image(doc, os.path.join(FC, "d41_validate_main.png")); caption(doc, "图 4-1　校验与激活主链（业务级）")
add_image(doc, os.path.join(FC, "d42_l1_rules.png")); caption(doc, "图 4-2　L1 行级校验规则（技术级）")
add_image(doc, os.path.join(FC, "d43_l2l3.png")); caption(doc, "图 4-3　L2/L3 校验规则（已定义未接线）")
add_image(doc, os.path.join(FC, "d44_gate.png")); caption(doc, "图 4-4　激活门 evaluate_activation（技术级）")
add_image(doc, os.path.join(FC, "d45_activate.png")); caption(doc, "图 4-5　数据集激活完整流程（技术级）")
add_image(doc, os.path.join(FC, "d46_events.png")); caption(doc, "图 4-6　事件发布与下游连锁（技术级）")
add_image(doc, os.path.join(FC, "d47_biz_validation.png")); caption(doc, "图 4-7　业务校验两套实现与门禁差异（技术级）")

# ───────── 第 5 章 ─────────
h2(doc, "第 5 章　科目自动映射（mapping_service）")
bullets(doc, [
    "auto_match 主流程：统计客户科目（source=client，有 active 数据集按 dataset_id 过滤）→ 为 0 则从 tb_balance 生成 account_chart(client)（年度三级回退：显式 → 最新 active → 项目审计年度，解析不到不猜；level 按编码段数/位数）→ 生成后重新计数 → 标准科目数 < 客户数//5 时按一级编码补生成标准科目（名称取首个客户科目、方向按类别、不写 dataset_id）→ 逐科目 auto_suggest → 保存（项目级已有映射跳过，不按年度；≥0.92 → auto_exact 否则 auto_fuzzy）→ saved>0 才发布 MAPPING_CHANGED（account_codes=None 全量）→ 返回完成率 round2 与未映射清单。",
    "匹配优先级链（_match_single，8 级首个命中即选）：P-1 坏账子账户（前缀 1231 + 名称关键词表，0.97，必须先于完整编码防被总类抢走）→ P0 归一化编码精确（1.0，归一化去除 .-/_\\ 空格）→ P1a 4 位前缀（0.98）→ P1b 一级编码（0.96，按 .-/_\\ 空格取首段、纯数字取前 4 位，且 ≠ 前缀）→ P2 名称完全相同（0.95）→ P2b 名称切首段剥离后缀（0.92）→ P3 模糊 max(Jaccard bigram, SequenceMatcher) ≥0.7（置信=分数）→ P4 全未中返回 None。",
    "MAPPING_CHANGED 订阅 4 处：试算表增量重算（recalc_unadjusted+recalc_audited）、公式缓存失效、底稿按科目 stale、stale 引擎逐科目 on_change。发布失败仅告警。",
])
add_image(doc, os.path.join(FC, "d51_map_biz.png")); caption(doc, "图 5-1　科目自动映射（业务级）")
add_image(doc, os.path.join(FC, "d52_map_chain.png")); caption(doc, "图 5-2　匹配优先级链（技术级，8 级）")
add_image(doc, os.path.join(FC, "d53_map_main.png")); caption(doc, "图 5-3　auto_match 主流程（技术级）")

# ───────── 第 6 章 ─────────
h2(doc, "第 6 章　试算表计算（trial_balance_service）")
bullets(doc, [
    "触发源：DATA_IMPORTED / 激活事件 → on_data_imported 全量 full_recalc；MAPPING_CHANGED → on_mapping_changed 增量（recalc_unadjusted + recalc_audited，按 codes 过滤）；ADJUSTMENT_* → on_adjustment_changed 增量。事件缺年度且项目无审计年度 → 记 stale_degraded 跳过；重算异常直接上抛（事务整体不提交）。",
    "full_recalc 严格顺序：recalc_unadjusted（全量，返回损益 fallback 清单）→ recalc_adjustments → recalc_audited。",
    "recalc_unadjusted 七步：生效数据集过滤（get_active_filter，查询失败 fail-open 退化）→ 叶子科目（NOT EXISTS 同数据集前缀子科目，防父子双计）→ 有符号期末/期初（credit→−abs、debit→+abs、无方向旧数据→原值）→ 标准码最长前缀继承（account_mapping LIKE 前缀，无映射祖先的行丢弃）→ 按标准码 SUM（另汇总 Σ借/Σ贷 发生额）→ 名称两级回退（余额表精确 '_' 前段 → 明细前缀最长 → 标准科目表多行取最短名）→ 按类型分桶：首位 5/6 损益类有发生额按方向取 Σ贷/Σ借（opening=0），无发生额退期末（贷方 abs）非 0 记 fallback 告警；资产负债权益类贷方 abs 转正、借方原值。",
    "「清零」真相：docstring 说全量时多余行清零，实际实现是——已有行必入科目全集，若不在聚合结果中则未审数/期初写 0、调整列与 wp 保留、audited 重算为旧调整之和，行本身不删除。",
    "recalc_adjustments 筛选五条件：project+year+未删、review_status=approved、origin ≠ workpaper（防与 wp_adjustment 双计）、排除当前有效「客户已入账」组与「不予更正」组、增量按 codes。净额 = Σ借−Σ贷，符号 = credit 方向 ? −1 : +1 归一到自然方向；更新集合 = 有分录科目 ∪ account_codes（增量时传入科目无有效分录 → 两列清零清撤销残留）；wp_adjustment 不写不碰。",
    "recalc_audited：audited = unadjusted + rje + aje + wp（四分量均已归一）。check_consistency 逐行校验审定公式一致性。",
])
add_image(doc, os.path.join(FC, "d61_tb_triggers.png")); caption(doc, "图 6-1　试算表重算触发与事件（技术级）")
add_image(doc, os.path.join(FC, "d62_tb_unadjusted.png")); caption(doc, "图 6-2　recalc_unadjusted 细节（技术级）")
add_image(doc, os.path.join(FC, "d63_tb_adjustments.png")); caption(doc, "图 6-3　recalc_adjustments（技术级）")

# ───────── 第 7 章 ─────────
h2(doc, "第 7 章　报表生成（report_engine / formula_engine / report_prior_period）")
h3(doc, "7.1 generate_all_reports 主流程（report_engine.py:1269-1441）")
bullets(doc, [
    "准则解析：template_type + '_' + report_scope，不在合法清单或项目缺失 → 降级 enterprise。",
    "十步：① skip_recalc=False 先 full_recalc（失败阻断）；② 加载有效配置——键 (report_type, row_code)，项目行命中准则行仅覆盖 6 个公式字段（formula/aje_formula/rje_formula/formula_category/formula_description/formula_source），结构字段保持准则行，返回只读拷贝；③ 全部准则行拓扑排序（Kahn + Tarjan）标记循环引用；④ RowScope（codes 全集/无公式行/手工输入行/cycles），全局行缓存 = 未过期且 calc_version=2 的行 + 无公式行预置 0；⑤ 按 _TYPE_ORDER 六类报表逐个生成（资产负债 → 利润 → 现金流量 → 权益变动 → 补充资料 → 减值准备）；⑥ 逐行 order_within_type（拓扑位置优先，退回行号序）→ compute_row → write_row → 上期数（异常吞掉留空）；⑦ 利润表附「试算表口径陈旧」提示；⑧ 每表写 Redis 缓存 report:{pid}:{year}:{type} TTL 600s（失败静默）；⑨ 版本戳一次生成只写 1 条；⑩ 发布 REPORT_ROW_CHANGED（前 100 个非零行码，异常吞掉）。",
    "write_row 两分支：成功 → 金额+formula_used+source_accounts+generated_at+calc_version=2、清 calc_error、is_stale=false；失败 → 不写 0，旧值保留（新行 NULL）、is_stale=true、calc_error 截断 500 字。",
    "mode='unadjusted' 三处生效：期末列改读 unadjusted_amount、本期发生额本期侧改未审、上期同项目上年重算传递 unadjusted；另有独立不落库路径 _compute_unadjusted_report_rows / generate_unadjusted_report（无拓扑、无缓存、无事件）。",
])
h3(doc, "7.2 compute_row 分支（report_row_compute.py）")
bullets(doc, [
    "循环引用行 → state=cycle，不求值，stale+calc_error；无公式行 → 0；技术异常（非 Formula*Error）→ 先写 attempt 再整体上抛——生成中断，不伪装成逐行失败；业务失败四态 error/damaged/blocked/not_ready → 失败行从缓存删除，引用它的行报「引用行未就绪」（scope 全集检查）。",
    "组成行告警：ROW 直接引用手工输入行 →「重新生成会清零」；引用无公式行 →「未定义公式」。TB 科目本级下级都无 → 按 0 计并记 trace。结果 0 且本次访问的第一个余额列科目本级 ≠0 → 追加「按公式结果 0 写入，请核对公式」。",
])
h3(doc, "7.3 公式引擎")
bullets(doc, [
    "两层结构：L2 evaluate_formula_result 逐引用物化真实来源（同引用 loaded 缓存；IF 惰性只物化被选分支）后交 L1 纯 AST 求值；regex 路径为降级。报表域禁用 PREV/AUX（解析即报错）；LEDGER/LEDGER_DETAIL/TB_AUX/COUNT_LEDGER 不在 L2 引用集，误用报「未取数」。",
    "拦截：非白名单函数 / eval / exec / URL / 外链 → state=blocked。错误分型：FormulaParseError→damaged、FormulaColumnError（列名未注册/ADJ 类型非法/锚点缺失）、FormulaEvalError（除零/缺行/未注册函数/超预算）、FormulaBusinessError（区间无效/来源 NULL 等）。",
    "TB 列名注册表 14 别名 8 规范列（见附录 C）；TB('码') 取数 = LIKE '码%' 宽集合后仅累加叶子行（父子不双算）；SUM_TB('起','止') = ≥起 且 ≤止 或 LIKE '止%'，止码下级并入；发生额列（本期借/贷方）走四表 tb_balance.debit/credit_amount 聚合；「本期发生额」= 本期（审定或未审）− 期初；ADJ = 实时净额（approved、排除 workpaper 来源，≠TB 快照列，两者可不等，由一致性检查报告）；ROUND 统一 HALF_UP 默认 2 位；MAX/MIN 参数 <2 返 0；除数 0 报错。",
    "aje_formula / rje_formula 不参与报表逐行计算——它们只作用于试算平衡表行级视图（trial_balance_service.get_summary_with_adjustments：公式净额 >0 显示借方、<0 取绝对值显示贷方；行审定数 = 未审 + AJE 净额 + RJE 净额 + wp，必须用归一净额）。该视图默认路径每科目先乘映射 account_sign 再取方向归一净额，两维度正交。",
])
h3(doc, "7.4 上期数 / 审核 / 增量")
bullets(doc, [
    "上期数四级：① 时点表（资产负债表/减值准备表）：本年 opening_balance 存在非 0 → opening parser 同公式求值（ADJ 记 0，row_code 缓存供 ROW 引用），否则 None；② 期间表：同项目 year−1 TB → 同公式重算（传递 unadjusted）；③ 上年项目（同 company_code + audit_year−1 + 同 scope，唯一才认）报表行：row_code 相同且行名归一一致 → 取值，行名归一唯一 → 取值，否则 None；④ 上年项目只有 TB → 本年公式在其 year−1 试算表求值（不置 unadjusted）；都没有 → None 留空不写 0。",
    "审核 run_audit_checks：内置 4 条真校验（BS 资产总计 vs 负债权益总计 BS-039/021 vs BS-099/057；负债+权益=总计；跨表净利润 informational 恒过；CFS 期末现金 vs BS 货币资金）；配置行 reasonability = 有值非 0 即过；logic_check 一律 passed=True（:2544「简化处理」，不执行公式）。报表生成全程不做平衡校验。",
    "增量重算 on_trial_balance_updated：受影响行重算 + 悬空引用探测，非全量。",
])
add_image(doc, os.path.join(FC, "d71_report_biz.png")); caption(doc, "图 7-1　报表生成（业务级）")
add_image(doc, os.path.join(FC, "d72_generate.png")); caption(doc, "图 7-2　generate_all_reports 主流程（技术级）")
add_image(doc, os.path.join(FC, "d73_compute_row.png")); caption(doc, "图 7-3　compute_row 分支（技术级）")
add_image(doc, os.path.join(FC, "d74_formula.png")); caption(doc, "图 7-4　公式求值与拦截（技术级）")
add_image(doc, os.path.join(FC, "d75_prior.png")); caption(doc, "图 7-5　上期数取数顺序（技术级）")
add_image(doc, os.path.join(FC, "d76_audit_cache.png")); caption(doc, "图 7-6　报表审核与缓存（技术级）")

# ───────── 第 8 章 函数级图谱 ─────────
doc.add_page_break()
h2(doc, "第 8 章　核心函数逐一流程图（一函数一图）")
para(doc, "本章把核心链路中每个有实质逻辑的函数单独绘制成流程图，共 26 个，编号图 8-01~8-26。琐碎的工具函数（safe_decimal、parse_date_val、parse_period_str、infer_level、_handle_round 等）逻辑极简，已在第 3/7 章的组合图中覆盖，不单独出图。每个函数给出：签名位置 → 流程图 → 关键分支要点（含行号）。")

FUNCTIONS = [
    ("8.01", "run_forever（import_job_runner.py:264-318）",
     "f01_run_forever.png", "图 8-01　run_forever（Worker 主循环）",
     ["每轮：写心跳 → recover_jobs 巡检 → 捞 queued（批量 ≤3）→ enqueue 触发执行。",
      "轮询间隔 30s（config.py:142-143）；进程内模式同样起 run_forever。"]),
    ("8.02", "recover_jobs（import_job_runner.py:101-261）",
     "f02_recover_jobs.png", "图 8-02　recover_jobs（巡检与恢复）",
     ["六步：超时判定 → stale 判定（DB now −120 分钟）→ 中断恢复 → pending 提升 → 孤儿清理 → 重新入队。",
      "中断恢复只读 attempt：activated→补收尾、sealed+五证据→只做激活、其余→重跑；异常兜底 rebuild。"]),
    ("8.03", "_execute（import_job_runner.py:382-426）",
     "f03_execute.png", "图 8-03　_execute（领取与引擎分流）",
     ["项目活跃作业守卫 → 全局槽 try_acquire（INCR 超限立即 DECR）→ claim CAS queued→running。",
      "finally 释放全局槽；claim 失败 / 异常同样释放。",
      "is_enabled(\"ledger_import_v2\") 分流 v2 pipeline / v1 旧引擎，互斥。"]),
    ("8.04", "detect_from_paths + _finalize_detection（orchestrator.py:95-231）",
     "f05_detect.png", "图 8-04　识别编排（线程池 + 收尾）",
     ["线程池 ≤4 并发逐文件 detect_file；收尾依次：identify → adapter hint → 年度 → 合并 → 缺表检查 → 人工确认标记。",
      "缺表（balance/ledger）记 missing_tables；低置信 sheet → requires_manual_confirm=True。"]),
    ("8.05", "ImportOrchestrator.submit（orchestrator.py:234-359）",
     "f06_submit.png", "图 8-05　submit（建任务）",
     ["同 project+year 活跃作业 → ValueError（HTTP 409）；artifact 缺失兜底新建。",
      "scale_warnings 且未 force_submit → 400；创建 ImportJob(queued) 后立即 enqueue，不等轮询。"]),
    ("8.06", "detect_file（detector.py:264-）",
     "f07_detect_file.png", "图 8-06　detect_file（文件分发）",
     ["xlsx：read_only 解析，窄行（预览 ≥3 行且宽 ≤2）回退 full-load；路径版 calamine 优先。",
      "zip 递归调用 detect_file；条目名无 UTF-8 flag 时 CP437→GBK 修复。",
      "永不抛异常，所有错误收敛到 FileDetection.errors（含 fatal）。"]),
    ("8.07", "detect_encoding（encoding_detector.py:66-121）",
     "f08_encoding.png", "图 8-07　编码四级探测",
     ["BOM（1.0）→ 试解码前 64KB utf-8/gb18030/gbk/big5（0.85）→ chardet（CJK 0.3/其他 0.7）→ latin1（0.3）。",
      "gb18030 必须排在 gbk 之前（超集）；utf-32 先于 utf-16；置信 <0.5 建议前端确认。"]),
    ("8.08", "_match_header（identifier.py:430-488）",
     "f11_match_header.png", "图 8-08　列匹配四级顺序",
     ["① 合并表头「组.子列」→ _MERGED_HEADER_MAPPING（95）；② 归一化精确（95）；③ 子串双向最长别名（70）；④ Levenshtein ≤2 由近及远（70）。",
      "全未命中 → None → extra 列（不校验、进 raw_extra）。"]),
    ("8.09", "convert_balance_rows（converter.py:405-592）",
     "f13_balance_rows.png", "图 8-09　余额行转换与组装配",
     ["期初 / 期末各按三分支换算（借贷分列 / 净额+方向列 / 全缺）；发生额本年累计优先。",
      "辅助维度每类型一行 aux 行；组内真实汇总行优先，只有明细则聚合虚拟行（_aggregated_from_aux）。",
      "多类型视图去重：四度量汇总相等（容差 0.01）只取行数最多者。"]),
    ("8.10", "_apply_sign_convention（converter.py:206-282）",
     "f14_sign_convention.png", "图 8-10　自然正数归一",
     ["方向回退链：源文件方向 → resolve_account_direction 类别推断。",
      "存储值 = 借 ? 净额 : −净额；实际方向 = 存储值 ≥0 ? 方向 : 相反；负值保留并记 sign_anomaly_flags。"]),
    ("8.11", "build_raw_extra（writer.py:31-103）",
     "f18_raw_extra.png", "图 8-11　raw_extra 组装与截断",
     ["已映射列剔除、非空未映射列保存；全部为空 → None。",
      "8192 字节按表头顺序截断 → EXTRA_TRUNCATED；多对一映射多余值存 _discarded_mappings。"]),
    ("8.12", "validate_l2（validator.py:491-712）",
     "f20_validate_l2.png", "图 8-12　L2 校验（★ 未接线）",
     ["借贷合计（容差 0.01）、凭证年度越界（不可 force）、科目表比对（仅导入科目表时检查）。",
      "★ 全库零调用——线上导入链不执行本函数。"]),
    ("8.13", "validate_l3（validator.py:720-1026）",
     "f21_validate_l3.png", "图 8-13　L3 校验（★ 未接线）",
     ["净发生额口径随 v2+期末贷方向切换；容差 = min(1+量级×0.00001, 100)。",
      "AUX_ACCOUNT_MISMATCH 为 warning；BALANCE_LEDGER_MISMATCH 带 drill_down 前 3 凭证。"]),
    ("8.14", "ActivationGate.evaluate（import_validation_service.py:240-288）",
     "f24_gate2.png", "图 8-14　第二套门禁",
     ["fatal >0 恒拒（force 无效）；仅 error → allowed=force；仅 warning/info → 放行。",
      "与 validator 版门禁语义不同（无不可 force 清单），仅增量合并 / 旧引擎使用。"]),
    ("8.15", "run_dataset_business_validation（import_validation_service.py:314-401）",
     "f25_bizval.png", "图 8-15　DB 版业务校验",
     ["只实现 BV-01（凭证借贷平衡）与 BV-04（期初期末勾稽），LIMIT 20 样本。",
      "★ WHERE is_deleted==true 与写入 false 矛盾 → 恒 0 行，疑似失效（:337、:372）。"]),
    ("8.16", "get_summary_with_adjustments（trial_balance_service.py:753-974）",
     "f30_summary_adj.png", "图 8-16　试算平衡表行级视图（三路径）",
     ["路径 A（有主公式）：aje/rje_formula 公式净额为准（异常 fail-open）；审定 = 未审 + 归一净额 + wp。",
      "路径 B（is_total 无公式）向前汇总子行；路径 C（无公式非合计）account_sign × 方向归一净额两维度正交。",
      "行公式 unadj=0 → 向前累加子行兜底；ajuste_formula 只作用于本视图，报表生成不使用。"]),
    ("8.17", "_check_report_balance（data_quality_service.py:299-402）",
     "f32_report_balance.png", "图 8-17　资产平衡检查",
     ["首选 row_code 精确（BS-039/021 vs BS-099/057），fallback row_name 模糊六组。",
      "容差 1 元；两合计均 0 → warning「可能报表未生成」；服务纯只读不落库。"]),
    ("8.18", "materiality_service.calculate（:66-151）",
     "f33_materiality.png", "图 8-18　重要性水平计算",
     ["三级公式全部 quantize 0.01；已有记录原位更新并重置覆盖标记。",
      "差异项追加 notes 尾部 __HISTORY__ 后的 JSON 数组；无差异不追加。"]),
    ("8.19", "_generate_report（report_engine.py:1497-1709）",
     "f35_gen_report.png", "图 8-19　单张报表生成循环",
     ["mode='unadjusted' → parser._use_unadjusted；逐行：compute_row(strict) → prior（异常留空）→ ACNR 规范化 → write_row。",
      "技术异常先写 attempt 再上抛（生成中断）；末尾 flush + coverage 统计。"]),
    ("8.20", "evaluate_formula_result（report_engine.py:937-1098，L2）",
     "f37_eval_formula.png", "图 8-20　公式 L2 引用物化",
     ["逐引用物化真实来源（同引用 loaded 缓存）；IF 惰性只物化选中分支。",
      "引用替换为 ASTNumber 后交 L1 纯求值；报表域 PREV/AUX 解析即报错。"]),
    ("8.21", "_resolve_tb / _resolve_sum_tb（report_engine.py:644-733）",
     "f38_resolve_tb.png", "图 8-21　TB / SUM_TB 取数口径",
     ["LIKE '码%' 宽集合 → 仅累加叶子（父子差 >0.005 告警）；列名未注册直接报错不回退。",
      "发生额列走四表 aggregate_occurrence；SUM_TB 止码前缀并入（LIKE 'end%'）。"]),
    ("8.22", "_handle_adj（formula_engine.py:846-881）",
     "f39_adj.png", "图 8-22　ADJ 公式取数",
     ["类型归一失败（aje_dr 等）strict 报错；只给净额不给借贷拆分。",
      "口径 = approved、排除 workpaper 来源，与 TB 快照列可不等；取数失败非 strict fail-open = 0。"]),
    ("8.23", "on_trial_balance_updated（report_engine.py:2639-）",
     "f41_tb_updated.png", "图 8-23　报表增量重算",
     ["缺年度 → 跳过；增量探测受影响行集合（零行则跳过；悬空引用计数告警）。",
      "逐行复用 compute_row 重算后写库。"]),
    ("8.24", "run_audit_checks（report_engine.py:2478-2552）",
     "f42_audit_checks.png", "图 8-24　报表审核",
     ["先跑内置 check_balance 4 条真校验；再按 formula_category 两类遍历。",
      "reasonability = 值非空非 0 即过；logic_check 一律 passed=True（:2544）；实际值查询未按 report_type 过滤。"]),
    ("8.25", "publish_dataset_activated（dataset_service.py:495-523）",
     "f43_publish.png", "图 8-25　生效事件发布",
     ["有 outbox id → publish_one（失败 → failed + 重试计数，outbox_replay_worker 重放，超限 DLQ）。",
      "无 outbox id → event_bus 直发且异常吞掉；发布失败不阻断导入。"]),
    ("8.26", "prepare_staged_append（append_stage.py:32-102）",
     "f44_append.png", "图 8-26　增量合并阶段",
     ["base 存在 → merge_into_staged 继承基准未覆盖月份（进度 82%）+ 四表计数替换。",
      "凭证差异报告无条件生成；仅增量合并时跑 DB 业务校验 + 第二套门禁，未过 → mark_failed + RuntimeError。"]),
]

for num, title, png, cap, bl in FUNCTIONS:
    h3(doc, f"{num}　{title}")
    figs(doc, [(png, cap)])
    bullets(doc, bl)

# ───────── 附录 A ─────────
doc.add_page_break()
h2(doc, "附录 A　与《数据处理规则》早期文档的差异对照")
table(doc, ["#", "主题", "早期文档说法", "本次代码实测结论"], [
    ("1", "金额解析", "括号负数 → 负值", "不支持括号负数，(123) → NULL；全角逗号也不处理（converter.py:57-67）"),
    ("2", "L2/L3 校验", "调用位置【未找到】", "复核确认全库零调用，线上链路仅跑 L1；激活门实际只能被 L1 blocking 触发"),
    ("3", "年度默认值", "未传时默认 2025", "两处不同：pipeline 兜底 `year or 2025`（pipeline.py:422）；year_detector 默认 = 当前年−1（year_detector.py:265-269）"),
    ("4", "多余科目清零", "汇总没有的科目被清零", "未审数/期初置 0，调整列与 wp 保留并重算审定数，行不删除"),
    ("5", "科目映射优先级", "4 条（前缀/同名/相似度/坏账）", "实为 8 级：坏账 P-1（0.97）最先、归一精确 1.0、前缀 0.98、一级编码 0.96、同名 0.95、基础名 0.92、模糊 ≥0.7、未匹配 None"),
    ("6", "aje/rje_formula", "报表行配了公式按净额显示", "只作用于试算平衡表行级视图；报表生成只执行 config.formula，两字段不参与逐行计算"),
    ("7", "辅助余额汇总重建", "激活步骤之一", "激活后的独立 pipeline phase（pipeline.py:891-900），不在激活事务内"),
    ("8", "别名词典来源", "优先 JSON column_aliases", "当前 JSON 无该键，实际生效内置 _RAW_HEADER_ALIASES"),
    ("9", "sheet 合并表头", "上行 2~4 分组 + 下行 ≥3 子列", "完整算法：数据行否决 + 三种确认条件 + 三层表头 + 双层皆空保留原值（detector.py:885-1043）"),
    ("10", "Excel 引擎", "内存 >80% 改 openpyxl", "补充：calamine 还要求 flag 开、包已装、sheet <50 万行（pipeline.py:298-341）"),
    ("11", "激活", "同年度旧集 superseded + 写审计 + 事件", "补充：REPEATABLE READ、已 active 幂等返回、完整性校验（DatasetIntegrityError）、FOR UPDATE 基准锁、保留期分类、outbox 重放/DLQ"),
    ("12", "ADJ 公式", "实时调整汇总净额", "与 TB 快照列口径不同（不排除 workpaper 与否、时点不同），可不相等，由一致性检查报告而非自动重算"),
    ("13", "上期数", "两级回退", "实为四级：时点表 opening → 同项目上年 TB → 上年项目报表行（行码+行名归一双条件）→ 上年项目 TB"),
    ("14", "报表缓存", "Redis 10 分钟", "TTL 600s 确认；补充：失效 SCAN report:{pid}:* 全删；回填时 NULL 金额写成 \"0\" 的瑕疵"),
])

# ───────── 附录 B ─────────
h2(doc, "附录 B　发现的疑似缺陷与死代码（供修复排期参考）")
table(doc, ["#", "类型", "位置", "说明"], [
    ("1", "未接线", "validator.py:491/720", "validate_l2 / validate_l3 零生产调用；五条跨表校验规则线上不生效"),
    ("2", "疑似缺陷", "import_validation_service.py:337,372", "DB 业务校验 WHERE is_deleted==true，与写入 false 矛盾 → 恒 0 行（B′ 迁移遗留）"),
    ("3", "疑似缺陷", "validator.py:1051 + writer.py:94-101", "EXTRA_TRUNCATED 混入 findings 缺 blocking 属性 → evaluate_activation 可能 AttributeError"),
    ("4", "疑似缺陷", "diagnostics_service.py:100-104", "以 dict 读 list 形态的 diff_breakdown，BALANCE_LEDGER_MISMATCH 诊断分支有崩溃/取零风险"),
    ("5", "死代码", "submit_gate.py 全文件", "SubmitGate.validate / convert_legacy_format 零调用"),
    ("6", "死代码", "import_validation_service.py:299", "内存版 run_business_validation 四件套零调用"),
    ("7", "死代码", "dataset_service.py:69-88 / writer.py:375-406", "_set_dataset_visibility 已废弃 no-op；clear_project_year 零调用"),
    ("8", "行为差异", "trial_balance_service.py:70 vs 实现", "docstring 称多余行清零，实际未审数置 0 调整保留、行不删除"),
    ("9", "边界", "converter.py:57-67", "safe_decimal 未校验 is_finite，「NaN」字符串可入库"),
    ("10", "口径提示", "adjustment_amount_source.py:262-266", "adj_net_batch 用分录侧科目名判向，recalc_adjustments 用 TB 科目名，两来源可能不同（代码已自带警告）"),
])

# ───────── 附录 C ─────────
h2(doc, "附录 C　TB 列名注册表与公式函数清单")
h3(doc, "TB 列别名（formula_engine.py:210-227 + report_engine.py:64-73）")
table(doc, ["别名", "规范列", "报表侧取数"], [
    ("期末余额 / 审定数", "期末余额", "trial_balance.audited_amount（unadjusted 模式改读 unadjusted_amount）"),
    ("年初余额 / 期初余额", "年初余额", "opening_balance"),
    ("未审数", "未审数", "unadjusted_amount"),
    ("本期发生额", "本期发生额", "本期（审定/未审）− 期初"),
    ("AJE调整 / RJE调整", "同名", "aje_adjustment / rje_adjustment（TB 快照列）"),
    ("本期借方 / 借方发生额 / 本期借方发生额", "本期借方", "tb_balance.debit_amount 四表聚合（叶子+映射归集）"),
    ("本期贷方 / 贷方发生额 / 本期贷方发生额", "本期贷方", "tb_balance.credit_amount 聚合"),
])
h3(doc, "公式函数全集（_REGISTRY，formula_engine.py:941-1019）")
table(doc, ["函数", "语义", "备注"], [
    ("TB('码','列')", "科目及全部后代（LIKE 前缀）叶子累加", "列名未注册直接报错，不回退"),
    ("SUM_TB('起','止','列')", "区间 + 止码前缀并入，叶子累加", "区间无效报 FormulaBusinessError"),
    ("ROW('行码') / SUM_ROW('起','止')", "已算报表行 / 区间求和", "跨报表共享行缓存；未就绪报「引用行未就绪」"),
    ("REPORT('行码','本期/上期')", "跨期报表行", "上期缓存报表域未填充，实际取数失败"),
    ("ADJ('码','aje/rje')", "实时调整净额", "approved、排除 workpaper；只给净额；取数失败 fail-open=0"),
    ("ROUND(x,n)", "HALF_UP 舍入", "默认 2 位"),
    ("ABS / MAX / MIN / IF", "数学与条件", "IF 惰性物化；MAX/MIN 参数 <2 返 0"),
    ("PREV / AUX", "上期数 / 辅助核算", "报表域禁用（解析即报错）"),
    ("NOTE / WP", "附注 / 底稿取数", "NOTE 缺数报错不补零；WP 三参=表!锚点"),
    ("LEDGER / LEDGER_DETAIL / TB_AUX / COUNT_LEDGER", "底稿域取数", "不在报表 L2 引用集，误用报「未取数」"),
    ("PLACEHOLDER", "占位", "—"),
])
para(doc, "—— 全文完 ——", color=RGBColor(0x80, 0x80, 0x80))

doc.save(OUT)
print("saved", OUT)

d2 = Document(OUT)
print("images:", len(d2.inline_shapes), "paragraphs:", len(d2.paragraphs))
