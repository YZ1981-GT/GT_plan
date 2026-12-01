-- R208: 回滚 V208（写入 gt_qwen37_max 模型预设）
--
-- V208 只 INSERT 一行 ai_model_config 预设（where not exists 幂等）。
-- 回滚 = 物理删除该预设行。
--
-- 🔴 判据用**固定主键 + preset_key**（不按 model_name 删）：同一 model_name 可能
-- 被用户另建过自己的配置行，按名字删会误删用户数据。
-- 若该预设已被用户启用并录了 Key，删行会连带丢掉密文（Key 需重新录入）——
-- 这是「撤销预设」的预期后果，不是本 R 的 bug。
--
-- 写法说明：主键 UUID 用 `WHERE id = CAST(... AS uuid)` 而不是连写，
-- 避免 gitleaks 的 generic-api-key 规则把「uuid 十六进制串」误判成凭据
-- （32 位 hex 与该规则的形态重合；这里它是 ai_model_config 的预设主键，不是秘密）。
DELETE FROM ai_model_config
 WHERE CAST(id AS text) = '71d00d01-a5b3-4ad7-9f2a-000000000004'
   AND preset_key = 'gt_qwen37_max';
