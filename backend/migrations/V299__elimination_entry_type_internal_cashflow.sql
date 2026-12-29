-- V299: 抵销分录类型加「内部现金流量抵销」（spec consol-five-feature-closure R3）
--
-- 合并工作底稿「内部现金流抵消表」由后端生成抵销分录：分录行 account_code 写现金流量表行次
-- （CFS-xxx），借贷约定流入行记借、流出行记贷；求值时只进现金流量表行种子，不进科目口径
-- （consol_calc_basis 装载时跳过此类型）。走与其他抵销分录同一审批流程。
-- 只加枚举值：ADD VALUE 在事务内执行时新值要等提交后才能使用，本文件不使用该值（写法同 V261）。
ALTER TYPE eliminationentrytype ADD VALUE IF NOT EXISTS 'internal_cashflow';
