# 合并附注重汇总性能收口 — 设计

## 1. 问题定位（代码级证据）

### 1.1 P0-1：模板归一化没缓存

`consol_note_formula_service.consol_note_tables()`：

```python
def consol_note_tables(template_type: str) -> list[dict]:
    data = _load_json(DATA_DIR / f"consol_note_sections_{template_type}.json")   # 有 mtime 缓存
    sections = data if isinstance(data, list) else []
    for section in sections:                    # 🔴 每次都遍历 422 项
        if not section.get("_column_groups"): ...   # multi_header_to_column_groups
        _ensure_columns(section)                    # 幂等早退
        _ensure_row_types(section)                  # 幂等早退
    return sections
```

`_load_json` 缓存的是**原始 JSON**，归一化**每次重做**。

`_ensure_columns` / `_ensure_row_types` 首行即早退（`if section.get("columns"): return`），所以 144.9 万次调用**没有重复计算**，代价 = **3434 次 × 422 项 = 144.9 万次字典查找 + 函数调用开销**。

**cProfile 证据**：`consol_note_tables` tottime **0.681 s**，cumtime **2.304 s**（含被调 `_ensure_*`）。

### 1.2 P0-2：报表行按章节重算

`consol_note_formula_service.note_cell_values()`：

```python
rows = [*report_rows, *note_rows(formulas)]                       # 每章节拼一次
by_measure = await node_report(rows, node_measure_values, ...)    # 5 个度量 × 全部 261 行
per_child = [
    (key, await report_values(rows, values, ...))                 # 每个子节点再跑一遍全部 261 行
    for key, values in children                                   # 4 个子节点
]
```

`node_report` 内部：`for measure in MEASURES: await report_values(rows, ...)` ⇒ 5 遍。

**每章节 9 遍全量**（5 度量 + 4 子节点）。

**关键证据：报表行值与章节无关**

| 检查 | 结果 |
| --- | --- |
| `node_report` 调用 | 45 次（= 有公式的章节数） |
| **measures 指纹** | **1 种**（45 次完全相同） |
| 连续相同 | 44 / 45 |
| `report_rows` 长度 | 261（40 次）、262（3）、263（1）、264（1） |

`self.view.rows` 与 `self.measures[node.node_key]` 都在 `_Run.__init__` / `prepare()` 里装载一次，**跨章节恒定**。

**重复度量**：58,765 行实例 / 281 不同 row_code = **209×**。

## 2. 方案

### 2.1 P0-1：整体 lru_cache

```python
@lru_cache(maxsize=8)
def _note_tables_normalized(template_type: str, stamp: float) -> tuple[dict, ...]:
    """归一化后的模板（按 (template_type, mtime) 缓存）。返回 tuple 防调用方就地改。"""
    ...

def consol_note_tables(template_type: str) -> list[dict]:
    path = DATA_DIR / f"consol_note_sections_{template_type}.json"
    if not path.exists():
        return []
    # 🔴 返回值必须仍是「可被调用方安全读取的 list[dict]」：
    # 既有 10+ 调用方按 list 遍历、按 dict 取值，且 docstring 明写不得修改。
    # 因此缓存存 tuple（防内部 list 被就地改），对外每次给 list（浅拷贝外壳）。
    return list(_note_tables_normalized(template_type, path.stat().st_mtime))
```

**为什么不加 `@lru_cache` 到 `consol_note_tables` 本身**：它对调用方返回 `list`，若直接缓存 list，任一调用方 `sections.append(...)` 会污染全局缓存。既有 docstring 只说「不得修改」，没有强制。用 tuple 缓存 + 外层 `list()` 是**唯一既保住缓存又零风险**的形态。

**成本**：每次调用多一次 `list(tuple)` 浅拷贝（422 元素，微秒级），换来 422 项归一化遍历只做一次。

**失效**：`stamp=path.stat().st_mtime` 进缓存键 ⇒ 模板文件被改写后自然换新键。`maxsize=8` 覆盖 soe/listed × 少量版本。

### 2.2 P0-2：报表行值一次算好，按章节复用

