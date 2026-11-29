# -*- coding: utf-8 -*-
import re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.table import Table

def dump(path):
    doc = Document(path)
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn('w:p'):
            p = Paragraph(child, doc)
            if p.text.strip():
                print(p.text.strip())
        elif child.tag == qn('w:tbl'):
            t = Table(child, doc)
            print("<<TABLE>>")
            for row in t.rows:
                seen, cells = set(), []
                for c in row.cells:
                    if c._tc in seen: continue
                    seen.add(c._tc)
                    cells.append(c.text.replace("\n", " ").strip())
                print(" | ".join(cells))
            print("<<END>>")

print("########## 税审平台部署形态对比_本地服务器vs私有云 ##########")
dump(r"C:\Users\Administrator\Desktop\税审平台部署形态对比_本地服务器vs私有云.docx")
