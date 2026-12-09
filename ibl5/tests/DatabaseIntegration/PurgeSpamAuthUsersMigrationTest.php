<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

/**
 * Exercises the spam-account purge migration against seeded fixtures.
 *
 * Each test seeds its own rows, applies the real migration file and rolls back.
 * Assertions read the seeded ids only, never global counts, because a worktree
 * database can hold real rows that match the purge predicate.
 *
 * The guard tests edit the migration text by a unique needle instead of keeping a
 * fixture copy, so they run the shipped guard. PURGE_MIGRATION_PATH points the
 * suite at a different file (used to check that the suite catches a weakened copy).
 */
#[Group('database')]
final class PurgeSpamAuthUsersMigrationTest extends DatabaseTestCase
{
    private const SPAM = 3900000001;
    private const RECENT = 3900000002;
    private const VERIFIED = 3900000003;
    private const LOGGED_IN = 3900000004;
    private const API_KEY = 3900000005;
    private const GM_LINK = 3900000006;
    // ibl_google_sheet_connections.user_id is a signed int(11), so this id stays under 2^31.
    private const SHEET = 2100000007;
    private const EVENT = 3900000008;
    private const ADMIN = 3900000009;
    private const OTHER_ID_NAMED = 3900000020;
    private const KEPT_ACCOUNT = 1175;
    private const NAMED_EDDIE = 1205;
    private const NAMED_PHILIP = 1217;

    private const AGED_30_DAYS = 'UNIX_TIMESTAMP() - 2592000';
    private const AGED_13_DAYS = 'UNIX_TIMESTAMP() - 1123200';
    private const LOGIN_YESTERDAY = 'UNIX_TIMESTAMP() - 86400';

    public function testPurgeDeletesOnlySpamAndNamedAccounts(): void
    {
        $this->seedWholeTable();

        $this->applyMigration();

        foreach ([self::SPAM, self::NAMED_EDDIE, self::NAMED_PHILIP] as $gone) {
            self::assertFalse($this->userExists($gone), "account $gone must be purged");
        }
        $kept = [
            self::RECENT, self::VERIFIED, self::LOGGED_IN, self::API_KEY, self::GM_LINK,
            self::SHEET, self::EVENT, self::ADMIN, self::KEPT_ACCOUNT,
        ];
        foreach ($kept as $id) {
            self::assertTrue($this->userExists($id), "account $id must survive");
        }
    }

