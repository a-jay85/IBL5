-- Purge never-activated spam signups and two named accounts from auth_users.
--
-- Scope (owner decision, 2026-12-06):
--   Spam arm: verified = 0, last_login IS NULL, registered more than 14 days ago, id is
--     not 1175, and the account has no ibl_team_info.gm_username link, no ibl_api_keys
--     row, no ibl_google_sheet_connections row, no ibl_events row under its username, and
--     no auth_users_audit_log row naming it as admin_id over another account.
--   Named arm: id 1205 with username EddieZer, id 1217 with username PhilipAmerb. Both
--     the id and the username must match.
-- Child rows go first, over the same id set: auth_users_confirmations, auth_users_otps,
--   auth_users_2fa and auth_users_audit_log by user_id; auth_users_remembered and
--   auth_users_resets by their user column. auth_users_throttling holds no account key.
-- No address or password column is read, copied or printed.
--
-- Guard. Before any delete, the guard aborts with error 1242 (Subquery returns more than
--   1 row) when the id set holds id 1175, an account with an api key, a gm_username link,
--   a sheet connection or an admin_id audit reference, or a verified or logged-in account
--   other than the two named ids. Keep the SELECT IF form: MariaDB 10.11 raises nothing
--   for the DO form. The temporary table is named once per statement, as MariaDB requires.
-- A missing table or column fails the id-set statement, so nothing is deleted.
-- Idempotent: a second run builds an empty id set and deletes nothing.
--
-- Locks. ibl_events takes a row on every page view and has no username index. The first
--   deploy (2026-12-08) checked ibl_events once per candidate under REPEATABLE READ, so the
--   INSERT ... SELECT held shared locks on ibl_events for minutes. Every page view's event
--   insert then hit the 10 s statement cap, and the query was killed before any delete.
--   This version reads ibl_events once, into a temporary table of usernames, and runs the
--   reads under READ COMMITTED, where InnoDB reads without locking. The session's isolation
--   level is put back at the end, because later migrations share the connection.
--
-- destructive-migration[rewrite-no-backup,down-file-missing]: the rows are spam signups with no league data; bin/predeploy-db-snapshot dumps the whole database before this deploys, and a backup table would keep the addresses and password hashes of non-members

SET @auth_users_spam_purge_prev_isolation = @@SESSION.tx_isolation;
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;

CREATE OR REPLACE TEMPORARY TABLE `auth_users_spam_event_names` (
  `username` VARCHAR(60) NOT NULL PRIMARY KEY
) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT IGNORE INTO `auth_users_spam_event_names` (`username`)
SELECT DISTINCT e.`username`
FROM `ibl_events` e
WHERE e.`username` IS NOT NULL;

CREATE OR REPLACE TEMPORARY TABLE `auth_users_spam_purge_ids` (
  `id` INT UNSIGNED NOT NULL PRIMARY KEY
);

INSERT INTO `auth_users_spam_purge_ids` (`id`)
SELECT u.`id`
FROM `auth_users` u
WHERE u.`id` <> 1175
  AND u.`verified` = 0
  AND u.`last_login` IS NULL
  AND u.`registered` < UNIX_TIMESTAMP() - 1209600
  AND NOT EXISTS (SELECT 1 FROM `ibl_team_info` t WHERE t.`gm_username` = u.`username`)
  AND NOT EXISTS (SELECT 1 FROM `ibl_api_keys` k WHERE k.`user_id` = u.`id`)
  AND NOT EXISTS (SELECT 1 FROM `ibl_google_sheet_connections` g WHERE g.`user_id` = u.`id`)
  AND NOT EXISTS (SELECT 1 FROM `auth_users_spam_event_names` e WHERE e.`username` = u.`username`)
  AND NOT EXISTS (SELECT 1 FROM `auth_users_audit_log` a WHERE a.`admin_id` = u.`id` AND (a.`user_id` IS NULL OR a.`user_id` <> a.`admin_id`))
UNION
SELECT n.`id`
FROM `auth_users` n
WHERE (n.`id` = 1205 AND n.`username` = 'EddieZer')
   OR (n.`id` = 1217 AND n.`username` = 'PhilipAmerb');

SELECT IF(
  NOT EXISTS (
    SELECT 1
    FROM `auth_users_spam_purge_ids` p
    JOIN `auth_users` w ON w.`id` = p.`id`
    WHERE p.`id` = 1175
       OR EXISTS (SELECT 1 FROM `ibl_api_keys` gk WHERE gk.`user_id` = p.`id`)
       OR EXISTS (SELECT 1 FROM `ibl_team_info` gt WHERE gt.`gm_username` = w.`username`)
       OR EXISTS (SELECT 1 FROM `ibl_google_sheet_connections` gg WHERE gg.`user_id` = p.`id`)
       OR EXISTS (SELECT 1 FROM `auth_users_audit_log` ga WHERE ga.`admin_id` = p.`id` AND (ga.`user_id` IS NULL OR ga.`user_id` <> ga.`admin_id`))
       OR (p.`id` NOT IN (1205, 1217) AND (w.`verified` <> 0 OR w.`last_login` IS NOT NULL))
  ),
  1,
  (SELECT 1 UNION SELECT 2)
) AS `spam_purge_guard`;

DELETE FROM `auth_users_confirmations` WHERE `user_id` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);
DELETE FROM `auth_users_otps` WHERE `user_id` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);
DELETE FROM `auth_users_2fa` WHERE `user_id` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);
DELETE FROM `auth_users_audit_log` WHERE `user_id` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);
DELETE FROM `auth_users_remembered` WHERE `user` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);
DELETE FROM `auth_users_resets` WHERE `user` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);
DELETE FROM `auth_users` WHERE `id` IN (SELECT `id` FROM `auth_users_spam_purge_ids`);

SET SESSION tx_isolation = @auth_users_spam_purge_prev_isolation;
