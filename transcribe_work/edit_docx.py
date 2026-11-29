# -*- coding: utf-8 -*-
"""Edit 税审平台部署方案.docx per the call requirements.
Keeps original formatting by cloning existing paragraphs/tables as templates.
"""
import copy, os, shutil, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table

SRC = r"C:\Users\Administrator\Desktop\税审平台部署方案.docx"
BAK = r"D:\java\GT_plan\transcribe_work\backup_税审平台部署方案_原始_20261128.docx"

shutil.copy2(SRC, BAK)
assert os.path.exists(BAK) and os.path.getsize(BAK) == os.path.getsize(SRC)
print(f"backup ok: {BAK}")

doc = Document(SRC)
body = doc.element.body

paras, tables = [], []
for child in body.iterchildren():
    if child.tag == qn('w:p'):
        paras.append(Paragraph(child, doc))
    elif child.tag == qn('w:tbl'):
        tables.append(Table(child, doc))
assert len(paras) == 46, len(paras)
assert len(tables) == 9, len(tables)
P, T = paras, tables

# ---------- helpers ----------
def set_para_text(p, text, bold=None):
    runs = p.runs
    if runs:
        runs[0].text = text
        for r in runs[1:]:
            r._r.getparent().remove(r._r)
        if bold is not None:
            runs[0].font.bold = bold
    else:
        r = p.add_run(text)
        if bold is not None:
            r.font.bold = bold

def new_para_from(template, text, bold=None):
    el = copy.deepcopy(template._p)
    p = Paragraph(el, doc)
    set_para_text(p, text, bold)
    return el

def clone_table(template):
    el = copy.deepcopy(template._tbl)
    return el, Table(el, doc)

def find_donor_rpr(tbl):
    for r in tbl.rows:
        for c in r.cells:
            for p in c.paragraphs:
                if p.runs:
                    rpr = p.runs[0]._r.find(qn('w:rPr'))
                    if rpr is not None:
                        return rpr
    return None

def set_cell_text(cell, text, donor_rpr):
    for extra in cell.paragraphs[1:]:
        extra._p.getparent().remove(extra._p)
    para = cell.paragraphs[0]
    runs = para.runs
    if runs:
        runs[0].text = text
        for r in runs[1:]:
            r._r.getparent().remove(r._r)
    else:
        r = para.add_run(text)
        if donor_rpr is not None:
            r._r.insert(0, copy.deepcopy(donor_rpr))

def rewrite_table(tbl, rows_data):
    donor = find_donor_rpr(tbl)
    for r_i, row in enumerate(tbl.rows):
        seen = set()
        for c_i, cell in enumerate(row.cells):
            if cell._tc in seen:
                continue
            seen.add(cell._tc)
            vals = rows_data[r_i] if r_i < len(rows_data) else []
            set_cell_text(cell, vals[c_i] if c_i < len(vals) else "", donor)

# ---------- a) subtitle scope note ----------
set_para_text(P[1], "目标规模：税务北京办公室全体员工 200 余人、峰值 40~50 人并发（正式上线完整配置口径；试点试运行口径见方案一）")

# ---------- b) 方案概述 rewrite ----------
set_para_text(P[4], "本方案给出税审平台内网私有化部署所需的服务器数量与硬件配置清单，按两个阶段给出两套配置：方案一为试点（试运行）基线配置——基于内网测试环境基线（基础版口径），2 台通用服务器 + 1 个备份存储（如 IT 具备整机 / 集中备份能力且可用，可不再单独配置备份存储）；方案二为正式上线完整配置——税审平台独占服务器A，中台与其他效率工具部署于服务器B，备份与文件存储独立一台（服务器C），算力（GPU）独立一台（服务器D），共四台设备。配置依据来自平台实测容量数据（单大客户账套约 3 GB 序时账、序时账两张表占全库存储约 96% 等容量锚点）、配置依据参数估算清单（见 3.5 及下表）与北京税务线的用户规模、并发模型、年审峰值场景综合测算。")

