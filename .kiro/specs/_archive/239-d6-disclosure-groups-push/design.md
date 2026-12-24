# d6-disclosure-groups-push 设计

## 1. 总体

沿用 D1 披露推送的链路，规模缩到一条规则：

规则 `D6.disc.listed.groups`（stage=source，policy=editable）→ `tier_a` 按 `source.name == "d6_disclosure"` 分派 → 新模块 `formula_hub/d6_disclosure_extract.py` 取数 → 写底稿键 `D6-note-listed-section4-groups` → 页面既有的离屏 / Tab 同步把它带进附注（本规格不动附注侧）。

## 2. 取数口径

来源键 `D6-8-groups`：`[{groupId, groupName, rows:[{segmentKey, agingBand, bookBalance|auditedBalance, expectedProvision, lossRate, archived?}]}]`。

输出行（与 `GroupedDetail` 一致）：`groupName`、`rows[{rowId, label=账龄段, balance, provision, lossRate}]`。

- 账龄段标签取 `agingBand`（与页面 `fillGroupAgingBands` 的段标签同源，行匹配键 = `(groupName, label)`）；`archived` 行不出。
- 空组合（无非零行）不出；来源整体为空返回「D6-8 没有账龄组合行」，规则 skip。

## 3. 单键混合列的三态处理（核心设计点）

`D6-note-listed-section4-groups` 一个键里既有期末段（推送拥有）又有上年段（手录）。直接整串比较会让「只改了上年列」被判成人工改动，从此挡住期末段推送。做法：**比较投影，写入合并。**

- 比较值 / 上次推送值 = 只含期末段列 `{groupName, label, balance, provision, lossRate}` 的规范串（`canonical_current` 对该键先投影再规范化）。
- `apply`：按 `(groupName, label)` 把期末段列写进现有行，保留 `rowId` 与上年列；现有而来源没有的行与组合不动；来源有而现有没有的行追加（新 `rowId` = 确定性哈希，避免每次推送换 id）。
- 用户改了期末段列 ⇒ 投影不等于上次推送 ⇒ `keep_manual`（既有三态，不改 policy.py）。

## 4. 前置核实（实现第一步，结论写回本节）

`useD6Disclosure` 载入时 `lossRate: parseNum(r.lossRate) * 100`，而 `persistGroupedDetails` 写回的是已 ×100 的值，读写不对称，疑似每次重载放大 100 倍。先用夹具复现：

- 若复现：属既有缺陷，按「复现 → 修主代码 → 防御测试」先修，再定推送里损失率存分数还是百分数；
- 若不复现（别处已折算）：以实测口径为准。

推送值必须与页面载入口径一致，所以此项决定 `lossRate` 的存储单位，不能先写后看。

## 5. 改动面

- 新增 `backend/app/services/formula_hub/d6_disclosure_extract.py`（≈120 行）、`wp_surfaced` D6 目录补 1 条、规则 JSON 补 1 条；
- `tier_a.py`：`_NOTE_DERIVATIONS["D6"]` 加 `d6_disclosure`，`workpaper_targets` / `apply` 各加一个分支（行数接近门禁，逻辑放伴生模块，`tier_a` 只做分派）；
- 前端：预计零改动（`D6-` 前缀已订阅 `formula.pushed`；`groupedDetails` 对 `allResponses` 的 `remark` 有 watch）。若 §4 发现 lossRate 口径缺陷则有 1 处前端修复。

## 6. 风险

- 行数门禁：`tier_a.py` 约 530 行，新增逻辑一律放伴生模块。
- 手录组合与 D6-8 组合同名但账龄段名不同：按 `(groupName, label)` 匹配不到则追加一行，用户会看到重复段。缓解：段标签统一取项目账龄配置（与 `fillGroupAgingBands` 同源），并在告警里点名「按账龄段生成」产生的空行。
