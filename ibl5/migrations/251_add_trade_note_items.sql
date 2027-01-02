-- Keeps what a called-off trade offer held, so its card can still list every item.
-- NULL means the note was saved before this column existed and has text only.
ALTER TABLE `ibl_trade_notes`
  ADD COLUMN IF NOT EXISTS `items` longtext CHARACTER SET utf8mb4 COLLATE utf8mb4_bin DEFAULT NULL
    COMMENT 'JSON list of the offer items: type, description, notes, from, to. Plain text, escaped on output'
    CHECK (json_valid(`items`)) AFTER `note`;