# ---------- c) 参数测算基础 table right below 概述 ----------
lead_el = new_para_from(P[6], "参数测算基础（正式上线完整配置口径；试点口径见方案一，明细见 3.5 配置依据参数估算清单）：", bold=True)
P[5]._p.addprevious(lead_el)

param_el, t_param = clone_table(T[5])
tr = t_param.rows[-1]._tr
tr.getparent().remove(tr)  # 8 -> 7 rows
rewrite_table(t_param, [
    ["参数", "测算口径", "说明"],
    ["用户规模", "税务北京办公室全体员工 200 余人", "试点期 10~20 名测试 / 试点用户"],
    ["并发量", "约 20% 并发活跃 ≈ 40~50 人并发（峰值 QPS 8~15）", "试点期并发远低于此口径"],
    ["账套 / 项目量", "年办 100~300 个项目（大中小混合）；单大型账套约 3 GB 序时账（约 65 万条序时行）", "试点期约 5~20 个项目"],
    ["文件量", "大型项目底稿包 10~20 GB / 包；530 汇算清缴期（1~5 月）每天数百次上传", "大包需拆分上传 + 追加"],
    ["数据增长", "业务数据约 30~110 GB/年；备份归档年增 ≤150 GB", "档案留存 10 年；按 1~2 年做冷热分离"],
    ["试运行口径（今年）", "小范围试点：约 5~20 个项目", "对应方案一（基线配置）"],
])
P[5]._p.addprevious(param_el)

# ---------- d) 总体配置结论 bold line ----------
set_para_text(P[6], "本次提供两套配置方案：方案一（试点·试运行基线）——2 台通用服务器 + 1 个备份存储（视 IT 备份能力可省）；方案二（正式上线·完整配置）——4 台服务器：3 台通用服务器（A 税务平台 / B 中台与效率工具 / C 备份与文件存储）+ 1 台算力（GPU）服务器（D）。")

# ---------- e) 2.1 方案一 content before T[0], then 2.2 heading ----------
h21 = new_para_from(P[16], "2.1 方案一：试点（试运行）基线配置")
intro1 = new_para_from(P[17], "定位：今年小范围试运行，仅选定试点项目使用（约 5~20 个项目，不做全办公室切换），沿用内网测试环境基线配置（基础版·50 人并发规模口径），试点期负载远低于该口径，余量充足。配置如下：")

t1_el, t1 = clone_table(T[0])
tr = t1.rows[-1]._tr
tr.getparent().remove(tr)  # 5 -> 4 rows
rewrite_table(t1, [
    ["节点", "数量", "CPU", "内存", "存储", "承载内容"],
    ["数据库节点", "1", "16 核 32 线程", "64 GB", "2 TB NVMe SSD（RAID10）", "PostgreSQL 16 + pgvector、PgBouncer、OnlyOffice、PaddleOCR、MinerU、Metabase"],
    ["应用节点", "1", "16 核 32 线程", "64 GB", "960 GB SSD（RAID1）", "Nginx、backend ×2 副本、Redis"],
    ["备份存储（NAS / 外置盘）", "1（视 IT 备份能力可省，见备注）", "—", "—", "8~10 TB", "pg_dump 全量备份 + WAL 归档（PITR）、平台文件转存"],
])

