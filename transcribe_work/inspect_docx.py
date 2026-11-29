# -*- coding: utf-8 -*-
"""Inspect 税审平台部署方案.docx structure: paragraph indexes, styles, and search for keywords."""
import sys, io, re
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table

PATH = r"C:\Users\Administrator\Desktop\税审平台部署方案.docx"
doc = Document(PATH)
body = doc.element.body

print("=== BODY BLOCKS (paragraph-level) ===")
pi = 0
ti = 0
for child in body.iterchildren():
    if child.tag == qn('w:p'):
        p = Paragraph(child, doc)
        style = ""
        try:
            style = p.style.name if p.style is not None else ""
        except Exception:
            style = "?"
        # alignment & run fonts of first run
        font_info = ""
        if p.runs:
            r0 = p.runs[0]
            font_info = f"font={r0.font.name}/{r0.font.size.pt if r0.font.size else None}pt bold={r0.font.bold}"
        print(f"P[{pi:03d}] style={style!r} {font_info} | {p.text.strip()[:80]}")
        pi += 1
    elif child.tag == qn('w:tbl'):
        t = Table(child, doc)
        print(f"T[{ti:03d}] TABLE rows={len(t.rows)} cols={len(t.columns)} | first row: {' | '.join(c.text.strip()[:22] for c in t.rows[0].cells)}")
        ti += 1

print("\n=== KEYWORD SEARCH (whole document.xml) ===")
part = doc.part
xml = part.element.xml
for kw in ["WPS", "云文档", "打通", "IaaS", "ias", "IAS"]:
    positions = [m.start() for m in re.finditer(re.escape(kw), xml)]
    print(f"{kw}: {len(positions)} hits in body xml")
    for pos in positions[:5]:
        snippet = xml[max(0,pos-200):pos+200]
        # strip xml tags for readability
        text = re.sub(r"<[^>]+>", "«", snippet)
        text = re.sub(r"«+", " | ", text)
        print(f"   ...{text[:200]}...")

# also check headers/footers/other parts for keywords
print("\n=== OTHER PARTS ===")
for rel in doc.part.rels.values():
    if "header" in rel.reltype or "footer" in rel.reltype:
        tgt = rel.target_part
        x = tgt.element.xml if hasattr(tgt, "element") else ""
        if "WPS" in x or "云文档" in x:
            print(f"keyword found in {tgt.partname}")
print("done")
