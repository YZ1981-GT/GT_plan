-- 回滚 V285：删除值来源两表（只含派生来源记录，可由重算重建）。
DROP TABLE IF EXISTS formula_value_provenance;
DROP TABLE IF EXISTS formula_value_run;
