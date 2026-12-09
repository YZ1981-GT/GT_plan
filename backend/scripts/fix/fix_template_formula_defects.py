# -*- coding: utf-8 -*-
r"""按正确口径修权威模板里的公式错误（spec oo-writeback-template-parity-closure R1）。

用户 2026-10-26：「模板本身算错的几处，这个你看下实际情况，如果真的模板错误就按正确的来；
D5-2 改成 L+M+N（包含重分类），可能也是模板错了吧」。逐格核实依据见 spec design §2。

做法沿用 ``fix_d3_template_footer_defects.py``：直接改 worksheet XML（独立公式改文本、
共享公式只改主格、空格补 ``<f>``、内联文本改字），其余 part 逐字节不动；判成败一律
openpyxl 逐格比对：**只有清单内的格变化，且变成期望值**，merged 区不变。

用法（backend 目录）：
  校验预演: ..\.venv\Scripts\python.exe scripts/fix/fix_template_formula_defects.py --check
  真修复:   ..\.venv\Scripts\python.exe scripts/fix/fix_template_formula_defects.py --apply
已修过的格视为完成（幂等）：现状 == 期望值的格跳过。
"""
from __future__ import annotations

import hashlib
import io
import re
import sys
import warnings
import zipfile
from dataclasses import dataclass
from pathlib import Path

from openpyxl.utils import column_index_from_string, get_column_letter

ROOT = Path(__file__).resolve().parents[2]  # backend/
TEMPLATES = ROOT / "wp_templates"


@dataclass(frozen=True)
class Fix:
    template: str
    sheet: str
    coord: str
    old: str | None  # openpyxl 读到的现状（公式带 =；None = 空格）
    new: str | None  # 期望值（公式带 =；否则是文本；None = 清成空的录入格，保留样式）
    #: 空格补公式时一并写的缓存值（None = 只写 <f>，由 Excel / OO 打开时重算）
    cached: str | None = None


def _col(column: str, rows: range, old: str | None, new: str, template: str, sheet: str,
         cached: str | None = None) -> list[Fix]:
    out = []
    for r in rows:
        out.append(Fix(template, sheet, f"{column}{r}",
                       None if old is None else old.format(r=r), new.format(r=r), cached))
    return out


D5, F1, K3 = "D/D5 应收款项融资.xlsx", "F/F1 预付账款.xlsx", "K/K3 其他应付款.xlsx"
N1, N3, N4, N5 = (
    "N/N1 递延所得税资产.xlsx",
    "N/N3 递延所得税负债.xlsx",
    "N/N4 税金及附加.xlsx",
    "N/N5 所得税费用.xlsx",
)
H2, G8, D6 = "H/H2 在建工程.xlsx", "G/G8 其他权益工具投资.xlsx", "D/D6 合同资产.xlsx"
K1, D1, G5 = "K/K1 其他应收款.xlsx", "D/D1 应收票据.xlsx", "G/G5 长期应收款.xlsx"
I3, H3 = "I/I3 商誉.xlsx", "H/H3 投资性房地产.xlsx"
G7, K6, L4 = "G/G7 长期股权投资.xlsx", "K/K6 持有待售资产和负债.xlsx", "L/L4 应付债券.xlsx"
D2I, D7, G10 = "D/D2-6至D2-13  应收账款 -检查（Leap应对措施-检查）.xlsx", "D/D7 合同负债.xlsx", "G/G10 交易性金融负债.xlsx"
D2A, G13 = "D/D2-1至D2-4  应收账款- 审定表明细表（Leap-常规程序）.xlsx", "G/G13 公允价值变动收益.xlsx"
G14, G9 = "G/G14 信用减值损失.xlsx", "G/G9 其他非流动金融资产.xlsx"
D4_BOOKS = ("D/D4 收入底稿.xlsx", "D/D4-22至D4-32营业收入-IPO 上市 新三板 重组 舞弊应对.xlsx")
N12S, N32S = "递延所得税资产明细表N1-2", "递延所得税负债明细表N3-2"


