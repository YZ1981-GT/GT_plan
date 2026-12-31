# -*- coding: utf-8 -*-
"""展开 G1 / G9 / H5 / H4 / H2 / H3 权威模板受管 sheet 的共享公式（让受管表可安全插行）。

spec: `workpaper-sync-phase1-bidirectional-acceptance` · 任务 5、6、7（照 L7 先例
`sanitize_l7_template_external_links.py` 第二步，复用它的 `_unshare` / `_sheet_part` 内核）

触发事实（2026-12-31 测试项目真 OO 往返）：三册受管 sheet 的逐行公式写成了共享公式组，
其中有横向组（跨多列），新增行继承它要做列平移，行位移模块按设计拒绝
（`excel_row_shift_shared_formula_orientation_unsupported`）。

处置：**只在受管 sheet 内**把每个 `<f t="shared">` 成员展开成显式公式（openpyxl
`Translator` 按主格→成员坐标平移），删 `t/ref/si` 属性。openpyxl 读模板时本就把共享公式
展开成同样的逐格公式 ⇒ 判据是「展开前后 openpyxl 逐格快照 0 diff + 合并区不变」。
这几册本无外链（首版发布已过 OOXML 安全门），所以不做外链净化，只要求门前后都 PASS。

判成败（任一不满足就不写盘）：①受管 sheet 逐格 0 diff、合并区不变 ②受管 sheet 共享公式
残留 0 ③展开成员数逐值等于冻结期望 ④净化前后安全门都 PASS。

用法（仓库根）::

    & .venv/Scripts/python.exe backend/scripts/fix/sanitize_template_shared_formulas.py          # 预演
    & .venv/Scripts/python.exe backend/scripts/fix/sanitize_template_shared_formulas.py --apply  # 写盘 + 备份

净化前原件备份到 `backend/backups/template_preclean/<相对路径>.preclean.bak`（gitignore）；
有备份时以备份为源重算（幂等）。
"""
from __future__ import annotations

import hashlib
import io
import shutil
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_REPO / "backend"))

from scripts.fix.sanitize_l7_template_external_links import _sheet_part, _unshare  # noqa: E402
from scripts.fix.sanitize_i_cycle_template_external_links import _gate, _snapshot  # noqa: E402

_TPL_ROOT = _REPO / "backend" / "wp_templates"
_BACKUP_DIR = _REPO / "backend" / "backups" / "template_preclean"


@dataclass(frozen=True)
class Target:
    relative_path: str
    managed_sheet: str
    #: 受管 sheet 里 `t="shared"` 成员（含主格）总数 —— 现算冻结，变了就拒绝写盘。
    expected_unshared: int
    #: 同一册里另有受管 sheet 也要展开（H3 成本 / 公允价值两张明细表）：`((sheet, 冻结计数), ...)`。
    #: 一册只能登记一条 Target —— 分两条会各自从备份重算、后写的盖掉先写的。
    also: tuple[tuple[str, int], ...] = ()

    @property
    def sheets(self) -> tuple[tuple[str, int], ...]:
        return ((self.managed_sheet, self.expected_unshared), *self.also)


TARGETS: tuple[Target, ...] = (
    #: 40 组（横向 13）
    Target("G/G1 交易性金融资产.xlsx", "明细表G1-2", 219),
    #: 39 组（横向 15）
    Target("G/G9 其他非流动金融资产.xlsx", "明细表G9-2", 225),
    #: 34 组（横向 12）
    Target("H/H5 油气资产.xlsx", "明细表H5-2", 614),
    #: 40 组（横向 22）—— 第一期 T1 批 A（任务 6）真 OO 往返新增行时同样报横向组
    Target("H/H4 工程物资.xlsx", "明细表H4-2", 585),
    #: 21 组（横向 3）—— 同上（任务 6）
    Target("H/H2 在建工程.xlsx", "明细表H2-2", 187),
    #: 成本 27 组（横向 12）+ 公允 16 组（横向 10）—— 第一期 T1 批 B（任务 7）真 OO 往返两张表各补行
    Target("H/H3 投资性房地产.xlsx", "明细表（成本模式）H3-2", 394,
           also=(("明细表（公允价值模式）H3-2", 235),)),
)


def shared_left(data: bytes, sheet: str) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(_sheet_part(z, sheet)).decode("utf-8").count('t="shared"')


