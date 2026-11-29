# -*- coding: utf-8 -*-
"""方案一改为 1 台服务器（全栈单机部署），删除 2+1 三节点表结构。"""
import copy, os, shutil, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from docx import Document
from docx.oxml.ns import qn

SRC = r"C:\Users\Administrator\Desktop\税审平台部署方案.docx"
BAK = r"D:\java\GT_plan\transcribe_work\backup_税审平台部署方案_改前v2_20261128.docx"
shutil.copy2(SRC, BAK)
assert os.path.getsize(BAK) == os.path.getsize(SRC)
print("backup ok:", BAK)

doc = Document(SRC)

def set_para_text(p, text):
    runs = p.runs
    if runs:
        runs[0].text = text
        for r in runs[1:]:
            r._r.getparent().remove(r._r)
    else:
        p.add_run(text)

def find_para(prefix):
    for p in doc.paragraphs:
        if p.text.strip().startswith(prefix):
            return p
    raise RuntimeError("paragraph not found: " + prefix)

def find_table_by_first_cell(value):
    for t in doc.tables:
        if t.rows and t.rows[1].cells[0].text.strip() == value:
            return t
    raise RuntimeError("table not found with row1 col0=" + value)

# ---------- 1) 方案概述 rewrite ----------
p = find_para("本方案给出税审平台内网私有化部署所需")
set_para_text(p, "本方案给出税审平台内网私有化部署所需的服务器数量与硬件配置清单，按两个阶段给出两套配置：方案一为试点（试运行）基线配置——基于内网测试环境基线（基础版口径），1 台通用服务器单机部署税审平台全栈（备份落本机独立分区；如 IT 具备整机 / 集中备份能力且可用，可按 IT 统一备份方案执行）；方案二为正式上线完整配置——税审平台独占服务器A，中台与其他效率工具部署于服务器B，备份与文件存储独立一台（服务器C），算力（GPU）独立一台（服务器D），共四台设备。配置依据来自平台实测容量数据（单大客户账套约 3 GB 序时账、序时账两张表占全库存储约 96% 等容量锚点）、配置依据参数估算清单（见 3.5 及下表）与北京税务线的用户规模、并发模型、年审峰值场景综合测算。")

# ---------- 2) 总体配置结论 bold line ----------
p = find_para("本次提供两套配置方案")
set_para_text(p, "本次提供两套配置方案：方案一（试点·试运行基线）——1 台通用服务器，税审平台全栈单机部署（备份落本机独立分区，如 IT 有整机 / 集中备份能力可按 IT 方案执行）；方案二（正式上线·完整配置）——4 台服务器：3 台通用服务器（A 税务平台 / B 中台与效率工具 / C 备份与文件存储）+ 1 台算力（GPU）服务器（D）。")

# ---------- 3) 方案一 table: header + 1 row ----------
t1 = find_table_by_first_cell("数据库节点")
print("plan1 table rows before:", len(t1.rows))
# delete data rows beyond the first data row
for row in list(t1.rows)[2:]:
    row._tr.getparent().remove(row._tr)
# rewrite first data row as single full-stack server
donor = None
for r in t1.rows:
    for c in r.cells:
        for pp in c.paragraphs:
            if pp.runs:
                rpr = pp.runs[0]._r.find(qn('w:rPr'))
                if rpr is not None:
                    donor = rpr
                    break
        if donor is not None: break
    if donor is not None: break

def set_cell(cell, text):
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
        if donor is not None:
            r._r.insert(0, copy.deepcopy(donor))

row1_vals = ["税审平台全栈（单机）", "1", "16 核 32 线程", "64 GB", "2 TB NVMe SSD（RAID10）",
             "PostgreSQL 16 + pgvector、PgBouncer、Nginx、backend ×2 副本、Redis、OnlyOffice、PaddleOCR、MinerU、Metabase"]
seen = set()
for c_i, cell in enumerate(t1.rows[1].cells):
    if cell._tc in seen:
        continue
    seen.add(cell._tc)
    set_cell(cell, row1_vals[c_i] if c_i < len(row1_vals) else "")
print("plan1 table rows after:", len(t1.rows))

# ---------- 4) 配置依据 paragraph ----------
p = find_para("配置依据：数据库节点承载")
set_para_text(p, "配置依据：单机承载税审平台全栈（PostgreSQL 16 + pgvector、PgBouncer、Nginx、backend ×2 副本、Redis、OnlyOffice、PaddleOCR、MinerU、Metabase），16 核 32 线程 / 64 GB 可承载：shared_buffers 取 25%（16 GB），backend 两个副本各约 2 核，其余给 OS page cache、Redis 与文档转换峰值；数据盘 2 TB NVMe SSD（RAID10）保障序时账随机 I/O 与数年增长。试点期约 5~20 个项目、负载远低于正式口径，该基线留有余量。")

# ---------- 5) 备份说明 paragraph ----------
p = find_para("备份说明：备份存储独立配置")
set_para_text(p, "备份说明：备份不再单独占用设备——pg_dump 全量备份 + WAL 归档（PITR）落在本机独立备份分区（业务数据年增 30~110 GB、备份归档年增 ≤150 GB，2 TB 数据盘可覆盖数年）；如 IT 已具备整机 / 集中备份能力且可用，可按 IT 统一备份方案执行（同 3.3 备注）。")

doc.save(SRC)
print("saved:", SRC)
