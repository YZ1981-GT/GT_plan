# 前端类型债清零 — 设计

## 分批

`tmp_type_debt/make_batches.py` 按目录把 1106 个错误分成 B01~B17（见 `tmp_type_debt/batches/summary.txt`）。
每批只改本批文件；改动波及别的文件时由批检查报出。

## 验证

- 批检查：`python tmp_type_debt/check_batch.py <批号>`，配置继承前端 tsconfig、只 include 本批文件。
  输出本批剩余错误与「其他文件超出基线个数的新错误」，两项都为 0 才算通过。
  临时 tsconfig 必须放前端目录内（放系统临时目录 Volar 找不到 vue，模板插槽参数误报 TS7006）。
- 每一轮若干批后跑一次全量 vue-tsc（`node --max-old-space-size=40960 node_modules/vue-tsc/bin/vue-tsc.js --noEmit`），以全量结果为准。
- 改到运行时代码的批次跑相关 vitest。

## 修法原则

| 错误类型 | 修法 |
|---|---|
| 测试替身缺字段 / 字段类型不符（TS2741/2739/2322） | 替身补齐字段或用被测类型的工厂；必要时 `satisfies` |
| 联合字面量收 string（TS2345） | 源头声明为字面量联合（`as const` / 类型标注），不在调用处断言 |
| 属性不存在（TS2339） | 补接口声明或修正访问路径 |
| 不可能的比较（TS2367） | 先判断是否真缺陷：事件名/枚举漏登记则补登记，死分支则删 |
| 重复键（TS2783） | 判断哪一个是有效值，删掉被覆盖的那个（行为不变） |
| 未定义名（TS2304/2305） | 真缺陷，补定义/导出并补测试 |

## 真缺陷优先

`useG6EclFormulaEngine.ts` 未定义 `effectivePdHorizonMonths`、`noteHeadlessDisclosure.ts` 迭代 number、
`useManualPreservingMerge.ts` 展开非对象、`AdjustmentBringInDialog.vue` 重复标识符、`colorMaps.ts` 导入冲突、
`G1TabDerivativeCheck.vue` 缺必填 `year`、`ThreeColumnLayout.vue` 比较 `sync.completed`、各处 TS2783 重复键。
