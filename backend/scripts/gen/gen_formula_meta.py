#!/usr/bin/env python
"""通用公式元数据生成器：按科目（Subject）配置扫描前端函数旁的 JSDoc 公式标签，生成
``backend/data/formula_meta/{subject}.json``（spec formula-center-generalization-and-coverage R1 / C2）。

科目配置只在 ``CONFIGS`` 一处登记（扫描范围、页签标签表文件与变量名、合法 @expand、输出路径）；
解析逻辑原样取自 ``gen_d1_formula_meta.py``（该文件现为 D1 薄包装，模块属性与函数签名不变）。
下文规则以 D1 为例，其他科目把「D1」「D1_SHEET_LABEL_MAP」换成本科目配置值。

公式文字、分类、所属表只写在前端函数旁（spec d1-formula-center-instance-driven R2）。
本脚本只解析 ``/** ... */`` 注释块，**不解析函数体**；输出按「表 → @order → id」排序、无时间戳，内容不变则字节不变。

标签语法（一个注释块里可写多组，每组以 ``@formula`` 开头）::

    /**
     * 说明文字（与标签组之间空一行）
     *
     * @formula 期初未审 + 本期增加 − 本期减少      必填；公式文字
     * @name 期末未审数                            必填；项目名
     * @category 计算                              必填；取数 | 计算 | logic_check
     * @sheet D1-2                                 必填；可写多个（逗号 / 顿号分隔，或重复 @sheet）
     * @id d1-2.current-unadjusted                 必填；小写字母数字，以 . 或 - 连接，全 D1 唯一
     * @order 20                                   可选；表内显示顺序（正整数，按 10 递增留空位）
     * @template H = B + F − G                     可选；模板单元格公式，单独成字段（模板改版时单独校验）
     * @source 模板 H = B + F − G（calcCurrentUnadjusted）   可选；给审计师看的说明
     * @owner useD1DetailCategory                  可选；页面上执行这条公式的模块，缺省 = 标签所在文件名
     * @symbol eclDifference                       可选；缺省 = 注释块后紧跟的声明名
     * @expand noteType                            可选；noteType（按票据种类）| agingSegment（按账龄段）
     */

- 标签值可跨行：后续行不以 ``@`` 开头即为续行，遇空行、下一个标签或注释块结尾为止；
  续行与上一行拼接时，两侧边界字符都是中文 / 全角字符则直接拼接，否则加一个空格。
- 第一个 ``@formula`` 之前出现本规范的标签 ⇒ 报错（孤立标签）；其他 JSDoc 标签（@param 等）不影响。
- 不含 ``@formula`` 的注释块整块忽略。

显示顺序（公式中心表内条目顺序）：
- 生成物按 ``(首张表在 D1_SHEET_LABEL_MAP 中的位置, @order, id)`` 排序；实例服务再按「表 → @order」排，
  同一 ``@order`` 下保持生成物顺序。顺序只看 ``@order``，改 id 不改变顺序。
- ``@order`` 是**表内**序号：同一张表里不得重复（重复 ⇒ 报错）；跨表可以重复。
- 新条目落点：插到两条之间就取它们 ``@order`` 之间的数（如 20、30 之间取 25）；不写 ``@order`` ⇒
  排在该表所有写了 ``@order`` 的条目之后，多条之间按 id。

用法：``--subject D1``（可重复；缺省 = 全部已登记科目，依次处理）；``--write``（默认）写生成物；
``--check`` 与生成物比对，漂移 exit 2 并点名该科目新增 / 删除 / 改动的 id；标签有错 exit 1。
多个科目时全部处理完再返回第一个非 0 的退出码。``--output`` 只在恰好处理一个科目时可用。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
FRONTEND_SRC = REPO / "audit-platform" / "frontend" / "src"
META_DIR = BACKEND / "data" / "formula_meta"


@dataclass(frozen=True)
class GenConfig:
    """一个科目的生成器配置。"""

    subject: str                     # "D1"
    scan_globs: tuple[str, ...]      # 扫描范围（相对 FRONTEND_SRC）
    sheet_labels_file: str           # 页签标签表文件（相对 FRONTEND_SRC），合法 @sheet 的单一来源
    sheet_map_name: str              # 标签表变量名，如 "D1_SHEET_LABEL_MAP"
    expands: tuple[str, ...]         # 本科目合法 @expand
    output: Path                     # 生成物路径


CONFIGS: dict[str, GenConfig] = {
    "D1": GenConfig(
        subject="D1",
        # d1FormulaDeclarations.ts 由 d1*.ts 覆盖
        scan_globs=(
            "components/workpaper/composables/useD1*.ts",
            "components/workpaper/composables/d1*.ts",
            "components/workpaper/d1/**/*.ts",
            "components/workpaper/d1/**/*.vue",
            "components/workpaper/GtD1NotesReceivable.vue",
            "composables/d1*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/d1SheetLabels.ts",
        sheet_map_name="D1_SHEET_LABEL_MAP",
        expands=("noteType", "agingSegment"),
        output=META_DIR / "d1.json",
    ),
    "D2": GenConfig(
        subject="D2",
        # d2SheetLabels.ts / d2FormulaDeclarations.ts 由 d2*.ts 覆盖（标签表必须在扫描范围内，否则报「读不到」）
        scan_globs=(
            "components/workpaper/composables/useD2*.ts",
            "components/workpaper/composables/d2*.ts",
            "components/workpaper/d2/**/*.ts",
            "components/workpaper/d2/**/*.vue",
            "components/workpaper/GtD2AccountsReceivable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/d2SheetLabels.ts",
        sheet_map_name="D2_SHEET_LABEL_MAP",
        expands=(),
        output=META_DIR / "d2.json",
    ),
    "D3": GenConfig(
        subject="D3",
        # d3FormulaDeclarations.ts 由 d3*.ts 覆盖（spec d3-formula-center-onboarding-pilot C2）
        scan_globs=(
            "components/workpaper/composables/useD3*.ts",
            "components/workpaper/composables/d3*.ts",
            "components/workpaper/d3/**/*.ts",
            "components/workpaper/d3/**/*.vue",
            "components/workpaper/GtD3PrepaidAccounts.vue",
        ),
        sheet_labels_file="components/workpaper/composables/d3SheetLabels.ts",
        sheet_map_name="D3_SHEET_LABEL_MAP",
        expands=(),
        output=META_DIR / "d3.json",
    ),
    # spec formula-center-subject-rollout：D4 起页签清单放 {code}FormulaSheets.ts（不进 ACNR 的 *SheetLabels.ts 输入）
    "D4": GenConfig(
        subject="D4",
        scan_globs=(
            "components/workpaper/composables/useD4*.ts",
            "components/workpaper/composables/d4*.ts",
            "components/workpaper/d4/**/*.ts",
            "components/workpaper/d4/**/*.vue",
            "components/workpaper/GtD4OperatingRevenue.vue",
        ),
        sheet_labels_file="components/workpaper/composables/d4FormulaSheets.ts",
        sheet_map_name="D4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "d4.json",
    ),
    "D5": GenConfig(
        subject="D5",
        scan_globs=(
            "components/workpaper/composables/useD5*.ts",
            "components/workpaper/composables/d5*.ts",
            "components/workpaper/d5/**/*.ts",
            "components/workpaper/d5/**/*.vue",
            "components/workpaper/GtD5ReceivablesFinancing.vue",
        ),
        sheet_labels_file="components/workpaper/composables/d5FormulaSheets.ts",
        sheet_map_name="D5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "d5.json",
    ),
    "D6": GenConfig(
        subject="D6",
        scan_globs=(
            "components/workpaper/composables/useD6*.ts",
            "components/workpaper/composables/d6*.ts",
            "components/workpaper/d6/**/*.ts",
            "components/workpaper/d6/**/*.vue",
            "components/workpaper/GtD6ContractAssets.vue",
        ),
        sheet_labels_file="components/workpaper/composables/d6FormulaSheets.ts",
        sheet_map_name="D6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "d6.json",
    ),
    "D7": GenConfig(
        subject="D7",
        scan_globs=(
            "components/workpaper/composables/useD7*.ts",
            "components/workpaper/composables/d7*.ts",
            "components/workpaper/d7/**/*.ts",
            "components/workpaper/d7/**/*.vue",
            "components/workpaper/GtD7ContractLiabilities.vue",
        ),
        sheet_labels_file="components/workpaper/composables/d7FormulaSheets.ts",
        sheet_map_name="D7_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "d7.json",
    ),
    # spec formula-center-subject-rollout 批 2：E1、F1~F5（代号后接 [A-Za-z] 防 F1 吃到将来的 F10）
    "E1": GenConfig(
        subject="E1",
        scan_globs=(
            "components/workpaper/composables/useE1[A-Za-z]*.ts",
            "components/workpaper/composables/e1[A-Za-z]*.ts",
            "components/workpaper/e1/**/*.ts",
            "components/workpaper/e1/**/*.vue",
            "components/workpaper/GtE1MonetaryFund.vue",
        ),
        sheet_labels_file="components/workpaper/composables/e1FormulaSheets.ts",
        sheet_map_name="E1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "e1.json",
    ),
    "F1": GenConfig(
        subject="F1",
        scan_globs=(
            "components/workpaper/composables/useF1[A-Za-z]*.ts",
            "components/workpaper/composables/f1[A-Za-z]*.ts",
            "components/workpaper/f1/**/*.ts",
            "components/workpaper/f1/**/*.vue",
            "components/workpaper/GtF1Prepayment.vue",
        ),
        sheet_labels_file="components/workpaper/composables/f1FormulaSheets.ts",
        sheet_map_name="F1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "f1.json",
    ),
    # F2 四个宿主（主表 / 专项 / 计价 / 监盘）共用一个科目：各底稿按自己的页签清册过滤
    "F2": GenConfig(
        subject="F2",
        scan_globs=(
            "components/workpaper/composables/useF2[A-Za-z]*.ts",
            "components/workpaper/composables/f2[A-Za-z]*.ts",
            "components/workpaper/f2/**/*.ts",
            "components/workpaper/f2/**/*.vue",
            "components/workpaper/f2-special/**/*.ts",
            "components/workpaper/f2-special/**/*.vue",
            "components/workpaper/GtF2InventoryMain.vue",
            "components/workpaper/GtF2InventorySpecial.vue",
            "components/workpaper/GtF2InventoryValuation.vue",
            "components/workpaper/GtF2StocktakeBundle.vue",
        ),
        sheet_labels_file="components/workpaper/composables/f2FormulaSheets.ts",
        sheet_map_name="F2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "f2.json",
    ),
    "F3": GenConfig(
        subject="F3",
        scan_globs=(
            "components/workpaper/composables/useF3[A-Za-z]*.ts",
            "components/workpaper/composables/f3[A-Za-z]*.ts",
            "components/workpaper/f3-notes-payable/**/*.ts",
            "components/workpaper/f3-notes-payable/**/*.vue",
            "components/workpaper/GtF3NotesPayable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/f3FormulaSheets.ts",
        sheet_map_name="F3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "f3.json",
    ),
    "F4": GenConfig(
        subject="F4",
        scan_globs=(
            "components/workpaper/composables/useF4[A-Za-z]*.ts",
            "components/workpaper/composables/f4[A-Za-z]*.ts",
            "components/workpaper/f4-accounts-payable/**/*.ts",
            "components/workpaper/f4-accounts-payable/**/*.vue",
            "components/workpaper/GtF4AccountsPayable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/f4FormulaSheets.ts",
        sheet_map_name="F4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "f4.json",
    ),
    "F5": GenConfig(
        subject="F5",
        scan_globs=(
            "components/workpaper/composables/useF5[A-Za-z]*.ts",
            "components/workpaper/composables/f5[A-Za-z]*.ts",
            "components/workpaper/f5-cost-of-sales/**/*.ts",
            "components/workpaper/f5-cost-of-sales/**/*.vue",
            "components/workpaper/GtF5CostOfSales.vue",
        ),
        sheet_labels_file="components/workpaper/composables/f5FormulaSheets.ts",
        sheet_map_name="F5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "f5.json",
    ),
    "H1": GenConfig(
        subject="H1",
        scan_globs=(
            "components/workpaper/composables/useH1[A-Za-z]*.ts",
            "components/workpaper/composables/h1[A-Za-z]*.ts",
            "components/workpaper/h1/**/*.ts",
            "components/workpaper/h1/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h1FormulaSheets.ts",
        sheet_map_name="H1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h1.json",
    ),
    "H2": GenConfig(
        subject="H2",
        scan_globs=(
            "components/workpaper/composables/useH2[A-Za-z]*.ts",
            "components/workpaper/composables/h2[A-Za-z]*.ts",
            "components/workpaper/h2/**/*.ts",
            "components/workpaper/h2/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h2FormulaSheets.ts",
        sheet_map_name="H2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h2.json",
    ),
    "H3": GenConfig(
        subject="H3",
        scan_globs=(
            "components/workpaper/composables/useH3[A-Za-z]*.ts",
            "components/workpaper/composables/h3[A-Za-z]*.ts",
            "components/workpaper/h3/**/*.ts",
            "components/workpaper/h3/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h3FormulaSheets.ts",
        sheet_map_name="H3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h3.json",
    ),
    "H4": GenConfig(
        subject="H4",
        scan_globs=(
            "components/workpaper/composables/useH4[A-Za-z]*.ts",
            "components/workpaper/composables/h4[A-Za-z]*.ts",
            "components/workpaper/h4/**/*.ts",
            "components/workpaper/h4/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h4FormulaSheets.ts",
        sheet_map_name="H4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h4.json",
    ),
    "H5": GenConfig(
        subject="H5",
        scan_globs=(
            "components/workpaper/composables/useH5[A-Za-z]*.ts",
            "components/workpaper/composables/h5[A-Za-z]*.ts",
            "components/workpaper/h5/**/*.ts",
            "components/workpaper/h5/**/*.vue",
            "components/workpaper/GtH5OilGasAssets.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h5FormulaSheets.ts",
        sheet_map_name="H5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h5.json",
    ),
    "H6": GenConfig(
        subject="H6",
        scan_globs=(
            "components/workpaper/composables/useH6[A-Za-z]*.ts",
            "components/workpaper/composables/h6[A-Za-z]*.ts",
            "components/workpaper/h6/**/*.ts",
            "components/workpaper/h6/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h6FormulaSheets.ts",
        sheet_map_name="H6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h6.json",
    ),
    "H7": GenConfig(
        subject="H7",
        scan_globs=(
            "components/workpaper/composables/useH7[A-Za-z]*.ts",
            "components/workpaper/composables/h7[A-Za-z]*.ts",
            "components/workpaper/h7/**/*.ts",
            "components/workpaper/h7/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h7FormulaSheets.ts",
        sheet_map_name="H7_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h7.json",
    ),
    "H8": GenConfig(
        subject="H8",
        scan_globs=(
            "components/workpaper/composables/useH8[A-Za-z]*.ts",
            "components/workpaper/composables/h8[A-Za-z]*.ts",
            "components/workpaper/h8/**/*.ts",
            "components/workpaper/h8/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h8FormulaSheets.ts",
        sheet_map_name="H8_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h8.json",
    ),
    "H9": GenConfig(
        subject="H9",
        scan_globs=(
            "components/workpaper/composables/useH9[A-Za-z]*.ts",
            "components/workpaper/composables/h9[A-Za-z]*.ts",
            "components/workpaper/h9/**/*.ts",
            "components/workpaper/h9/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h9FormulaSheets.ts",
        sheet_map_name="H9_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h9.json",
    ),
    "H10": GenConfig(
        subject="H10",
        scan_globs=(
            "components/workpaper/composables/useH10[A-Za-z]*.ts",
            "components/workpaper/composables/h10[A-Za-z]*.ts",
            "components/workpaper/h10/**/*.ts",
            "components/workpaper/h10/**/*.vue",
        ),
        sheet_labels_file="components/workpaper/composables/h10FormulaSheets.ts",
        sheet_map_name="H10_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "h10.json",
    ),
    # spec jk-cycle-formula-second-tier-closure 波次 5.1：J1/J2/K1~K13 进 CONFIGS
    # （J3 不登记——J3_RULING：组件目录存在但 0 个 @formula 标签、j3.json 0 条目）。
    # 代号后接 [A-Za-z] 防 K1 吃到 K10~K13 / J1 吃到将来的 J10（数字边界防呆）。
    # 宿主分布现扫钉死：J1 标签在 composables/workpaper/j1/ + components/workpaper/j1/；
    # J2 只在 components/workpaper/j2/；K 系在 components/workpaper/k{c}/**，
    # k1/k11/useK* 标签另在 components/workpaper/composables/ 下。
    # 十五科 @formula 均无 @expand（现扫 j*/k* 目录 @expand 用量 = 0）。
    "J1": GenConfig(
        subject="J1",
        scan_globs=(
            "composables/workpaper/j1/useJ1[A-Za-z]*.ts",
            "composables/workpaper/j1/j1*.ts",
            "components/workpaper/j1/**/*.ts",
            "components/workpaper/j1/**/*.vue",
            "components/workpaper/composables/j1FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/j1FormulaSheets.ts",
        sheet_map_name="J1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "j1.json",
    ),
    "J2": GenConfig(
        subject="J2",
        scan_globs=(
            "components/workpaper/j2/**/*.ts",
            "components/workpaper/j2/**/*.vue",
            "components/workpaper/composables/j2FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/j2FormulaSheets.ts",
        sheet_map_name="J2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "j2.json",
    ),
    "K1": GenConfig(
        subject="K1",
        scan_globs=(
            "components/workpaper/composables/k1[A-Za-z]*.ts",
            "components/workpaper/k1/**/*.ts",
            "components/workpaper/k1/**/*.vue",
            "components/workpaper/composables/useK1[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k1FormulaSheets.ts",
        sheet_map_name="K1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k1.json",
    ),
    "K2": GenConfig(
        subject="K2",
        scan_globs=(
            "components/workpaper/composables/k2[A-Za-z]*.ts",
            "components/workpaper/k2/**/*.ts",
            "components/workpaper/k2/**/*.vue",
            "components/workpaper/composables/useK2[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k2FormulaSheets.ts",
        sheet_map_name="K2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k2.json",
    ),
    "K3": GenConfig(
        subject="K3",
        scan_globs=(
            "components/workpaper/composables/k3[A-Za-z]*.ts",
            "components/workpaper/k3/**/*.ts",
            "components/workpaper/k3/**/*.vue",
            "components/workpaper/composables/useK3[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k3FormulaSheets.ts",
        sheet_map_name="K3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k3.json",
    ),
    "K4": GenConfig(
        subject="K4",
        scan_globs=(
            "components/workpaper/composables/k4[A-Za-z]*.ts",
            "components/workpaper/k4/**/*.ts",
            "components/workpaper/k4/**/*.vue",
            "components/workpaper/composables/useK4[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k4FormulaSheets.ts",
        sheet_map_name="K4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k4.json",
    ),
    "K5": GenConfig(
        subject="K5",
        scan_globs=(
            "components/workpaper/composables/k5[A-Za-z]*.ts",
            "components/workpaper/k5/**/*.ts",
            "components/workpaper/k5/**/*.vue",
            "components/workpaper/composables/useK5[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k5FormulaSheets.ts",
        sheet_map_name="K5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k5.json",
    ),
    "K6": GenConfig(
        subject="K6",
        scan_globs=(
            "components/workpaper/composables/k6[A-Za-z]*.ts",
            "components/workpaper/k6/**/*.ts",
            "components/workpaper/k6/**/*.vue",
            "components/workpaper/composables/useK6[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k6FormulaSheets.ts",
        sheet_map_name="K6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k6.json",
    ),
    "K7": GenConfig(
        subject="K7",
        scan_globs=(
            "components/workpaper/composables/k7[A-Za-z]*.ts",
            "components/workpaper/k7/**/*.ts",
            "components/workpaper/k7/**/*.vue",
            "components/workpaper/composables/useK7[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k7FormulaSheets.ts",
        sheet_map_name="K7_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k7.json",
    ),
    "K8": GenConfig(
        subject="K8",
        scan_globs=(
            "components/workpaper/composables/k8[A-Za-z]*.ts",
            "components/workpaper/k8/**/*.ts",
            "components/workpaper/k8/**/*.vue",
            "components/workpaper/composables/useK8[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k8FormulaSheets.ts",
        sheet_map_name="K8_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k8.json",
    ),
    "K9": GenConfig(
        subject="K9",
        scan_globs=(
            "components/workpaper/composables/k9[A-Za-z]*.ts",
            "components/workpaper/k9/**/*.ts",
            "components/workpaper/k9/**/*.vue",
            "components/workpaper/composables/useK9[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k9FormulaSheets.ts",
        sheet_map_name="K9_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k9.json",
    ),
    "K10": GenConfig(
        subject="K10",
        scan_globs=(
            "components/workpaper/composables/k10[A-Za-z]*.ts",
            "components/workpaper/k10/**/*.ts",
            "components/workpaper/k10/**/*.vue",
            "components/workpaper/composables/useK10[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k10FormulaSheets.ts",
        sheet_map_name="K10_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k10.json",
    ),
    "K11": GenConfig(
        subject="K11",
        scan_globs=(
            "components/workpaper/composables/k11[A-Za-z]*.ts",
            "components/workpaper/k11/**/*.ts",
            "components/workpaper/k11/**/*.vue",
            "components/workpaper/composables/useK11[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k11FormulaSheets.ts",
        sheet_map_name="K11_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k11.json",
    ),
    "K12": GenConfig(
        subject="K12",
        scan_globs=(
            "components/workpaper/composables/k12[A-Za-z]*.ts",
            "components/workpaper/k12/**/*.ts",
            "components/workpaper/k12/**/*.vue",
            "components/workpaper/composables/useK12[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k12FormulaSheets.ts",
        sheet_map_name="K12_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k12.json",
    ),
    "K13": GenConfig(
        subject="K13",
        scan_globs=(
            "components/workpaper/composables/k13[A-Za-z]*.ts",
            "components/workpaper/k13/**/*.ts",
            "components/workpaper/k13/**/*.vue",
            "components/workpaper/composables/useK13[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/k13FormulaSheets.ts",
        sheet_map_name="K13_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "k13.json",
    ),
    # spec l-cycle-formula-second-tier-closure 波次 5.3：L1~L8 进 CONFIGS。
    # 代号后接 [A-Za-z] 防 L1 吃到将来的 L10；标签源分布照 GEN_GLOBS_PROBE 现扫——
    # L1/L3 的 composable 另有一份在 src/composables（useL1*/useL3* 共 25 文件），其余科只在
    # components/workpaper 侧；页签清单 l{c}FormulaSheets.ts 全在 components/workpaper/composables/。
    # 八科 @formula 均无 @expand（现扫 l* 目录 @expand 用量 = 0）。
    "L1": GenConfig(
        subject="L1",
        scan_globs=(
            "components/workpaper/composables/useL1[A-Za-z]*.ts",
            "components/workpaper/composables/l1[A-Za-z]*.ts",
            "components/workpaper/l1/**/*.ts",
            "components/workpaper/l1/**/*.vue",
            "components/workpaper/GtL1ShortTermLoans.vue",
            "composables/useL1[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/l1FormulaSheets.ts",
        sheet_map_name="L1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l1.json",
    ),
    "L2": GenConfig(
        subject="L2",
        scan_globs=(
            "components/workpaper/composables/useL2[A-Za-z]*.ts",
            "components/workpaper/composables/l2[A-Za-z]*.ts",
            "components/workpaper/l2/**/*.ts",
            "components/workpaper/l2/**/*.vue",
            "components/workpaper/GtL2InterestPayable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/l2FormulaSheets.ts",
        sheet_map_name="L2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l2.json",
    ),
    "L3": GenConfig(
        subject="L3",
        scan_globs=(
            "components/workpaper/composables/useL3[A-Za-z]*.ts",
            "components/workpaper/composables/l3[A-Za-z]*.ts",
            "components/workpaper/l3/**/*.ts",
            "components/workpaper/l3/**/*.vue",
            "components/workpaper/GtL3LongTermLoans.vue",
            "composables/useL3[A-Za-z]*.ts",
        ),
        sheet_labels_file="components/workpaper/composables/l3FormulaSheets.ts",
        sheet_map_name="L3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l3.json",
    ),
    "L4": GenConfig(
        subject="L4",
        scan_globs=(
            "components/workpaper/composables/useL4[A-Za-z]*.ts",
            "components/workpaper/composables/l4[A-Za-z]*.ts",
            "components/workpaper/l4/**/*.ts",
            "components/workpaper/l4/**/*.vue",
            "components/workpaper/GtL4BondsPayable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/l4FormulaSheets.ts",
        sheet_map_name="L4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l4.json",
    ),
    "L5": GenConfig(
        subject="L5",
        scan_globs=(
            "components/workpaper/composables/useL5[A-Za-z]*.ts",
            "components/workpaper/composables/l5[A-Za-z]*.ts",
            "components/workpaper/l5/**/*.ts",
            "components/workpaper/l5/**/*.vue",
            "components/workpaper/GtL5LongTermPayables.vue",
        ),
        sheet_labels_file="components/workpaper/composables/l5FormulaSheets.ts",
        sheet_map_name="L5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l5.json",
    ),
    "L6": GenConfig(
        subject="L6",
        scan_globs=(
            "components/workpaper/composables/useL6[A-Za-z]*.ts",
            "components/workpaper/composables/l6[A-Za-z]*.ts",
            "components/workpaper/l6/**/*.ts",
            "components/workpaper/l6/**/*.vue",
            "components/workpaper/GtL6SpecialPayables.vue",
        ),
        sheet_labels_file="components/workpaper/composables/l6FormulaSheets.ts",
        sheet_map_name="L6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l6.json",
    ),
    "L7": GenConfig(
        subject="L7",
        scan_globs=(
            "components/workpaper/composables/useL7[A-Za-z]*.ts",
            "components/workpaper/composables/l7[A-Za-z]*.ts",
            "components/workpaper/l7/**/*.ts",
            "components/workpaper/l7/**/*.vue",
            "components/workpaper/GtL7OtherNoncurrentLiabilities.vue",
        ),
        sheet_labels_file="components/workpaper/composables/l7FormulaSheets.ts",
        sheet_map_name="L7_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l7.json",
    ),
    "L8": GenConfig(
        subject="L8",
        scan_globs=(
            "components/workpaper/composables/useL8[A-Za-z]*.ts",
            "components/workpaper/composables/l8[A-Za-z]*.ts",
            "components/workpaper/l8/**/*.ts",
            "components/workpaper/l8/**/*.vue",
            "components/workpaper/GtL8FinancialExpenses.vue",
        ),
        sheet_labels_file="components/workpaper/composables/l8FormulaSheets.ts",
        sheet_map_name="L8_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "l8.json",
    ),
    # spec m-n-cycle-formula-second-tier-closure 波次 5.1 补齐：M1~M10 / N1~N5 进 CONFIGS
    # （此前只出过生成物、--check 不覆盖，改前端标签不报 drift——照 jk 批 J1~K13 补登先例）。
    # 代号后接 [A-Za-z] 防 useM1[A-Za-z]* 吃到 useM10（同 jk K1/K10 数字边界防呆）。
    # 标签分布现扫（2026-12-19，tmp_mn_formula_review/_ORCH_TAG_SCAN.txt）：
    # M 系标签全在 composables/useM{c}[A-Za-z]*.ts + m{c}/**（DisclosureListed 等）；
    # N 系另有两支非 use 前缀文件 n{c}[A-Za-z]*.ts（n1LossMigration / n1NoteSectionMap）。
    # 十五科 @formula 均无 @expand（现扫 m*/n* 目录 @expand 用量 = 0）。
    "M1": GenConfig(
        subject="M1",
        scan_globs=(
            "components/workpaper/composables/useM1[A-Za-z]*.ts",
            "components/workpaper/m1/**/*.ts",
            "components/workpaper/m1/**/*.vue",
            "components/workpaper/composables/m1FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m1FormulaSheets.ts",
        sheet_map_name="M1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m1.json",
    ),
    "M2": GenConfig(
        subject="M2",
        scan_globs=(
            "components/workpaper/composables/useM2[A-Za-z]*.ts",
            "components/workpaper/m2/**/*.ts",
            "components/workpaper/m2/**/*.vue",
            "components/workpaper/composables/m2FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m2FormulaSheets.ts",
        sheet_map_name="M2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m2.json",
    ),
    "M3": GenConfig(
        subject="M3",
        scan_globs=(
            "components/workpaper/composables/useM3[A-Za-z]*.ts",
            "components/workpaper/m3/**/*.ts",
            "components/workpaper/m3/**/*.vue",
            "components/workpaper/composables/m3FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m3FormulaSheets.ts",
        sheet_map_name="M3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m3.json",
    ),
    "M4": GenConfig(
        subject="M4",
        scan_globs=(
            "components/workpaper/composables/useM4[A-Za-z]*.ts",
            "components/workpaper/m4/**/*.ts",
            "components/workpaper/m4/**/*.vue",
            "components/workpaper/composables/m4FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m4FormulaSheets.ts",
        sheet_map_name="M4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m4.json",
    ),
    "M5": GenConfig(
        subject="M5",
        scan_globs=(
            "components/workpaper/composables/useM5[A-Za-z]*.ts",
            "components/workpaper/m5/**/*.ts",
            "components/workpaper/m5/**/*.vue",
            "components/workpaper/composables/m5FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m5FormulaSheets.ts",
        sheet_map_name="M5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m5.json",
    ),
    "M6": GenConfig(
        subject="M6",
        scan_globs=(
            "components/workpaper/composables/useM6[A-Za-z]*.ts",
            "components/workpaper/m6/**/*.ts",
            "components/workpaper/m6/**/*.vue",
            "components/workpaper/composables/m6FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m6FormulaSheets.ts",
        sheet_map_name="M6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m6.json",
    ),
    "M7": GenConfig(
        subject="M7",
        scan_globs=(
            "components/workpaper/composables/useM7[A-Za-z]*.ts",
            "components/workpaper/m7/**/*.ts",
            "components/workpaper/m7/**/*.vue",
            "components/workpaper/composables/m7FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m7FormulaSheets.ts",
        sheet_map_name="M7_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m7.json",
    ),
    "M8": GenConfig(
        subject="M8",
        scan_globs=(
            "components/workpaper/composables/useM8[A-Za-z]*.ts",
            "components/workpaper/m8/**/*.ts",
            "components/workpaper/m8/**/*.vue",
            # m8-4.accounts-found 标签在宿主根文件（适用性提示，H5OilGasAssets 同型先例）
            "components/workpaper/GtM8GeneralRiskReserve.vue",
            "components/workpaper/composables/m8FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m8FormulaSheets.ts",
        sheet_map_name="M8_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m8.json",
    ),
    "M9": GenConfig(
        subject="M9",
        scan_globs=(
            "components/workpaper/composables/useM9[A-Za-z]*.ts",
            "components/workpaper/m9/**/*.ts",
            "components/workpaper/m9/**/*.vue",
            "components/workpaper/composables/m9FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m9FormulaSheets.ts",
        sheet_map_name="M9_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m9.json",
    ),
    "M10": GenConfig(
        subject="M10",
        scan_globs=(
            "components/workpaper/composables/useM10[A-Za-z]*.ts",
            "components/workpaper/m10/**/*.ts",
            "components/workpaper/m10/**/*.vue",
            "components/workpaper/composables/m10FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/m10FormulaSheets.ts",
        sheet_map_name="M10_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "m10.json",
    ),
    "N1": GenConfig(
        subject="N1",
        scan_globs=(
            "components/workpaper/composables/useN1[A-Za-z]*.ts",
            "components/workpaper/composables/n1[A-Za-z]*.ts",
            "components/workpaper/n1/**/*.ts",
            "components/workpaper/n1/**/*.vue",
            "components/workpaper/composables/n1FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/n1FormulaSheets.ts",
        sheet_map_name="N1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "n1.json",
    ),
    "N2": GenConfig(
        subject="N2",
        scan_globs=(
            "components/workpaper/composables/useN2[A-Za-z]*.ts",
            "components/workpaper/composables/n2[A-Za-z]*.ts",
            "components/workpaper/n2/**/*.ts",
            "components/workpaper/n2/**/*.vue",
            "components/workpaper/composables/n2FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/n2FormulaSheets.ts",
        sheet_map_name="N2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "n2.json",
    ),
    "N3": GenConfig(
        subject="N3",
        scan_globs=(
            "components/workpaper/composables/useN3[A-Za-z]*.ts",
            "components/workpaper/composables/n3[A-Za-z]*.ts",
            "components/workpaper/n3/**/*.ts",
            "components/workpaper/n3/**/*.vue",
            "components/workpaper/composables/n3FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/n3FormulaSheets.ts",
        sheet_map_name="N3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "n3.json",
    ),
    "N4": GenConfig(
        subject="N4",
        scan_globs=(
            "components/workpaper/composables/useN4[A-Za-z]*.ts",
            "components/workpaper/composables/n4[A-Za-z]*.ts",
            "components/workpaper/n4/**/*.ts",
            "components/workpaper/n4/**/*.vue",
            "components/workpaper/composables/n4FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/n4FormulaSheets.ts",
        sheet_map_name="N4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "n4.json",
    ),
    "N5": GenConfig(
        subject="N5",
        scan_globs=(
            "components/workpaper/composables/useN5[A-Za-z]*.ts",
            "components/workpaper/composables/n5[A-Za-z]*.ts",
            "components/workpaper/n5/**/*.ts",
            "components/workpaper/n5/**/*.vue",
            "components/workpaper/composables/n5FormulaSheets.ts",
        ),
        sheet_labels_file="components/workpaper/composables/n5FormulaSheets.ts",
        sheet_map_name="N5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "n5.json",
    ),

    # F-2 修复（2026-12-19）：G1~G14 此前从未进 CONFIGS（json 在库但 --check 不覆盖 ⇒ 改前端标签不报 drift）
    # glob 照既有惯例：composables/use{S}[A-Za-z]*.ts + {s}[A-Za-z]*.ts（[A-Za-z] 数值边界防呆，
    # g1 不会吃到 g10~g14）+ 前端子目录全扫 + 宿主 Vue；expands=() 现扫 @expand 标签用量 0。
    "G1": GenConfig(
        subject="G1",
        scan_globs=(
            "components/workpaper/composables/useG1[A-Za-z]*.ts",
            "components/workpaper/composables/g1[A-Za-z]*.ts",
            "components/workpaper/g1-trading-financial-assets/**/*.ts",
            "components/workpaper/g1-trading-financial-assets/**/*.vue",
            "components/workpaper/GtG1TradingFinancialAssets.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g1FormulaSheets.ts",
        sheet_map_name="G1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g1.json",
    ),
    "G2": GenConfig(
        subject="G2",
        scan_globs=(
            "components/workpaper/composables/useG2[A-Za-z]*.ts",
            "components/workpaper/composables/g2[A-Za-z]*.ts",
            "components/workpaper/g2-interest-receivable/**/*.ts",
            "components/workpaper/g2-interest-receivable/**/*.vue",
            "components/workpaper/GtG2InterestReceivable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g2FormulaSheets.ts",
        sheet_map_name="G2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g2.json",
    ),
    "G3": GenConfig(
        subject="G3",
        scan_globs=(
            "components/workpaper/composables/useG3[A-Za-z]*.ts",
            "components/workpaper/composables/g3[A-Za-z]*.ts",
            "components/workpaper/g3-dividend-receivable/**/*.ts",
            "components/workpaper/g3-dividend-receivable/**/*.vue",
            "components/workpaper/GtG3DividendReceivable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g3FormulaSheets.ts",
        sheet_map_name="G3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g3.json",
    ),
    "G4": GenConfig(
        subject="G4",
        scan_globs=(
            "components/workpaper/composables/useG4[A-Za-z]*.ts",
            "components/workpaper/composables/g4[A-Za-z]*.ts",
            "composables/useG4[A-Za-z]*.ts",
            "components/workpaper/g4-bond-investment-main/**/*.ts",
            "components/workpaper/g4-bond-investment-main/**/*.vue",
            "components/workpaper/g4-bond-investment-ecl/**/*.ts",
            "components/workpaper/g4-bond-investment-ecl/**/*.vue",
            "components/workpaper/g4-bond-investment-sppi/**/*.ts",
            "components/workpaper/g4-bond-investment-sppi/**/*.vue",
            "components/workpaper/GtG4BondInvestmentMain.vue",
            "components/workpaper/GtG4BondInvestmentEcl.vue",
            "components/workpaper/GtG4BondInvestmentSppi.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g4FormulaSheets.ts",
        sheet_map_name="G4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g4.json",
    ),
    "G5": GenConfig(
        subject="G5",
        scan_globs=(
            "components/workpaper/composables/useG5[A-Za-z]*.ts",
            "components/workpaper/composables/g5[A-Za-z]*.ts",
            "composables/useG5[A-Za-z]*.ts",
            "components/workpaper/g5-long-term-receivable/**/*.ts",
            "components/workpaper/g5-long-term-receivable/**/*.vue",
            "components/workpaper/GtG5LongTermReceivable.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g5FormulaSheets.ts",
        sheet_map_name="G5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g5.json",
    ),
    "G6": GenConfig(
        subject="G6",
        scan_globs=(
            "components/workpaper/composables/useG6[A-Za-z]*.ts",
            "components/workpaper/composables/g6[A-Za-z]*.ts",
            "composables/useG6[A-Za-z]*.ts",
            "components/workpaper/g6-other-bond-investment-main/**/*.ts",
            "components/workpaper/g6-other-bond-investment-main/**/*.vue",
            "components/workpaper/g6-other-bond-investment-ecl/**/*.ts",
            "components/workpaper/g6-other-bond-investment-ecl/**/*.vue",
            "components/workpaper/g6-other-bond-investment-sppi/**/*.ts",
            "components/workpaper/g6-other-bond-investment-sppi/**/*.vue",
            "components/workpaper/GtG6OtherBondMain.vue",
            "components/workpaper/GtG6OtherBondInvestmentEcl.vue",
            "components/workpaper/GtG6OtherBondSppi.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g6FormulaSheets.ts",
        sheet_map_name="G6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g6.json",
    ),
    "G7": GenConfig(
        subject="G7",
        scan_globs=(
            "components/workpaper/composables/useG7[A-Za-z]*.ts",
            "components/workpaper/composables/g7[A-Za-z]*.ts",
            "components/workpaper/g7-long-term-equity-main/**/*.ts",
            "components/workpaper/g7-long-term-equity-main/**/*.vue",
            "components/workpaper/g7-long-term-equity-method/**/*.ts",
            "components/workpaper/g7-long-term-equity-method/**/*.vue",
            "components/workpaper/g7-long-term-equity-subsidiary/**/*.ts",
            "components/workpaper/g7-long-term-equity-subsidiary/**/*.vue",
            "components/workpaper/g7-shared/**/*.ts",
            "components/workpaper/g7-shared/**/*.vue",
            "components/workpaper/GtG7LongTermEquityMain.vue",
            "components/workpaper/GtG7EquityMethod.vue",
            "components/workpaper/GtG7EquitySubsidiary.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g7FormulaSheets.ts",
        sheet_map_name="G7_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g7.json",
    ),
    "G8": GenConfig(
        subject="G8",
        scan_globs=(
            "components/workpaper/composables/useG8[A-Za-z]*.ts",
            "components/workpaper/composables/g8[A-Za-z]*.ts",
            "components/workpaper/g8-other-equity-instruments/**/*.ts",
            "components/workpaper/g8-other-equity-instruments/**/*.vue",
            "components/workpaper/GtG8OtherEquityInstruments.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g8FormulaSheets.ts",
        sheet_map_name="G8_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g8.json",
    ),
    "G9": GenConfig(
        subject="G9",
        scan_globs=(
            "components/workpaper/composables/useG9[A-Za-z]*.ts",
            "components/workpaper/composables/g9[A-Za-z]*.ts",
            "components/workpaper/g9-other-noncurrent-financial/**/*.ts",
            "components/workpaper/g9-other-noncurrent-financial/**/*.vue",
            "components/workpaper/GtG9OtherNoncurrentFinancial.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g9FormulaSheets.ts",
        sheet_map_name="G9_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g9.json",
    ),
    "G10": GenConfig(
        subject="G10",
        scan_globs=(
            "components/workpaper/composables/useG10[A-Za-z]*.ts",
            "components/workpaper/composables/g10[A-Za-z]*.ts",
            "components/workpaper/g10-trading-financial-liabilities/**/*.ts",
            "components/workpaper/g10-trading-financial-liabilities/**/*.vue",
            "components/workpaper/GtG10TradingFinancialLiabilities.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g10FormulaSheets.ts",
        sheet_map_name="G10_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g10.json",
    ),
    "G11": GenConfig(
        subject="G11",
        scan_globs=(
            "components/workpaper/composables/useG11[A-Za-z]*.ts",
            "components/workpaper/composables/g11[A-Za-z]*.ts",
            "components/workpaper/g11-investment-income/**/*.ts",
            "components/workpaper/g11-investment-income/**/*.vue",
            "components/workpaper/GtG11InvestmentIncome.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g11FormulaSheets.ts",
        sheet_map_name="G11_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g11.json",
    ),
    "G12": GenConfig(
        subject="G12",
        scan_globs=(
            "components/workpaper/composables/useG12[A-Za-z]*.ts",
            "components/workpaper/composables/g12[A-Za-z]*.ts",
            "components/workpaper/g12-net-hedge-gains/**/*.ts",
            "components/workpaper/g12-net-hedge-gains/**/*.vue",
            "components/workpaper/GtG12NetHedgeGains.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g12FormulaSheets.ts",
        sheet_map_name="G12_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g12.json",
    ),
    "G13": GenConfig(
        subject="G13",
        scan_globs=(
            "components/workpaper/composables/useG13[A-Za-z]*.ts",
            "components/workpaper/composables/g13[A-Za-z]*.ts",
            "components/workpaper/g13-fair-value-changes/**/*.ts",
            "components/workpaper/g13-fair-value-changes/**/*.vue",
            "components/workpaper/GtG13FairValueChanges.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g13FormulaSheets.ts",
        sheet_map_name="G13_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g13.json",
    ),
    "G14": GenConfig(
        subject="G14",
        scan_globs=(
            "components/workpaper/composables/useG14[A-Za-z]*.ts",
            "components/workpaper/composables/g14[A-Za-z]*.ts",
            "components/workpaper/g14-credit-impairment-loss/**/*.ts",
            "components/workpaper/g14-credit-impairment-loss/**/*.vue",
            "components/workpaper/GtG14CreditImpairmentLoss.vue",
        ),
        sheet_labels_file="components/workpaper/composables/g14FormulaSheets.ts",
        sheet_map_name="G14_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "g14.json",
    ),
    # F-2 修复（2026-12-19）：I1~I6 同上
    # glob 照既有惯例：composables/use{S}[A-Za-z]*.ts + {s}[A-Za-z]*.ts（[A-Za-z] 数值边界防呆，
    # g1 不会吃到 g10~g14）+ 前端子目录全扫 + 宿主 Vue；expands=() 现扫 @expand 标签用量 0。
    "I1": GenConfig(
        subject="I1",
        scan_globs=(
            "components/workpaper/composables/useI1[A-Za-z]*.ts",
            "components/workpaper/composables/i1[A-Za-z]*.ts",
            "components/workpaper/i1/**/*.ts",
            "components/workpaper/i1/**/*.vue",
            "components/workpaper/GtI1IntangibleAssets.vue",
        ),
        sheet_labels_file="components/workpaper/composables/i1FormulaSheets.ts",
        sheet_map_name="I1_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "i1.json",
    ),
    "I2": GenConfig(
        subject="I2",
        scan_globs=(
            "components/workpaper/composables/useI2[A-Za-z]*.ts",
            "components/workpaper/composables/i2[A-Za-z]*.ts",
            # cutoffCanonical.ts 承载 i2-13 / i2-14 截止测试标签（非 i2 前缀，须单列）
            "components/workpaper/composables/cutoffCanonical.ts",
            "components/workpaper/i2/**/*.ts",
            "components/workpaper/i2/**/*.vue",
            "components/workpaper/GtI2DevelopmentExpenditure.vue",
        ),
        sheet_labels_file="components/workpaper/composables/i2FormulaSheets.ts",
        sheet_map_name="I2_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "i2.json",
    ),
    "I3": GenConfig(
        subject="I3",
        scan_globs=(
            "components/workpaper/composables/useI3[A-Za-z]*.ts",
            "components/workpaper/composables/i3[A-Za-z]*.ts",
            "components/workpaper/i3/**/*.ts",
            "components/workpaper/i3/**/*.vue",
            "components/workpaper/GtI3Goodwill.vue",
        ),
        sheet_labels_file="components/workpaper/composables/i3FormulaSheets.ts",
        sheet_map_name="I3_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "i3.json",
    ),
    "I4": GenConfig(
        subject="I4",
        scan_globs=(
            "components/workpaper/composables/useI4[A-Za-z]*.ts",
            "components/workpaper/composables/i4[A-Za-z]*.ts",
            "components/workpaper/i4/**/*.ts",
            "components/workpaper/i4/**/*.vue",
            "components/workpaper/GtI4LongTermPrepaid.vue",
        ),
        sheet_labels_file="components/workpaper/composables/i4FormulaSheets.ts",
        sheet_map_name="I4_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "i4.json",
    ),
    "I5": GenConfig(
        subject="I5",
        scan_globs=(
            "components/workpaper/composables/useI5[A-Za-z]*.ts",
            "components/workpaper/composables/i5[A-Za-z]*.ts",
            "components/workpaper/i5/**/*.ts",
            "components/workpaper/i5/**/*.vue",
            "components/workpaper/GtI5OtherNoncurrentAssets.vue",
        ),
        sheet_labels_file="components/workpaper/composables/i5FormulaSheets.ts",
        sheet_map_name="I5_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "i5.json",
    ),
    "I6": GenConfig(
        subject="I6",
        scan_globs=(
            "components/workpaper/composables/useI6[A-Za-z]*.ts",
            "components/workpaper/composables/i6[A-Za-z]*.ts",
            "components/workpaper/i6/**/*.ts",
            "components/workpaper/i6/**/*.vue",
            "components/workpaper/GtI6ResearchDevelopmentExpense.vue",
        ),
        sheet_labels_file="components/workpaper/composables/i6FormulaSheets.ts",
        sheet_map_name="I6_FORMULA_SHEET_MAP",
        expands=(),
        output=META_DIR / "i6.json",
    ),
}
_D1 = CONFIGS["D1"]

VERSION = 1
CATEGORIES: tuple[str, ...] = ("取数", "计算", "logic_check")
TAGS = frozenset({
    "formula", "name", "category", "sheet", "id", "order", "template", "source", "owner", "symbol", "expand",
})
REQUIRED: tuple[str, ...] = ("formula", "name", "category", "sheet", "id")
#: 生成物字段顺序
FIELDS: tuple[str, ...] = (
    "id", "sheets", "order", "name", "formula", "category", "source", "template_ref", "expand", "symbol", "owner",
    "file",
)

_BLOCK_RE = re.compile(r"/\*\*(?!\*)(.*?)\*/", re.S)
_VUE_SCRIPT_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S)
_TAG_RE = re.compile(r"^@([A-Za-z]+)(?:\s+(.*))?$")
_DECL_RE = re.compile(
    r"\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s*\*?\s*([A-Za-z_$][\w$]*)|(?:const|let|var)\s+([A-Za-z_$][\w$]*))"
)
_ID_RE = re.compile(r"^[a-z0-9]+(?:[.\-][a-z0-9]+)*$")
_ORDER_RE = re.compile(r"^[1-9]\d{0,5}$")
_IDENT_RE = re.compile(r"^[A-Za-z_$][\w$]*$")
_SHEET_SPLIT_RE = re.compile(r"[,，、\s]+")
_LABEL_KEY_RE = re.compile(r"^\s*(?:'([^']+)'|\"([^\"]+)\"|([^\s:'\"]+))\s*:", re.M)


@dataclass
class ScanResult:
    entries: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _is_wide(ch: str) -> bool:
    return ord(ch) >= 0x2E80


def _join(prev: str, nxt: str) -> str:
    if not prev:
        return nxt
    if not nxt:
        return prev
    return prev + nxt if (_is_wide(prev[-1]) and _is_wide(nxt[0])) else f"{prev} {nxt}"


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _regions(text: str, is_vue: bool) -> list[tuple[int, int]]:
    if not is_vue:
        return [(0, len(text))]
    return [m.span(1) for m in _VUE_SCRIPT_RE.finditer(text)]


def _block_lines(body: str) -> list[str]:
    out = []
    for raw in body.split("\n"):
        line = raw.strip()
        if line.startswith("*"):
            line = line[1:]
            if line.startswith(" "):
                line = line[1:]
        out.append(line.rstrip())
    return out


def _parse_block(body: str) -> tuple[list[dict[str, list[str]]], list[str]]:
    """一个注释块 → 标签组列表（每组 tag → 值列表）、错误列表。"""
    groups: list[dict[str, list[str]]] = []
    errors: list[str] = []
    cur: dict[str, list[str]] | None = None
    last: str | None = None
    for line in _block_lines(body):
        s = line.strip()
        m = _TAG_RE.match(s)
        if m:
            tag, val = m.group(1), (m.group(2) or "").strip()
            if tag == "formula":
                cur = {}
                groups.append(cur)
            if tag in TAGS:
                if cur is None:
                    errors.append(f"孤立标签 @{tag}（第一个 @formula 之前）")
                    last = None
                    continue
                cur.setdefault(tag, []).append(val)
                last = tag
            else:
                last = None  # 其他 JSDoc 标签：结束续行
        elif not s:
            last = None
        elif last is not None and cur is not None:
            cur[last][-1] = _join(cur[last][-1], s)
    return groups, errors


@lru_cache(maxsize=None)
def _label_map_re(sheet_map_name: str) -> re.Pattern[str]:
    return re.compile(re.escape(sheet_map_name) + r"[^=]*=\s*\{(.*?)\n\s*\}", re.S)


def parse_known_sheets(labels_text: str, sheet_map_name: str = _D1.sheet_map_name) -> list[str]:
    m = _label_map_re(sheet_map_name).search(_normalize_newlines(labels_text))
    if not m:
        return []
    return [next(g for g in km.groups() if g) for km in _LABEL_KEY_RE.finditer(m.group(1))]


def _group_to_entry(
    g: dict[str, list[str]], *, file: str, symbol_hint: str | None, known_sheets: set[str], where: str,
    config: GenConfig = _D1,
) -> tuple[dict | None, list[str]]:
    errs: list[str] = []
    for tag, vals in g.items():
        if tag != "sheet" and len(vals) > 1:
            errs.append(f"{where}：@{tag} 重复出现 {len(vals)} 次")
    for tag in REQUIRED:
        if not any(v.strip() for v in g.get(tag, [])):
            errs.append(f"{where}：缺少必填标签 @{tag}")

    def one(tag: str) -> str | None:
        vals = g.get(tag)
        return vals[0].strip() or None if vals else None

    entry_id = one("id")
    if entry_id and not _ID_RE.match(entry_id):
        errs.append(f"{where}：@id {entry_id!r} 不合规（小写字母数字，以 . 或 - 连接）")
    category = one("category")
    if category and category not in CATEGORIES:
        errs.append(f"{where}：@category {category!r} 不在白名单 {'|'.join(CATEGORIES)}")
    order_text = one("order")
    order: int | None = None
    if order_text is not None:
        if _ORDER_RE.match(order_text):
            order = int(order_text)
        else:
            errs.append(f"{where}：@order {order_text!r} 不是正整数")
    expand = one("expand")
    if expand and expand not in config.expands:
        errs.append(f"{where}：@expand {expand!r} 不在白名单 {'|'.join(config.expands)}")
    sheets: list[str] = []
    for val in g.get("sheet", []):
        for sheet in _SHEET_SPLIT_RE.split(val.strip()):
            if sheet and sheet not in sheets:
                sheets.append(sheet)
    for sheet in sheets:
        if sheet not in known_sheets:
            errs.append(f"{where}：@sheet {sheet!r} 不是 {config.sheet_map_name} 里的表")
    symbol = one("symbol") or symbol_hint
    if symbol and not _IDENT_RE.match(symbol):
        errs.append(f"{where}：@symbol {symbol!r} 不是合法标识符")
    if errs:
        return None, errs
    entry = {
        "id": entry_id,
        "sheets": sheets,
        "order": order,
        "name": one("name"),
        "formula": one("formula"),
        "category": category,
        "source": one("source"),
        "template_ref": one("template"),
        "expand": expand,
        "symbol": symbol,
        "owner": one("owner") or Path(file).stem,
        "file": file,
    }
    return {k: entry[k] for k in FIELDS}, []


def scan_sources(sources: Mapping[str, str], config: GenConfig = _D1) -> ScanResult:
    """sources：{相对仓库根的 posix 路径: 文件文本}。纯函数，便于在内存里做变异检验。"""
    result = ScanResult()
    labels_file, map_name = config.sheet_labels_file, config.sheet_map_name
    labels_key = next((k for k in sources if k.endswith(labels_file)), None)
    sheet_list = parse_known_sheets(sources[labels_key], map_name) if labels_key else []
    known = set(sheet_list)
    if not known:
        result.errors.append(f"读不到 {labels_file} 的 {map_name}，无法校验 @sheet")
    seen: dict[str, str] = {}
    order_seen: dict[tuple[str, int], str] = {}
    for file in sorted(sources):
        text = _normalize_newlines(sources[file])
        for start, end in _regions(text, file.endswith(".vue")):
            for m in _BLOCK_RE.finditer(text, start, end):
                body = m.group(1)
                if "@formula" not in body:
                    continue
                line_no = text.count("\n", 0, m.start()) + 1
                where = f"{file}:{line_no}"
                groups, errs = _parse_block(body)
                result.errors.extend(f"{where}：{e}" for e in errs)
                decl = _DECL_RE.match(text, m.end(), end)
                hint = (decl.group(1) or decl.group(2)) if decl else None
                for g in groups:
                    entry, gerrs = _group_to_entry(
                        g, file=file, symbol_hint=hint, known_sheets=known, where=where, config=config,
                    )
                    result.errors.extend(gerrs)
                    if entry is None:
                        continue
                    if entry["id"] in seen:
                        result.errors.append(f"{where}：@id {entry['id']!r} 重复（已在 {seen[entry['id']]}）")
                        continue
                    seen[entry["id"]] = where
                    if entry["order"] is not None:
                        dup = [s for s in entry["sheets"] if (s, entry["order"]) in order_seen]
                        for s in dup:
                            result.errors.append(
                                f"{where}：@order {entry['order']} 在 {s} 表内重复（已被 {order_seen[(s, entry['order'])]} 占用）"
                            )
                        for s in entry["sheets"]:
                            order_seen.setdefault((s, entry["order"]), entry["id"])
                    result.entries.append(entry)
    result.entries.sort(key=lambda e: sort_key(e, sheet_list))
    return result


def sort_key(entry: Mapping, sheet_list: list[str]) -> tuple:
    """生成物顺序：首张表在页签标签表（D1 为 D1_SHEET_LABEL_MAP）的位置 → 表内 @order（未写的殿后）→ id。"""
    first = entry["sheets"][0] if entry["sheets"] else ""
    rank = sheet_list.index(first) if first in sheet_list else len(sheet_list)
    order = entry.get("order")
    return (rank, order is None, order or 0, entry["id"])


def collect_sources(
    config: GenConfig = _D1, src_root: Path = FRONTEND_SRC, *, reader: Callable[[Path], str] | None = None,
) -> dict[str, str]:
    """按 config.scan_globs 读取文件文本（跳过测试文件）。reader 可替换，供进程内变异检验。"""
    read = reader or (lambda p: p.read_bytes().decode("utf-8"))
    files: set[Path] = set()
    for pattern in config.scan_globs:
        files.update(p for p in src_root.glob(pattern) if p.is_file())
    out: dict[str, str] = {}
    for path in sorted(files):
        rel = path.resolve().relative_to(REPO.resolve()).as_posix()
        if "/__tests__/" in rel or ".spec." in rel or ".test." in rel:
            continue
        out[rel] = read(path)
    return out


def render(entries: list[dict]) -> str:
    return json.dumps({"version": VERSION, "entries": entries}, ensure_ascii=False, indent=2) + "\n"


def diff_ids(existing_text: str, entries: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """（新增, 删除, 改动）id；旧文件解析失败视为全部新增。"""
    try:
        old = {e["id"]: e for e in json.loads(existing_text).get("entries", [])}
    except (ValueError, AttributeError, KeyError, TypeError):
        old = {}
    new = {e["id"]: e for e in entries}
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(i for i in set(new) & set(old) if new[i] != old[i])
    return added, removed, changed


def run_subject(config: GenConfig, *, check: bool, output: Path | None = None, rerun_hint: str | None = None) -> int:
    """处理一个科目：写生成物（0）或比对（一致 0 / 漂移 2）；标签有错 1。"""
    subject = config.subject
    output = output or config.output
    rerun_hint = rerun_hint or f"gen_formula_meta.py --subject {subject} --write"
    result = scan_sources(collect_sources(config), config)
    if result.errors:
        print(f"{subject} 公式标签有错：", file=sys.stderr)
        for err in result.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    content = render(result.entries)

    if check:
        if not output.exists():
            print(f"生成物不存在：{output}", file=sys.stderr)
            return 2
        existing = output.read_bytes().decode("utf-8")
        if existing == content:
            print(f"{subject} 公式元数据与前端标签一致（{len(result.entries)} 条）")
            return 0
        added, removed, changed = diff_ids(existing, result.entries)
        msg = [f"{subject} 公式元数据与前端标签不一致，请运行 {rerun_hint}"]
        if added:
            msg.append(f"  新增：{added}")
        if removed:
            msg.append(f"  删除：{removed}")
        if changed:
            msg.append(f"  改动：{changed}")
        if not (added or removed or changed):
            msg.append("  条目相同但文件字节不同（格式 / 顺序漂移）")
        print("\n".join(msg), file=sys.stderr)
        return 2

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content.encode("utf-8"))
    print(f"已生成 {output}（{len(result.entries)} 条）")
    return 0


def main(
    argv: list[str] | None = None, *, configs: Mapping[str, GenConfig] | None = None,
    rerun_hint: str | None = None, description: str | None = None,
) -> int:
    """configs 缺省 = CONFIGS（调用时读取）；D1 薄包装传自己的配置与提示文字。"""
    registry = CONFIGS if configs is None else configs
    parser = argparse.ArgumentParser(
        description=description or "按科目生成公式元数据 backend/data/formula_meta/{subject}.json",
    )
    parser.add_argument(
        "--subject", action="append", type=str.upper, choices=sorted(registry),
        help="科目编码，可重复；缺省 = 全部已登记科目",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="写入模式（默认）")
    mode.add_argument("--check", action="store_true", help="检查模式：与生成物不一致 exit 2")
    parser.add_argument("--output", type=Path, default=None, help="生成物路径（只处理一个科目时可用）")
    args = parser.parse_args(argv)

    subjects = list(dict.fromkeys(args.subject)) if args.subject else list(registry)
    if not subjects:
        print("没有已登记的科目", file=sys.stderr)
        return 1
    if args.output is not None and len(subjects) != 1:
        print(f"--output 只能在处理一个科目时使用（本次 {len(subjects)} 个：{subjects}）", file=sys.stderr)
        return 1
    code = 0
    for subject in subjects:
        rc = run_subject(registry[subject], check=args.check, output=args.output, rerun_hint=rerun_hint)
        code = code or rc
    return code


if __name__ == "__main__":
    sys.exit(main())