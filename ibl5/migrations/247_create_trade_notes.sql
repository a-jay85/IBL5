-- One Dismiss-only note per team for a trade offer that was auto-rejected.
-- No foreign key: a leftover note must never block a write to the team table.
-- rollback-incompatible: only production's SchemaInvariantTest FK-gap inventory breaks, since it pins the exact list of pid/teamid columns without an FK and this new table adds ibl_trade_notes.teamid; production PHP never reads or writes ibl_trade_notes
CREATE TABLE IF NOT EXISTS `ibl_trade_notes` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `tradeofferid` int(11) NOT NULL COMMENT 'Offer that was auto-rejected; its own rows are gone',
  `teamid` int(11) NOT NULL COMMENT 'Team that reads and dismisses this note',
  `note` text NOT NULL COMMENT 'Plain text, one sentence per line; escaped on output',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp(),
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_trade_notes_offer_team` (`tradeofferid`,`teamid`),
  KEY `idx_trade_notes_teamid` (`teamid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
