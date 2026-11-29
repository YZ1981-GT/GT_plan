# -*- coding: utf-8 -*-
"""Extract text from the two deployment-plan docx files and audio metadata."""
import sys, json
from docx import Document
import av

def dump_docx(path, out_txt):
    doc = Document(path)
    lines = []
    body = doc.element.body

    def iter_block_items(parent):
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        for child in parent.iterchildren():
            if child.tag == qn('w:p'):
                yield Paragraph(child, parent)
            elif child.tag == qn('w:tbl'):
                yield Table(child, parent)

    from docx.text.paragraph import Paragraph as P
    from docx.table import Table as T

    for block in iter_block_items(body):
        if isinstance(block, P):
            try:
                style = block.style.name if block.style is not None else ""
            except Exception:
                style = ""
            txt = block.text.strip()
            if txt:
                prefix = f"[{style}] " if style and style != "Normal" else ""
                lines.append(prefix + txt)
        elif isinstance(block, T):
            lines.append("<<TABLE>>")
            for r_i, row in enumerate(block.rows):
                cells = []
                seen = set()
                for c in row.cells:
                    if c._tc in seen:
                        continue
                    seen.add(c._tc)
                    cells.append(c.text.replace("\n", " ").strip())
                lines.append(" | ".join(cells))
            lines.append("<<END TABLE>>")
    text = "\n".join(lines)
    with open(out_txt, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"{path} -> {out_txt}: {len(lines)} blocks, {len(text)} chars")

base = r"D:\java\GT_plan\transcribe_work"
dump_docx(r"C:\Users\Administrator\Desktop\税审平台部署方案.docx", base + r"\shuishen_current.txt")
dump_docx(r"C:\Users\Administrator\Desktop\基础版-智审平台部署方案.docx", base + r"\jichuban.txt")

# audio metadata
af = r"C:\Users\Administrator\Desktop\微信A-科技 张敬妍_20261128_154623.m4a"
with av.open(af) as c:
    dur = c.duration
    st = c.streams.audio[0]
    print(json.dumps({
        "duration_sec": dur / 1000000.0 if dur else None,
        "codec": st.codec_context.name,
        "sample_rate": st.codec_context.sample_rate,
        "channels": st.codec_context.channels,
        "bit_rate": st.codec_context.bit_rate,
    }, ensure_ascii=False))
