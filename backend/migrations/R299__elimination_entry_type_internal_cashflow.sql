-- R299: 回滚 V299（抵销分录类型 internal_cashflow）
--
-- 🔴 **显式 no-op**：PG 没有 `ALTER TYPE ... DROP VALUE`（删除枚举值需要重建整个类型并改写
-- elimination_entries.entry_type；存量里已有该类型的分录时会失败）。多出的枚举标签不影响既有数据。
-- 如需停用：业务层不再生成「内部现金流量抵销」分录，并软删已有此类分录（审计链保留）。
-- 显式写 `SELECT 1` 以满足 V/R 配对守卫（同 R281）。
SELECT 1;