**不能**简单 `hoist node_report`，因为 `rows = [*report_rows, *note_rows(formulas)]` 里 note 行随章节变。必须**拆成两段**：

```python
async def note_cell_values(
    report_rows, formulas, node_measure_values, *,
    categories=None, children=(),
    hoisted: "_HoistedReportValues | None" = None,   # 新增，可选
) -> list[dict]:
    note = note_rows(formulas)
    if hoisted is None:
        by_measure = await node_report([*report_rows, *note], node_measure_values, categories=categories)
        per_child = [...]
    else:
        # 报表部分复用；附注部分只算 note 行，用报表行值作种子
        by_measure = await hoisted.measures_with(note, node_measure_values, categories) 
        per_child = hoisted.children_with(note, ...)
    ...
```

**种子语义（关键）**：`PassState` 已有 `cache` / `done` / `known` 三个集合。报表行先算完 ⇒ 其值进 `cache` 且 `row_code` 进 `done`。附注行再算时，`inputs()` 里的 `take()` 检查 `code in self.done` 就通过 ⇒ **`REPORT('BS-006')` 能拿到报表行值**，与既有行为完全一致。

实现上提供 `PassState.seeded(report_state)`：把报表行结果作为起始 cache/done/known 传入，再只跑 note 行。

### 2.3 调用方改动（subtree_reaggregate）

`_Run` 新增一个惰性缓存字段：

```python
self._hoisted: _HoistedReportValues | None = None

async def _report_values_seed(self):
    """报表行值全树只算一次（与章节无关）。"""
    if self._hoisted is None:
        self._hoisted = await build_hoisted(self.view.rows, self.measures, ...)
    return self._hoisted
```

`_elim` / `_refresh_exact_record` 传入 `hoisted=await self._report_values_seed()`。

**行数约束**：`consol_note_subtree_reaggregate.py` 现 787 行 / 上限 800，新增逻辑必须抽到**新模块** `consol_note_report_snapshot.py`（放 `_HoistedReportValues` 与 `build_hoisted`），调用方只加 ~6 行。

### 2.4 模块划分

| 文件 | 新增内容 | 行数预算 |
| --- | --- | --- |
| `consol_note_report_snapshot.py`（**新建**） | `_HoistedReportValues`、`build_hoisted` | ~90 行 |
| `consol_note_formula_service.py` | `note_cell_values` 加 `hoisted` 参数 + 分支 | +18 行（余 55） |
| `consol_note_subtree_reaggregate.py` | `_hoisted` 字段 + `_report_values_seed()` + 2 处调用传参 | +10 行（余 13）⚠ 需把 `_report_values_seed` 也放新模块或用一行表达式压缩 |
| `consol_report_values.py` | `PassState.seeded()` classmethod | +12 行（余 38） |

**⚠ 风险评估**：`subtree_reaggregate` 只剩 13 行余量。缓解：`_report_values_seed` 改为 lambda 式单行属性 + 把主体放新模块：

```python
async def _seed(self):
    from app.services.consol_note_report_snapshot import build_hoisted
    if self._hoisted is None:
        self._hoisted = await build_hoisted(self.view.rows, self.measures, self.view.basis.categories)
    return self._hoisted
```
5 行。加字段 1 行 + 2 处调用各 1 行 ≈ 9 行，在 13 行内。

## 3. 收益（外推口径必须明示）

### 3.1 实测（有真实值）

| 项 | 值 | 性质 |
| --- | --- | --- |
| `report_values` 调用 | 225 | **实测** |
| 总行实例 | 58,765 | **实测** |
| 不同 row_code | 281 | **实测** |
| 平均重复度 | 209× | **实测** |
| `node_report` measures 指纹唯一 | 1 种 | **实测** |
| `consol_note_tables` 调用 | 3,434 | **实测** |
| `_ensure_*` 调用 | 各 1,449,148 | **实测** |

### 3.2 外推（理想化，⛔ 非实测）

用 260 真实报表行 + 53 条 listed 模板公式 + **空 measures 值**跑 3 章节后外推 422：

```
现状  = 133.6 ms/章节 × 422 = 56,394 ms
修复后 = 51.7 ms（报表行一次） + 0.5 ms/章节 × 422 = 261 ms
削减   = 99.5%，加速 216×
```