    public function testPurgeDeletesChildRowsOfPurgedAccountsOnly(): void
    {
        foreach ([[self::SPAM, 'purge_spam', 0, null], [self::VERIFIED, 'purge_verified', 1, null]] as [$id, $name, $verified, $login]) {
            $this->seedUser($id, $name, $verified, self::AGED_30_DAYS, $login);
            $this->seedChildren($id);
        }
        $this->seedUser(self::NAMED_EDDIE, 'EddieZer', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedChildren(self::NAMED_EDDIE);
        $this->seedUser(self::NAMED_PHILIP, 'PhilipAmerb', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedChildren(self::NAMED_PHILIP);

        $this->applyMigration();

        self::assertSame(0, $this->childCount(self::SPAM));
        self::assertSame(0, $this->childCount(self::NAMED_EDDIE));
        self::assertSame(0, $this->childCount(self::NAMED_PHILIP));
        self::assertSame(6, $this->childCount(self::VERIFIED));
    }

    public function testApiKeyHolderSurvivesWithKeyLinked(): void
    {
        $this->seedWholeTable();

        $this->applyMigration();

        self::assertTrue($this->userExists(self::API_KEY));
        self::assertSame(1, $this->scalar('SELECT COUNT(*) FROM ibl_api_keys WHERE user_id = ' . self::API_KEY));
    }

    public function testAccount1175SurvivesWhileMatchingSpamArm(): void
    {
        $this->seedUser(self::KEPT_ACCOUNT, 'Smandel999', 0, self::AGED_30_DAYS, null);

        $this->applyMigration();

        self::assertTrue($this->userExists(self::KEPT_ACCOUNT));
    }

    public function testNamedIdWithOtherUsernameSurvives(): void
    {
        $this->seedUser(self::NAMED_PHILIP, 'purge_not_philip', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);

        $this->applyMigration();

        self::assertTrue($this->userExists(self::NAMED_PHILIP));
    }

    public function testNamedUsernameOnOtherIdSurvives(): void
    {
        $this->db->query("DELETE FROM auth_users WHERE id = 1205 OR username = 'EddieZer'");
        $this->seedUser(self::OTHER_ID_NAMED, 'EddieZer', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);

        $this->applyMigration();

        self::assertTrue($this->userExists(self::OTHER_ID_NAMED));
    }

    public function testSecondApplicationChangesNothing(): void
    {
        $this->seedWholeTable();
        $this->applyMigration();
        $before = $this->snapshot();

        $this->applyMigration();

        self::assertSame($before, $this->snapshot());
    }

    public function testGuardAbortsWhenNamedIdHoldsApiKey(): void
    {
        $this->seedSpamWithChildren();
        $this->seedUser(self::NAMED_EDDIE, 'EddieZer', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedApiKey(self::NAMED_EDDIE);

        $this->applyExpectingGuardAbort();

        $this->assertNothingDeleted([self::NAMED_EDDIE]);
    }

    public function testGuardAbortsWhenNamedIdIsGmLinked(): void
    {
        $this->seedSpamWithChildren();
        $this->seedUser(self::NAMED_PHILIP, 'PhilipAmerb', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->linkGm('PhilipAmerb');

        $this->applyExpectingGuardAbort();

        $this->assertNothingDeleted([self::NAMED_PHILIP]);
    }

    public function testGuardAbortsWhenNamedIdHoldsSheetConnection(): void
    {
        $this->seedSpamWithChildren();
        $this->seedUser(self::NAMED_EDDIE, 'EddieZer', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedSheetConnection(self::NAMED_EDDIE);

        $this->applyExpectingGuardAbort();

        $this->assertNothingDeleted([self::NAMED_EDDIE]);
    }

    public function testGuardAbortsWhenNamedIdIsAuditAdmin(): void
    {
        $this->seedSpamWithChildren();
        $this->seedUser(self::VERIFIED, 'purge_verified', 1, self::AGED_30_DAYS, null);
        $this->seedUser(self::NAMED_EDDIE, 'EddieZer', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedAdminAudit(self::NAMED_EDDIE, self::VERIFIED);

        $this->applyExpectingGuardAbort();

        $this->assertNothingDeleted([self::NAMED_EDDIE, self::VERIFIED]);
    }

    public function testGuardAbortsWhenSelectionAdmitsAccount1175(): void
    {
        $this->seedSpamWithChildren();
        $this->seedUser(self::KEPT_ACCOUNT, 'Smandel999', 0, self::AGED_30_DAYS, null);

        $this->applyExpectingGuardAbort('u.`id` <> 1175', 'u.`id` <> 0');

        $this->assertNothingDeleted([self::KEPT_ACCOUNT]);
    }

    public function testGuardAbortsWhenSelectionAdmitsVerifiedAccount(): void
    {
        $this->seedSpamWithChildren();
        $this->seedUser(self::VERIFIED, 'purge_verified', 1, self::AGED_30_DAYS, null);

        $this->applyExpectingGuardAbort('AND u.`verified` = 0', 'AND 1 = 1');

        $this->assertNothingDeleted([self::VERIFIED]);
    }

    public function testMigrationNeverNamesEmailColumn(): void
    {
        // phpunit-hygiene-allow: the property under test is the migration text itself (it must not name the address column)
        $sql = file_get_contents(self::migrationPath());

        self::assertIsString($sql);
        self::assertFalse(stripos($sql, 'email'), 'the migration must never name the address column');
    }

    public function testMigrationPathFallsBackWhenEnvUnsetOrEmpty(): void
    {
        $saved = getenv('PURGE_MIGRATION_PATH');
        try {
            putenv('PURGE_MIGRATION_PATH');
            $unset = self::migrationPath();
            putenv('PURGE_MIGRATION_PATH=');
            $empty = self::migrationPath();
        } finally {
            if ($saved === false) {
                putenv('PURGE_MIGRATION_PATH');
            } else {
                putenv('PURGE_MIGRATION_PATH=' . $saved);
            }
        }

        foreach ([$unset, $empty] as $path) {
            self::assertStringEndsWith('_purge_spam_auth_users.sql', $path);
            self::assertFileExists($path);
        }
    }

    // ── Helpers ────────────────────────────────────────────────────────────────

    private static function migrationPath(): string
    {
        $override = getenv('PURGE_MIGRATION_PATH');
        if (is_string($override) && $override !== '') {
            return $override;
        }

        $matches = glob(__DIR__ . '/../../migrations/*_purge_spam_auth_users.sql');
        self::assertIsArray($matches);
        self::assertCount(1, $matches, 'expected exactly one *_purge_spam_auth_users.sql migration');

        return $matches[0];
    }

    private function applyMigration(?string $needle = null, string $replacement = ''): void
    {
        // phpunit-hygiene-allow: the test applies the shipped migration file, not a transcription of it
        $sql = file_get_contents(self::migrationPath());
        self::assertIsString($sql);
        if ($needle !== null) {
            self::assertSame(1, substr_count($sql, $needle), "needle drifted in the migration: $needle");
            $sql = str_replace($needle, $replacement, $sql);
        }
        self::assertTrue($this->db->multi_query($sql), $this->db->error);
        // The guard SELECT returns a result set. Read and free it, or next_result() stalls on it.
        do {
            $result = $this->db->store_result();
            if ($result instanceof \mysqli_result) {
                $result->free();
            }
        } while ($this->db->more_results() && $this->db->next_result());
    }

    private function applyExpectingGuardAbort(?string $needle = null, string $replacement = ''): void
    {
        try {
            $this->applyMigration($needle, $replacement);
        } catch (\mysqli_sql_exception $e) {
            self::assertSame(1242, $e->getCode(), 'the guard must abort with error 1242');
            return;
        }
        self::fail('the guard did not abort');
    }

    private function seedUser(int $id, string $username, int $verified, string $registeredExpr, ?string $lastLoginExpr): void
    {
        $login = $lastLoginExpr ?? 'NULL';
        $stmt = $this->db->prepare(
            "INSERT INTO auth_users (id, email, password, username, verified, registered, last_login)
             VALUES (?, ?, 'x', ?, ?, $registeredExpr, $login)
             ON DUPLICATE KEY UPDATE email = VALUES(email), username = VALUES(username),
                 verified = VALUES(verified), registered = VALUES(registered), last_login = VALUES(last_login)"
        );
        self::assertNotFalse($stmt, $this->db->error);
        $address = $username . '@example.invalid';
        $stmt->bind_param('issi', $id, $address, $username, $verified);
        $stmt->execute();
        $stmt->close();
    }

    private function seedChildren(int $id): void
    {
        $tag = substr(md5((string) $id), 0, 12);
        $address = 'child' . $id . '@example.invalid';
        $statements = [
            "INSERT INTO auth_users_confirmations (user_id, email, selector, token, expires) VALUES ($id, '$address', 'c$tag', 'tok', 4000000000)",
            "INSERT INTO auth_users_otps (user_id, mechanism, selector, token) VALUES ($id, 1, 'o$tag', 'tok')",
            "INSERT INTO auth_users_2fa (user_id, mechanism, created_at) VALUES ($id, 1, 1)",
            "INSERT INTO auth_users_audit_log (user_id, event_at, event_type) VALUES ($id, 1, 'purge_test')",
            "INSERT INTO auth_users_remembered (`user`, selector, token, expires) VALUES ($id, 'm$tag', 'tok', 4000000000)",
            "INSERT INTO auth_users_resets (`user`, selector, token, expires) VALUES ($id, 'r$tag', 'tok', 4000000000)",
        ];
        foreach ($statements as $statement) {
            $this->db->query($statement);
        }
    }

    private function childCount(int $id): int
    {
        return $this->scalar(
            "SELECT (SELECT COUNT(*) FROM auth_users_confirmations WHERE user_id = $id)
                  + (SELECT COUNT(*) FROM auth_users_otps WHERE user_id = $id)
                  + (SELECT COUNT(*) FROM auth_users_2fa WHERE user_id = $id)
                  + (SELECT COUNT(*) FROM auth_users_audit_log WHERE user_id = $id)
                  + (SELECT COUNT(*) FROM auth_users_remembered WHERE `user` = $id)
                  + (SELECT COUNT(*) FROM auth_users_resets WHERE `user` = $id)"
        );
    }

    private function scalar(string $sql): int
    {
        $result = $this->db->query($sql);
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_row();
        $result->free();
        self::assertIsArray($row);

        return (int) $row[0];
    }

    private function userExists(int $id): bool
    {
        return $this->scalar("SELECT COUNT(*) FROM auth_users WHERE id = $id") === 1;
    }

    private function seedApiKey(int $userId): void
    {
        $hash = hash('sha256', 'purge-test-' . $userId);
        $this->db->query(
            "INSERT INTO ibl_api_keys (user_id, key_hash, key_prefix, owner_name)
             VALUES ($userId, '$hash', 'purgetst', 'purge test')"
        );
    }

    private function seedSheetConnection(int $userId): void
    {
        $this->db->query(
            "INSERT INTO ibl_google_sheet_connections (user_id, refresh_token_enc, spreadsheet_id, spreadsheet_url)
             VALUES ($userId, 'enc', 'sheet-$userId', 'https://example.invalid/sheet-$userId')"
        );
    }

    private function seedEvent(string $username): void
    {
        $stmt = $this->db->prepare("INSERT INTO ibl_events (request_uri, username) VALUES ('/purge-test', ?)");
        self::assertNotFalse($stmt, $this->db->error);
        $stmt->bind_param('s', $username);
        $stmt->execute();
        $stmt->close();
    }

    private function seedAdminAudit(int $adminId, int $targetId): void
    {
        $this->db->query(
            "INSERT INTO auth_users_audit_log (user_id, event_at, event_type, admin_id)
             VALUES ($targetId, 1, 'purge_test_admin', $adminId)"
        );
    }

    private function linkGm(string $username): void
    {
        $stmt = $this->db->prepare('UPDATE ibl_team_info SET gm_username = ? WHERE teamid = 1');
        self::assertNotFalse($stmt, $this->db->error);
        $stmt->bind_param('s', $username);
        $stmt->execute();
        self::assertSame(1, $stmt->affected_rows, 'team 1 must exist and change');
        $stmt->close();
    }

    private function seedSpamWithChildren(): void
    {
        $this->seedUser(self::SPAM, 'purge_spam', 0, self::AGED_30_DAYS, null);
        $this->seedChildren(self::SPAM);
    }

    /**
     * After an aborted run the spam account and its six child rows are all still present.
     *
     * @param list<int> $alsoPresent
     */
    private function assertNothingDeleted(array $alsoPresent): void
    {
        self::assertTrue($this->userExists(self::SPAM), 'the guard must abort before any delete');
        self::assertSame(6, $this->childCount(self::SPAM), 'child rows must survive an aborted run');
        foreach ($alsoPresent as $id) {
            self::assertTrue($this->userExists($id), "account $id must survive an aborted run");
        }
    }

    private function seedWholeTable(): void
    {
        $this->seedUser(self::SPAM, 'purge_spam', 0, self::AGED_30_DAYS, null);
        $this->seedChildren(self::SPAM);
        $this->seedUser(self::RECENT, 'purge_recent', 0, self::AGED_13_DAYS, null);
        $this->seedUser(self::VERIFIED, 'purge_verified', 1, self::AGED_30_DAYS, null);
        $this->seedChildren(self::VERIFIED);
        $this->seedUser(self::LOGGED_IN, 'purge_login', 0, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedUser(self::API_KEY, 'purge_apikey', 0, self::AGED_30_DAYS, null);
        $this->seedApiKey(self::API_KEY);
        $this->seedUser(self::GM_LINK, 'purge_gm', 0, self::AGED_30_DAYS, null);
        $this->linkGm('purge_gm');
        $this->seedUser(self::SHEET, 'purge_sheet', 0, self::AGED_30_DAYS, null);
        $this->seedSheetConnection(self::SHEET);
        $this->seedUser(self::EVENT, 'purge_event', 0, self::AGED_30_DAYS, null);
        $this->seedEvent('purge_event');
        $this->seedUser(self::ADMIN, 'purge_admin', 0, self::AGED_30_DAYS, null);
        $this->seedAdminAudit(self::ADMIN, self::VERIFIED);
        $this->seedUser(self::KEPT_ACCOUNT, 'Smandel999', 0, self::AGED_30_DAYS, null);
        $this->seedUser(self::NAMED_EDDIE, 'EddieZer', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedChildren(self::NAMED_EDDIE);
        $this->seedUser(self::NAMED_PHILIP, 'PhilipAmerb', 1, self::AGED_30_DAYS, self::LOGIN_YESTERDAY);
        $this->seedChildren(self::NAMED_PHILIP);
    }

    /**
     * Presence of every seeded account plus child counts, to compare two runs.
     *
     * @return array<int, array{bool, int}>
     */
    private function snapshot(): array
    {
        $ids = [
            self::SPAM, self::RECENT, self::VERIFIED, self::LOGGED_IN, self::API_KEY, self::GM_LINK,
            self::SHEET, self::EVENT, self::ADMIN, self::KEPT_ACCOUNT, self::NAMED_EDDIE, self::NAMED_PHILIP,
        ];
        $snapshot = [];
        foreach ($ids as $id) {
            $snapshot[$id] = [$this->userExists($id), $this->childCount($id)];
        }

        return $snapshot;
    }
}
