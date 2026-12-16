-- =====================================================================
-- 阶段三迁移 07 · 版本落账（最后一步，只在全部结构改动成功后执行）
--   回滚脚本 99 会把它改回 14 并删掉 phase3b_* 键。
-- =====================================================================
INSERT INTO meta(k, v) VALUES ('schema_version', '15')
  ON CONFLICT(k) DO UPDATE SET v = '15';
INSERT INTO meta(k, v) VALUES ('schema_prev_version', '14')
  ON CONFLICT(k) DO UPDATE SET v = '14';
INSERT INTO meta(k, v) VALUES ('schema_step', 'phase3b')
  ON CONFLICT(k) DO UPDATE SET v = 'phase3b';
INSERT INTO meta(k, v) VALUES ('schema_migrated_at', strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime'))
  ON CONFLICT(k) DO UPDATE SET v = strftime('%Y-%m-%d %H:%M:%S', 'now', 'localtime');