def unshare_sheet(src: bytes, sheet: str) -> tuple[bytes, int]:
    """只改受管 sheet 一个部件，其余部件原样拷贝。"""
    zin = zipfile.ZipFile(io.BytesIO(src))
    part = _sheet_part(zin, sheet)
    out = io.BytesIO()
    zout = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    unshared = 0
    for info in zin.infolist():
        data = zin.read(info.filename)
        if info.filename == part:
            text, unshared = _unshare(data.decode("utf-8"))
            data = text.encode("utf-8")
        zout.writestr(info, data)
    zout.close()
    zin.close()
    return out.getvalue(), unshared


def unshare_sheets(src: bytes, t: Target) -> tuple[bytes, dict[str, int]]:
    """按 `t.sheets` 逐张展开（每趟只改一个部件）；返回 `{sheet: 展开成员数}`。"""
    out, counts = src, {}
    for sheet, _expected in t.sheets:
        out, counts[sheet] = unshare_sheet(out, sheet)
    return out, counts


def verify(src: bytes, out: bytes, t: Target, unshared: int | dict[str, int]) -> list[str]:
    """返回不满足的判据（空 = 可写盘）。`unshared` 为整数时只对应 `t.managed_sheet`。"""
    problems: list[str] = []
    counts = unshared if isinstance(unshared, dict) else {t.managed_sheet: unshared}
    for sheet, expected in t.sheets:
        where = "" if sheet == t.managed_sheet and not t.also else f"[{sheet}] "
        b_snap, b_merged = _snapshot(src, sheet)
        a_snap, a_merged = _snapshot(out, sheet)
        diffs = [k for k in sorted(set(b_snap) | set(a_snap)) if b_snap.get(k) != a_snap.get(k)]
        if diffs:
            problems.append(f"{where}受管 sheet 逐格不一致 {len(diffs)} 格：{diffs[:8]}")
        if b_merged != a_merged:
            problems.append(f"{where}合并区变了")
        left = shared_left(out, sheet)
        if left:
            problems.append(f"{where}共享公式残留 {left}")
        if counts.get(sheet) != expected:
            problems.append(f"{where}展开成员数 {counts.get(sheet)} ≠ 冻结期望 {expected}")
    for label, data in (("净化前", src), ("净化后", out)):
        passed, reason = _gate(data)
        if not passed:
            problems.append(f"{label}安全门 {reason}")
    return problems


def backup_path(t: Target) -> Path:
    #: 备份不放 wp_templates：G / H 循环守卫按目录逐文件核对登记集合，多一个 .bak 就红。
    return _BACKUP_DIR / (t.relative_path.replace("/", "__") + ".preclean.bak")


def run_one(t: Target, *, apply: bool) -> bool:
    path = _TPL_ROOT / t.relative_path
    bak = backup_path(t)
    label = " / ".join(sheet for sheet, _ in t.sheets)
    if not bak.exists() and all(shared_left(path.read_bytes(), sheet) == 0 for sheet, _ in t.sheets):
        #: 备份已清理、模板已是净化态 ⇒ 无事可做（再展开一次计数必为 0，不能当失败）
        print(f"== {t.relative_path} / {label}：已是净化态（无备份）")
        return True
    src = bak.read_bytes() if bak.exists() else path.read_bytes()
    out, counts = unshare_sheets(src, t)
    problems = verify(src, out, t, counts)
    unshared = counts[t.managed_sheet] if not t.also else counts
    print(f"== {t.relative_path} / {label}")
    print(f"   before sha256={hashlib.sha256(src).hexdigest()} size={len(src)}")
    print(f"   after  sha256={hashlib.sha256(out).hexdigest()} size={len(out)} unshared={unshared}")
    if problems:
        for p in problems:
            print(f"   [FAIL] {p}")
        print("   不写盘")
        return False
    if apply:
        if not bak.exists():
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, bak)
            print(f"   [apply] 备份净化前模板 -> {bak.name}")
        if path.read_bytes() != out:
            path.write_bytes(out)
            print("   [apply] 已净化写盘")
        else:
            print("   [apply] 已是净化态（幂等）")
    else:
        print("   预演通过（加 --apply 写盘）")
    return True


def main() -> int:
    apply = "--apply" in sys.argv[1:]
    results = [run_one(t, apply=apply) for t in TARGETS]
    print(f"结果 {sum(results)}/{len(results)} 通过")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