basis1 = new_para_from(P[17], "配置依据：数据库节点承载 PostgreSQL 16 + pgvector、PgBouncer、OnlyOffice、PaddleOCR、MinerU、Metabase，数据盘 2 TB NVMe SSD（RAID10）保障序时账随机 I/O 与数年增长；应用节点承载 Nginx、backend ×2 副本与 Redis，960 GB SSD（RAID1）满足系统与容器镜像需求。")
llm1 = new_para_from(P[17], "大模型接入：本阶段不单独配置 GPU 算力服务器，本地大模型能力通过内网已有服务接入（由服务方提供链接 URL、密钥与调用示例）。")
bak1 = new_para_from(P[17], "备份说明：备份存储独立配置；如 IT 已具备整机 / 集中备份能力且可用，可不再单独配置备份存储（同 3.3 备注）。")
risk1 = new_para_from(P[17], "迁移与风险说明：若试点期按方案一落地，次年全所上线切换至方案二环境时，将产生以下额外成本与风险：① 全量数据迁移与格式转换（含底稿、报表、附件与向量库数据）；② 平台重新部署与版本对齐；③ 与周边系统的接口重新调整、联调与回归测试；④ 已跑通业务流程（数据→查账→报表→底稿）的复核验证（每次切换约需 0.5~1 天复核工作量）。全量迁移本身预计 2~3 天可完成，工作量可通过排期消化；但迁移过程伴随业务中断窗口与数据安全风险——风险成本高于工作量成本，需在资源决策时一并知悉并预留处理时间。")
h22 = new_para_from(P[16], "2.2 方案二：正式上线完整配置")
intro2 = new_para_from(P[17], "定位：明年北京办公室全所上线，覆盖全体员工与汇算清缴项目（200 余人、峰值 40~50 并发），一次性到位、覆盖试点到正式全流程，配置如下：")

for el in [h21, intro1, t1_el, basis1, llm1, bak1, risk1, h22, intro2]:
    T[0]._tbl.addprevious(el)

# ---------- f) section 三 heading clarifier ----------
set_para_text(P[8], "三、各节点配置依据（方案二：正式上线完整配置）")

# ---------- g) backup remark in 3.3 ----------
bak_note = new_para_from(P[17], "备注：备份方式与运维归属需在资源申请阶段与 IT 对齐——若 IT 已具备整机备份或集中备份能力且对本环境可用，可不再单独配置备份服务器；若运维与数据备份归属税务侧（应用侧）自行管理，则需保留本备份服务器；若运维与数据备份由 IT 统筹，则按 IT 统一备份方案执行。")
T[3]._tbl.addprevious(bak_note)

# ---------- h) scope note under section 四 heading ----------
scope_note = new_para_from(P[17], "适用范围：本节按方案二（正式上线完整配置）口径说明。方案一（试点基线）阶段不单独配置 GPU 算力服务器，大模型能力通过内网已有服务接入（由服务方提供链接 URL、密钥与调用示例）；试点验证通过后，按方案二配置本地算力。")
P[22]._p.addprevious(scope_note)

# ---------- i) 6.3 上线节奏 table update ----------
rewrite_table(T[8], [
    ["阶段", "用户范围", "规模口径"],
    ["测试", "各部门以部门为单位筛选的测试人员（具备测试能力）", "10~20 人（使用方案一基线环境）"],
    ["试点（今年试运行）", "年审阶段选定的试点项目（分阶段提交业务测试：数据→查账→报表→底稿）", "约 5~20 个试点项目，不做全办公室切换（方案一基线配置）"],
    ["正式（明年全所上线）", "税务北京办公室全体员工", "200 余人，峰值并发 40~50（方案二完整配置）"],
])

# ---------- j) new final section 七、方案选型建议 ----------
h7 = new_para_from(P[36], "七、方案选型建议")
rec1 = new_para_from(P[17], "建议：在资源可申请、可获取的情况下，优先按方案二（正式上线完整配置）一次性申请资源并完成部署——试点与全所推广均在同一环境进行，后续无需数据迁移、转换与重新测试，综合成本与数据安全风险最低。")
rec2 = new_para_from(P[17], "若资源申请受限，可先按方案一（试点基线）落地试运行、次年扩容或切换至方案二；届时将产生 2.1 所述的数据迁移与转换、重新部署、接口重新调整与回归测试等额外成本，并存在迁移过程中的数据安全风险，需提前预留处理时间，并在迁移前完成全量备份与恢复演练。")
cursor = P[45]._p
for el in [h7, rec1, rec2]:
    cursor.addnext(el)
    cursor = el

doc.save(SRC)
print("saved:", SRC)
