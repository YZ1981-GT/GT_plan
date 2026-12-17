"""G4 债权投资：公式中心「实例公式清单」的科目定义（spec formula-center-subject-rollout 批 3）。

G4 债权投资（一册三宿主：main / sppi / ecl）。无展开维度、不读 checklist、无勾稽产出，本模块只放页签名解析
:func:`resolve_g4_sheet_code`。三个宿主的 ``currentSheet`` 输出**小写英文分发键**（``adjudication`` /
``detail`` / …）再经各自 ``SHEET_CODE_MAP`` 渲染；公式中心按元数据表编码（``G4-n``）组织 ⇒ 这里把三宿主
判定合并移植、直接归一到编码键（编码空间无重叠：main 认 G4A / G4-[1-4]、sppi 认 G4-[5-8]、
ecl 认 G4-9~13 与两张参考材料表）。⚠ 宿主默认页签名（如「债权投资实质性程序表G4A」）在宿主里也解析不回
编码（``G4-[1-4]`` 匹配不到 G4A），真实清册页签「…G4-2」类才命中；移植保持同语义。
"""
from __future__ import annotations

import re
from typing import Any

_LISTED = re.compile(r"G4-note-listed|附注披露.*上市|附注.*上市")
_SOE = re.compile(r"G4-note-soe|附注披露.*国企|附注.*国企")
_DIR = re.compile(r"G4-directory|底稿目录")
_MAIN_CODE = re.compile(r"(G4A|G4-[1-4])")
# ecl 宿主：中文参考材料优先，再认 G4-9~13
_REF_PD = re.compile(r"参考-根据剩余期限折算PD|参考-剩余期限折算PD")
_REF_GUIDE = re.compile(r"参考-中证协|参考-减值指引")
_ECL_CODE = re.compile(r"G4-(9|1[0-3])")
# sppi 宿主：G4-5~8
_SPPI_CODE = re.compile(r"G4-([5-8])")
#: 宿主 SHEET_CODE_MAP：编码 → 小写英文分发键（公式中心不消费分发键，只用于保持移植同语义）
_SHEET_CODE_MAP = {
    "G4A": "procedure", "G4-1": "adjudication", "G4-2": "detail", "G4-3": "adjustment", "G4-4": "interestCalc",
    "附注披露信息（上市公司）": "disclosureListed", "附注披露信息（国企）": "disclosureSOE", "底稿目录": "directory",
    "G4-9": "stageClassification", "G4-10": "impairmentCalc", "G4-11": "eclMeasurement",
    "G4-12": "reversalWriteOff", "G4-13": "voucherCheck",
    "G4-5": "businessModel", "G4-6": "sppiTest", "G4-7": "securitiesInventory", "G4-8": "inventoryReconciliation",
    "参考-中证协": "refImpairmentGuidance", "参考-根据剩余期限折算PD": "refPdConversion",
}
#: 宿主 SHEET_CODE_MAP 反转：默认页签名（键）→ 元数据表编码；只有编码形态的表进实例清单
_KEY_TO_CODE = {v: k for k, v in _SHEET_CODE_MAP.items() if re.fullmatch(r"G4A|G4-[0-9]+", k)}


def resolve_g4_sheet_code(sheet_name: Any) -> str:
    """G4 页签名 → 元数据表编码。三宿主判定合并移植（编码空间无重叠），顺序与各自宿主一致。"""
    name = "" if sheet_name is None else str(sheet_name)
    # ecl 宿主：参考材料表优先（返回参考标记，实例清单丢弃）
    if _REF_PD.search(name) or "参考-剩余期限折算PD" in name:
        return "参考-剩余期限折算PD"
    if _REF_GUIDE.search(name) or "参考-减值指引" in name:
        return "参考-减值指引"
    m = _ECL_CODE.search(name)
    if m:
        return f"G4-{m.group(1)}"
    m = _SPPI_CODE.search(name)
    if m:
        return f"G4-{m.group(1)}"
    # main 宿主：默认页签名先精确命中（SHEET_CODE_MAP[name] 分支），再附注 / 目录 / 编码
    if name in _SHEET_CODE_MAP:
        code = _KEY_TO_CODE.get(_SHEET_CODE_MAP[name])
        if code:
            return code
        if _SHEET_CODE_MAP[name] in ("directory", "disclosureListed", "disclosureSOE",
                                     "refImpairmentGuidance", "refPdConversion"):
            return {"directory": "底稿目录", "disclosureListed": "附注上市", "disclosureSOE": "附注国企",
                    "refImpairmentGuidance": "参考-减值指引", "refPdConversion": "参考-剩余期限折算PD"}[_SHEET_CODE_MAP[name]]
    if _LISTED.search(name):
        return "附注上市"
    if _SOE.search(name):
        return "附注国企"
    if _DIR.search(name):
        return "底稿目录"
    if re.search(r"附注", name):
        return "附注国企" if "国企" in name else "附注上市"
    m = _MAIN_CODE.search(name)
    return _SHEET_CODE_MAP.get(m.group(1), "") if m else ""