**外推误差来源**：
1. `measures` 全为空（`consol_trial` 全库仅 6 行）⇒ 真实非空数据下 `report_values` 每行更贵，报表行「算一次」的绝对收益更大，但**比例不变**（因为两边同比例变贵）。
2. `53` 条是 `listed` 模板去重后的条数，非 111 条全量；章节实测 `note_rows=0`（该项目公式未落库）⇒ 附注行部分的外推最弱。
3. 修复后每章节 0.5 ms 是「只有附注行」的代价；真实项目附注行更多时会上升，但**与报表行 261 行无关**。

### 3.3 保守结论

- **结构性问题确证**：209× 重复、measures 指纹唯一 —— 这两条不依赖数据量。
- **收益下限**：即使真实数据下每行更贵，只要「报表行与章节无关」成立（已用指纹唯一确证），削减比例的下界由 `report_rows / (report_rows + note_rows)` 结构决定，当前 `note_rows=0` ⇒ 下界即 ~100%。真实项目 note_rows 非空时比例下降，但仍远高于 50%。
- **诚实标注**：216× 是理想化上界，真实落点未实测。

## 4. 验证策略

### 4.1 结构守卫（主判据）

| 守卫 | 断言 | 变异后必须 RED |
| --- | --- | --- |
| `test_consol_note_report_rows_computed_once` | N 章节下 `report_values` 调用数 == `len(MEASURES) + len(children)`（**与 N 无关**） | 把 hoist 退回循环内 |
| `test_consol_note_tables_normalized_once` | 连续调 `consol_note_tables` 100 次，`_ensure_row_types` 实际执行 1 次 | 去掉 lru_cache |
| `test_consol_note_cell_values_seed_equivalence` | 有/无 `hoisted` 两条路径结果**逐值相等**（含 linear/note/children） | 种子漏传（如只传 cache 不传 done） |
| `test_consol_note_tables_callers_cannot_mutate` | 调用方 append 到返回值后，再次调用不受影响 | 缓存直接返 list |

### 4.2 回归

- `backend/tests/test_consol_note_formulas.py`（已有 `note_cell_values` 用例）
- `backend/tests/services/test_consol_note_subtree_reaggregate.py`
- `backend/tests/test_consol_reaggregate_batch_prefetch.py`
- `backend/tests/test_consol_note_writers_guard.py`

### 4.3 禁写耗时断言

Windows `process_time` 量化 15.6 ms；422 章节累计虚高（实测单章节 wall 23 ms 而 cpu 报 15.6 ms，是量化伪影）。**判据一律用调用计数**。

## 5. 未验证项（如实登记）

| 项 | 状态 |
| --- | --- |
| 非空 `consol_trial` 下的收益 | ❌ 未实测（全库 6 行） |
| 真实项目 `note_rows` 非空时的比例 | ❌ 未实测（该项目 note_rows=0） |
| `per_child` 在非空 values 下是否也跨章节恒定 | ⚠️ 理论成立（来自 `node_measures`，与章节无关），未实测 |
| 216× 加速 | ⚠️ 理想化外推，非实测 |

## 6. 不做（明确边界）

- 不并 5 个度量（它们是不同口径，必须分别算）。
- 不做跨 `reaggregate_subtree` 调用的进程级缓存（报表行依赖 TB 数据，会脏）。
- 不动 `node_rows` 的 `row_type` 排序（`NOTE_ROW_TYPE` 排在最后是 `REPORT()` 依赖）。

## 7. 附：Amdahl 对照（用于说明为什么不走 Rust）

修复 P0-1 + P0-2 后：

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 公式求值 | 1123 ms（47.3%） | ~5 ms（≈0.4%） |
| 模板归一化 | 440 ms（18.5%） | ~0 ms |
| 其余（SQL + 编排） | 810 ms | 810 ms |
| **合计** | **2373 ms** | **~815 ms** |

⇒ 公式求值占比掉到 ~0.5%，**Rust 化已无目标**。这是「先修算法再谈换语言」的具体实例。
