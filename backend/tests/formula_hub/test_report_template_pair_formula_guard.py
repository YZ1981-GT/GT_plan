"""单体 / 合并报表模板的同名行公式一致守卫（缺陷 6.3 资产负债表起；2026-12-22 合并实跑第二段扩到 6 张报表）。

背景：

- 6.3：国企单体 BS-027「投资性房地产」是原值 − 累计折旧，国企合并与上市合并的同一行只取原值 ``TB('1521')``，
  合并报表的投资性房地产因此多算了累计折旧与减值。2026-12-22 经全局公式发布把四套都改成
  ``TB('1521')-TB('1525')-TB('1526')-TB('1527')``（v1→v2）。
- 合并实跑第二段（2026-12-22）：国企合并所有者权益变动表 EQ-006「（一）综合收益总额」、现金流量表补充资料 13 行没有
  公式（合并报表这些行一直是 0），CFSS-008 两边列名写法不同（「年初余额」/「期初余额」在 ``TB()`` 里同义）。经全局公式
  发布照国企单体补齐、统一为规范写法「年初余额」后，把守卫扩到全部 6 张报表。

同一张表的同名行，单体版与合并版公式应当相同。两套模板只允许两类不同：

- 结构不同：编码不同、只在一边有的行（合并版的归母口径、少数股东权益、版式别名行等）；
- 按设计公式不同：合并版的少数股东拆分（归母净利润 = 净利润 − 少数股东损益等），上市合并版多出的「同一控制下企业
  合并」行（本年年初余额要加它）。

判据（国企单体 vs 国企合并、上市单体 vs 上市合并；:data:`REPORT_TYPES` 6 张报表）：

- 对齐：每套模板每张报表按行号排序，键 =（报表类型, 规范化行名, 该行名在本表里第几次出现）；
- 比公式：去掉空白，``ROW('编码')`` 换成被引用行的对齐键（跨报表引用同样换，如 EQ-006 = ``ROW('IS-031')``；
  编码不同、指向同名行算一致）；``SUM_ROW`` 区间按编码原样比；
- 公式不一致即红。唯一例外是按设计不同的公式，逐条登记在 :data:`DESIGNED_FORMULA_DIFFS`（两边编码、两边公式、
  原因）：登记的公式必须与现行一致（去空白后逐字比），合并版公式必须引用名称含「少数股东」或「同一控制下企业合并」的行
  （普通公式漂移不能登记成设计差异）；两边改成一致后登记即过期，同样红；
- 结构差异逐条登记在 :data:`STRUCTURAL_DIFFS`（种类、两边编码、原因），登记的每一条必须仍然成立，过期豁免同样红；
- 两套都没有的报表登记在 :data:`ABSENT_REPORT_TYPES`（上市模板没有减值准备表），登记了却出现行同样红；其余每对每张表，
  两边行数与「两边都带公式的对齐行数」不得低于下限（读取空转即红）。

数据源：

- 库内 ``report_config``（pg_only，``pg_tx`` 回滚事务内只读）：运行时取数的权威来源。四套全局模板，不含 ``project:``
  项目层行，含版式别名行（``formula_source = layout_alias``，按编码取数的地方会用到）。缺任一套全局模板（只跑过迁移的
  一次性库）时库内用例跳过；结构登记表按版式归一后的模板冻结（2026-12-22 共享库现扫），库里没有别名行（早于版式归一的
  快照库、种子初装的库）时只跳过结构用例，公式一致用例照跑。``GT_REQUIRE_PG=1`` 时这两种跳过都改为失败。
- 种子 ``report_config_seed.json``（非 PG）：新库初装的来源。种子早于版式归一，编码与库内不同，差异另登记在
  :data:`SEED_STRUCTURAL_DIFFS` / :data:`SEED_DESIGNED_FORMULA_DIFFS`（资产负债表、现金流量表、补充资料、减值准备表
  两套编码与公式逐行一致）。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace

import pytest
from sqlalchemy import text

from tests.formula_hub._pg_harness import pg_required
from tests.formula_hub._report_definition_rows import DefRow, seed_definitions

BS = "balance_sheet"
IS = "income_statement"
CFS = "cash_flow_statement"
EQ = "equity_statement"
CFSS = "cash_flow_supplement"
IMP = "impairment_provision"
REPORT_TYPES = (BS, IS, CFS, EQ, CFSS, IMP)
RT_LABELS = {BS: "资产负债表", IS: "利润表", CFS: "现金流量表", EQ: "所有者权益变动表", CFSS: "现金流量表补充资料",
             IMP: "减值准备表"}
PAIRS: dict[str, tuple[str, str]] = {"soe": ("soe_standalone", "soe_consolidated"),
                                     "listed": ("listed_standalone", "listed_consolidated")}
STRUCTURAL_KINDS = ("code_only", "only_standalone", "only_consolidated")
ROW_REF = re.compile(r"(?<![A-Za-z0-9_])ROW\([ \t]*'([^']*)'[ \t]*\)")
SUM_ROW_REF = re.compile(r"(?<![A-Za-z0-9_])SUM_ROW\([ \t]*'([^']*)'[ \t]*,[ \t]*'([^']*)'[ \t]*\)")
#: 按设计不同的公式，合并版必须引用这类行（少数股东拆分 / 同一控制下企业合并）
DESIGN_REF_NAME = re.compile(r"少数股东|同一控制下企业合并")
LAYOUT_ALIAS_SOURCE = "layout_alias"
#: 读取空转下限：每对模板每张表两边各自的行数，以及两边都带公式的对齐行数
MIN_ROWS = 15
MIN_COMPARED_FORMULAS: dict[str, dict[str, int]] = {
    "live": {BS: 50, IS: 20, CFS: 20, EQ: 5, CFSS: 5, IMP: 5},
    # 种子补充资料两边都没有公式（版式归一前），只查行数
    "seed": {BS: 5, IS: 5, CFS: 3, EQ: 1, CFSS: 0, IMP: 1},
}

Key = tuple[str, str, int]
DiffKey = tuple[str, str, str, int]

#: 两套都没有的报表（模板对, 报表类型）→ 原因；登记的必须两边都 0 行
ABSENT_REPORT_TYPES: dict[tuple[str, str], str] = {
    ("listed", IMP): "上市模板没有减值准备表（种子与库内都只有国企两套有 IMP 行），两边都是 0 行",
}

# ─── 登记表（库内按 2026-12-22 共享库发布后现扫冻结；种子按 report_config_seed.json）─────────────────────────────
# 资产负债表的原因沿用 6.3 原登记；其余报表的原因写明两边编码、被占用的编码在另一套里是哪一行、别名行指向。

#: 库内结构差异：（模板对, 报表类型, 规范化行名, 第几次出现）→（种类, 单体编码, 合并编码, 原因）
STRUCTURAL_DIFFS: dict[DiffKey, tuple[str, str | None, str | None, str]] = {
    ('soe', BS, '*少数股东权益', 1): (
        'code_only', 'BS-127', 'BS-090', '合并版少数股东权益沿用 BS-090（取试算表审定数）；单体版同在行号 127，编码 BS-127'),
    ('soe', BS, '*少数股东权益', 2): (
        'only_consolidated', None, 'BS-127', '合并版的版式别名行 BS-127 → BS-090：与单体版少数股东权益的编码对齐'),
    ('soe', BS, '△分出再保险合同负债', 1): (
        'code_only', 'BS-090', 'BS-155', '合并版把 BS-090 给了「*少数股东权益」，同在行号 90 的本行改用 BS-155；两边都无公式'),
    ('soe', BS, '归属于母公司所有者权益合计', 1): (
        'code_only', 'BS-126', 'BS-089', '合并版归母合计沿用 BS-089（单体版 BS-089 是所有者权益合计）；同在行号 126、公式相同'),
    ('soe', BS, '归属于母公司所有者权益合计', 2): (
        'only_consolidated', None, 'BS-126', '合并版的版式别名行 BS-126 → BS-089：按单体版编码 BS-126 取归母合计也能取到'),
    ('soe', BS, '所有者权益合计', 1): (
        'code_only', 'BS-089', 'BS-091', '= 归母合计 + 少数股东权益，同在行号 128、语义一致；编码随上面两行各自沿用'),
    ('soe', BS, '所有者权益合计', 2): (
        'code_only', 'BS-091', 'BS-128', '版式别名行（值 = ROW(所有者权益合计)），给按旧编码取数的地方用，两边各留一个旧码'),
    ('soe', BS, '所有者权益合计', 3): (
        'only_standalone', 'BS-128', None, '单体版第二个版式别名行 BS-128 → BS-089（合并版的 BS-128 是它自己的别名，见第 2 次出现）'),
    ('soe', IS, '*2.少数股东损益', 1): (
        'code_only', 'IS-049', 'IS-026', '两边都无公式，只是编码不同：单体版的 IS-026 是「其中：利息费用」，合并版的 IS-049 是「*2.少数股东损益」'),
    ('soe', IS, '*2.少数股东损益', 2): (
        'only_consolidated', None, 'IS-049', "合并版的版式别名行（值 = ROW('IS-026')）：保留旧编码 IS-049 给按编码取数的地方用；单体版的 IS-049 是「*2.少数股东损益」"),
    ('soe', IS, '*归属于少数股东的综合收益总额', 2): (
        'only_consolidated', None, 'IS-075', "合并版的版式别名行（值 = ROW('IS-033')）：保留旧编码 IS-075 给按编码取数的地方用；单体版的 IS-075 是「*归属于少数股东的综合收益总额」"),
    ('soe', IS, '以摊余成本计量的金融资产终止确认收益', 2): (
        'only_standalone', 'IS-033', None, "单体版的版式别名行（值 = ROW('IS-013')）：保留旧编码 IS-033 给按编码取数的地方用；合并版的 IS-033 是「*归属于少数股东的综合收益总额」"),
    ('soe', IS, '其中：利息费用', 2): (
        'only_standalone', 'IS-026', None, "单体版的版式别名行（值 = ROW('IS-008')）：保留旧编码 IS-026 给按编码取数的地方用；合并版的 IS-026 是「*2.少数股东损益」"),
    ('soe', IS, '其中：对联营企业和合营企业的投资收益', 2): (
        'only_standalone', 'IS-032', None, "单体版的版式别名行（值 = ROW('IS-012')）：保留旧编码 IS-032 给按编码取数的地方用；合并版的 IS-032 是「归属于母公司所有者的综合收益总额」"),
    ('soe', IS, '归属于母公司所有者的综合收益总额', 1): (
        'code_only', 'IS-074', 'IS-032', '两边公式相同（按对齐键比），只是编码不同：单体版的 IS-032 是「其中：对联营企业和合营企业的投资收益」，合并版的 IS-074 是「归属于母公司所有者的综合收益总额」'),
    ('soe', IS, '归属于母公司所有者的综合收益总额', 2): (
        'only_consolidated', None, 'IS-074', "合并版的版式别名行（值 = ROW('IS-032')）：保留旧编码 IS-074 给按编码取数的地方用；单体版的 IS-074 是「归属于母公司所有者的综合收益总额」"),
    ('soe', IS, '财务费用', 2): (
        'only_standalone', 'IS-025', None, "单体版的版式别名行（值 = ROW('IS-007')）：保留旧编码 IS-025 给按编码取数的地方用；合并版的 IS-025 是「（一）归属于母公司所有者的净利润」"),
    ('soe', IS, '（一）归属于母公司所有者的净利润', 1): (
        'only_consolidated', None, 'IS-025', "合并版的版式别名行（值 = ROW('IS-048')）：保留旧编码 IS-025 给按编码取数的地方用；单体版的 IS-025 是「财务费用」"),
    ('listed', BS, '其中：数据资源', 2): (
        'code_only', 'BS-111', 'BS-105', '「其中：数据资源」出现三次（行号 13 / 34 / 36），后两次两套编码不同；均无公式（只列示）'),
    ('listed', BS, '其中：数据资源', 3): (
        'code_only', 'BS-112', 'BS-106', '同上：行号 36 的「其中：数据资源」，单体 BS-112 / 合并 BS-106，均无公式'),
    ('listed', BS, '归属于母公司股东权益合计', 1): (
        'code_only', 'BS-113', 'BS-089', '合并版归母合计用 BS-089（单体版 BS-089 是股东权益合计）；同在行号 85、公式相同'),
    ('listed', BS, '所有者权益合计', 1): (
        'only_standalone', 'BS-091', None, '单体版的版式别名行 BS-091 → BS-089，保留合并版股东权益合计的编码，按 BS-091 取数两边同义'),
    ('listed', BS, '股东（或所有者）权益合计', 1): (
        'code_only', 'BS-089', 'BS-091', '= 归母合计 + 少数股东权益，同在行号 87、语义一致；编码随归母合计各自沿用'),
    ('listed', IS, '其中：归属于母公司股东的净利润（净亏损以“-”号填列）', 2): (
        'only_consolidated', None, 'IS-029', "合并版的版式别名行（值 = ROW('IS-025')）：保留旧编码 IS-029 给按编码取数的地方用；单体版的 IS-029 是「其中：归属于母公司股东的净利润（净亏损以“-”号填列）」"),
    ('listed', IS, '其中：持续经营净利润（净亏损以“-”号填列）', 1): (
        'code_only', 'IS-026', 'IS-057', '两边公式相同（按对齐键比），只是编码不同：单体版没有 IS-057，合并版的 IS-026 是「少数股东损益（净亏损以“-”号填列）」'),
    ('listed', IS, '少数股东损益（净亏损以“-”号填列）', 1): (
        'code_only', 'IS-063', 'IS-026', '两边都无公式，只是编码不同：单体版的 IS-026 是「其中：持续经营净利润（净亏损以“-”号填列）」，合并版没有 IS-063'),
    ('listed', IS, '归属于少数股东的综合收益总额', 2): (
        'only_consolidated', None, 'IS-052', "合并版的版式别名行（值 = ROW('IS-033')）：保留旧编码 IS-052 给按编码取数的地方用；单体版的 IS-052 是「归属于少数股东的综合收益总额」"),
    ('listed', IS, '归属于母公司股东的其他综合收益的税后净额', 1): (
        'code_only', 'IS-032', 'IS-058', '两边公式相同（按对齐键比），只是编码不同：单体版没有 IS-058，合并版的 IS-032 是「归属于母公司股东的综合收益总额」'),
    ('listed', IS, '归属于母公司股东的综合收益总额', 1): (
        'code_only', 'IS-051', 'IS-032', '两边公式相同（按对齐键比），只是编码不同：单体版的 IS-032 是「归属于母公司股东的其他综合收益的税后净额」，合并版的 IS-051 是「归属于母公司股东的综合收益总额」'),
    ('listed', IS, '归属于母公司股东的综合收益总额', 2): (
        'only_consolidated', None, 'IS-051', "合并版的版式别名行（值 = ROW('IS-032')）：保留旧编码 IS-051 给按编码取数的地方用；单体版的 IS-051 是「归属于母公司股东的综合收益总额」"),
    ('listed', IS, '（一）不能重分类进损益的其他综合收益', 1): (
        'code_only', 'IS-033', 'IS-059', '两边公式相同（按对齐键比），只是编码不同：单体版没有 IS-059，合并版的 IS-033 是「归属于少数股东的综合收益总额」'),
    ('listed', IS, '（一）按经营持续性分类：', 1): (
        'code_only', 'IS-025', 'IS-056', '两边都无公式，只是编码不同：单体版没有 IS-056，合并版的 IS-025 是「其中：归属于母公司股东的净利润（净亏损以“-”号填列）」'),
    ('listed', EQ, '1．本期提取', 1): (
        'code_only', 'EQ-026', 'EQ-027', '两边都无公式，只是编码不同：单体版的 EQ-027 是「2．本期使用（以负号填列）」，合并版的 EQ-026 是「（五）专项储备」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '1．资本公积转增股本（或资本）', 1): (
        'code_only', 'EQ-019', 'EQ-020', '两边都无公式，只是编码不同：单体版的 EQ-020 是「2．盈余公积转增股本（或资本）」，合并版的 EQ-019 是「（四）股东权益内部结转」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '2．本期使用（以负号填列）', 1): (
        'code_only', 'EQ-027', 'EQ-028', '两边都无公式，只是编码不同：单体版的 EQ-028 是「（六）其他」，合并版的 EQ-027 是「1．本期提取」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '2．盈余公积转增股本（或资本）', 1): (
        'code_only', 'EQ-020', 'EQ-021', '两边都无公式，只是编码不同：单体版的 EQ-021 是「3．弥补亏损」，合并版的 EQ-020 是「1．资本公积转增股本（或资本）」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '3．弥补亏损', 1): (
        'code_only', 'EQ-021', 'EQ-022', '两边都无公式，只是编码不同：单体版的 EQ-022 是「4.设定受益计划变动额结转留存收益」，合并版的 EQ-021 是「2．盈余公积转增股本（或资本）」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '4.设定受益计划变动额结转留存收益', 1): (
        'code_only', 'EQ-022', 'EQ-023', '两边都无公式，只是编码不同：单体版的 EQ-023 是「5．其他综合收益结转留存收益」，合并版的 EQ-022 是「3．弥补亏损」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '4．其他', 2): (
        'code_only', 'EQ-035', 'EQ-018', '两边都无公式，只是编码不同：单体版的 EQ-018 是「（四）股东权益内部结转」，合并版没有 EQ-035；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '5．其他综合收益结转留存收益', 1): (
        'code_only', 'EQ-023', 'EQ-024', '两边都无公式，只是编码不同：单体版的 EQ-024 是「6．其他」，合并版的 EQ-023 是「4.设定受益计划变动额结转留存收益」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '6．其他', 1): (
        'code_only', 'EQ-024', 'EQ-025', '两边都无公式，只是编码不同：单体版的 EQ-025 是「（五）专项储备」，合并版的 EQ-024 是「5．其他综合收益结转留存收益」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '同一控制下企业合并', 1): (
        'only_consolidated', None, 'EQ-031', '上市合并版独有的「同一控制下企业合并」行（同一控制下合并追溯调整年初数），单体版没有这一行；两边编码见登记'),
    ('listed', EQ, '四、本年年末余额', 2): (
        'code_only', 'EQ-029', 'EQ-030', '两边公式相同（按对齐键比），只是编码不同：单体版没有 EQ-030，合并版的 EQ-029 是「（六）其他」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '（五）专项储备', 2): (
        'code_only', 'EQ-025', 'EQ-026', '两边公式相同（按对齐键比），只是编码不同：单体版的 EQ-026 是「1．本期提取」，合并版的 EQ-025 是「6．其他」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '（六）其他', 2): (
        'code_only', 'EQ-028', 'EQ-029', '两边公式相同（按对齐键比），只是编码不同：单体版的 EQ-029 是「四、本年年末余额」，合并版的 EQ-028 是「2．本期使用（以负号填列）」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
    ('listed', EQ, '（四）股东权益内部结转', 2): (
        'code_only', 'EQ-018', 'EQ-019', '两边公式相同（按对齐键比），只是编码不同：单体版的 EQ-019 是「1．资本公积转增股本（或资本）」，合并版的 EQ-018 是「4．其他」；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开'),
}
#: 库内按设计不同的公式：（模板对, 报表类型, 规范化行名, 第几次出现）→（单体编码, 合并编码, 单体公式, 合并公式, 原因）
DESIGNED_FORMULA_DIFFS: dict[DiffKey, tuple[str | None, str | None, str | None, str | None, str]] = {
    ('soe', IS, '*归属于少数股东的综合收益总额', 1): (
        'IS-075', 'IS-033', None,
        "ROW('IS-026')+ROW('IS-072')",
        '合并版 = 少数股东损益 + 归属于少数股东的其他综合收益税后净额；单体版没有少数股东（录入行、无公式）'),
    ('soe', IS, '1.归属于母公司所有者的净利润', 1): (
        'IS-048', 'IS-048', "ROW('IS-024')",
        "ROW('IS-024')-ROW('IS-026')",
        '合并版归母净利润 = 净利润 − 少数股东损益；单体版没有少数股东，= 净利润'),
    ('soe', IS, '六、其他综合收益的税后净额', 1): (
        'IS-030', 'IS-030', "ROW('IS-054')",
        "ROW('IS-054')+ROW('IS-072')",
        '合并版 = 归属于母公司的其他综合收益税后净额 + 归属于少数股东的其他综合收益税后净额；单体版只有前一项'),
    ('listed', IS, '五、其他综合收益的税后净额', 1): (
        'IS-030', 'IS-030', "ROW('IS-032')",
        "ROW('IS-058')+ROW('IS-049')",
        '合并版 = 归属于母公司的其他综合收益税后净额 + 归属于少数股东的其他综合收益税后净额；单体版只有前一项'),
    ('listed', IS, '其中：归属于母公司股东的净利润（净亏损以“-”号填列）', 1): (
        'IS-029', 'IS-025', "ROW('IS-024')",
        "ROW('IS-024')-ROW('IS-026')",
        '合并版归母净利润 = 净利润 − 少数股东损益；单体版没有少数股东，= 净利润'),
    ('listed', IS, '归属于少数股东的综合收益总额', 1): (
        'IS-052', 'IS-033', None,
        "ROW('IS-026')+ROW('IS-049')",
        '合并版 = 少数股东损益 + 归属于少数股东的其他综合收益税后净额；单体版没有少数股东（录入行、无公式）'),
    ('listed', EQ, '二、本年年初余额', 1): (
        'EQ-004', 'EQ-004', "ROW('EQ-001') + ROW('EQ-002') + ROW('EQ-003') + ROW('EQ-032')",
        "ROW('EQ-001') + ROW('EQ-002') + ROW('EQ-003') + ROW('EQ-031') + ROW('EQ-032')",
        '上市合并版的本年年初余额多加「同一控制下企业合并」行；单体版没有这一行'),
}
_SEED_LISTED_EQ = "；上市合并版多出「同一控制下企业合并」一行，其后明细行两套沿用的编码错开"
#: 种子结构差异（资产负债表、现金流量表、补充资料、减值准备表、利润表两套编码一致，只有上市所有者权益变动表错位）
SEED_STRUCTURAL_DIFFS: dict[DiffKey, tuple[str, str | None, str | None, str]] = {
    ('listed', EQ, '1．提取盈余公积', 1): (
        'code_only', 'EQ-014', 'EQ-015', '两边都无公式，只是编码不同：单体版的 EQ-015 是「2．提取一般风险准备」，合并版的 EQ-014 是「（三）利润分配」' + _SEED_LISTED_EQ),
    ('listed', EQ, '1．本期提取', 1): (
        'code_only', 'EQ-026', 'EQ-027', '两边都无公式，只是编码不同：单体版的 EQ-027 是「2．本期使用（以负号填列）」，合并版的 EQ-026 是「（五）专项储备」' + _SEED_LISTED_EQ),
    ('listed', EQ, '1．股东投入的普通股', 1): (
        'code_only', 'EQ-009', 'EQ-010', '两边都无公式，只是编码不同：单体版的 EQ-010 是「2.其他权益工具持有者投入资本」，合并版的 EQ-009 是「（二）股东（或所有者）投入和减少资本」' + _SEED_LISTED_EQ),
    ('listed', EQ, '1．资本公积转增股本（或资本）', 1): (
        'code_only', 'EQ-019', 'EQ-020', '两边都无公式，只是编码不同：单体版的 EQ-020 是「2．盈余公积转增股本（或资本）」，合并版的 EQ-019 是「（四）股东权益内部结转」' + _SEED_LISTED_EQ),
    ('listed', EQ, '2.其他权益工具持有者投入资本', 1): (
        'code_only', 'EQ-010', 'EQ-011', '两边都无公式，只是编码不同：单体版的 EQ-011 是「3．股份支付计入股东权益的金额」，合并版的 EQ-010 是「1．股东投入的普通股」' + _SEED_LISTED_EQ),
    ('listed', EQ, '2．提取一般风险准备', 1): (
        'code_only', 'EQ-015', 'EQ-016', '两边都无公式，只是编码不同：单体版的 EQ-016 是「3．对股东（或所有者）的分配」，合并版的 EQ-015 是「1．提取盈余公积」' + _SEED_LISTED_EQ),
    ('listed', EQ, '2．本期使用（以负号填列）', 1): (
        'code_only', 'EQ-027', 'EQ-028', '两边都无公式，只是编码不同：单体版的 EQ-028 是「（六）其他」，合并版的 EQ-027 是「1．本期提取」' + _SEED_LISTED_EQ),
    ('listed', EQ, '2．盈余公积转增股本（或资本）', 1): (
        'code_only', 'EQ-020', 'EQ-021', '两边都无公式，只是编码不同：单体版的 EQ-021 是「3．弥补亏损」，合并版的 EQ-020 是「1．资本公积转增股本（或资本）」' + _SEED_LISTED_EQ),
    ('listed', EQ, '3．对股东（或所有者）的分配', 1): (
        'code_only', 'EQ-016', 'EQ-017', '两边都无公式，只是编码不同：单体版的 EQ-017 是「4．其他」，合并版的 EQ-016 是「2．提取一般风险准备」' + _SEED_LISTED_EQ),
    ('listed', EQ, '3．弥补亏损', 1): (
        'code_only', 'EQ-021', 'EQ-022', '两边都无公式，只是编码不同：单体版的 EQ-022 是「4.设定受益计划变动额结转留存收益」，合并版的 EQ-021 是「2．盈余公积转增股本（或资本）」' + _SEED_LISTED_EQ),
    ('listed', EQ, '3．股份支付计入股东权益的金额', 1): (
        'code_only', 'EQ-011', 'EQ-012', '两边都无公式，只是编码不同：单体版的 EQ-012 是「4．其他」，合并版的 EQ-011 是「2.其他权益工具持有者投入资本」' + _SEED_LISTED_EQ),
    ('listed', EQ, '4.设定受益计划变动额结转留存收益', 1): (
        'code_only', 'EQ-022', 'EQ-023', '两边都无公式，只是编码不同：单体版的 EQ-023 是「5．其他综合收益结转留存收益」，合并版的 EQ-022 是「3．弥补亏损」' + _SEED_LISTED_EQ),
    ('listed', EQ, '4．其他', 1): (
        'code_only', 'EQ-012', 'EQ-013', '两边都无公式，只是编码不同：单体版的 EQ-013 是「（三）利润分配」，合并版的 EQ-012 是「3．股份支付计入股东权益的金额」' + _SEED_LISTED_EQ),
    ('listed', EQ, '4．其他', 2): (
        'code_only', 'EQ-017', 'EQ-018', '两边都无公式，只是编码不同：单体版的 EQ-018 是「（四）股东权益内部结转」，合并版的 EQ-017 是「3．对股东（或所有者）的分配」' + _SEED_LISTED_EQ),
    ('listed', EQ, '5．其他综合收益结转留存收益', 1): (
        'code_only', 'EQ-023', 'EQ-024', '两边都无公式，只是编码不同：单体版的 EQ-024 是「6．其他」，合并版的 EQ-023 是「4.设定受益计划变动额结转留存收益」' + _SEED_LISTED_EQ),
    ('listed', EQ, '6．其他', 1): (
        'code_only', 'EQ-024', 'EQ-025', '两边都无公式，只是编码不同：单体版的 EQ-025 是「（五）专项储备」，合并版的 EQ-024 是「5．其他综合收益结转留存收益」' + _SEED_LISTED_EQ),
    ('listed', EQ, '三、本年增减变动金额（减少以“-”号填列）', 1): (
        'code_only', 'EQ-006', 'EQ-007', '两边都无公式，只是编码不同：单体版的 EQ-007 是「（一）综合收益总额」，合并版的 EQ-006 是「二、本年年初余额」' + _SEED_LISTED_EQ),
    ('listed', EQ, '二、本年年初余额', 1): (
        'code_only', 'EQ-005', 'EQ-006', '两边都无公式，只是编码不同：单体版的 EQ-006 是「三、本年增减变动金额（减少以“-”号填列）」，合并版的 EQ-005 是「其他」' + _SEED_LISTED_EQ),
    ('listed', EQ, '其他', 1): (
        'code_only', 'EQ-004', 'EQ-005', '两边都无公式，只是编码不同：单体版的 EQ-005 是「二、本年年初余额」，合并版的 EQ-004 是「同一控制下企业合并」' + _SEED_LISTED_EQ),
    ('listed', EQ, '同一控制下企业合并', 1): (
        'only_consolidated', None, 'EQ-004', '上市合并版独有的「同一控制下企业合并」行（同一控制下合并追溯调整年初数），单体版没有这一行；两边编码见登记'),
    ('listed', EQ, '四、本年年末余额', 1): (
        'code_only', 'EQ-029', 'EQ-030', '两边都无公式，只是编码不同：单体版没有 EQ-030，合并版的 EQ-029 是「（六）其他」' + _SEED_LISTED_EQ),
    ('listed', EQ, '（三）利润分配', 1): (
        'code_only', 'EQ-013', 'EQ-014', '两边都无公式，只是编码不同：单体版的 EQ-014 是「1．提取盈余公积」，合并版的 EQ-013 是「4．其他」' + _SEED_LISTED_EQ),
    ('listed', EQ, '（二）股东（或所有者）投入和减少资本', 1): (
        'code_only', 'EQ-008', 'EQ-009', '两边都无公式，只是编码不同：单体版的 EQ-009 是「1．股东投入的普通股」，合并版的 EQ-008 是「（一）综合收益总额」' + _SEED_LISTED_EQ),
    ('listed', EQ, '（五）专项储备', 1): (
        'code_only', 'EQ-025', 'EQ-026', '两边都无公式，只是编码不同：单体版的 EQ-026 是「1．本期提取」，合并版的 EQ-025 是「6．其他」' + _SEED_LISTED_EQ),
    ('listed', EQ, '（六）其他', 1): (
        'code_only', 'EQ-028', 'EQ-029', '两边都无公式，只是编码不同：单体版的 EQ-029 是「四、本年年末余额」，合并版的 EQ-028 是「2．本期使用（以负号填列）」' + _SEED_LISTED_EQ),
    ('listed', EQ, '（四）股东权益内部结转', 1): (
        'code_only', 'EQ-018', 'EQ-019', '两边都无公式，只是编码不同：单体版的 EQ-019 是「1．资本公积转增股本（或资本）」，合并版的 EQ-018 是「4．其他」' + _SEED_LISTED_EQ),
}
#: 种子按设计不同的公式（编码是种子的编码，与库内不同）
SEED_DESIGNED_FORMULA_DIFFS: dict[DiffKey, tuple[str | None, str | None, str | None, str | None, str]] = {
    ('soe', IS, '*归属于少数股东的综合收益总额', 1): (
        'IS-075', 'IS-075', None,
        "ROW('IS-049')+ROW('IS-072')",
        '合并版 = 少数股东损益 + 归属于少数股东的其他综合收益税后净额；单体版没有少数股东（录入行、无公式）'),
    ('soe', IS, '1.归属于母公司所有者的净利润', 1): (
        'IS-048', 'IS-048', "ROW('IS-046')",
        "ROW('IS-046')-ROW('IS-049')",
        '合并版归母净利润 = 净利润 − 少数股东损益；单体版没有少数股东，= 净利润'),
    ('soe', IS, '六、其他综合收益的税后净额', 1): (
        'IS-053', 'IS-053', "ROW('IS-054')",
        "ROW('IS-054')+ROW('IS-072')",
        '合并版 = 归属于母公司的其他综合收益税后净额 + 归属于少数股东的其他综合收益税后净额；单体版只有前一项'),
    ('listed', IS, '五、其他综合收益的税后净额', 1): (
        'IS-031', 'IS-031', "ROW('IS-032')",
        "ROW('IS-032')+ROW('IS-049')",
        '合并版 = 归属于母公司的其他综合收益税后净额 + 归属于少数股东的其他综合收益税后净额；单体版只有前一项'),
    ('listed', IS, '其中：归属于母公司股东的净利润（净亏损以“-”号填列）', 1): (
        'IS-029', 'IS-029', "ROW('IS-024')",
        "ROW('IS-024')-ROW('IS-030')",
        '合并版归母净利润 = 净利润 − 少数股东损益；单体版没有少数股东，= 净利润'),
    ('listed', IS, '归属于少数股东的综合收益总额', 1): (
        'IS-052', 'IS-052', None,
        "ROW('IS-030')+ROW('IS-049')",
        '合并版 = 少数股东损益 + 归属于少数股东的其他综合收益税后净额；单体版没有少数股东（录入行、无公式）'),
    ('listed', EQ, '（一）综合收益总额', 1): (
        'EQ-007', 'EQ-008', "SUM_ROW('EQ-001','EQ-006')",
        "SUM_ROW('EQ-001','EQ-007')",
        '种子这一行写成 SUM_ROW（把上年年末余额到本年增减变动金额都加进来，本身不对，库内版式归一后两套都已改为无公式）；'
        '两边只差合并版多出的「同一控制下企业合并」行落在区间里'),
}


@dataclass(frozen=True)
class PairDiff:
    pair: str
    report_type: str
    kind: str
    name: str
    occ: int
    s_code: str | None
    c_code: str | None
    s_formula: str | None
    c_formula: str | None
    #: 合并版公式引用到的行名（ROW 按编码；SUM_ROW 取编码落在区间内的行），只对 kind = formula 填
    c_ref_names: tuple[str, ...] = ()

    @property
    def key(self) -> DiffKey:
        return (self.pair, self.report_type, self.name, self.occ)

    def describe(self) -> str:
        return (f"{self.pair} {RT_LABELS.get(self.report_type, self.report_type)}「{self.name}」第 {self.occ} 次出现 "
                f"[{self.kind}] 单体 {self.s_code} {self.s_formula!r} ‖ 合并 {self.c_code} {self.c_formula!r}")


def norm_name(name: str | None) -> str:
    return re.sub(r"\s+", "", name or "").replace(":", "：")


def compact(formula: str | None) -> str | None:
    """去空白；无公式 ⇒ None。"""
    return re.sub(r"\s+", "", formula or "") or None


def align(rows: list[DefRow]) -> tuple[dict[Key, DefRow], dict[str, Key]]:
    """（对齐键 → 行, 编码 → 对齐键）；同一张报表里的同名行按行号先后编第 1、2、3 次出现。"""
    seen: Counter[tuple[str, str]] = Counter()
    by_key: dict[Key, DefRow] = {}
    key_of_code: dict[str, Key] = {}
    for row in sorted(rows, key=lambda r: (r.report_type, r.row_number, r.row_code)):
        name = norm_name(row.row_name)
        seen[(row.report_type, name)] += 1
        key = (row.report_type, name, seen[(row.report_type, name)])
        by_key[key] = row
        key_of_code[row.row_code] = key
    return by_key, key_of_code


def semantic(formula: str | None, key_of_code: dict[str, Key]) -> str | None:
    """去空白、ROW 引用换成对齐键（含报表类型）后的公式；无公式 ⇒ None。"""
    if compact(formula) is None:
        return None

    def ref(match: re.Match[str]) -> str:
        key = key_of_code.get(match.group(1))
        return f"ROW<{key[0]}|{key[1]}#{key[2]}>" if key else f"ROW<?{match.group(1)}>"

    return compact(ROW_REF.sub(ref, formula or ""))


def referenced_names(formula: str | None, rows_by_code: dict[str, DefRow]) -> tuple[str, ...]:
    """公式引用的行名：``ROW`` 按编码；``SUM_ROW`` 与报表引擎同口径，取编码落在 [起, 止] 内的行。"""
    names = [norm_name(rows_by_code[c].row_name) for c in ROW_REF.findall(formula or "") if c in rows_by_code]
    for start, end in SUM_ROW_REF.findall(formula or ""):
        names += [norm_name(r.row_name) for code, r in sorted(rows_by_code.items()) if start <= code <= end]
    return tuple(names)


def pair_diffs(pair: str, single: list[DefRow], consol: list[DefRow],
               report_types: tuple[str, ...] = REPORT_TYPES) -> tuple[list[PairDiff], dict[str, int]]:
    """（差异清单, {报表类型: 两边都带公式的对齐行数}）。

    ``single`` / ``consol`` 传整套模板（全部报表）：跨报表的 ROW 引用要按被引用表的对齐键比；只比 ``report_types``。
    差异按报表、两边较小的行号排序。
    """
    s_rows, s_keys = align(single)
    c_rows, c_keys = align(consol)
    c_by_code = {r.row_code: r for r in consol}
    order = {rt: i for i, rt in enumerate(REPORT_TYPES)}
    compared = {rt: 0 for rt in report_types}
    diffs: list[PairDiff] = []
    keys = [k for k in set(s_rows) | set(c_rows) if k[0] in compared]
    for key in sorted(keys, key=lambda k: (order.get(k[0], len(order)),
                                           min(r.row_number for r in (s_rows.get(k), c_rows.get(k)) if r), k)):
        s, c = s_rows.get(key), c_rows.get(key)
        fields = dict(pair=pair, report_type=key[0], name=key[1], occ=key[2], s_code=s and s.row_code,
                      c_code=c and c.row_code, s_formula=s and s.formula, c_formula=c and c.formula)
        if s is None or c is None:
            diffs.append(PairDiff(kind="only_consolidated" if s is None else "only_standalone", **fields))
            continue
        fs, fc = semantic(s.formula, s_keys), semantic(c.formula, c_keys)
        compared[key[0]] += bool(fs and fc)
        if fs != fc:
            diffs.append(PairDiff(kind="formula", c_ref_names=referenced_names(c.formula, c_by_code), **fields))
        elif s.row_code != c.row_code:
            diffs.append(PairDiff(kind="code_only", **fields))
    return diffs, compared


def registry_problems(diffs: list[PairDiff], structural: dict, designed: dict | None = None) -> list[str]:
    """公式不一致（未登记 / 与登记不符 / 合并版没有引用少数股东或同一控制行）+ 结构差异未登记 / 与登记不符
    + 登记了却已不成立（两张登记表的过期豁免）。"""
    designed = designed or {}
    problems: list[str] = []
    formula_now = {d.key: d for d in diffs if d.kind == "formula"}
    for key, d in formula_now.items():
        entry = designed.get(key)
        if entry is None:
            problems.append(f"公式不一致：{d.describe()}")
            continue
        s_code, c_code, s_formula, c_formula = entry[:4]
        if (s_code, c_code, compact(s_formula), compact(c_formula)) != (
                d.s_code, d.c_code, compact(d.s_formula), compact(d.c_formula)):
            problems.append(f"按设计不同的公式与登记不符：登记 单体 {s_code} {s_formula!r} ‖ 合并 {c_code} {c_formula!r}，"
                            f"现为 {d.describe()} —— 改了公式要重新裁决")
        elif not any(DESIGN_REF_NAME.search(n) for n in d.c_ref_names):
            problems.append(f"登记为按设计不同，但合并版公式没有引用少数股东 / 同一控制下企业合并行：{d.describe()}"
                            " —— 普通公式漂移不能豁免")
    current = {d.key: d for d in diffs if d.kind in STRUCTURAL_KINDS}
    for key, d in current.items():
        entry = structural.get(key)
        if entry is None:
            problems.append(f"未登记的结构差异：{d.describe()} —— 确属结构差异就写进 STRUCTURAL_DIFFS 并写原因")
        elif tuple(entry[:3]) != (d.kind, d.s_code, d.c_code):
            problems.append(f"结构差异与登记不符：登记 {tuple(entry[:3])}，现为 {(d.kind, d.s_code, d.c_code)}"
                            f"（{d.describe()}）")
    for key in sorted(set(structural) - set(current), key=str):
        problems.append(f"过期豁免：{key} 登记为 {tuple(structural[key][:3])}，现已不是结构差异 —— 从 STRUCTURAL_DIFFS 删除")
    for key in sorted(set(designed) - set(formula_now), key=str):
        problems.append(f"过期豁免：{key} 登记为按设计不同的公式，现两边已一致（或该行已不在）—— 从 DESIGNED_FORMULA_DIFFS 删除")
    return problems


def scan(defs: dict[str, list[DefRow]], pairs: tuple[str, ...] = tuple(PAIRS),
         report_types: tuple[str, ...] = REPORT_TYPES):
    """（差异清单, {(模板对, 报表类型): 两边都带公式的对齐行数}, {(模板对, 报表类型): (单体行数, 合并行数)}）。"""
    diffs: list[PairDiff] = []
    compared: dict[tuple[str, str], int] = {}
    rows: dict[tuple[str, str], tuple[int, int]] = {}
    for pair in pairs:
        single_std, consol_std = PAIRS[pair]
        single, consol = defs.get(single_std, []), defs.get(consol_std, [])
        found, counts = pair_diffs(pair, single, consol, report_types)
        diffs += found
        for rt in report_types:
            compared[(pair, rt)] = counts[rt]
            rows[(pair, rt)] = (sum(r.report_type == rt for r in single), sum(r.report_type == rt for r in consol))
    return diffs, compared, rows


def coverage_problems(compared: dict, rows: dict, source: str,
                      absent: dict[tuple[str, str], str] = ABSENT_REPORT_TYPES) -> list[str]:
    """读取空转（行数或两边都带公式的对齐行数低于下限）+ 登记为两套都没有的报表却出现了行。"""
    problems: list[str] = []
    floor = MIN_COMPARED_FORMULAS[source]
    for (pair, rt), (n_single, n_consol) in sorted(rows.items()):
        where = f"{pair} {RT_LABELS.get(rt, rt)}"
        if (pair, rt) in absent:
            if n_single or n_consol:
                problems.append(f"{where} 登记为两套都没有，现有 单体 {n_single} 行 / 合并 {n_consol} 行 —— "
                                "从 ABSENT_REPORT_TYPES 删除并纳入比较")
            continue
        if min(n_single, n_consol) < MIN_ROWS or compared[(pair, rt)] < floor[rt]:
            problems.append(f"{where} 读取空转：单体 {n_single} 行 / 合并 {n_consol} 行，两边都带公式的对齐行 "
                            f"{compared[(pair, rt)]}（下限 {MIN_ROWS} 行 / {floor[rt]} 条）")
    return problems


# ─── 判据自检（合成样本）────────────────────────────────────────────────────────────────


def _rows(report_type: str, *specs: tuple[str, int, str, str | None]) -> list[DefRow]:
    return [DefRow(report_type, code, number, name, False, formula) for code, number, name, formula in specs]


def _bs(*specs: tuple[str, int, str, str | None]) -> list[DefRow]:
    return _rows(BS, *specs)


SINGLE = _bs(("BS-001", 1, "货币资金", "TB('1001','期末余额')"),
             ("BS-002", 2, "投资性房地产", "TB('1521','期末余额')-TB('1525','期末余额')"),
             ("BS-003", 3, "其中：数据资源", None), ("BS-004", 4, "其中：数据资源", None),
             ("BS-005", 5, "资产总计", "ROW('BS-001')+ROW('BS-002')"),
             ("BS-010", 6, "非流动资产合计", "ROW('BS-004')"),
             ("BS-006", 7, "所有者权益合计", "ROW('BS-005')"))
CONSOL = _bs(("BS-001", 1, "货币资金", "TB('1001', '期末余额')"),
             ("BS-002", 2, "投资性房地产", "TB('1521','期末余额')"),
             ("BS-003", 3, "其中：数据资源", None), ("BS-009", 4, "其中：数据资源", None),
             ("BS-007", 5, "资产 总计", "ROW('BS-001') + ROW('BS-002')"),
             ("BS-010", 6, "非流动资产合计", "ROW('BS-009')"),
             ("BS-008", 8, "归属于母公司所有者权益合计", "ROW('BS-007')"))


def test_scanner_classifies_each_difference_kind():
    """只差空白 / ROW 引用编码不同但指向同名行 ⇒ 一致；公式漂移、编码不同、只在一边有 ⇒ 各报一条。"""
    diffs, compared = pair_diffs("t", SINGLE, CONSOL)
    assert [(d.kind, d.name, d.occ, d.s_code, d.c_code) for d in diffs] == [
        ("formula", "投资性房地产", 1, "BS-002", "BS-002"),
        ("code_only", "其中：数据资源", 2, "BS-004", "BS-009"),
        ("code_only", "资产总计", 1, "BS-005", "BS-007"),
        ("only_standalone", "所有者权益合计", 1, "BS-006", None),
        ("only_consolidated", "归属于母公司所有者权益合计", 1, None, "BS-008"),
    ]
    assert {d.report_type for d in diffs} == {BS}
    assert compared == {**dict.fromkeys(REPORT_TYPES, 0), BS: 4}, "自检样本空转：两边都带公式的对齐行没数到"


#: 跨报表引用：权益变动表的综合收益总额引用利润表同名行；合并版利润表编码不同、但指向同名行
X_SINGLE = [*_rows(IS, ("IS-031", 31, "七、综合收益总额", "ROW('IS-024')"), ("IS-024", 24, "五、净利润", None)),
            *_rows(EQ, ("EQ-006", 7, "（一）综合收益总额", "ROW('IS-031')"),
                   ("EQ-007", 8, "（二）所有者投入", "ROW('IS-024')"))]
X_CONSOL = [*_rows(IS, ("IS-073", 31, "七、综合收益总额", "ROW('IS-024')"), ("IS-024", 24, "五、净利润", None),
                   ("IS-031", 40, "其他行", None)),
            *_rows(EQ, ("EQ-006", 7, "（一）综合收益总额", "ROW('IS-073')"),
                   ("EQ-007", 8, "（二）所有者投入", "ROW('IS-031')"))]


def test_scanner_resolves_row_refs_across_report_types():
    """EQ 引用 IS：编码不同但指向同名行 ⇒ 一致；同编码却指向不同名的行 ⇒ 公式不一致。只比传入的报表。"""
    diffs, compared = pair_diffs("t", X_SINGLE, X_CONSOL, (EQ,))
    assert [(d.kind, d.report_type, d.name) for d in diffs] == [("formula", EQ, "（二）所有者投入")]
    assert compared == {EQ: 2}
    # 利润表本身：IS-031 编码不同（code_only）+ 合并版多一行
    is_diffs, _ = pair_diffs("t", X_SINGLE, X_CONSOL, (IS,))
    assert [(d.kind, d.name) for d in is_diffs] == [("code_only", "七、综合收益总额"), ("only_consolidated", "其他行")]


def test_registry_problems_report_drift_unregistered_mismatched_and_stale():
    diffs, _ = pair_diffs("t", SINGLE, CONSOL)
    registry = {("t", BS, "其中：数据资源", 2): ("code_only", "BS-004", "BS-009", "合成：登记正确"),
                ("t", BS, "资产总计", 1): ("code_only", "BS-005", "BS-099", "合成：合并编码登记错"),
                ("t", BS, "所有者权益合计", 1): ("only_standalone", "BS-006", None, "合成：登记正确"),
                ("t", BS, "已删除的行", 1): ("only_consolidated", None, "BS-777", "合成：过期")}
    problems = registry_problems(diffs, registry)
    assert [p.split("：")[0] for p in problems] == ["公式不一致", "结构差异与登记不符", "未登记的结构差异", "过期豁免"]
    assert "投资性房地产" in problems[0] and "BS-099" in problems[1] and "归属于母公司" in problems[2]
    assert "已删除的行" in problems[3] and "从 STRUCTURAL_DIFFS 删除" in problems[3]
    # 公式漂移不能靠结构登记表豁免
    drift_registered = {**registry, ("t", BS, "投资性房地产", 1): ("formula", "BS-002", "BS-002", "合成：想豁免公式")}
    assert any(p.startswith("公式不一致") for p in registry_problems(diffs, drift_registered))


#: 按设计不同：合并版归母净利润 = 净利润 − 少数股东损益（引用了少数股东行）
D_SINGLE = _rows(IS, ("IS-024", 24, "五、净利润", "ROW('IS-001')"), ("IS-048", 48, "1.归属于母公司所有者的净利润", "ROW('IS-024')"),
                 ("IS-001", 1, "一、营业收入", None), ("IS-002", 2, "二、营业成本", "TB('6401','本期发生额')"))
D_CONSOL = _rows(IS, ("IS-024", 24, "五、净利润", "ROW('IS-001')"), ("IS-026", 49, "*2.少数股东损益", None),
                 ("IS-048", 48, "1.归属于母公司所有者的净利润", "ROW('IS-024')-ROW('IS-026')"),
                 ("IS-001", 1, "一、营业收入", None), ("IS-002", 2, "二、营业成本", "TB('6401','本期发生额')*1"))
D_KEY = ("t", IS, "1.归属于母公司所有者的净利润", 1)
D_ENTRY = ("IS-048", "IS-048", "ROW('IS-024')", "ROW('IS-024') - ROW('IS-026')", "合成：少数股东拆分，登记正确（空白不同）")


def test_designed_formula_registry_semantics():
    """登记正确 ⇒ 豁免；改了任一边公式 ⇒ 与登记不符；没引用少数股东行的漂移登记了也红；两边一致后 ⇒ 过期豁免。"""
    diffs, _ = pair_diffs("t", D_SINGLE, D_CONSOL, (IS,))
    struct = {("t", IS, "*2.少数股东损益", 1): ("only_consolidated", None, "IS-026", "合成：合并版独有的少数股东损益")}
    assert {d.key for d in diffs if d.kind == "formula"} == {D_KEY, ("t", IS, "二、营业成本", 1)}
    ok = registry_problems(diffs, struct, {D_KEY: D_ENTRY})
    assert len(ok) == 1 and ok[0].startswith("公式不一致") and "二、营业成本" in ok[0]
    # 改了合并版公式 ⇒ 与登记不符（登记的公式必须与现行一致）
    drifted = [replace(r, formula="ROW('IS-024')-ROW('IS-026')-ROW('IS-001')") if r.row_code == "IS-048" else r
               for r in D_CONSOL]
    mism = registry_problems(pair_diffs("t", D_SINGLE, drifted, (IS,))[0], struct, {D_KEY: D_ENTRY})
    assert any(p.startswith("按设计不同的公式与登记不符") for p in mism)
    # 普通漂移（没引用少数股东 / 同一控制行）登记成设计差异也红
    cost_key = ("t", IS, "二、营业成本", 1)
    fake = {D_KEY: D_ENTRY, cost_key: ("IS-002", "IS-002", "TB('6401','本期发生额')", "TB('6401','本期发生额')*1", "合成：想豁免")}
    assert any(p.startswith("登记为按设计不同，但合并版公式没有引用") and "二、营业成本" in p
               for p in registry_problems(diffs, struct, fake))
    # 两边改成一致 ⇒ 过期豁免
    fixed = [replace(r, formula="ROW('IS-024')") if r.row_code == "IS-048" else r for r in D_CONSOL]
    stale = registry_problems(pair_diffs("t", D_SINGLE, fixed, (IS,))[0], struct, {D_KEY: D_ENTRY})
    assert any(p.startswith("过期豁免") and "DESIGNED_FORMULA_DIFFS" in p for p in stale)


def test_coverage_problems_flag_idle_reads_and_stale_absence():
    rows = {("soe", BS): (100, 100), ("soe", IMP): (0, 0), ("listed", IMP): (3, 0)}
    compared = {("soe", BS): 10, ("soe", IMP): 0, ("listed", IMP): 0}
    problems = coverage_problems(compared, rows, "live")
    assert any("soe 资产负债表 读取空转" in p for p in problems), problems
    assert any("soe 减值准备表 读取空转" in p for p in problems), problems
    assert any("listed 减值准备表 登记为两套都没有" in p for p in problems), problems
    assert coverage_problems({("listed", IMP): 0}, {("listed", IMP): (0, 0)}, "live") == []


REGISTRIES = {"STRUCTURAL_DIFFS": STRUCTURAL_DIFFS, "SEED_STRUCTURAL_DIFFS": SEED_STRUCTURAL_DIFFS,
              "DESIGNED_FORMULA_DIFFS": DESIGNED_FORMULA_DIFFS, "SEED_DESIGNED_FORMULA_DIFFS": SEED_DESIGNED_FORMULA_DIFFS}


@pytest.mark.parametrize("name", list(REGISTRIES))
def test_registries_are_well_formed(name):
    designed = "DESIGNED" in name
    for (pair, rt, row_name, occ), entry in REGISTRIES[name].items():
        where = f"{name} {pair} {rt}「{row_name}」第 {occ} 次"
        assert pair in PAIRS and rt in REPORT_TYPES and occ >= 1, where
        assert row_name == norm_name(row_name), f"{where}：行名要写规范化后的形式"
        assert len(entry[-1].strip()) >= 10, f"{where}：原因太短"
        if designed:
            s_code, c_code, s_formula, c_formula, _reason = entry
            assert s_code and c_code and compact(s_formula) != compact(c_formula), where
            assert DESIGN_REF_NAME.search(_reason), f"{where}：原因要写明是少数股东拆分还是同一控制下企业合并"
            continue
        kind, s_code, c_code, _reason = entry
        assert kind in STRUCTURAL_KINDS, where
        assert (s_code is None) == (kind == "only_consolidated"), where
        assert (c_code is None) == (kind == "only_standalone"), where
        assert kind != "code_only" or s_code != c_code, f"{where}：code_only 两边编码应不同"


# ─── 种子（非 PG）───────────────────────────────────────────────────────────────────


def test_seed_template_pairs_match_except_registered(request):
    diffs, compared, rows = scan(seed_definitions())
    request.node.user_properties.append(("seed_compared_formulas", str(sorted(compared.items()))))
    assert coverage_problems(compared, rows, "seed") == []
    assert registry_problems(diffs, SEED_STRUCTURAL_DIFFS, SEED_DESIGNED_FORMULA_DIFFS) == []


# ─── 库内（真 PG，回滚事务内只读）────────────────────────────────────────────────────

_ROWS_SQL = text(
    "SELECT applicable_standard, report_type::text, row_code, row_number, row_name, is_total_row, formula, "
    "coalesce(formula_source, '') FROM report_config WHERE is_deleted = false AND report_type::text = ANY(:rts) "
    "AND applicable_standard = ANY(:stds)")


def _skip_or_fail(reason: str) -> None:
    """数据前提不满足：``GT_REQUIRE_PG=1`` 时失败，否则跳过（与 ``require_snapshot`` 同口径）。"""
    if pg_required():
        pytest.fail(reason, pytrace=False)
    pytest.skip(reason)


async def _live(db) -> tuple[dict[str, list[DefRow]], dict[str, int]]:
    """（准则 → 6 张报表的行, 准则 → 版式别名行数）；四套全局模板缺任一套 ⇒ 跳过（只跑过迁移的一次性库没有模板行）。"""
    defs: dict[str, list[DefRow]] = {}
    aliases: Counter[str] = Counter()
    stds = [std for pair in PAIRS.values() for std in pair]
    params = {"stds": stds, "rts": list(REPORT_TYPES)}
    for std, rt, code, number, name, total, formula, source in (await db.execute(_ROWS_SQL, params)).all():
        defs.setdefault(std, []).append(DefRow(rt, code, int(number or 0), name or "", total is True, formula))
        aliases[std] += source == LAYOUT_ALIAS_SOURCE
    counts = {std: sum(r.report_type == BS for r in defs.get(std, [])) for std in stds}
    if not all(counts.values()):
        database = (await db.execute(text("SELECT current_database()"))).scalar_one()
        _skip_or_fail(f"库 {database} 缺全局资产负债表模板行 {counts}：本守卫按库内真实模板判定")
    return defs, {std: aliases[std] for std in stds}


def _of_pair(registry: dict, pair: str) -> dict:
    """只扫一对模板时，登记表也只取这一对（否则另一对的登记全会被判成过期豁免）。"""
    return {k: v for k, v in registry.items() if k[0] == pair}


def _formula_problems(problems: list[str]) -> list[str]:
    return [p for p in problems if p.startswith(("公式不一致", "按设计不同", "登记为按设计不同"))
            or (p.startswith("过期豁免") and "DESIGNED_FORMULA_DIFFS" in p)]


@pytest.mark.pg_only
async def test_live_same_name_rows_have_same_formula(pg_tx, request):
    defs, aliases = await _live(pg_tx)
    diffs, compared, rows = scan(defs)
    request.node.user_properties.extend([("compared_formulas", str(sorted(compared.items()))), ("alias_rows", str(aliases))])
    assert coverage_problems(compared, rows, "live") == []
    assert _formula_problems(registry_problems(diffs, STRUCTURAL_DIFFS, DESIGNED_FORMULA_DIFFS)) == []


@pytest.mark.pg_only
async def test_live_structural_differences_are_registered(pg_tx, request):
    defs, aliases = await _live(pg_tx)
    if not all(aliases.values()):
        database = (await pg_tx.execute(text("SELECT current_database()"))).scalar_one()
        _skip_or_fail(f"结构登记表按版式归一后的模板冻结，库 {database} 版式别名行 {aliases}"
                      "（早于版式归一的快照库 / 种子初装的库）")
    diffs, _, _ = scan(defs)
    request.node.user_properties.append(("structural", str(sorted(d.key for d in diffs if d.kind != "formula"))))
    problems = registry_problems(diffs, STRUCTURAL_DIFFS, DESIGNED_FORMULA_DIFFS)
    assert [p for p in problems if p not in _formula_problems(problems)] == []


#: （报表类型, 行名, 注入合并版的公式）：投资性房地产 = 6.3 修复前；补充资料 / 权益变动表 = 本轮修复的同类行
INJECTIONS = [(BS, "投资性房地产", "TB('1521','期末余额')"),
              (CFSS, "现金的期末余额", "TB('1001','期末余额')"),
              (EQ, "（一）综合收益总额", "ROW('IS-024')")]


@pytest.mark.pg_only
@pytest.mark.parametrize("pair", list(PAIRS))
@pytest.mark.parametrize("target", INJECTIONS, ids=[t[0] for t in INJECTIONS])
async def test_live_injected_formula_drift_is_caught(pg_tx, pair, target):
    """内存里改合并版一行公式：公式差异恰好多出这一条，且判为「公式不一致」（读取 + 判据不空转）。"""
    report_type, name, injected = target
    defs, _ = await _live(pg_tx)
    consol_std = PAIRS[pair][1]
    targets = [r for r in defs[consol_std] if r.report_type == report_type and norm_name(r.row_name) == name]
    assert len(targets) == 1, f"{consol_std} {RT_LABELS[report_type]}「{name}」应恰好一行：{targets}"
    mutated = {**defs, consol_std: [replace(r, formula=injected) if r is targets[0] else r for r in defs[consol_std]]}

    def formula_diffs(source: dict[str, list[DefRow]]) -> set[tuple]:
        return {(*d.key, d.c_formula) for d in scan(source, (pair,))[0] if d.kind == "formula"}

    key = (pair, report_type, name, 1)
    before, after = formula_diffs(defs), formula_diffs(mutated)
    assert after == {t for t in before if t[:4] != key} | {(*key, injected)}
    problems = registry_problems(scan(mutated, (pair,))[0], _of_pair(STRUCTURAL_DIFFS, pair),
                                 _of_pair(DESIGNED_FORMULA_DIFFS, pair))
    assert [p for p in problems if not (p.startswith("公式不一致") and f"「{name}」" in p)] == []
    assert any(p.startswith("公式不一致") and f"「{name}」" in p for p in problems), problems


#: 每对模板一条按设计不同的行：（行名, 改成与单体相同的公式, 改成另一个仍引用少数股东行的公式）
DESIGNED_PROBES = {"soe": ("1.归属于母公司所有者的净利润", "ROW('IS-024')", "ROW('IS-024')-ROW('IS-026')-ROW('IS-030')"),
                   "listed": ("其中：归属于母公司股东的净利润（净亏损以“-”号填列）", "ROW('IS-024')",
                              "ROW('IS-024')-ROW('IS-026')-ROW('IS-030')")}


@pytest.mark.pg_only
@pytest.mark.parametrize("pair", list(PAIRS))
async def test_live_designed_and_stale_registrations_are_caught(pg_tx, pair):
    """按设计差异改公式 ⇒ 与登记不符；改成与单体一致 ⇒ 过期豁免；给没有差异的行加两种登记 ⇒ 两条过期豁免。"""
    defs, _ = await _live(pg_tx)
    consol_std = PAIRS[pair][1]
    name, same_as_single, other = DESIGNED_PROBES[pair]
    key = (pair, IS, name, 1)
    assert key in DESIGNED_FORMULA_DIFFS
    target = align(defs[consol_std])[0][(IS, name, 1)]  # 上市合并版同名行还有一个版式别名行（第 2 次出现）
    structural, designed = _of_pair(STRUCTURAL_DIFFS, pair), _of_pair(DESIGNED_FORMULA_DIFFS, pair)

    def problems_with(formula: str | None, extra_structural=None, extra_designed=None) -> list[str]:
        mutated = {**defs, consol_std: [replace(r, formula=formula) if r is target else r for r in defs[consol_std]]}
        return registry_problems(scan(mutated, (pair,))[0], {**structural, **(extra_structural or {})},
                                 {**designed, **(extra_designed or {})})

    assert problems_with(target.formula) == []
    mismatch = problems_with(other)
    assert len(mismatch) == 1 and mismatch[0].startswith("按设计不同的公式与登记不符") and name in mismatch[0], mismatch
    # 改成与单体一致 ⇒ 过期豁免（上市两边编码不同，还会多报一条「未登记的结构差异」，同样只涉及这一行）
    stale_designed = problems_with(same_as_single)
    assert any(p.startswith("过期豁免") and "DESIGNED_FORMULA_DIFFS" in p for p in stale_designed), stale_designed
    assert all(name in p for p in stale_designed), stale_designed
    fake = (pair, CFSS, "现金的期末余额", 1)
    stale = problems_with(target.formula, {fake: ("code_only", "CFSS-026", "CFSS-099", "合成：过期结构豁免")},
                          {fake: ("CFSS-026", "CFSS-026", None, "ROW('IS-026')", "合成：过期设计豁免")})
    assert len(stale) == 2 and all(p.startswith("过期豁免") and "现金的期末余额" in p for p in stale), stale
