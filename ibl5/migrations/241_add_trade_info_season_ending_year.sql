-- Migration: 241_add_trade_info_season_ending_year.sql
-- Purpose: Accepted trades stay in ibl_trade_info as approval='completed'. The .trn
--   export needs the league season each one was accepted in; created_at is real time
--   and cannot be compared with a league year.
-- Additive and idempotent. No backfill: pending rows stay NULL.

ALTER TABLE ibl_trade_info
    ADD COLUMN IF NOT EXISTS season_ending_year smallint(5) unsigned DEFAULT NULL
        COMMENT 'League season ending year when the trade was accepted; NULL while pending'
        AFTER approval;
