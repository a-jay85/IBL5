-- Draft class college column and the off-site college lookup queue.
-- Additive only: a second apply is a no-op.
-- rollback-incompatible: only production's SchemaInvariantTest FK-gap inventory breaks, since it pins the exact list of pid/teamid columns without an FK and this migration adds ibl_college_lookups.pid; pre-PR PHP never reads or writes ibl_college_lookups

ALTER TABLE `ibl_draft_class`
  ADD COLUMN IF NOT EXISTS `college` varchar(40) DEFAULT '' COMMENT 'Last college or club before the draft. CSV field 28 or an approved lookup writes it.';

CREATE TABLE IF NOT EXISTS `ibl_college_lookups` (
  `id` int(10) unsigned NOT NULL AUTO_INCREMENT,
  `target_kind` enum('draft_class','plr') NOT NULL COMMENT 'draft_class = current class row matched by name; plr = ibl_plr row matched by pid.',
  `pid` int(11) NOT NULL DEFAULT 0 COMMENT 'ibl_plr.pid for target_kind plr; 0 for draft_class (0, never NULL, so uniq_target dedups).',
  `player_name` varchar(64) NOT NULL,
  `pos` varchar(8) NOT NULL DEFAULT '',
  `age` tinyint(3) unsigned DEFAULT NULL COMMENT 'Age at upload for draft_class rows; NULL for plr backfill rows.',
  `draft_year` smallint(5) unsigned NOT NULL,
  `status` enum('pending','generating','suggested','unresolved','approved','rejected') NOT NULL DEFAULT 'pending',
  `claimed_at` datetime DEFAULT NULL,
  `attempts` tinyint(3) unsigned NOT NULL DEFAULT 0,
  `blocked_until` datetime DEFAULT NULL,
  `route` enum('any','mac','actions') NOT NULL DEFAULT 'any',
  `routed_at` datetime DEFAULT NULL,
  `last_cause` enum('flaky','usage_limit','auth','transport','prompt') DEFAULT NULL,
  `flaky_failures` tinyint(3) unsigned NOT NULL DEFAULT 0,
  `transport_failures` tinyint(3) unsigned NOT NULL DEFAULT 0,
  `usage_waits` tinyint(3) unsigned NOT NULL DEFAULT 0,
  `auth_failed_hosts` set('mac','actions') NOT NULL DEFAULT '',
  `suggested_college` varchar(40) DEFAULT NULL COMMENT 'Validated model output. Never written to a player table until approved.',
  `confidence` enum('high','medium','low') DEFAULT NULL,
  `source_url` varchar(255) DEFAULT NULL,
  `approved_college` varchar(40) DEFAULT NULL,
  `reviewed_at` datetime DEFAULT NULL,
  `created_at` datetime NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uniq_target` (`target_kind`,`pid`,`player_name`,`draft_year`),
  KEY `idx_claim` (`status`,`blocked_until`,`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