def fixes() -> list[Fix]:
    out: list[Fix] = []
    # §2-1 D5-2 期末审定 = 期末未审 + 账项 + 重分类（同结构六张表都是这样）
    out += _col("O", range(12, 17), "=J{r}+N{r}+M{r}", "=L{r}+M{r}+N{r}", D5, "应收款项融资明细表D5-2")
    # §2-2/3 F1-2、K3-2 同型：审定数从期末余额起算漏了被审计单位重分类
    out += _col("X", range(14, 35), "=O{r}+V{r}+W{r}", "=Q{r}+V{r}+W{r}", F1, "明细表F1-2")
    out += _col("T", range(10, 31), "=O{r}+R{r}+S{r}", "=Q{r}+R{r}+S{r}", K3, "明细表K3-2")
    # §2-4 N1-2：审定数漏重分类调整；G / M 列无合计
    out += _col("H", range(11, 41), "=F{r}+E{r}", "=E{r}+F{r}+G{r}", N1, N12S)
    out += _col("N", range(11, 41), "=L{r}+K{r}", "=K{r}+L{r}+M{r}", N1, N12S)
    out += [Fix(N1, N12S, "G42", None, "=SUM(G11:G41)"), Fix(N1, N12S, "M42", None, "=SUM(M11:M41)")]
    # §2-5 N3-2：期初审定 F+O3…（O3 起是空格）、期末审定漏重分类、E 列合计区间整块错、表头错字
    out += [Fix(N3, N32S, f"H{r}", f"=F{r}+O{r - 8}", f"=E{r}+F{r}+G{r}") for r in range(11, 22)]
    out += _col("N", range(11, 22), "=L{r}+K{r}", "=K{r}+L{r}+M{r}", N3, N32S)
    out += [Fix(N3, N32S, "E23", "=SUM(E3:O22)", "=SUM(E11:E22)"),
            Fix(N3, N32S, "G23", None, "=SUM(G11:G22)"), Fix(N3, N32S, "M23", None, "=SUM(M11:M22)"),
            Fix(N3, N32S, "H10", "递延所得税资产期初审定数", "递延所得税负债期初审定数")]
    # §2-6 N4-2：首行第三项引错格；D 列合计区间整块错
    out += [Fix(N4, "税金及附加明细表N4-2", "E9", "=B9+C9+N4", "=B9+C9+D9"),
            Fix(N4, "税金及附加明细表N4-2", "D19", "=SUM(D4:N18)", "=SUM(D9:D18)")]
    # §2-7 H2-2：期末三处都错成右边一列（「其中：累计资本化」）；比例除数是预算 B
    out += _col("D", range(13, 21), "=IF(AH{r}=0,0,AH{r}/B{r})", "=IF(B{r}=0,0,AG{r}/B{r})", H2, "明细表H2-2")
    out += _col("AV", range(13, 21), "=R{r}-AL{r}", "=Q{r}-AL{r}", H2, "明细表H2-2")
    out += _col("AW", range(13, 21), "=AH{r}-AS{r}", "=AG{r}-AS{r}", H2, "明细表H2-2")
    # §2-8 G8-2：M11 多加了 L（M = Q − E，L 是权益内部结转）、P 漏加 K、R/T 缺公式
    g8 = "明细表G8-2"
    out += [Fix(G8, g8, "M11", "=SUM(I11:L11)", "=SUM(I11:K11)"), Fix(G8, g8, "P11", "=D11+J11", "=D11+J11+K11")]
    out += _col("P", range(13, 21), "=D{r}+J{r}", "=D{r}+J{r}+K{r}", G8, g8)
    out += _col("R", range(13, 21), None, "=F{r}+J{r}+L{r}", G8, g8)
    # 合计行 K / L / R 三列没有 SUM（同行其余数值列都有）
    out += [Fix(G8, g8, f"{c}21", None, f"=SUM({c}11:{c}20)") for c in ("K", "L", "R")]
    out += [Fix(G8, g8, "T12", None, "=Q12+S12")]
    # §2-9 D5-4：G / I / J 只有首行有公式
    d54 = "应收款项融资公允价值测算表D5-4"
    out += _col("G", range(13, 17), None, "=F{r}-E{r}", D5, d54)
    out += _col("I", range(13, 17), None, "=D{r}*H{r}*G{r}/365", D5, d54)
    out += _col("J", range(13, 17), None, "=D{r}-I{r}", D5, d54)
    # §2-10/11 小计行乱写
    out += [Fix(D6, "合同资产减值准备明细表D6-3", f"N{r}", f"=E{r}+SUM(H{r}:I{r})-SUM(J{r}:L{r})",
                f"=K{r}+L{r}+M{r}") for r in (12, 17)]
    out += [Fix(K1, "坏账准备明细表K1-3", "L11", "=D11+SUM(G11:G11)-SUM(I11:K11)", "=J11+K11")]
    # §2-12 D1-7：Q23 原写 A23（同列其他行取 C 列日期），已修；§2-34 再整列改成新口径，Q23 并入那一批
    # §2-34 D1-7 年初余额只认「上一年收到」：两年前收到、跨年仍在手的票据算成 0、整笔记进本期收到（R=H−Q）。
    #       改为截止年之前收到的都算年初持有；收到日期空白 ⇒ 0（同前端 calcMemoOpeningBalance）
    d17_q = '=IF(AND(C{r}<>"",YEAR(C{r})<YEAR($B$10)),H{r},0)'
    d17 = "应收票据备查簿核对D1-7"
    out += _col("Q", (*range(13, 18), *range(19, 24)), "=IF(YEAR(C{r})=YEAR($B$10)-1,H{r},0)", d17_q, D1, d17)
    # §2-13 D4-27：M17:M19 缺「总计」（两本 D4 工作簿同一张表）
    for book in D4_BOOKS:
        out += _col("M", range(17, 20), None, "=SUM(C{r}:L{r})", book, "识别未披露的关联方D4-27")
    # §2-14 已登记未修：I3-2 引错区间 + 首行漏公式、H3-2 公允 R 列缺公式、G5-2 段合计漏小计、G5-1 越界
    i32 = "明细表I3-2"
    out += [Fix(I3, i32, f"{c}23", f"=SUM({c}27:{c}30)", f"=SUM({c}14:{c}22)") for c in ("AA", "AB", "AC", "AD")]
    out += [Fix(I3, i32, "I14", None, "=SUM(D14:E14)-G14")]
    out += _col("R", range(13, 27), None, "=P{r}+Q{r}", H3, "明细表（公允价值模式）H3-2")
    g52 = "余额明细表G5-2"
    for total, (a, b, c, d) in ((40, (18, 25, 32, 39)), (72, (50, 57, 64, 71)), (104, (82, 89, 96, 103))):
        for col in (get_column_letter(i) for i in range(column_index_from_string("D"), column_index_from_string("R") + 1)):
            out.append(Fix(G5, g52, f"{col}{total}", f"={col}{a}+{col}{b}+{col}{d}",
                           f"={col}{a}+{col}{b}+{col}{c}+{col}{d}"))
    out += [Fix(G5, "审定表G5-1", "B35", "=B9-B225", "=B9-B22")]
    # §2-15 同行跨表单格引用指错行（scan_row_xref 普查后逐条核实）
    # G5-1 期末账项 / 重分类取了明细表首个数据行 R13，同行 B..F 都取小计行 R18
    out += [Fix(G5, "审定表G5-1", "G9", "='余额明细表G5-2'!K13", "='余额明细表G5-2'!K18"),
            Fix(G5, "审定表G5-1", "H9", "='余额明细表G5-2'!L13", "='余额明细表G5-2'!L18")]
    # G7-1 减值准备「重分类调整 · 对子公司」：期初取了数据行 M62，增减抄成账项调整的 N/O 列
    # （同块 R40/R41 是 M/P/Q 小计；明细表 R79 S=H+N+P、T=I+O+Q ⇒ P/Q 是重分类增减）
    g71, g72 = "长期股权投资审定表G7-1", "'明细表G7-2'"
    out += [Fix(G7, g71, "C39", f"={g72}!M62", f"={g72}!M63"),
            Fix(G7, g71, "D39", f"={g72}!N63", f"={g72}!P63"),
            Fix(G7, g71, "E39", f"={g72}!O63", f"={g72}!Q63")]
    # K6 附注（上市）上年年末数整列错位一行：E9~E11 指向下一行，E8 应与 B8 一样是小计
    k6n, k62 = "附注披露信息（上市公司）", "'明细表K6-2'"
    out += [Fix(K6, k6n, "E8", f"={k62}!L12", "=SUM(E9:E11)")]
    out += [Fix(K6, k6n, f"E{r}", f"={k62}!L{r + 4}", f"={k62}!L{r + 3}") for r in (9, 10, 11)]
    # L4 附注（上市）「是否违约」：可转换债券两行取到了小计行 / 区标题行（同行其余列取 R19/R20）
    l4n, l42 = "附注披露信息核对（上市公司）", "'应付债券明细表L4-2'"
    out += [Fix(L4, l4n, "H30", f"={l42}!I17", f"={l42}!I19"),
            Fix(L4, l4n, "H31", f"={l42}!I18", f"={l42}!I20")]
    # §2-16 L4-3 合计行期初调整四列抄成了「期初 + 增加 − 减少」的错位交叉式（已登记未修）：
    # 数据行 T/U/V/W 都是录入格，合计应与同行 L..Q、X..AK 一样逐列 SUM
    l43 = "划分为金融负债的其他金融工具明细表L4-3"
    for col, a, b, c in (("T", "N", "P", "R"), ("U", "O", "Q", "S"), ("V", "P", "R", "T"), ("W", "Q", "S", "U")):
        out.append(Fix(L4, l43, f"{col}18", f"={a}18+{b}18-{c}18", f"=SUM({col}13:{col}17)"))
    # ── 第二批（按模板对齐前端时逐表核出，design §2 #20~#25）──
    # §2-20 D1-1 银行承兑汇票期初三列取了 D1-2 合计行 R14（同行期末 F..H 取 R11、下一行取 R13；
    # 取合计会让小计 B10 把商业承兑汇票算两遍）
    d11, d12 = "审定表D1-1", "'原值明细表（按类别）D1-2'"
    out += [Fix(D1, d11, f"{c}8", f"={d12}!{c}14", f"={d12}!{c}11") for c in ("B", "C", "D")]
    # §2-21 D1-15 ④「期末坏账准备账面余额」是被审计单位已记录的坏账准备（录入；A8「与被审计单位已记录的
    # 坏账准备进行比较」），模板写成 ①−③（账面价值）⇒ ⑤=③−④ 恒为 2×③−①；同结构 D2-9 的 ④ 是录入格
    d115 = "应收票据坏账准备测试表D1-15"
    out += [Fix(D1, d115, f"E{r}", f"=B{r}-D{r}", None) for r in (*range(14, 18), *range(22, 25))]
    out += [Fix(D1, d115, f"E{r}", "④=①-③", "④") for r in (13, 21)]
    # §2-22 D2-9 单项区差异写成 ①−④（表头 ⑤=③−④，两个组合区各行都是 D−E）；
    # 小计行「预期信用损失率」列在加总比例、「应计提」列在算比例，两格互换
    d29 = "应收坏账准备测算D2-9"
    out += _col("F", range(14, 19), "=B{r}-E{r}", "=D{r}-E{r}", D2I, d29)
    out += [Fix(D2I, d29, "C19", "=SUM(C14:C18)", '=IF(B19=0,"",D19/B19)'),
            Fix(D2I, d29, "D19", '=IF(B19=0,"",C19/B19)', "=SUM(D14:D18)")]
    # §2-23 D7-6 合同负债是贷方科目：期末 = 期初 − 借方 + 贷方（同册 D7-2 P=F−N+O）；模板按资产方向写成 C+D−E
    out += _col("F", range(12, 15), "=C{r}+D{r}-E{r}", "=C{r}-D{r}+E{r}", D7, "关联方关系及交易检查表D7-6")
    # §2-24 D7-1 期初重分类小计多含表头行 R7（同行其余列 SUM(x8:x13)；SUM 忽略文字，数值不变）
    out += [Fix(D7, "审定表D7-1", "D14", "=SUM(D7:D13)", "=SUM(D8:D13)")]
    # §2-25 G10-1「发行的交易性债券」：变动额 / 变动率取了上一行小计 G8，账面余额 G29 也取了 G8
    # （同行 D..F、H 与其他行都取本行 R9）
    g101 = "审定表G10-1"
    out += [Fix(G10, g101, "H9", "=G8-D9", "=G9-D9"),
            Fix(G10, g101, "I9", '=IF(AND(D9=0,G8=0),"",IF(AND(D9=0,G8>0),1,H9/D9))',
                '=IF(AND(D9=0,G9=0),"",IF(AND(D9=0,G9>0),1,H9/D9))'),
            Fix(G10, g101, "G29", "=G8+G19", "=G9+G19")]
    # §2-26 D2-3 组合区数据行是 R18~R21（四行都有 E/K/N 公式），小计 R17 只有 E/K/N 求和到 R21、其余 10 列
    # 漏了 R21；期末审定 N18:N21 漏加重分类 M（单项区 N13:N16 与同结构 D1-4 都是 K+L+M）
    d23 = "坏账准备明细表D2-3"
    out += [Fix(D2A, d23, f"{c}17", f"=SUM({c}18:{c}20)", f"=SUM({c}18:{c}21)") for c in "BCDFGHIJLM"]
    out += _col("N", range(18, 22), "=K{r}+L{r}", "=K{r}+L{r}+M{r}", D2A, d23)
    # §2-27 D2-10 方法 2 的前瞻性调整 C 列逐行取 G64~G69，末行 C90 取到了表外的 G70（R70 是说明文字行）
    out += [Fix(D2I, "预期信用损失的计量测试D2-10", "C90", "=G70", "=G69")]
    # §2-28 G13-1 合计行上期审定取了「衍生金融资产」G9（同行其余列取小计 R7）；R7 变动率分母也是 G9
    g131 = "审定表G13-1"
    out += [Fix(G13, g131, "G17", "=SUM(G9,G10,G13,G15:G16)", "=SUM(G7,G10,G13,G15:G16)"),
            Fix(G13, g131, "I7", '=IF(AND(G9=0,D7=0),"",IF(AND(G9=0,D7>0),1,H7/G9))',
                '=IF(AND(G7=0,D7=0),"",IF(AND(G7=0,D7>0),1,H7/G7))')]
    # ── 第三批（前端 ↔ 模板公式普查核出，design §2 #29~#32）──
    # §2-29 G14-2 K「计入损益」= 计提 + 转回；同行 J = F+G−H−I 把 H（转回，正数）作减项 ⇒ 损益 = G − H
    out += _col("K", range(11, 20), "=G{r}+H{r}", "=G{r}-H{r}", G14, "明细表G14-2")
    # §2-30 D6-8 单项区差异写成 ①−④（表头 ⑤=③−④，组合区各行都是 D−E）；小计行损失率 / 应计提两格互换
    #       （与 D2-9 #22 同一处错）
    d68 = "减值准备测算D6-8"
    out += _col("F", range(13, 18), "=B{r}-E{r}", "=D{r}-E{r}", D6, d68)
    out += [Fix(D6, d68, "C18", "=SUM(C13:C17)", '=IF(B18=0,"",D18/B18)'),
            Fix(D6, d68, "D18", '=IF(B18=0,"",C18/B18)', "=SUM(D13:D17)")]
    # §2-31 G9-2「期初 / 期末报表数」取了未审公允价值 E / R；报表数 = 审定 + 重分类（同结构 G1-2 是 J+K / W+X）
    g92 = "明细表G9-2"
    for rows in (range(12, 17), range(19, 24), range(26, 29)):
        out += _col("L", rows, "=E{r}+K{r}", "=J{r}+K{r}", G9, g92)
        out += _col("Y", rows, "=R{r}+X{r}", "=W{r}+X{r}", G9, g92)
    # §2-32 D2-2 期初审定余额 H 漏公式（同表期末审定 AB=S+Z+AA，同结构 D1-3 / D3-2 / D5-2 / D6-2 / D7-2 期初审定
    #       都是 未审 + 账项 + 重分类）
    #       补的公式格带缓存值 0：同行 Q/S/AB 模板格都是 `<f>…</f><v>0</v>`（数据行 E/F/G 为空，算得 0），
    #       只写 <f> 时未经 OO 重算的反读读不到 H（键缺失），与同行三列不同形
    out += _col("H", range(13, 26), None, "=E{r}+F{r}+G{r}", D2A, "明细表D2-2", cached="0")
    # ── 第四批（NC-32：wp_code 与 A1 列引用同形，静默吞 D12）────────────
    # N5-6-1 E12 同列 37 个正常式均为 C+D；N5-8 H12 同列 28 个正常式均含 +D。
    # 同表 D11 是「人员费用」小计，应只求 D12:D16；原式 D5:N16 跨整块并越出有效列。
    out += [
        Fix(N5, "加计扣除研发费用情况明细表N5-6-1", "D11", "=SUM(D5:N16)", "=SUM(D12:D16)"),
        Fix(N5, "加计扣除研发费用情况明细表N5-6-1", "E12", "=C12+N5", "=C12+D12"),
        Fix(
            N5,
            "递延所得税费用核对表N5-8",
            "H12",
            "=C12-B12+N5-E12-F12+G12",
            "=C12-B12+D12-E12-F12+G12",
        ),
    ]
    out += _d1_review_three()
    return out


