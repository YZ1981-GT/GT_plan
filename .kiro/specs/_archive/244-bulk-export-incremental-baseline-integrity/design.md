# 设计：底稿批量增量导出基线完整性

## 1. 当前缺陷

- `bulk_export_service.export()` 读写 `Project.wizard_state._last_bulk_export_manifest`，但同步路由、异步 worker 均不 commit。
- 写入发生在 ZIP finalize / AES 加密之前，且异常被吞；加密失败也可能先改 ORM 状态。
- `manifest.files` 在 unchanged / 失败 / 范围过滤后已裁剪，用它反推基线会丢旧条目。
- 模板模式也写同一基线；部分循环会覆盖完整项目基线。
- 前端只接同步导出，>5 循环仅弹提示，已有 async API 未消费。

## 2. 基线模型

在 `wizard_state["_last_bulk_export_manifest"]` 保持无迁移方案，升级 payload：

```json
{
  "version": 2,
  "mode": "data",
  "exported_at": "...",
  "file_hashes": {"<addr_id>": "<sha256>"}
}
```

- 仅 data 模式使用；旧版 / template 记录视为无基线。
- 循环中另建 `computed_hashes`，每张成功算出哈希立即登记，早于 unchanged 判定和 manifest 裁剪。
- XLSX 不按原始 ZIP 字节哈希：按成员名排序后读取解压内容，忽略 ZIP 时间戳 / 压缩差异，并排除每次导出都会变化的 `docProps/core.xml`；工作表内容变化仍改变哈希。
- `next_hashes = locked_current_hashes | computed_hashes`；失败、不可见、未涉及条目不删除。
- 未来删除 ACNR 条目留下的旧键不影响比较；另设低优先级压缩工具，不在导出热路径删键。

## 3. 事务边界

Service 仍只 flush，不 commit，但不再直接吞持久化失败。将生成结果与待提交基线分离：

- `BulkExportResult(buffer, baseline_update | None)` 或等价返回对象；兼容调用方由薄适配层承接。
- 先 finalize / AES 复核，成功后才准备 baseline update。
- `persist_incremental_baseline(db, project_id, update)`：`SELECT ... FOR UPDATE` 重读项目，合并最新 JSON，只改一个键并 flush。

同步路由在 `_PROJECT_EXPORT_LOCKS` 内：生成 → persist → commit → 返回流；失败 rollback。

异步 worker：生成 → 写同目录临时文件 → `os.replace` → persist → commit → complete。任一步失败 rollback；commit 失败删除最终文件。

## 4. 并发与失败

- 数据库项目行锁覆盖多进程、同步+异步；内存锁只保留同步单进程优化。
- 不因客户端断开回滚服务器已完成基线。
- 如果本轮所有成功计算条目都 unchanged，沿用现有零 Tab 422，但中文原因必须点明未变化数量并提示取消增量选项；非 incremental 的零 Tab 同样 422。
- 加密失败、文件落盘失败、commit 失败均不推进基线。

## 5. 前端范围裁决

前端异步接线移出本 spec：它需要新增导出任务状态、SSE 完成下载和取消语义，属于独立体验功能，不是修复基线丢失所必需。当前 UI 继续走同步端点；「文件可能较大，请耐心等待」只描述真实同步耗时，不构成假异步承诺。后端现有 async API 仍按本设计修复事务、原子落盘与失败清理，为后续接线保留正确基础。

## 6. 测试

- 纯 service 三轮累计、模板隔离、部分范围、fail-soft、addr_id 键，以及 XLSX 稳定语义哈希。
- PG 事务：成功 / 回滚的新 session 可见性；两个 stale identity session 并发不丢哈希和其他 wizard_state 键。
- runner 顺序故障注入：write / replace / persist / commit。
- 浏览器：同步首次导出、无变化中文 422；单格变化在隔离测试中覆盖，不修改真实底稿。
- HEAD 基线失败集合差集与本 spec 新测试单独验证。