def _d1_review_three() -> list[Fix]:
    """第五批：D1 公式全面复核（spec formula-hub-data-chain-closure design §8.4 / §8.5）。"""
    out: list[Fix] = []
    # §2-35 D1-15 小计行 H25 对「索引号」文本列求和（SUM 忽略文本恒 0）；单项区小计 R18 本就不加 H
    out += [Fix(D1, "应收票据坏账准备测试表D1-15", "H25", "=SUM(H22:H24)", None)]
    # §2-36 D1-13 检查比例：G48 取 4 位、G49 / G50 取 2 位（百分比格式下只显示到整数百分比），
    #       账面金额为 0 时 #DIV/0! ⇒ 统一 4 位、账面为 0 留空
    d113 = "应收票据检查表D1-13"
    out += [Fix(D1, d113, "G48", "=ROUND(F48/E48,4)", '=IF(E48=0,"",ROUND(F48/E48,4))'),
            Fix(D1, d113, "G49", "=ROUND(F49/E49,2)", '=IF(E49=0,"",ROUND(F49/E49,4))'),
            Fix(D1, d113, "G50", "=ROUND(F50/E50,2)", '=IF(E50=0,"",ROUND(F50/E50,4))')]
    # §2-37 D1-3 合计行漏了「被审计单位重分类调整」K21（同行其余 11 列都有 SUM(x11:x20)）
    out += [Fix(D1, "原值明细表（按客户）D1-3", "K21", None, "=SUM(K11:K20)", cached="0")]
    # §2-38 上市披露「上年年末余额」段：比例分母取了期末段的银行承兑汇票 B47（应为本段合计 B62，
    #       合计行 C62 自己就用 B62）；按组合计提 B58 / D58 加的是「其中：」行 R59 而非银行承兑 R60
    #       （同表期末段 B45 = B47 + B48）；银行承兑行 R60 缺预期信用损失率与账面价值
    lst = "附注披露信息（上市公司）"
    out += [Fix(D1, lst, f"C{r}", f"=IFERROR(B{r}/$B$47,0)", f"=IFERROR(B{r}/$B$62,0)")
            for r in (53, 54, 55, 56, 57, 58, 60, 61)]
    out += [Fix(D1, lst, "B58", "=B59+B61", "=B60+B61"), Fix(D1, lst, "D58", "=D59+D61", "=D60+D61"),
            Fix(D1, lst, "E60", None, "=IF(B60=0,,D60/B60)", cached="0"),
            Fix(D1, lst, "F60", None, "=B60-D60", cached="0")]
    # §2-39 国企披露分类表：比例分母取了表头文字格 B15 / B22（IFERROR 后恒 0），合计行取了表外 B57；
    #       应为本段合计 B18（期末）/ B25（期初）
    soe = "附注披露信息（国企）"
    out += [Fix(D1, soe, f"C{r}", f"=IFERROR(B{r}/$B$15*100,0)", f"=IFERROR(B{r}/$B$18*100,0)") for r in (16, 17)]
    out += [Fix(D1, soe, "C18", "=IFERROR(B18/$B$57*100,0)", "=IFERROR(B18/$B$18*100,0)")]
    out += [Fix(D1, soe, f"C{r}", f"=IFERROR(B{r}/$B$22*100,0)", f"=IFERROR(B{r}/$B$25*100,0)") for r in (23, 24, 25)]
    # §2-40 D1-1 坏账区重分类调整 D12/D13（期初）、H12/H13（期末）是空白录入格，而同行未审 / 账项调整
    #       都取 D1-4「按票据种类小计」R23 / R24（B/C ← B/C、F/G ← K/L）；D1-4 有重分类列 D / M，
    #       平台页面也按 D1-4 带入 ⇒ OO 侧审定数 E12 / I12 漏算重分类。补成同口径取数
    #       （spec d1-formula-management-and-save-integrity-closure design §8）
    d11, d14 = "审定表D1-1", "'坏账准备明细表D1-4'"
    out += [Fix(D1, d11, f"{c}{r}", None, f"={d14}!{src}{r + 11}", cached="0")
            for c, src in (("D", "D"), ("H", "M")) for r in (12, 13)]
    # §2-41 D1-7「已背书 / 已贴现未到期商业承兑汇票」按 A 列 = 「商业承兑汇票」求和；而备查簿区二
    #       存放除银行承兑以外的全部种类（财务公司承兑、信用证等，A 列是各自种类名）⇒ 它们不计入，
    #       H34 勾稽 = W25 − H33 − I33 显示假差异。改为「同条件全部票据 − 银行承兑那一行」：
    #       仍用原 13:24 整段（两区插行时区间照常随位移扩张；小计行 K 列为空、天然不满足 K 条件），
    #       H34 只剩「未填是否终止确认」一类真差异
    d17s = "应收票据备查簿核对D1-7"
    for coord, flag, status, bank in (("H30", "是", "背书", "H29"), ("I30", "否", "背书", "I29"),
                                      ("H32", "是", "贴现", "H31"), ("I32", "否", "贴现", "I31")):
        rng = f'$W$13:$W$24,$X$13:$X$24,"{flag}",$K$13:$K$24,"{status}"'
        out.append(Fix(D1, d17s, coord, f'=SUMIFS({rng},$A$13:$A$24,"商业承兑汇票")', f"=SUMIFS({rng})-{bank}"))
    return out


# ── OOXML 层 ────────────────────────────────────────────────────────────────

_CELL = r'<c r="{coord}"(?P<attrs>(?:\s[^>/]*)?)(?:/>|>(?P<body>.*?)</c>)'
_F_TEXT = re.compile(r"<f(?P<fattrs>[^>]*)>(?P<text>.*?)</f>", re.S)
_F_EMPTY = re.compile(r"<f(?P<fattrs>[^>]*)/>")


def _sheet_parts(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        wb = zf.read("xl/workbook.xml").decode("utf-8")
        rels = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    targets = {}
    for rel in re.findall(r"<Relationship\b[^>]*>", rels):
        rid, tgt = re.search(r'\bId="([^"]+)"', rel), re.search(r'\bTarget="([^"]+)"', rel)
        if rid and tgt:
            targets[rid.group(1)] = tgt.group(1).lstrip("/")
    out = {}
    for name, rid in re.findall(r'<sheet [^>]*name="([^"]+)"[^>]*r:id="([^"]+)"', wb):
        target = targets.get(rid, "")
        out[name.replace("&amp;", "&")] = target if target.startswith("xl/") else f"xl/{target}"
    return out


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# 共享公式主格：开标签不能是自闭合（否则会从前面的空格一路吃到主格），且不跨格
_MASTER = r'<c r="(?P<coord>[A-Z]+\d+)"(?:\s[^>/]*)?>(?:(?!</c>|<c\b).)*?<f(?P<fattrs>[^>]*\bsi="{si}"[^>]*)>'


def _shared_master(xml: str, si: str) -> tuple[str, str] | None:
    """返回 (主格坐标, ref)；从属格的 <f> 没有 ref，跳过。"""
    for m in re.finditer(_MASTER.format(si=si), xml, re.S):
        ref = re.search(r'\bref="([^"]+)"', m.group("fattrs"))
        if ref:
            return m.group("coord"), ref.group(1)
    return None


_DEPENDENT = r'<c r="(?P<coord>[A-Z]+\d+)"(?:\s[^>/]*)?>(?:(?!</c>|<c\b).)*?<f[^>]*\bsi="{si}"[^>]*/>'


def _shared_members(xml: str, si: str, master: str) -> set[str]:
    """共享公式组里真正用这条公式的格（主格 + 从属格）。

    ``ref`` 只是外接矩形：区内自带公式的格（如 D2-3 的 E17）不属于该组，不能按 ``ref`` 判。
    """
    return {master} | {m.group("coord") for m in re.finditer(_DEPENDENT.format(si=si), xml, re.S)}


def _ref_cells(ref: str) -> set[str]:
    a, _, b = ref.partition(":")
    b = b or a
    ma, mb = re.match(r"([A-Z]+)(\d+)", a), re.match(r"([A-Z]+)(\d+)", b)
    cols = range(column_index_from_string(ma.group(1)), column_index_from_string(mb.group(1)) + 1)
    return {f"{get_column_letter(c)}{r}" for c in cols for r in range(int(ma.group(2)), int(mb.group(2)) + 1)}


def _assert_group_in_targets(xml: str, fix: Fix, fattrs: str, targets: dict[str, Fix]) -> None:
    """改共享公式主格 = 改整组：组里每个格都必须在清单内（否则会把清单外的格一起改掉）。"""
    ref = re.search(r'\bref="([^"]+)"', fattrs)
    si = re.search(r'\bsi="(\d+)"', fattrs)
    if ref is None or si is None:
        return
    outside = _shared_members(xml, si.group(1), fix.coord) - set(targets)
    if outside:
        raise RuntimeError(f"{fix.sheet}!{fix.coord} 是共享公式主格（{ref.group(1)}），"
                           f"组内有清单外的格 {sorted(outside)}")


def _patch_sheet(xml: str, items: list[Fix]) -> str:
    targets = {f.coord: f for f in items}
    for fix in items:
        m = re.search(_CELL.format(coord=fix.coord), xml, re.S)
        if m is None:
            raise RuntimeError(f"{fix.sheet}!{fix.coord} 在 XML 里不存在（不凭空造格）")
        attrs, body = m.group("attrs") or "", m.group("body") or ""
        if fix.new is None:  # 清成空的录入格：去掉公式与缓存值，只留样式
            f_text = _F_TEXT.search(body)
            fattrs = f_text.group("fattrs") if f_text else (_F_EMPTY.search(body).group("fattrs")
                                                          if _F_EMPTY.search(body) else "")
            _assert_group_in_targets(xml, fix, fattrs, targets)
            clean = re.sub(r'\s+t="[^"]*"', "", attrs)
            new_cell = f'<c r="{fix.coord}"{clean}/>'
        elif not fix.new.startswith("="):  # 文本格：内联字符串原地改；共享字符串格转成内联字符串
            if 't="inlineStr"' in attrs:
                new_cell = f'<c r="{fix.coord}"{attrs}><is><t>{_esc(fix.new)}</t></is></c>'
            elif 't="s"' in attrs:
                inline = attrs.replace('t="s"', 't="inlineStr"')
                new_cell = f'<c r="{fix.coord}"{inline}><is><t>{_esc(fix.new)}</t></is></c>'
            else:
                raise RuntimeError(f"{fix.sheet}!{fix.coord} 不是文本格，拒绝改写")
        else:
            f_text, f_empty = _F_TEXT.search(body), _F_EMPTY.search(body)
            if f_text is not None:
                fattrs = f_text.group("fattrs")
                _assert_group_in_targets(xml, fix, fattrs, targets)
                new_body = body.replace(f_text.group(0), f"<f{fattrs}>{_esc(fix.new[1:])}</f>", 1)
                new_cell = f'<c r="{fix.coord}"{attrs}>{new_body}</c>'
            elif f_empty is not None:
                si = re.search(r'\bsi="(\d+)"', f_empty.group("fattrs"))
                master = _shared_master(xml, si.group(1)) if si else None
                if master is None or master[0] not in targets or fix.coord not in _ref_cells(master[1]):
                    raise RuntimeError(f"{fix.sheet}!{fix.coord} 是共享公式从属格，主格不在清单内")
                continue  # 随主格一起改
            else:  # 空格 / 只有值：补公式
                clean = re.sub(r'\s+t="[^"]*"', "", attrs)
                cached = "" if fix.cached is None else f"<v>{_esc(fix.cached)}</v>"
                new_cell = f'<c r="{fix.coord}"{clean}><f>{_esc(fix.new[1:])}</f>{cached}</c>'
        xml = xml[: m.start()] + new_cell + xml[m.end():]
    return xml


def patch_bytes(data: bytes, items: list[Fix]) -> bytes:
    parts = _sheet_parts(data)
    by_part: dict[str, list[Fix]] = {}
    for fix in items:
        by_part.setdefault(parts[fix.sheet], []).append(fix)
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            payload = zin.read(info.filename)
            if info.filename in by_part:
                payload = _patch_sheet(payload.decode("utf-8"), by_part[info.filename]).encode("utf-8")
            zout.writestr(info, payload)
    zin.close()
    return out.getvalue()


def _snapshot(data: bytes) -> dict[str, tuple[dict[str, str], list[str]]]:
    import openpyxl

    warnings.filterwarnings("ignore")
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    snap = {}
    for ws in wb.worksheets:
        cells = {c.coordinate: str(c.value) for row in ws.iter_rows() for c in row if c.value is not None}
        snap[ws.title] = (cells, sorted(str(m) for m in ws.merged_cells.ranges))
    wb.close()
    return snap


def run(apply: bool, templates: Path = TEMPLATES) -> int:
    ok = True
    by_template: dict[str, list[Fix]] = {}
    for fix in fixes():
        by_template.setdefault(fix.template, []).append(fix)
    for rel, items in by_template.items():
        path = templates / rel
        src = path.read_bytes()
        before = _snapshot(src)
        pending = [f for f in items if before[f.sheet][0].get(f.coord) != f.new]
        for f in pending:
            if before[f.sheet][0].get(f.coord) != f.old:
                print(f"[FAIL] {rel} {f.sheet}!{f.coord} 现状 {before[f.sheet][0].get(f.coord)!r} ≠ 预期旧值 {f.old!r}")
                ok = False
        if not pending:
            print(f"[done] {rel}：{len(items)} 格均已是期望值")
            continue
        if not ok:
            continue
        out = patch_bytes(src, pending)
        after = _snapshot(out)
        changed = {
            (title, coord)
            for title in before
            for coord in set(before[title][0]) | set(after[title][0])
            if before[title][0].get(coord) != after[title][0].get(coord)
        }
        expected = {(f.sheet, f.coord) for f in pending}
        wrong = [f for f in pending if after[f.sheet][0].get(f.coord) != f.new]
        merged = [t for t in before if before[t][1] != after[t][1]]
        if changed != expected or wrong or merged:
            print(f"[FAIL] {rel}：多改 {sorted(changed - expected)[:5]} 漏改 {sorted(expected - changed)[:5]} "
                  f"值不对 {[(f.coord, after[f.sheet][0].get(f.coord)) for f in wrong][:5]} merged {merged}")
            ok = False
            continue
        print(f"[ok] {rel}：{len(pending)} 格  sha256 {hashlib.sha256(src).hexdigest()[:12]} → "
              f"{hashlib.sha256(out).hexdigest()[:12]}")
        if apply:
            path.write_bytes(out)
    print("全部判据通过" if ok else "存在失败，未写盘的模板见上")
    return 0 if ok else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--apply" not in args and "--check" not in args:
        print(__doc__)
        raise SystemExit(2)
    # --templates <目录>：在隔离副本上预演 / 修复（缺省 = 本仓库 backend/wp_templates）
    root = Path(args[args.index("--templates") + 1]) if "--templates" in args else TEMPLATES
    raise SystemExit(run(apply="--apply" in args, templates=root))
