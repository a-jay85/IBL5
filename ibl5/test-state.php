<?php // phpcs:ignore -- test-state endpoint for E2E testing

declare(strict_types=1);

/**
 * E2E Test State Control Endpoint
 *
 * Allows Playwright tests to read/write ibl_settings for deterministic test state.
 * Gated by E2E_TESTING environment variable — returns 403 in production.
 *
 * GET  → returns all ibl_settings as JSON {"name": "value", ...}
 * POST → accepts JSON body {"Setting Name": "value", ...}
 *        returns {"previous": {...}, "applied": {...}}
 */

// Environment gate: check getenv first, then fall back to .env.test file
$allowed = getenv('E2E_TESTING') === '1';

if (!$allowed) {
    $envFile = __DIR__ . '/.env.test';
    if (file_exists($envFile)) {
        $lines = file($envFile, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
        if ($lines !== false) {
            foreach ($lines as $line) {
                $line = trim($line);
                if ($line === '' || $line[0] === '#') {
                    continue;
                }
                if (str_starts_with($line, 'E2E_TESTING=1')) {
                    $allowed = true;
                    break;
                }
            }
        }
    }
}

if (!$allowed) {
    http_response_code(403);
    header('Content-Type: application/json');
    echo json_encode(['error' => 'E2E_TESTING is not enabled']);
    exit;
}

// Minimal bootstrap — config.php for DB credentials, Composer autoloader for
// the delight-auth seeding actions below (reset/confirm user fixtures). Both
// requires sit after the E2E_TESTING gate, so neither loads in production.
require __DIR__ . '/config.php';
require_once __DIR__ . '/vendor/autoload.php';

// In git worktrees vendor/ is symlinked to the main repo, so Composer resolves
// classes/ through the symlink's realpath and app classes (e.g. PdoConnection)
// fail to load. Mirror mainfile.php's worktree fallback autoloader so the
// seeding actions below can reach classes/. No-op in CI (vendor/ is real).
if (is_link(__DIR__ . '/vendor')) {
    $worktreeClasses = realpath(__DIR__ . '/classes');
    if ($worktreeClasses !== false) {
        spl_autoload_register(static function (string $class) use ($worktreeClasses): void {
            $file = $worktreeClasses . '/' . str_replace('\\', '/', $class) . '.php';
            if (file_exists($file)) {
                require $file;
            }
        }, true, true);
    }
}

/** @var string $dbhost */
/** @var string $dbuname */
/** @var string $dbpass */
/** @var string $dbname */

/**
 * Build a Delight\Auth\Auth instance over the shared PDO connection.
 *
 * Mirrors classes/Auth/AuthService.php's construction (prefix 'auth_') but with
 * throttling disabled — E2E seeds many accounts and must not trip the lockout.
 * Used only by the seed-reset-user / seed-confirm-user actions.
 */
function e2eAuth(): \Delight\Auth\Auth
{
    return new \Delight\Auth\Auth(
        \Database\PdoConnection::getInstance(),
        null,
        'auth_',
        false,
    );
}

$db = new mysqli($dbhost, $dbuname, $dbpass, $dbname);
if ($db->connect_error) {
    http_response_code(500);
    header('Content-Type: application/json');
    echo json_encode(['error' => 'Database connection failed']);
    exit;
}
$db->set_charset('utf8mb4');

// Allowlist of mutable settings
$ALLOWLIST = [
    'Current Season Phase',
    'Current Season Ending Year',
    'Allow Trades',
    'Allow Waiver Moves',
    'Show Draft Link',
    'Trivia Mode',
    'ASG Voting',
    'EOY Voting',
    'Free Agency Notifications',
];

$method = $_SERVER['REQUEST_METHOD'];
$action = $_GET['action'] ?? '';
header('Content-Type: application/json');

// Every action this harness answers, in the `$method === X && $action === Y`
// branches below. KEEP IN SYNC when adding a branch — a missing entry makes the
// new action 400 immediately, which is loud rather than silent.
$knownActions = [
    'cash-leg-offer',
    'clear-fa-offers',
    'clear-throttle',
    'clear-trade-offers',
    'contract-state',
    'count-demands',
    'count-fa-stories',
    'college-namesake-plant',
    'college-namesake-read',
    'college-namesake-restore',
    'count-shadow-rows',
    'delete-awards-after',
    'delete-google-sheet-connection',
    'delete-planted-player',
    'delete-test-user',
    'draft-prospect-plant',
    'draft-prospect-read',
    'draft-prospect-remove',
    'engine-binary-ready',
    'get-allstar-ids',
    'get-allstar-name',
    'get-awards',
    'get-draft-class',
    'get-google-sheet-connection',
    'get-pick-rollover',
    'get-plr-snapshots',
    'get-retirees',
    'get-votes',
    'offseason-export-plant',
    'offseason-export-restore',
    'plant-retiree-save',
    'render-allstar-rename',
    'reset-allstar-names',
    'reset-demands',
    'reset-draft-order',
    'reset-draft-pick',
    'set-season-draft-pick',
    'reset-extension',
    'reset-fa-offers',
    'reset-fa-signings',
    'reset-rookie-option',
    'reset-saved-dc-names',
    'reset-trade-offers',
    'reset-vote',
    'reset-waiver-player',
    'restore-draft-class',
    'waived-contract-player',
    'revoke-api-key',
    'rollover-backups-writable',
    'rollover-plant-save',
    'rollover-restore',
    'rollover-snapshot',
    'rollover-status',
    'saved-rows',
    'seed-api-key',
    'seed-confirm-user',
    'seed-google-sheet-connection',
    'seed-reset-user',
    'set-award',
    'stale-trade-offer',
    'cash-trade-offer',
    'trade-readback-plant',
    'trade-readback-restore',
    'trade-readback-story',
    'clear-shadow-rows',
    'falsify-standings',
    'sim-save-plant',
    'sim-save-remove',
    'tradition-plant',
    'tradition-restore',
    'waived-trade-offer',
    'set-champion',
    'set-draft-pick-notes',
    'set-eoy-votes',
    'set-leaders-htm',
    'set-offseason-step-log',
    'set-pick-rollover-fixture',
    'set-player-name',
    'set-stat-leader-files',
    'set-title-fixture',
    'shadow-log',
    'snapshot-draft-class',
    'trade-note-cleanup',
    'trade-note-create-offer',
    'trade-note-create-rival',
    'trade-note-state',
    'trade-note-waive-player',
];

// A named-but-unrecognised action is a client mistake, not a method mistake.
// This guard sits ABOVE every branch rather than beside the trailing 405,
// because the bare `$method === 'GET'` settings dump near the end of this file
// is a catch-all: without this, a typo'd action silently returned the league
// settings with HTTP 200. A wrong-METHOD call on a KNOWN action deliberately
// falls through untouched (405, or the GET settings dump) — this rejects
// unknown names only, never a live action. The 400 is what surfaces a typo'd
// `setup=` in a `vr:` cell (ADR-0126) in the PR comment instead of a mystery.
if ($action !== '' && !in_array($action, $knownActions, true)) {
    http_response_code(400);
    echo json_encode(['error' => 'Unknown action: ' . $action]);
    $db->close();
    exit;
}

// Google Sheets card and API key card fixtures, all scoped to the E2E regular
// user, named by ?username= (the PHP container does not get
// IBL_TEST_USER_REGULAR; only the Playwright container does). The seeded token
// is a fixed fake encrypted with GOOGLE_TOKEN_KEY; nothing here calls Google.
// The seeded API key is a hash of random bytes, so no plaintext key matches it.
if (in_array($action, ['seed-google-sheet-connection', 'get-google-sheet-connection', 'delete-google-sheet-connection', 'seed-api-key', 'revoke-api-key'], true)) {
    $regularName = $_GET['username'] ?? '';
    $regular = is_string($regularName) && $regularName !== ''
        ? (new \Repositories\TeamIdentityRepository($db))->getUserByUsername($regularName)
        : null;
    if ($regular === null) {
        http_response_code(400);
        echo json_encode(['error' => 'username is missing or unknown']);
        $db->close();
        exit;
    }
    $regularId = (int) $regular['user_id'];
    $googleRepo = new \GoogleSheets\GoogleSheetConnectionRepository($db);

    // POST ?action=seed-google-sheet-connection&username=NAME&status=active|broken&reason=<REASON_*>
    if ($method === 'POST' && $action === 'seed-google-sheet-connection') {
        $googleRepo->upsert(
            $regularId,
            \Security\SecretBox::fromEnv()->encrypt('e2e-fake-refresh-token'),
            'e2e-sheet-id',
            'https://docs.google.com/spreadsheets/d/e2e-sheet-id/edit'
        );
        if (($_GET['status'] ?? '') === 'broken') {
            $reason = is_string($_GET['reason'] ?? null) ? $_GET['reason'] : 'invalid_grant';
            $googleRepo->markBroken($regularId, $reason);
        }
        echo json_encode(['seeded' => $regularId]);
        $db->close();
        exit;
    }

    // GET ?action=get-google-sheet-connection&username=NAME — {status, broken_reason} or 404
    if ($method === 'GET' && $action === 'get-google-sheet-connection') {
        $row = $googleRepo->findByUserId($regularId);
        if ($row === null) {
            http_response_code(404);
            echo json_encode(['error' => 'no connection']);
        } else {
            echo json_encode(['status' => $row['status'], 'broken_reason' => $row['broken_reason']]);
        }
        $db->close();
        exit;
    }

    // DELETE ?action=delete-google-sheet-connection&username=NAME
    if ($method === 'DELETE' && $action === 'delete-google-sheet-connection') {
        $googleRepo->deleteByUserId($regularId);
        echo json_encode(['deleted' => true]);
        $db->close();
        exit;
    }

    $apiKeysRepo = new \ApiKeys\ApiKeysRepository($db);

    // POST ?action=seed-api-key&username=NAME. The ApiKeys card renders from the
    // newest row, so this row shows the key card until revoke-api-key runs.
    if ($method === 'POST' && $action === 'seed-api-key') {
        $keyHash = hash('sha256', random_bytes(32));
        $apiKeysRepo->createKey(
            $regularId,
            $keyHash,
            substr($keyHash, 0, 8),
            is_string($regularName) ? $regularName : ''
        );
        echo json_encode(['seeded' => $regularId]);
        $db->close();
        exit;
    }

    // DELETE ?action=revoke-api-key&username=NAME. Revokes every key the user
    // holds; getUserKeyStatus() then returns null and the key card is hidden.
    if ($method === 'DELETE' && $action === 'revoke-api-key') {
        $apiKeysRepo->revokeByUserId($regularId);
        echo json_encode(['revoked' => true]);
        $db->close();
        exit;
    }
}

// DELETE ?action=clear-throttle — clear auth throttling for E2E login
if ($method === 'DELETE' && $action === 'clear-throttle') {
    $db->query('DELETE FROM auth_users_throttling WHERE 1=1');
    echo json_encode(['cleared' => $db->affected_rows]);
    $db->close();
    exit;
}

// DELETE ?action=reset-extension&pid=N — reset rolling player's contract back
// to seed values after a contract-extension submission test. Scaffolded for
// PR-B's contract-extension flow; pid=30 (Extension Vet, Metros) is the only
// supported player today since it's the seed fixture for that test. See
// tests/e2e/fixtures/ci-seed.sql for the source-of-truth values.
if ($method === 'DELETE' && $action === 'reset-extension') {
    $pid = (int)($_GET['pid'] ?? 0);
    if ($pid !== 30) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-extension only supports pid=30 (Extension Vet seed)']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare(
        'UPDATE ibl_plr SET cy = 2, cyt = 2,
            salary_yr1 = 1500, salary_yr2 = 1650,
            salary_yr3 = 0, salary_yr4 = 0, salary_yr5 = 0, salary_yr6 = 0
         WHERE pid = ?'
    );
    $stmt->bind_param('i', $pid);
    $stmt->execute();
    $reset = $stmt->affected_rows > 0 ? 1 : 0;
    $stmt->close();
    // Also reset the team-level extension flags for Metros (teamid=1) so
    // repeated local runs are idempotent — the processExtension() happy path
    // sets Used_Extension_This_Season=1 on accept; without this reset the next
    // run's Block 1 sees "already used" on its first request.
    $db->query(
        'UPDATE ibl_team_info SET Used_Extension_This_Season = 0, Used_Extension_This_Chunk = 0
         WHERE teamid = 1'
    );
    echo json_encode(['reset' => $reset]);
    $db->close();
    exit;
}

// DELETE ?action=reset-draft-order&year=N — clear ibl_draft rows for one
// season year and flip `Draft Order Finalized` back to 'No', allowing repeat
// runs of the ProjectedDraftOrder save_order test. ProjectedDraftOrderService::
// saveLotteryOrder writes draft slots to ibl_draft (not ibl_draft_picks, the
// pick-ownership table) and sets the finalized flag as a side effect; both
// must be reset for a clean slate.
if ($method === 'DELETE' && $action === 'reset-draft-order') {
    $year = (int)($_GET['year'] ?? 0);
    if ($year < 1900 || $year > 2200) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-draft-order requires a valid year']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('DELETE FROM ibl_draft WHERE year = ?');
    $stmt->bind_param('i', $year);
    $stmt->execute();
    $cleared = $stmt->affected_rows;
    $stmt->close();
    $db->query("UPDATE ibl_settings SET setting_value = 'No' WHERE setting_key = 'Draft Order Finalized' AND league = 'ibl'");
    echo json_encode(['cleared' => $cleared]);
    $db->close();
    exit;
}

// DELETE ?action=delete-test-user&username=NAME — remove a registration-test
// user from auth_users. Refuses to delete usernames that do not start with
// the `e2e_` prefix so the endpoint cannot wipe real accounts even if
// E2E_TESTING is mistakenly enabled in a non-test environment.
if ($method === 'DELETE' && $action === 'delete-test-user') {
    $username = (string)($_GET['username'] ?? '');
    if (!str_starts_with($username, 'e2e_')) {
        http_response_code(400);
        echo json_encode(['error' => 'delete-test-user only accepts usernames starting with e2e_']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('DELETE FROM auth_users WHERE username = ?');
    $stmt->bind_param('s', $username);
    $stmt->execute();
    $deleted = $stmt->affected_rows;
    $stmt->close();
    echo json_encode(['deleted' => $deleted]);
    $db->close();
    exit;
}

// POST ?action=seed-reset-user — create a VERIFIED e2e_reset_<rand> account
// and generate a real password-reset selector/token pair via the delight-auth
// library. The reset row stores a password_hash() digest of the token, so a
// raw SQL INSERT cannot mint a usable pair — only forgotPassword()'s callback
// can. forgotPassword() requires a confirmed account, so we register then
// immediately confirm before requesting the reset. Returns the pair plus the
// known oldPassword so the E2E can prove the new password works / old fails.
if ($method === 'POST' && $action === 'seed-reset-user') {
    $rand = bin2hex(random_bytes(4));
    $username = 'e2e_reset_' . $rand;
    $email = $username . '@example.test';
    $oldPassword = 'OldPass!' . $rand;
    try {
        $auth = e2eAuth();
        $confirm = ['selector' => '', 'token' => ''];
        $auth->register($email, $oldPassword, $username, function (string $selector, string $token) use (&$confirm): void {
            $confirm['selector'] = $selector;
            $confirm['token'] = $token;
        });
        $auth->confirmEmail($confirm['selector'], $confirm['token']);

        $reset = ['selector' => '', 'token' => ''];
        $auth->forgotPassword($email, function (string $selector, string $token) use (&$reset): void {
            $reset['selector'] = $selector;
            $reset['token'] = $token;
        });
    } catch (\Throwable $e) {
        http_response_code(500);
        echo json_encode(['error' => 'seed-reset-user failed: ' . $e->getMessage()]);
        $db->close();
        exit;
    }
    echo json_encode([
        'username' => $username,
        'email' => $email,
        'selector' => $reset['selector'],
        'token' => $reset['token'],
        'oldPassword' => $oldPassword,
    ]);
    $db->close();
    exit;
}

// POST ?action=seed-confirm-user — register an UNVERIFIED e2e_confirm_<rand>
// account and capture the confirmation selector/token from the registration
// email callback, so the confirm_email success round-trip can be driven E2E.
if ($method === 'POST' && $action === 'seed-confirm-user') {
    $rand = bin2hex(random_bytes(4));
    $username = 'e2e_confirm_' . $rand;
    $email = $username . '@example.test';
    $password = 'ConfirmPass!' . $rand;
    try {
        $auth = e2eAuth();
        $confirm = ['selector' => '', 'token' => ''];
        $auth->register($email, $password, $username, function (string $selector, string $token) use (&$confirm): void {
            $confirm['selector'] = $selector;
            $confirm['token'] = $token;
        });
    } catch (\Throwable $e) {
        http_response_code(500);
        echo json_encode(['error' => 'seed-confirm-user failed: ' . $e->getMessage()]);
        $db->close();
        exit;
    }
    echo json_encode([
        'username' => $username,
        'email' => $email,
        'selector' => $confirm['selector'],
        'token' => $confirm['token'],
    ]);
    $db->close();
    exit;
}

// Season rollover fixtures. Playwright calls them through
// tests/e2e/helpers/season-rollover.ts. They run here because the updater runs as
// this web user too: a folder the updater creates can only be removed by its owner.
//   GET    ?action=rollover-backups-writable&year=2026   changes nothing
//   DELETE ?action=rollover-snapshot   copy every table to a side database
//   DELETE ?action=rollover-plant-save&year=2026&folder=current|next&lge=1|0&odd=1
//   GET    ?action=rollover-status&year=2026
//   DELETE ?action=rollover-restore&year=2026
// `year` is the season ending year before the rollover. The planted save is
// for the season after it and holds made-up data only. Adding `&ahead=2` to
// rollover-plant-save makes the save two seasons ahead of `year` instead of one.
if (in_array($action, ['rollover-backups-writable', 'rollover-snapshot', 'rollover-plant-save', 'rollover-status', 'rollover-restore'], true)
    && $method === (in_array($action, ['rollover-backups-writable', 'rollover-status'], true) ? 'GET' : 'DELETE')
) {
    $marker = 'ibl5-e2e-season-rollover';
    $teamName = 'E2E Rollover Team';
    $snapshotDb = $dbname . '_e2e_rollover';

    $year = (int) ($_GET['year'] ?? 0);
    if ($action !== 'rollover-snapshot' && ($year < 1990 || $year > 2098)) {
        http_response_code(400);
        echo json_encode(['error' => $action . ' requires year=1990..2098']);
        $db->close();
        exit;
    }
    $backups = __DIR__ . '/backups';
    $currentDir = $backups . '/' . \BulkImport\BackupArchiveLocator::seasonLabel($year - 1, $year);
    $nextDir = $backups . '/' . \BulkImport\BackupArchiveLocator::seasonLabel($year, $year + 1);

    $listFiles = static fn (string $dir): array => is_dir($dir)
        ? array_values(array_diff(scandir($dir) ?: [], ['.', '..']))
        : [];
    // The zip comment marks a save as ours. It survives the updater's move and
    // rename, so restore never deletes a save it did not plant.
    $isPlanted = static function (string $path) use ($marker): bool {
        $zip = new ZipArchive();
        if (!is_file($path) || $zip->open($path, ZipArchive::RDONLY) !== true) {
            return false;
        }
        $comment = $zip->getArchiveComment();
        $zip->close();

        return $comment === $marker;
    };
    $baseTables = static function (string $schema) use ($db): array {
        $stmt = $db->prepare("SELECT table_name AS t FROM information_schema.tables WHERE table_schema = ? AND table_type = 'BASE TABLE' ORDER BY table_name");
        $stmt->bind_param('s', $schema);
        $stmt->execute();
        $names = array_column($stmt->get_result()->fetch_all(MYSQLI_ASSOC), 't');
        $stmt->close();

        return $names;
    };
    // Generated columns reject explicit values, so copies name the stored columns.
    $storedColumns = static function (string $table) use ($db, $dbname): string {
        $stmt = $db->prepare("SELECT column_name AS c FROM information_schema.columns WHERE table_schema = ? AND table_name = ? AND COALESCE(generation_expression, '') = '' ORDER BY ordinal_position");
        $stmt->bind_param('ss', $dbname, $table);
        $stmt->execute();
        $names = array_column($stmt->get_result()->fetch_all(MYSQLI_ASSOC), 'c');
        $stmt->close();

        return '`' . implode('`, `', $names) . '`';
    };

    try {
        $db->query('SET FOREIGN_KEY_CHECKS = 0');
        $db->query("SET SESSION sql_mode = CONCAT(@@sql_mode, ',NO_AUTO_VALUE_ON_ZERO')");

        if ($action === 'rollover-backups-writable') {
            // A worktree stack mounts backups read-only. A missing folder counts as
            // writable when its parent is, because rollover-plant-save creates it.
            $writable = is_writable(is_dir($backups) ? $backups : __DIR__);
            foreach ([$currentDir, $nextDir] as $dir) {
                $writable = $writable && (!is_dir($dir) || is_writable($dir));
            }
            $response = ['writable' => $writable];
        } elseif ($action === 'rollover-snapshot') {
            // `_complete` is created last. A side database without it is a
            // half-made copy and must not be restored from.
            if (in_array('_complete', $baseTables($snapshotDb), true)) {
                throw new RuntimeException('a snapshot already exists; call rollover-restore first');
            }
            $db->query("DROP DATABASE IF EXISTS `{$snapshotDb}`");
            $db->query("CREATE DATABASE `{$snapshotDb}`");
            $tables = $baseTables($dbname);
            foreach ($tables as $table) {
                $columns = $storedColumns($table);
                $db->query("CREATE TABLE `{$snapshotDb}`.`{$table}` LIKE `{$dbname}`.`{$table}`");
                $db->query("INSERT INTO `{$snapshotDb}`.`{$table}` ({$columns}) SELECT {$columns} FROM `{$dbname}`.`{$table}`");
            }
            $db->query("CREATE TABLE `{$snapshotDb}`.`_complete` (id INT PRIMARY KEY)");
            $response = ['tables' => count($tables)];
        } elseif ($action === 'rollover-plant-save') {
            $dir = ($_GET['folder'] ?? '') === 'next' ? $nextDir : $currentDir;
            $withLge = ($_GET['lge'] ?? '1') === '1';
            // The .lge stores the season's beginning year.
            $lgeBeginningYear = ($_GET['ahead'] ?? '1') === '2' ? $year + 1 : $year;
            foreach ($listFiles($dir) as $file) {
                if (!$isPlanted($dir . '/' . $file)) {
                    throw new RuntimeException(basename($dir) . ' already holds files this fixture did not plant');
                }
            }
            foreach ([$backups, $dir] as $path) {
                if (!is_dir($path)) {
                    // mkdir's mode goes through umask, so chmod sets the real one:
                    // the web user and the checkout owner both need write access.
                    if (!mkdir($path) || !chmod($path, 0777)) {
                        throw new RuntimeException('could not create ' . $path);
                    }
                }
            }

            // A full-size .lge: header, one team, then the season fields.
            $lge = str_repeat(' ', \LeagueConfig\LgeFileParser::FILE_SIZE);
            $put = static function (int $offset, string $value) use (&$lge): void {
                $lge = substr_replace($lge, $value, $offset, strlen($value));
            };
            $team = \LeagueConfig\LgeFileParser::TEAM_ENTRIES_OFFSET;
            $put(0, '8 teams per conference');
            $put($team, $teamName);
            $put($team + 32, 'Human');
            $put($team + 40, 'Eastern');
            $put($team + 56, 'Atlantic');
            $put(\LeagueConfig\LgeFileParser::SEASON_INFO_OFFSET, (string) $lgeBeginningYear . '0');
            $put(\LeagueConfig\LgeFileParser::SEASON_INFO_OFFSET + 10, ' 1');

            $odd = ($_GET['odd'] ?? '0') === '1';
            $name = $odd ? 'older-new-season.zip' : basename($nextDir) . '_01_preseason.zip';
            $zip = new ZipArchive();
            if ($zip->open($dir . '/' . $name, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== true
                || !$zip->addFromString($withLge ? 'IBL5.lge' : 'readme.txt', $withLge ? $lge : $marker)
                || !$zip->setArchiveComment($marker)
                || !$zip->close()
                || !chmod($dir . '/' . $name, 0666)
            ) {
                throw new RuntimeException('could not write ' . $name);
            }
            if ($odd && !touch($dir . '/' . $name, time() - 3600)) {
                throw new RuntimeException('could not date ' . $name);
            }
            $response = ['file' => $name, 'folder' => basename($dir)];
        } elseif ($action === 'rollover-status') {
            $stmt = $db->prepare('SELECT team_name FROM ibl_league_config WHERE season_ending_year = ? ORDER BY team_slot');
            $newYear = $year + 1;
            $stmt->bind_param('i', $newYear);
            $stmt->execute();
            $teams = array_column($stmt->get_result()->fetch_all(MYSQLI_ASSOC), 'team_name');
            $stmt->close();
            $response = [
                'current_folder' => $listFiles($currentDir),
                'next_folder' => $listFiles($nextDir),
                'next_season_config_teams' => $teams,
            ];
        } else {
            $restored = [];
            $snapshotTables = $baseTables($snapshotDb);
            if (in_array('_complete', $snapshotTables, true)) {
                $db->begin_transaction();
                foreach (array_diff($snapshotTables, ['_complete']) as $table) {
                    $sums = $db->query("CHECKSUM TABLE `{$dbname}`.`{$table}`, `{$snapshotDb}`.`{$table}`")->fetch_all(MYSQLI_ASSOC);
                    if ($sums[0]['Checksum'] === $sums[1]['Checksum']) {
                        continue;
                    }
                    $columns = $storedColumns($table);
                    $db->query("DELETE FROM `{$dbname}`.`{$table}`");
                    $db->query("INSERT INTO `{$dbname}`.`{$table}` ({$columns}) SELECT {$columns} FROM `{$snapshotDb}`.`{$table}`");
                    $restored[] = $table;
                }
                $db->commit();
            }
            $db->query("DROP DATABASE IF EXISTS `{$snapshotDb}`");

            foreach ([$currentDir, $nextDir] as $dir) {
                foreach ($listFiles($dir) as $file) {
                    if ($isPlanted($dir . '/' . $file) && !unlink($dir . '/' . $file)) {
                        throw new RuntimeException('could not delete ' . $file);
                    }
                }
                if (is_dir($dir) && $listFiles($dir) === [] && !rmdir($dir)) {
                    throw new RuntimeException('could not remove ' . $dir);
                }
            }
            $response = ['restored_tables' => $restored];
        }
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// True while rollover-snapshot holds a full copy that rollover-restore can put back.
$hasRolloverSnapshot = static function () use ($db, $dbname): bool {
    $stmt = $db->prepare("SELECT 1 FROM information_schema.tables WHERE table_schema = ? AND table_name = '_complete'");
    $snapshotDb = $dbname . '_e2e_rollover';
    $stmt->bind_param('s', $snapshotDb);
    $stmt->execute();
    $found = $stmt->get_result()->num_rows > 0;
    $stmt->close();

    return $found;
};

// Empty the shadow tables, so the engine spec can see one run write rows. Rows from an
// older run go too, and only rollover-restore puts those back, so it refuses without
// that snapshot.
if ($method === 'DELETE' && $action === 'clear-shadow-rows') {
    if (!$hasRolloverSnapshot()) {
        http_response_code(409);
        echo json_encode(['error' => 'clear-shadow-rows needs a rollover-snapshot to restore from']);
        $db->close();
        exit;
    }
    $db->query('DELETE FROM ibl_box_scores_engine_shadow');
    $db->query('DELETE FROM ibl_box_scores_engine_shadow_teams');
    echo json_encode(['success' => true]);
    $db->close();
    exit;
}

// POST ?action=falsify-standings: overwrite every saved record with values no season
// gives, so a spec can prove that the next updater press saved new ones. Only
// rollover-restore puts the old rows back, so it refuses without that snapshot.
if ($method === 'POST' && $action === 'falsify-standings') {
    if (!$hasRolloverSnapshot()) {
        http_response_code(409);
        echo json_encode(['error' => 'falsify-standings needs a rollover-snapshot to restore from']);
        $db->close();
        exit;
    }
    $db->query("UPDATE ibl_standings SET wins = 0, losses = 99, pct = 0, league_record = '0-99', conf_gb = 99.9, div_gb = 99.9");
    echo json_encode(['falsified' => $db->affected_rows]);
    $db->close();
    exit;
}

// Sim save fixtures for the engine spec. Playwright calls them through
// tests/e2e/helpers/season-rollover.ts.
//   POST   ?action=sim-save-plant&year=YYYY   plant a .sch/.sco save the updater can load
//   DELETE ?action=sim-save-remove&year=YYYY  delete only the saves this action planted
// The save holds one newly played game and one unplayed game. Both go into the
// tracked IBL5.sch bytes, so every other game stays as it is.
if (($action === 'sim-save-plant' && $method === 'POST') || ($action === 'sim-save-remove' && $method === 'DELETE')) {
    $marker = 'ibl5-e2e-sim-save';
    $year = (int) ($_GET['year'] ?? 0);
    if ($year < 1990 || $year > 2098) {
        http_response_code(400);
        echo json_encode(['error' => $action . ' requires year=1990..2098']);
        $db->close();
        exit;
    }
    $label = \BulkImport\BackupArchiveLocator::seasonLabel($year - 1, $year);
    $backups = __DIR__ . '/backups';
    $dir = $backups . '/' . $label;
    $listFiles = static fn (): array => is_dir($dir)
        ? array_values(array_diff(scandir($dir) ?: [], ['.', '..']))
        : [];
    $isPlanted = static function (string $path) use ($marker): bool {
        $zip = new ZipArchive();
        if (!is_file($path) || $zip->open($path, ZipArchive::RDONLY) !== true) {
            return false;
        }
        $comment = $zip->getArchiveComment();
        $zip->close();

        return $comment === $marker;
    };
    $rows = static function (string $sql, string $types, int|string ...$params) use ($db): array {
        $stmt = $db->prepare($sql);
        if ($types !== '') {
            $stmt->bind_param($types, ...$params);
        }
        $stmt->execute();
        $result = $stmt->get_result()->fetch_all(MYSQLI_ASSOC);
        $stmt->close();

        return $result;
    };

    try {
        if ($action === 'sim-save-remove') {
            foreach ($listFiles() as $file) {
                if ($isPlanted($dir . '/' . $file) && !unlink($dir . '/' . $file)) {
                    throw new RuntimeException('could not delete ' . $file);
                }
            }
            if (is_dir($dir) && $listFiles() === [] && !rmdir($dir)) {
                throw new RuntimeException('could not remove ' . $dir);
            }
            echo json_encode(['success' => true]);
            $db->close();
            exit;
        }

        foreach ($listFiles() as $file) {
            if (!$isPlanted($dir . '/' . $file)) {
                http_response_code(409);
                echo json_encode(['error' => $label . ' already holds files this fixture did not plant']);
                $db->close();
                exit;
            }
        }

        $sch = (string) file_get_contents(__DIR__ . '/IBL5.sch');
        $size = \JsbParser\SchFileParser::RECORD_SIZE;
        $slots = \JsbParser\SchFileParser::SLOTS_PER_DATE;
        $days = \JsbParser\SchFileParser::DAYS_PER_MONTH;
        $record = static function (int $month, int $day, int $slot) use (&$sch, $days, $slots, $size): string {
            return substr($sch, (($month * $days + $day - 1) * $slots + $slot) * $size, $size);
        };
        $isEmpty = static fn (string $r): bool => rtrim(substr($r, 0, 4)) === '0';
        $isPlayed = static fn (string $r): bool => !$isEmpty($r) && rtrim(substr($r, 4, 6)) !== '0';

        // Box id 517 (2 November, slot 2) pins the byte layout before anything is written.
        if (rtrim(substr($record(1, 2, 2), 0, 4)) !== '1401') {
            throw new RuntimeException('IBL5.sch layout changed: 2 November slot 2 is not Phoenixes at Metros');
        }

        // Months counted from October: 1 is November, 6 is April.
        $dates = [];
        for ($month = 1; $month <= 6; $month++) {
            $calendarMonth = $month + 10 > 12 ? $month - 2 : $month + 10;
            $calendarYear = $month <= 2 ? $year - 1 : $year;
            for ($day = $month === 1 ? 2 : 1; $day <= $days; $day++) {
                if (checkdate($calendarMonth, $day, $calendarYear)) {
                    $dates[] = [$month, $day, sprintf('%04d-%02d-%02d', $calendarYear, $calendarMonth, $day)];
                }
            }
        }
        $lastPlayed = -1;
        $hasGame = [];
        foreach ($dates as $i => [$month, $day]) {
            for ($slot = 0; $slot < $slots; $slot++) {
                $r = $record($month, $day, $slot);
                $hasGame[$i] = ($hasGame[$i] ?? false) || !$isEmpty($r);
                if ($isPlayed($r)) {
                    $lastPlayed = $i;
                }
            }
        }
        $played = null;
        $unplayed = null;
        foreach ($dates as $i => $date) {
            if ($played === null && $i < $lastPlayed && !$hasGame[$i]
                && $rows('SELECT 1 FROM ibl_box_scores_teams WHERE game_date = ? LIMIT 1', 's', $date[2]) === []
            ) {
                $played = $date;
            }
            if ($unplayed === null && $i > $lastPlayed && $isEmpty($record($date[0], $date[1], 0))) {
                $unplayed = $date;
            }
        }
        if ($played === null || $unplayed === null) {
            http_response_code(409);
            echo json_encode(['error' => 'no free date to plant a played and an unplayed game']);
            $db->close();
            exit;
        }

        $teams = $rows('SELECT teamid, COUNT(*) AS c FROM ibl_plr WHERE ordinal <= 1440 AND teamid BETWEEN 1 AND 28 GROUP BY teamid ORDER BY c DESC, teamid LIMIT 2', '');
        if (count($teams) !== 2) {
            throw new RuntimeException('fewer than two teams have players');
        }
        $unplayedVisitor = (int) $teams[0]['teamid'];
        $unplayedHome = (int) $teams[1]['teamid'];

        $put = static function (array $date, int $visitor, int $home, string $scores) use (&$sch, $days, $slots, $size): void {
            $offset = (($date[0] * $days + $date[1] - 1) * $slots) * $size;
            $sch = substr_replace($sch, str_pad($visitor . str_pad((string) $home, 2, '0', STR_PAD_LEFT), 4) . str_pad($scores, 6), $offset, $size);
        };
        // Every team already has a full 82 games and the standings step rejects an
        // 83rd, so each planted game takes the place of a meeting of the same two teams.
        $drop = static function (int $a, int $b) use (&$sch, $dates, $slots, $days, $size, $record): void {
            foreach (array_reverse($dates) as [$month, $day]) {
                for ($slot = 0; $slot < $slots; $slot++) {
                    $r = $record($month, $day, $slot);
                    $teams = rtrim(substr($r, 0, 4));
                    if (strlen($teams) < 3) {
                        continue;
                    }
                    $pair = [(int) substr($teams, 0, -2), (int) substr($teams, -2)];
                    if ($pair === [$a, $b] || $pair === [$b, $a]) {
                        $offset = (($month * $days + $day - 1) * $slots + $slot) * $size;
                        $sch = substr_replace($sch, str_pad('0', 4) . str_pad('0', 6), $offset, $size);

                        return;
                    }
                }
            }
            throw new RuntimeException('IBL5.sch has no game between teams ' . $a . ' and ' . $b);
        };
        $drop(2, 1);
        $drop($unplayedVisitor, $unplayedHome);
        $put($played, 2, 1, '103117');
        $put($unplayed, $unplayedVisitor, $unplayedHome, '0');

        // Player lines for one team, summing to its score. Slot 0 is the team total.
        $teamSlots = static function (int $teamid, int $points) use ($rows): array {
            $players = $rows('SELECT pid, name, pos FROM ibl_plr WHERE teamid = ? AND ordinal <= 1440 AND pid < 1000000 ORDER BY ordinal LIMIT 5', 'i', $teamid);
            if ($players === []) {
                throw new RuntimeException('team ' . $teamid . ' has no players');
            }
            $count = count($players);
            $lines = [];
            $made = 0;
            $free = 0;
            foreach ($players as $i => $player) {
                $share = intdiv($points, $count) + ($i === 0 ? $points % $count : 0);
                $two = intdiv($share, 2);
                $ft = $share % 2;
                $made += $two;
                $free += $ft;
                $lines[] = \JsbParser\ScoFileWriter::buildPlayerSlot(substr((string) $player['name'], 0, \JsbParser\ScoFileWriter::W_NAME), (string) $player['pos'], (int) $player['pid'], 48, $two, $two, $ft, $ft, 0, 0, 0, 0, 0, 0, 0, 0, 0);
            }
            $name = $rows('SELECT team_name FROM ibl_team_info WHERE teamid = ?', 'i', $teamid);
            array_unshift($lines, \JsbParser\ScoFileWriter::buildTeamTotalSlot(substr((string) ($name[0]['team_name'] ?? ''), 0, \JsbParser\ScoFileWriter::W_NAME), $made, $made, $free, $free, 0, 0, 0, 0, 0, 0, 0, 0, 0));
            $blank = str_repeat(' ', \JsbParser\ScoFileParser::PLAYER_SLOT_SIZE);

            return array_pad($lines, \JsbParser\ScoFileParser::VISITOR_SLOT_COUNT, $blank);
        };
        // The .sco stores month since October, day - 1 and teamid - 1.
        $gameInfo = \JsbParser\ScoFileWriter::buildGameInfo($played[0], $played[1] - 1, 0, 1, 0, 10000, 20000, 0, 0, 0, 0, [25, 25, 25, 28, 0], [30, 29, 28, 30, 0]);
        $sco = str_repeat("\0", \JsbParser\ScoFileParser::HEADER_OFFSET_BYTES)
            . \JsbParser\ScoFileWriter::buildRecord($gameInfo, array_merge($teamSlots(2, 103), $teamSlots(1, 117)));

        foreach ([$backups, $dir] as $path) {
            if (!is_dir($path) && (!mkdir($path) || !chmod($path, 0777))) {
                throw new RuntimeException('could not create ' . $path);
            }
        }
        // The updater builds standings from the saved league config, which the CI
        // seed lacks. Only the spec asks for rows: it snapshots every table first.
        if (($_GET['league'] ?? '') === '1'
            && $rows('SELECT 1 FROM ibl_league_config WHERE season_ending_year = ? LIMIT 1', 'i', $year) === []
        ) {
            $stmt = $db->prepare("INSERT INTO ibl_league_config (season_ending_year, team_slot, team_name, teamid, conference, division, playoff_qualifiers_per_conf, playoff_round1_format, playoff_round2_format, playoff_round3_format, playoff_round4_format, team_count) SELECT ?, s.teamid, t.team_name, s.teamid, s.conference, s.division, 8, '4of7', '4of7', '4of7', '4of7', 28 FROM ibl_standings s JOIN ibl_team_info t ON t.teamid = s.teamid");
            $stmt->bind_param('i', $year);
            $stmt->execute();
            $stmt->close();
        }
        $name = $label . '_99_e2e-sim.zip';
        $zip = new ZipArchive();
        if ($zip->open($dir . '/' . $name, ZipArchive::CREATE | ZipArchive::OVERWRITE) !== true
            || !$zip->addFromString('IBL5.sch', $sch)
            || !$zip->addFromString('IBL5.sco', $sco)
            || !$zip->setArchiveComment($marker)
            || !$zip->close()
            || !chmod($dir . '/' . $name, 0666)
        ) {
            throw new RuntimeException('could not write ' . $name);
        }
        echo json_encode([
            'playedDate' => $played[2],
            'unplayedDate' => $unplayed[2],
            'played' => ['visitor' => 2, 'home' => 1],
            'unplayed' => ['visitor' => $unplayedVisitor, 'home' => $unplayedHome],
        ]);
    } catch (Throwable $e) {
        http_response_code(500);
        echo json_encode(['error' => $action . ': ' . $e->getMessage()]);
    }
    $db->close();
    exit;
}

// Offseason export fixtures. Playwright calls them through
// tests/e2e/helpers/offseason-export.ts. They run here because jsbExport.php
// writes its output as this web user too.
//   DELETE ?action=offseason-export-plant     plant a save, a finished draft, one undrafted player and
//                                             three prospects who share a name (two drafted, one not)
//   DELETE ?action=offseason-export-restore   put everything back; safe to call at any time
// The fixture uses season 2041, which has no backups folder, so jsbExport.php
// falls back to the loose files in ibl5/. Real files with those names wait in
// $savedDir until the restore. The state file is written after the last move,
// so its presence means every file now under the real name is ours.
if ($method === 'DELETE' && ($action === 'offseason-export-plant' || $action === 'offseason-export-restore')) {
    $year = 2041;
    $marker = 'ibl5-e2e-offseason-export';
    $draftedName = 'E2E Drafted Pick';
    $undraftedName = 'E2E Undrafted Camper';
    $veteranPid = 89777;
    $namesakeName = 'E2E Namesake Rookie';
    // pid => [draft pick, oo rating]. The third namesake, undrafted, has oo 9.
    $namesakes = [89778 => [2, 3], 89779 => [3, 7]];
    $savedDir = __DIR__ . '/IBL5.e2e-offseason-saved';
    $stateFile = $savedDir . '/state.json';
    $files = ['IBL5.plr', 'IBL5.trn', 'IBL5.lge', 'IBL5_export.plr', 'IBL5_export.trn', 'IBL5_export.lge'];
    $run = static function (string $sql, string $types, int|string ...$params) use ($db): void {
        $stmt = $db->prepare($sql);
        $stmt->bind_param($types, ...$params);
        $stmt->execute();
        $stmt->close();
    };

    try {
        if ($action === 'offseason-export-plant') {
            if (file_exists($savedDir)) {
                throw new RuntimeException('an earlier plant was never undone; call offseason-export-restore first');
            }
            if (file_exists(__DIR__ . '/backups/' . \BulkImport\BackupArchiveLocator::seasonLabel($year - 1, $year))) {
                throw new RuntimeException('a real backups folder exists for season ' . $year);
            }
            $setting = $db->query("SELECT setting_value FROM ibl_settings WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'")->fetch_assoc();
            if ($setting === null) {
                throw new RuntimeException('Current Season Ending Year is not set');
            }

            if (!mkdir($savedDir)) {
                throw new RuntimeException('could not create ' . $savedDir);
            }
            foreach ($files as $file) {
                if (is_file(__DIR__ . '/' . $file) && !rename(__DIR__ . '/' . $file, $savedDir . '/' . $file)) {
                    throw new RuntimeException('could not move ' . $file);
                }
            }
            if (file_put_contents($stateFile, json_encode(['ending_year' => $setting['setting_value']])) === false) {
                throw new RuntimeException('could not write the state file');
            }

            // A .plr with empty slots 1-1440 and one free agent in the first free-agent slot.
            $record = static function (int $ordinal, int $pid, string $name) : string {
                $line = str_repeat(' ', \PlrParser\PlrFileWriter::PLAYER_RECORD_LENGTH);
                $put = static function (int $offset, string $value) use (&$line): void {
                    $line = substr_replace($line, $value, $offset, strlen($value));
                };
                $put(0, \PlrParser\PlrFieldSerializer::formatInt($ordinal, 4));
                $put(38, \PlrParser\PlrFieldSerializer::formatInt($pid, 6));
                if ($pid !== 0) {
                    $put(4, str_pad($name, 32));
                    $put(44, ' 0');
                    $put(132, '000000');
                    $put(331, ' 0-1-1');
                }

                return $line;
            };
            $lines = [$record(0, 0, '')];
            for ($ordinal = 1; $ordinal <= 1440; $ordinal++) {
                $lines[] = $ordinal === 961 ? $record($ordinal, $veteranPid, 'E2E Veteran') : $record($ordinal, 0, '');
            }
            $lines[] = '';

            // A .lge from after JSB's End Season: the year, then '3' in both phase bytes.
            $lge = str_repeat(' ', \LeagueConfig\LgeFileParser::FILE_SIZE);
            $lge = substr_replace($lge, (string) $year, \LeagueConfig\LgeFileWriter::YEAR_OFFSET, \LeagueConfig\LgeFileWriter::YEAR_WIDTH);
            foreach (\LeagueConfig\LgeFileWriter::PHASE_OFFSETS as $offset) {
                $lge[$offset] = \LeagueConfig\LgeFileWriter::PREDRAFT_PHASE;
            }

            $planted = [
                'IBL5.plr' => implode("\r\n", $lines),
                'IBL5.trn' => \JsbParser\TrnFileWriter::generate([]),
                'IBL5.lge' => $lge,
            ];
            foreach ($planted as $file => $bytes) {
                if (file_put_contents(__DIR__ . '/' . $file, $bytes) !== strlen($bytes)) {
                    throw new RuntimeException('could not write ' . $file);
                }
            }

            $phase = \PlrParser\PlrOffseasonContractPolicy::PRE_FA_SNAPSHOT_PHASE;
            $run('INSERT INTO ibl_plr_snapshots (pid, name, season_year, snapshot_phase, source_archive, teamid) VALUES (?, ?, ?, ?, ?, 0)', 'isiss', $veteranPid, 'E2E Veteran', $year, $phase, $marker);
            // One pick in 2041, already made, so the newest draft has no open pick.
            $run('INSERT INTO ibl_draft (year, team, teamid, player, round, pick) VALUES (?, ?, 1, ?, 1, 1)', 'iss', $year, $marker, $draftedName);
            // [name, drafted, oo]
            $prospects = [[$draftedName, 1, 5], [$undraftedName, 0, 5], [$namesakeName, 0, 9]];
            foreach ($namesakes as $pid => [$pick, $oo]) {
                $prospects[] = [$namesakeName, 1, $oo];
                $run('INSERT INTO ibl_draft (year, team, teamid, player, round, pick) VALUES (?, ?, 1, ?, 1, ?)', 'issi', $year, $marker, $namesakeName, $pick);
                // The row the site's draft leaves behind: his own class row's ratings.
                $run(
                    'INSERT INTO ibl_plr (pid, name, uuid, teamid, pos, age, exp, retired, draftyear, draftround, draftpickno, oo, r_drive_off, po, r_trans_off, od, dd, pd, td, talent, skill, intangibles)'
                    . " VALUES (?, ?, UUID(), 1, 'SF', 21, 0, 0, ?, 1, ?, ?, 5, 4, 5, 4, 5, 4, 5, 3, 3, 3)",
                    'isiii',
                    $pid,
                    $namesakeName,
                    $year,
                    $pick,
                    $oo,
                );
            }
            foreach ($prospects as [$name, $drafted, $oo]) {
                $run(
                    'INSERT INTO ibl_draft_class (name, pos, age, fga, fgp, fta, ftp, r_3ga, r_3gp, orb, drb, ast, stl, tvr, blk, oo, r_drive_off, po, r_trans_off, od, dd, pd, td, talent, skill, intangibles, height_in, weight_lb, drafted)'
                    . " VALUES (?, 'SF', 21, 40, 45, 30, 70, 20, 33, 25, 35, 30, 25, 30, 15, ?, 5, 4, 5, 4, 5, 4, 5, 3, 3, 3, 79, 215, ?)",
                    'sii',
                    $name,
                    $oo,
                    $drafted,
                );
            }
            $run("UPDATE ibl_settings SET setting_value = ? WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'", 's', (string) $year);
            $response = ['undrafted_name' => $undraftedName, 'veteran_pid' => $veteranPid, 'namesake_name' => $namesakeName];
        } else {
            $run('DELETE FROM ibl_plr_snapshots WHERE season_year = ? AND source_archive = ?', 'is', $year, $marker);
            $run('DELETE FROM ibl_draft WHERE year = ? AND team = ?', 'is', $year, $marker);
            $run('DELETE FROM ibl_draft_class WHERE name IN (?, ?, ?)', 'sss', $draftedName, $undraftedName, $namesakeName);
            foreach (array_keys($namesakes) as $pid) {
                $run('DELETE FROM ibl_plr WHERE pid = ? AND name = ?', 'is', $pid, $namesakeName);
            }

            $restored = [];
            if (is_file($stateFile)) {
                $state = json_decode((string) file_get_contents($stateFile), true, 4, JSON_THROW_ON_ERROR);
                $run("UPDATE ibl_settings SET setting_value = ? WHERE setting_key = 'Current Season Ending Year' AND league = 'ibl'", 's', (string) $state['ending_year']);
                foreach ($files as $file) {
                    // A name with no saved copy was free before the plant, so this file is ours too.
                    if (is_file(__DIR__ . '/' . $file) && !unlink(__DIR__ . '/' . $file)) {
                        throw new RuntimeException('could not delete ' . $file);
                    }
                }
                // From here on the files under the real names are gone, so a retry must only move copies back.
                unlink($stateFile);
            }
            foreach ($files as $file) {
                if (is_file($savedDir . '/' . $file)) {
                    if (!rename($savedDir . '/' . $file, __DIR__ . '/' . $file)) {
                        throw new RuntimeException('could not move back ' . $file);
                    }
                    $restored[] = $file;
                }
            }
            if (is_dir($savedDir) && !rmdir($savedDir)) {
                throw new RuntimeException('could not remove ' . $savedDir);
            }
            $response = ['restored_files' => $restored];
        }
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// Same-name prospects for flows/updater-college-namesakes.spec.ts.
//   DELETE ?action=college-namesake-plant    two drafted players with one name and blank colleges
//   GET    ?action=college-namesake-read     pid => ibl_plr.college
//   DELETE ?action=college-namesake-restore  remove them; safe to call at any time
// The draft year is later than any seeded one, because FillCollegeStep reads
// draft-class rows for the newest draft only.
if (($method === 'DELETE' && ($action === 'college-namesake-plant' || $action === 'college-namesake-restore'))
    || ($method === 'GET' && $action === 'college-namesake-read')
) {
    $year = 2091;
    $marker = 'ibl5-e2e-college';
    $name = 'E2E College Namesake';
    // pid => [draft pick, oo rating, college on his draft-class row]
    $players = [89780 => [1, 3, 'E2E Duke'], 89781 => [2, 7, 'E2E Kansas']];
    $run = static function (string $sql, string $types, int|string ...$params) use ($db): void {
        $stmt = $db->prepare($sql);
        $stmt->bind_param($types, ...$params);
        $stmt->execute();
        $stmt->close();
    };

    try {
        if ($action === 'college-namesake-plant') {
            foreach ($players as $pid => [$pick, $oo, $college]) {
                $run('INSERT INTO ibl_draft (year, team, teamid, player, round, pick) VALUES (?, ?, 1, ?, 1, ?)', 'issi', $year, $marker, $name, $pick);
                $run(
                    'INSERT INTO ibl_draft_class (name, pos, age, team, fga, fgp, fta, ftp, r_3ga, r_3gp, orb, drb, ast, stl, tvr, blk, oo, r_drive_off, po, r_trans_off, od, dd, pd, td, talent, skill, intangibles, college, drafted)'
                    . " VALUES (?, 'SF', 21, ?, 40, 45, 30, 70, 20, 33, 25, 35, 30, 25, 30, 15, ?, 5, 4, 5, 4, 5, 4, 5, 3, 3, 3, ?, 1)",
                    'ssis',
                    $name,
                    $marker,
                    $oo,
                    $college,
                );
                // The row the .plr import leaves behind: the class ratings and no college.
                $run(
                    'INSERT INTO ibl_plr (pid, name, uuid, teamid, pos, age, college, draftyear, draftround, draftpickno, oo, r_drive_off, po, r_trans_off, od, dd, pd, td, talent, skill, intangibles)'
                    . " VALUES (?, ?, UUID(), 0, 'SF', 21, '', ?, 1, ?, ?, 5, 4, 5, 4, 5, 4, 5, 3, 3, 3)",
                    'isiii',
                    $pid,
                    $name,
                    $year,
                    $pick,
                    $oo,
                );
            }
            $response = ['pids' => array_keys($players)];
        } elseif ($action === 'college-namesake-read') {
            $stmt = $db->prepare("SELECT pid, COALESCE(college, '') AS college FROM ibl_plr WHERE name = ? ORDER BY pid");
            $stmt->bind_param('s', $name);
            $stmt->execute();
            $response = ['colleges' => array_column($stmt->get_result()->fetch_all(MYSQLI_ASSOC), 'college', 'pid')];
            $stmt->close();
        } else {
            foreach (array_keys($players) as $pid) {
                $run('DELETE FROM ibl_plr WHERE pid = ? AND name = ?', 'is', $pid, $name);
            }
            $run('DELETE FROM ibl_draft WHERE year = ? AND team = ?', 'is', $year, $marker);
            $run('DELETE FROM ibl_draft_class WHERE name = ? AND team = ?', 'ss', $name, $marker);
            $response = ['removed' => true];
        }
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=set-leaders-htm&present=1|0 — create or remove Leaders.htm
// for E2E testing of the GenerateSeasonAwardsStep (Leaders.htm gate).
// present=1&stat_leader=1&year=N writes a Leaders.htm with two stat leader rows and
// plants the player they name, plus a rebounding spot held under another name.
// present=1&award_teams=1 writes a Leaders.htm with five players for the defensive award
// and for each of the nine teams. The planted player is in it without their apostrophe.
// It also plants a ballot from team 0 that votes for them with the apostrophe.
// With &old_rows=1&year=N it also saves the player's All-Rookie spots under both spellings,
// as presses did before the name matching.
// present=0 removes any of these fixtures and every planted row.
if ($method === 'DELETE' && $action === 'set-leaders-htm') {
    $present = (int)($_GET['present'] ?? -1);
    if ($present !== 0 && $present !== 1) {
        http_response_code(400);
        echo json_encode(['error' => 'set-leaders-htm requires present=0 or present=1']);
        $db->close();
        exit;
    }
    $statLeader = (int)($_GET['stat_leader'] ?? 0) === 1;
    $awardTeams = (int)($_GET['award_teams'] ?? 0) === 1;
    $oldRows = $awardTeams && (int)($_GET['old_rows'] ?? 0) === 1;
    $year = (int)($_GET['year'] ?? 0);
    if (($statLeader || $oldRows) && ($year < 1900 || $year > 2200)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-leaders-htm with stat_leader=1 or old_rows=1 requires a valid year']);
        $db->close();
        exit;
    }
    $path = \JsbParser\LeadersHtmParser::sitePath(__DIR__);
    $fixture = '<!-- E2E test fixture -->';
    $pid = 990562;
    $fullName = "E2E O'Leader";
    $jsbName = 'E2E OLeader';
    $priorHolder = 'E2E Prior Holder';
    $statFixture = $fixture . '<html><body><pre><table>';
    foreach (['scoring leader', 'rebound leader'] as $header) {
        $statFixture .= '<tr><th>po</th><th>' . $header . '</th><th>team</th><th>ppg</th></tr>'
            . '<tr><td CLASS=tdp>PG</td><td CLASS=tdp>' . $jsbName . '</td><td>Team1</td><td>10.0</td></tr>';
    }
    $statFixture .= '</table></pre></body></html>';

    // The raw name sits on the 2nd All League and All Rookie teams, and first for defense.
    $td = static fn (string $name): string => '<td CLASS=tdp>PG</td><td CLASS=tdp>' . $name . '</td><td>Team1</td>';
    $awardFixture = $fixture . '<html><body><pre><table><tr><th>po</th><th>defensive player</th><th>team</th></tr>';
    for ($i = 1; $i <= 5; $i++) {
        $awardFixture .= '<tr>' . $td($i === 1 ? $jsbName : 'E2E Filler DPOY ' . $i) . '</tr>';
    }
    foreach (['All League' => 2, 'All Defense' => 1, 'All Rookie' => 2] as $section => $rawTeam) {
        $awardFixture .= '<tr>';
        foreach (['1st', '2nd', '3rd'] as $rank) {
            $awardFixture .= '<th></th><th>' . $section . ' ' . $rank . '</th><th></th>';
        }
        $awardFixture .= '</tr><tr>' . str_repeat('<th>po</th><th>player</th><th>team</th>', 3) . '</tr>';
        for ($i = 1; $i <= 5; $i++) {
            $awardFixture .= '<tr>';
            for ($t = 1; $t <= 3; $t++) {
                $awardFixture .= $td($i === 1 && $t === $rawTeam ? $jsbName : "E2E Filler {$section} {$t}-{$i}");
            }
            $awardFixture .= '</tr>';
        }
    }
    $awardFixture .= '</table></pre></body></html>';
    $ballotTeam = 'E2E Ballot';

    try {
        // A local checkout can hold a real synced Leaders.htm here: never overwrite or delete it.
        $existing = file_exists($path) ? file_get_contents($path) : null;
        $planted = in_array($existing, [$fixture, $statFixture, $awardFixture], true);
        if ($present === 1 && ($statLeader || $awardTeams) && $existing !== null && !$planted) {
            throw new RuntimeException($path . ' is a real file; move it away first');
        }

        if ($statLeader || $awardTeams || $present === 0) {
            $stmt = $db->prepare('DELETE FROM ibl_awards WHERE name IN (?, ?, ?)');
            $stmt->bind_param('sss', $fullName, $jsbName, $priorHolder);
            $stmt->execute();
            $stmt->close();
            $db->query("DELETE FROM ibl_awards WHERE name LIKE 'E2E Filler %'");
            $stmt = $db->prepare('DELETE FROM ibl_votes_EOY WHERE teamid = 0 AND team_name = ?');
            $stmt->bind_param('s', $ballotTeam);
            $stmt->execute();
            $stmt->close();
            $stmt = $db->prepare('DELETE FROM ibl_plr WHERE pid = ? AND name = ?');
            $stmt->bind_param('is', $pid, $fullName);
            $stmt->execute();
            $stmt->close();
        }

        $ok = true;
        if ($present === 1 && ($statLeader || $awardTeams)) {
            $ok = @file_put_contents($path, $statLeader ? $statFixture : $awardFixture) !== false;
            // A pid that is already taken fails here on the primary key.
            $stmt = $db->prepare('INSERT INTO ibl_plr (pid, name, uuid, teamid) VALUES (?, ?, UUID(), 1)');
            $stmt->bind_param('is', $pid, $fullName);
            $stmt->execute();
            $stmt->close();
            if ($statLeader) {
                $stmt = $db->prepare("INSERT INTO ibl_awards (year, award, name) VALUES (?, 'Rebounding Leader (1st)', ?)");
                $stmt->bind_param('is', $year, $priorHolder);
            } else {
                $vote = $fullName . ', Metros';
                $gm = 'E2E GM';
                // Every spot is filled, so the ballot adds no blank votes.
                $stmt = $db->prepare('INSERT INTO ibl_votes_EOY (teamid, team_name, mvp_1, mvp_2, mvp_3, six_1, six_2, six_3, roy_1, roy_2, roy_3, gm_1, gm_2, gm_3) VALUES (0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)');
                $stmt->bind_param('sssssssssssss', $ballotTeam, $vote, $vote, $vote, $vote, $vote, $vote, $vote, $vote, $vote, $gm, $gm, $gm);
            }
            $stmt->execute();
            $stmt->close();
            if ($oldRows) {
                $stmt = $db->prepare("INSERT INTO ibl_awards (year, award, name) VALUES (?, 'All-Rookie Team (1st)', ?), (?, 'All-Rookie Team (2nd)', ?)");
                $stmt->bind_param('isis', $year, $fullName, $year, $jsbName);
                $stmt->execute();
                $stmt->close();
            }
        } elseif ($present === 1 && $existing === null) {
            $ok = @file_put_contents($path, $fixture) !== false;
        } elseif ($present === 0 && $planted) {
            $ok = @unlink($path);
        }
        if (!$ok) {
            throw new RuntimeException('set-leaders-htm could not write or remove ' . $path);
        }
        $response = ['leaders_htm' => $present === 1 ? 'created' : 'removed'];
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=set-champion&year=N&present=1|0 — insert or remove a
// won_championship=1 row in ibl_jsb_history for E2E testing of
// EndOfSeasonImportStep (champion gate).
if ($method === 'DELETE' && $action === 'set-champion') {
    $year = (int)($_GET['year'] ?? 0);
    $present = (int)($_GET['present'] ?? -1);
    if ($year < 1900 || $year > 2200 || ($present !== 0 && $present !== 1)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-champion requires valid year and present=0|1']);
        $db->close();
        exit;
    }
    if ($present === 1) {
        $stmt = $db->prepare("INSERT IGNORE INTO ibl_jsb_history (season_year, team_name, wins, losses, won_championship) VALUES (?, '__e2e_champ', 50, 32, 1)");
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $stmt->close();
    } else {
        $stmt = $db->prepare("DELETE FROM ibl_jsb_history WHERE season_year = ? AND team_name = '__e2e_champ'");
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $stmt->close();
    }
    echo json_encode(['champion' => $present === 1 ? 'inserted' : 'removed']);
    $db->close();
    exit;
}

// DELETE ?action=set-title-fixture&year=N&present=1|0 — plant or remove a finished
// Finals and a one-player title roster (pid 1) for flows/champion-award-press.spec.ts.
// present=0 also removes the IBL Champion rows and the step log row the pressed step wrote.
if ($method === 'DELETE' && $action === 'set-title-fixture') {
    $year = (int)($_GET['year'] ?? 0);
    $present = (int)($_GET['present'] ?? -1);
    if ($year < 1900 || $year > 2200 || ($present !== 0 && $present !== 1)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-title-fixture requires valid year and present=0|1']);
        $db->close();
        exit;
    }
    $statements = $present === 1
        ? [
            "INSERT INTO ibl_playoff_series_results (year, round, winner_tid, loser_tid, winner, loser, winner_games, loser_games, total_games)
             VALUES (?, 4, 1, 2, '__e2e_champ', '__e2e_loser', 4, 0, 4)",
            "INSERT IGNORE INTO ibl_league_config (season_ending_year, team_slot, team_name, conference, division,
                playoff_qualifiers_per_conf, playoff_round1_format, playoff_round2_format, playoff_round3_format,
                playoff_round4_format, team_count)
             VALUES (?, 250, '__e2e_champ', '__e2e', '__e2e', 8, '4 of 7', '4 of 7', '4 of 7', '4 of 7', 28)",
            "INSERT INTO ibl_plr_snapshots (pid, name, season_year, snapshot_phase, source_archive, teamid, ordinal)
             VALUES (1, 'Test Player', ?, 'end-of-season', '__e2e_champ', 1, 1)",
        ]
        : [
            "DELETE FROM ibl_playoff_series_results WHERE year = ? AND winner = '__e2e_champ'",
            "DELETE FROM ibl_league_config WHERE season_ending_year = ? AND team_name = '__e2e_champ'",
            "DELETE FROM ibl_plr_snapshots WHERE season_year = ? AND source_archive = '__e2e_champ'",
            "DELETE FROM ibl_awards WHERE year = ? AND award = 'IBL Champion'",
            "DELETE FROM ibl_offseason_step_log WHERE season_year = ? AND step_key = 'champion_award'",
        ];
    foreach ($statements as $sql) {
        $stmt = $db->prepare($sql);
        $stmt->bind_param('i', $year);
        $ok = $stmt->execute();
        $error = $stmt->error;
        $stmt->close();
        if (!$ok) {
            http_response_code(500);
            echo json_encode(['error' => 'set-title-fixture failed: ' . $error]);
            $db->close();
            exit;
        }
    }
    echo json_encode(['title_fixture' => $present === 1 ? 'inserted' : 'removed']);
    $db->close();
    exit;
}

// Retired-player import fixtures for flows/updater-retired-players.spec.ts.
//   DELETE ?action=plant-retiree-save&year=N&his_year=M&present=1
//          write a made-up save (loose IBL5.his and IBL5.ret) whose .his ends at season M;
//          listed=1 leaves the second retiree out of the .ret
//   DELETE ?action=plant-retiree-save&year=N&present=0
//          remove that save and every row the updater stored from it
//   GET    ?action=get-retirees&year=N
// The updater reads loose files when season N has no archive. A local checkout can
// hold a real synced save in the same place, so a file without the made-up names
// is never overwritten or deleted.
if (($method === 'DELETE' && $action === 'plant-retiree-save') || ($method === 'GET' && $action === 'get-retirees')) {
    $hisTeam = 'E2E Retiree Team';
    $retirees = [990101 => 'E2E Retiree One', 990102 => 'E2E Retiree Two'];
    $pids = array_keys($retirees);

    $year = (int) ($_GET['year'] ?? 0);
    $hisYear = (int) ($_GET['his_year'] ?? 0);
    $present = (int) ($_GET['present'] ?? -1);
    $validPlant = $present === 0 || ($present === 1 && $hisYear >= 1990 && $hisYear <= 2098);
    if ($year < 1990 || $year > 2098 || ($action === 'plant-retiree-save' && !$validPlant)) {
        http_response_code(400);
        echo json_encode(['error' => $action . ' requires year=1990..2098; plant-retiree-save also takes present=0, or present=1 with his_year=1990..2098']);
        $db->close();
        exit;
    }

    try {
        if ($action === 'get-retirees') {
            $stmt = $db->prepare('SELECT jsb_pid, player_name, retirement_year FROM ibl_jsb_retired_players WHERE jsb_pid IN (?, ?) ORDER BY jsb_pid, retirement_year');
            $stmt->bind_param('ii', ...$pids);
            $stmt->execute();
            $planted = $stmt->get_result()->fetch_all(MYSQLI_ASSOC);
            $stmt->close();
            $stmt = $db->prepare('SELECT COUNT(*) AS total FROM ibl_jsb_retired_players WHERE retirement_year = ?');
            $stmt->bind_param('i', $year);
            $stmt->execute();
            $total = (int) ($stmt->get_result()->fetch_assoc()['total'] ?? 0);
            $stmt->close();
            $response = ['planted' => $planted, 'year_total' => $total];
        } else {
            $ret = '';
            $listed = (int) ($_GET['listed'] ?? 2) === 1 ? 1 : 2;
            foreach (array_slice($retirees, 0, $listed, true) as $pid => $name) {
                $ret .= $name . ' ' . $pid . "\r\n";
            }
            // JSB writes the year a season began, one less than its ending year.
            $files = [
                __DIR__ . '/IBL5.his' => [$hisTeam, sprintf("%s (50-32) (%d)\r\n", $hisTeam, $hisYear - 1)],
                __DIR__ . '/IBL5.ret' => [$retirees[990101], $ret . " 0\r\n 0\r\n"],
            ];
            $isOurs = static fn (string $path, string $name): bool => str_starts_with((string) file_get_contents($path), $name);

            if ($present === 1) {
                $folder = __DIR__ . '/backups/' . \BulkImport\BackupArchiveLocator::seasonLabel($year - 1, $year);
                if ((new \BulkImport\BackupArchiveLocator(new \BulkImport\ArchiveExtractor()))->findLatestArchive($folder) !== null) {
                    throw new RuntimeException(basename($folder) . ' holds an archive, so the updater would not read the planted save');
                }
                foreach ($files as $path => [$name, $contents]) {
                    if (file_exists($path) && !$isOurs($path, $name)) {
                        throw new RuntimeException(basename($path) . ' is a real file this fixture did not plant');
                    }
                }
                foreach ($files as $path => [$name, $contents]) {
                    if (file_put_contents($path, $contents) === false) {
                        throw new RuntimeException('could not write ' . basename($path));
                    }
                }
                $response = ['retirees' => array_values(array_slice($retirees, 0, $listed, true))];
            } else {
                foreach ($files as $path => [$name, $contents]) {
                    if (file_exists($path) && $isOurs($path, $name) && !unlink($path)) {
                        throw new RuntimeException('could not delete ' . basename($path));
                    }
                }
                $stmt = $db->prepare('DELETE FROM ibl_jsb_retired_players WHERE jsb_pid IN (?, ?)');
                $stmt->bind_param('ii', ...$pids);
                $stmt->execute();
                $stmt->close();
                $stmt = $db->prepare('DELETE FROM ibl_jsb_history WHERE team_name = ?');
                $stmt->bind_param('s', $hisTeam);
                $stmt->execute();
                $stmt->close();
                $response = ['removed' => true];
            }
        }
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=set-stat-leader-files&year=N&present=1|0 — plant or remove what the
// stat leader import reads at season end. present=1 adds one made-up player, IBL5.awa
// with that player 1st in scoring and in rebounding for the year, and IBL5.car with the
// player's name cut to 16 characters. It also saves the rebounding spot under the cut
// name, as imports did before backlog#2484. present=0 removes the files, the player and
// the player's awards. Both files must be absent or planted: a local checkout can hold
// real synced ones, and this action never overwrites or deletes those.
if ($method === 'DELETE' && $action === 'set-stat-leader-files') {
    $year = (int)($_GET['year'] ?? 0);
    $present = (int)($_GET['present'] ?? -1);
    if ($year < 1900 || $year > 2200 || ($present !== 0 && $present !== 1)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-stat-leader-files requires valid year and present=0|1']);
        $db->close();
        exit;
    }
    // The .awa format holds a pid in 4 characters, so this stays under 10000.
    $pid = 9001;
    $fullName = 'E2E Statleader Longname';
    $carName = substr($fullName, 0, 16);
    $marker = 'ibl5-e2e-stat-leaders';
    $markerOffset = 100;
    $awaPath = __DIR__ . '/IBL5.awa';
    $carPath = __DIR__ . '/IBL5.car';

    try {
        foreach ([$awaPath, $carPath] as $path) {
            if (!file_exists($path)) {
                continue;
            }
            if (file_get_contents($path, false, null, $markerOffset, strlen($marker)) !== $marker) {
                throw new RuntimeException(basename($path) . ' is a real save file; move it away first');
            }
            if (!unlink($path)) {
                throw new RuntimeException('could not delete ' . basename($path));
            }
        }
        $stmt = $db->prepare('DELETE FROM ibl_awards WHERE name IN (?, ?)');
        $stmt->bind_param('ss', $fullName, $carName);
        $stmt->execute();
        $stmt->close();
        $stmt = $db->prepare('DELETE FROM ibl_plr WHERE pid = ? AND name = ?');
        $stmt->bind_param('is', $pid, $fullName);
        $stmt->execute();
        $stmt->close();

        if ($present === 1) {
            // A pid that is already taken fails here on the primary key.
            $stmt = $db->prepare('INSERT INTO ibl_plr (pid, name, uuid) VALUES (?, ?, UUID())');
            $stmt->bind_param('is', $pid, $fullName);
            $stmt->execute();
            $stmt->close();
            $stmt = $db->prepare("INSERT INTO ibl_awards (year, award, name) VALUES (?, 'Rebounding Leader (1st)', ?)");
            $stmt->bind_param('is', $year, $carName);
            $stmt->execute();
            $stmt->close();

            // Block 0 is the header. Block 1 is the season after the header's year.
            $blockSize = \JsbParser\AwaFileParser::BLOCK_SIZE;
            $awa = str_repeat(' ', $blockSize * 2);
            foreach ([
                0 => (string) ($year - 1),
                $markerOffset => $marker,
                $blockSize + 32 => (string) $pid, // 1st in scoring
                $blockSize + 44 => (string) $pid, // 1st in rebounding
            ] as $offset => $value) {
                $awa = substr_replace($awa, $value, $offset, strlen($value));
            }

            // A player's block number is their pid. The player has one season, the year
            // before, so the step that reads this season's career lines skips them.
            $header = substr_replace(str_repeat(' ', \JsbParser\CarFileParser::BLOCK_SIZE), '   1', 0, 4);
            $header = substr_replace($header, $marker, $markerOffset, strlen($marker));
            $player = '  1' . sprintf('%5d', $pid) . $carName . ($year - 1);
            $car = $header
                . str_repeat(' ', \JsbParser\CarFileParser::BLOCK_SIZE * ($pid - 1))
                . str_pad($player, \JsbParser\CarFileParser::BLOCK_SIZE);

            foreach ([$awaPath => $awa, $carPath => $car] as $path => $data) {
                if (file_put_contents($path, $data) !== strlen($data)) {
                    throw new RuntimeException('could not write ' . basename($path));
                }
            }
        }
        $response = ['full_name' => $fullName, 'car_name' => $carName];
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=set-player-name&pid=N&name=STR — rename one ibl_plr row so
// E2E can plant a hostile name and assert the page escapes it
// (flows/faprep-xss-escape.spec.ts). Returns the previous name so the caller
// restores it in a finally block.
if ($method === 'DELETE' && $action === 'set-player-name') {
    $pid = (int)($_GET['pid'] ?? 0);
    $name = (string)($_GET['name'] ?? '');
    if ($pid < 1 || $name === '' || mb_strlen($name) > 64) {
        http_response_code(400);
        echo json_encode(['error' => 'set-player-name requires pid>=1 and a 1..64 char name']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('SELECT name FROM ibl_plr WHERE pid = ?');
    $stmt->bind_param('i', $pid);
    $stmt->execute();
    $res = $stmt->get_result();
    $row = $res instanceof mysqli_result ? $res->fetch_assoc() : null;
    $stmt->close();
    if (!is_array($row)) {
        http_response_code(404);
        echo json_encode(['error' => 'set-player-name: no ibl_plr row for pid ' . $pid]);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('UPDATE ibl_plr SET name = ? WHERE pid = ?');
    $stmt->bind_param('si', $name, $pid);
    $stmt->execute();
    $stmt->close();
    echo json_encode(['previous' => (string)$row['name'], 'applied' => $name]);
    $db->close();
    exit;
}

// DELETE ?action=set-draft-pick-notes&year=N&round=1|2&teampick=STR&notes=STR — set
// the notes on one ibl_draft_picks row so E2E can drive the projected draft order
// notes expander (flows/projected-draft-order.spec.ts). Empty notes stores NULL.
// Returns the previous notes ('' for NULL) so the caller restores them in finally.
if ($method === 'DELETE' && $action === 'set-draft-pick-notes') {
    $year = (int)($_GET['year'] ?? 0);
    $round = (int)($_GET['round'] ?? 0);
    $teampick = (string)($_GET['teampick'] ?? '');
    $notes = (string)($_GET['notes'] ?? '');
    if ($year < 1900 || $year > 2200 || ($round !== 1 && $round !== 2)
        || $teampick === '' || mb_strlen($teampick) > 32 || mb_strlen($notes) > 280) {
        http_response_code(400);
        echo json_encode(['error' => 'set-draft-pick-notes requires year, round=1|2, a 1..32 char teampick and notes of at most 280 chars']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('SELECT notes FROM ibl_draft_picks WHERE year = ? AND round = ? AND teampick = ? LIMIT 1');
    $stmt->bind_param('iis', $year, $round, $teampick);
    $stmt->execute();
    $res = $stmt->get_result();
    $row = $res instanceof mysqli_result ? $res->fetch_assoc() : null;
    $stmt->close();
    if (!is_array($row)) {
        http_response_code(404);
        echo json_encode(['error' => 'set-draft-pick-notes: no ibl_draft_picks row for ' . $year . ' round ' . $round . ' ' . $teampick]);
        $db->close();
        exit;
    }
    $stmt = $db->prepare("UPDATE ibl_draft_picks SET notes = NULLIF(?, '') WHERE year = ? AND round = ? AND teampick = ?");
    $stmt->bind_param('siis', $notes, $year, $round, $teampick);
    $stmt->execute();
    $stmt->close();
    echo json_encode(['previous' => (string)($row['notes'] ?? ''), 'applied' => $notes]);
    $db->close();
    exit;
}

// DELETE ?action=set-award&year=N&award=NAME&present=1|0 — insert or remove an
// award row in ibl_awards for E2E testing. Used to control awardsAlreadyGenerated
// (award='Most Valuable Player (1st)') and hasFinalsMvp (award='IBL Finals MVP').
if ($method === 'DELETE' && $action === 'set-award') {
    $year = (int)($_GET['year'] ?? 0);
    $award = (string)($_GET['award'] ?? '');
    $present = (int)($_GET['present'] ?? -1);
    $allowedAwards = ['Most Valuable Player (1st)', 'IBL Finals MVP', 'IBL Champion'];
    if ($year < 1900 || $year > 2200 || !in_array($award, $allowedAwards, true) || ($present !== 0 && $present !== 1)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-award requires valid year, allowed award name, and present=0|1']);
        $db->close();
        exit;
    }
    if ($present === 1) {
        $stmt = $db->prepare("INSERT IGNORE INTO ibl_awards (year, Award, name) VALUES (?, ?, '__e2e_test')");
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $stmt->close();
    } else {
        $stmt = $db->prepare("DELETE FROM ibl_awards WHERE year = ? AND Award = ? AND name = '__e2e_test'");
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $stmt->close();
    }
    echo json_encode(['award' => $present === 1 ? 'inserted' : 'removed']);
    $db->close();
    exit;
}

// DELETE ?action=cash-leg-offer&state=off|good|no-cash-row: a pending cash-only offer
// (9103) from the Stars to the Metros. `no-cash-row` leaves out its ibl_trade_cash row and adds
// a player from each team and cash from the Metros, so the offer holds several items. Returns
// the ledger rows and approval values found, then resets the offer and its notes to `state`.
// `players` names the two players it added.
if ($method === 'DELETE' && $action === 'cash-leg-offer') {
    $state = $_GET['state'] ?? '';
    if (!in_array($state, ['off', 'good', 'no-cash-row'], true)) {
        http_response_code(400);
        echo json_encode(['error' => 'cash-leg-offer requires state=off|good|no-cash-row']);
        $db->close();
        exit;
    }
    $ledger = [];
    $result = $db->query("SELECT t.team_name AS team, c.salary_yr1 FROM ibl_cash_considerations c
        JOIN ibl_team_info t ON t.teamid = c.teamid
        WHERE c.trade_offer_id = 9103 ORDER BY c.salary_yr1 DESC");
    if ($result instanceof mysqli_result) {
        while ($row = $result->fetch_assoc()) {
            $ledger[] = ['team' => $row['team'], 'salary_yr1' => (int)$row['salary_yr1']];
        }
    }
    $approvals = [];
    $result = $db->query("SELECT approval FROM ibl_trade_info WHERE tradeofferid = 9103");
    if ($result instanceof mysqli_result) {
        while ($row = $result->fetch_assoc()) {
            $approvals[] = $row['approval'];
        }
    }
    $db->query("DELETE FROM ibl_cash_considerations WHERE trade_offer_id = 9103");
    $db->query("DELETE FROM ibl_trade_cash WHERE trade_offer_id = 9103");
    $db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = 9103");
    $db->query("DELETE FROM ibl_trade_offers WHERE id = 9103");
    $db->query("DELETE FROM ibl_trade_notes WHERE tradeofferid = 9103");
    if ($state !== 'off') {
        $db->query("INSERT INTO ibl_trade_offers (id) VALUES (9103)");
        $db->query("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
            (9103, 9103, 'cash', 'Stars', 'Metros', 'Metros')");
    }
    if ($state === 'good') {
        $db->query("INSERT INTO ibl_trade_cash (trade_offer_id, sending_team, receiving_team, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6) VALUES
            (9103, 'Stars', 'Metros', 100, 0, 0, 0, 0, 0)");
    }
    $players = [];
    if ($state === 'no-cash-row') {
        foreach ([['Stars', 'Metros'], ['Metros', 'Stars']] as [$from, $to]) {
            $stmt = $db->prepare('SELECT p.pid, p.name, p.teamid FROM ibl_plr p JOIN ibl_team_info t ON t.teamid = p.teamid
                WHERE t.team_name = ? AND p.retired = 0 AND p.ordinal <= ? ORDER BY p.pid LIMIT 1');
            $lastActive = \League\JsbConstants::WAIVERS_ORDINAL;
            $stmt->bind_param('si', $from, $lastActive);
            $stmt->execute();
            $player = $stmt->get_result()->fetch_assoc();
            $stmt->close();
            if ($player === null) {
                http_response_code(500);
                echo json_encode(['error' => "cash-leg-offer found no active player on the {$from}"]);
                $db->close();
                exit;
            }
            $pid = (int) $player['pid'];
            $stmt = $db->prepare("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES (9103, ?, '1', ?, ?, 'Metros')");
            $stmt->bind_param('iss', $pid, $from, $to);
            $stmt->execute();
            $stmt->close();
            $players[] = ['pid' => $pid, 'name' => $player['name'], 'teamid' => (int) $player['teamid']];
        }
        $db->query("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
            (9103, 9103, 'cash', 'Metros', 'Stars', 'Metros')");
        $db->query("INSERT INTO ibl_trade_cash (trade_offer_id, sending_team, receiving_team, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6) VALUES
            (9103, 'Metros', 'Stars', 100, 0, 0, 0, 0, 0)");
    }
    echo json_encode(['ledger' => $ledger, 'approvals' => $approvals, 'players' => $players]);
    $db->close();
    exit;
}

// DELETE ?action=stale-trade-offer&present=0|1 — a pending offer whose sender no
// longer holds one asset. Returns pid 24's team so a test can prove it stayed put.
if ($method === 'DELETE' && $action === 'stale-trade-offer') {
    // Offer 9101: Stars "send" pid 24 (a Cougars player) to Metros, Metros send pid 27.
    // Stale by construction: the ownership guard must refuse it on Accept.
    $present = (int)($_GET['present'] ?? -1);
    if ($present !== 0 && $present !== 1) {
        http_response_code(400);
        echo json_encode(['error' => 'stale-trade-offer requires present=0|1']);
        $db->close();
        exit;
    }
    $db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = 9101");
    $db->query("DELETE FROM ibl_trade_offers WHERE id = 9101");
    if ($present === 1) {
        $db->query("INSERT INTO ibl_trade_offers (id) VALUES (9101)");
        $db->query("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
            (9101, 24, '1', 'Stars', 'Metros', 'Metros'),
            (9101, 27, '1', 'Metros', 'Stars', 'Metros')");
    }
    $result = $db->query("SELECT teamid FROM ibl_plr WHERE pid = 24");
    $row = $result instanceof mysqli_result ? $result->fetch_assoc() : null;
    echo json_encode([
        'offer' => $present === 1 ? 'inserted' : 'removed',
        'teamid' => is_array($row) ? (int)$row['teamid'] : null,
    ]);
    $db->close();
    exit;
}

// DELETE ?action=cash-trade-offer&present=0|1 — a pending cash-only offer from the
// Stars to the Metros. Returns the ledger rows booked for it, then clears them.
if ($method === 'DELETE' && $action === 'cash-trade-offer') {
    $present = (int)($_GET['present'] ?? -1);
    if ($present !== 0 && $present !== 1) {
        http_response_code(400);
        echo json_encode(['error' => 'cash-trade-offer requires present=0|1']);
        $db->close();
        exit;
    }
    $ledger = [];
    $result = $db->query("SELECT t.team_name AS team, c.salary_yr1, c.cyt FROM ibl_cash_considerations c
        JOIN ibl_team_info t ON t.teamid = c.teamid
        WHERE c.trade_offer_id = 9103 ORDER BY c.salary_yr1 DESC");
    if ($result instanceof mysqli_result) {
        while ($row = $result->fetch_assoc()) {
            $ledger[] = [
                'team' => $row['team'],
                'salary_yr1' => (int)$row['salary_yr1'],
                'cyt' => (int)$row['cyt'],
            ];
        }
    }
    $db->query("DELETE FROM ibl_cash_considerations WHERE trade_offer_id = 9103");
    $db->query("DELETE FROM ibl_trade_cash WHERE trade_offer_id = 9103");
    $db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = 9103");
    $db->query("DELETE FROM ibl_trade_offers WHERE id = 9103");
    if ($present === 1) {
        $db->query("INSERT INTO ibl_trade_offers (id) VALUES (9103)");
        $db->query("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
            (9103, 9103, 'cash', 'Stars', 'Metros', 'Metros')");
        $db->query("INSERT INTO ibl_trade_cash (trade_offer_id, sending_team, receiving_team, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6) VALUES
            (9103, 'Stars', 'Metros', 100, 0, 0, 0, 0, 0)");
    }
    echo json_encode(['ledger' => $ledger]);
    $db->close();
    exit;
}

// The date windows that hold the planted 2024 and 2025 seasons (Metros is team 1, Stars is team 2).
$traditionWindows = "(game_date BETWEEN '2023-11-01' AND '2024-01-31' OR game_date BETWEEN '2024-11-01' AND '2025-01-31')";
// Deletes planted games only: $afterId is the highest box score id from before the plant.
$deleteTradition = static function (int $afterId) use ($db, $traditionWindows): int {
    $stmt = $db->prepare("DELETE FROM ibl_box_scores_teams
        WHERE id > ? AND visitor_teamid IN (1, 2) AND home_teamid IN (1, 2) AND $traditionWindows");
    $stmt->bind_param('i', $afterId);
    $stmt->execute();
    $deleted = (int) $stmt->affected_rows;
    $stmt->close();

    return $deleted;
};

// POST ?action=tradition-plant&games=81|82 — plant two Metros-Stars seasons for the Update Tradition button.
if ($method === 'POST' && $action === 'tradition-plant') {
    $games = $_GET['games'] ?? '';
    if (!in_array($games, ['81', '82'], true)) {
        http_response_code(400);
        echo json_encode(['error' => 'tradition-plant requires games=81 or games=82']);
        $db->close();
        exit;
    }
    $games = (int) $games;

    $existing = $db->query("SELECT COUNT(*) AS c FROM ibl_box_scores_teams
        WHERE (visitor_teamid IN (1, 2) OR home_teamid IN (1, 2)) AND $traditionWindows")->fetch_assoc();
    if ((int) $existing['c'] !== 0) {
        http_response_code(409);
        echo json_encode(['error' => 'tradition-plant: Metros or Stars already have box scores in the planted windows', 'rows' => (int) $existing['c']]);
        $db->close();
        exit;
    }

    $previous = $db->query('SELECT teamid, contract_avg_w, contract_avg_l FROM ibl_team_info
        WHERE teamid IN (1, 2) ORDER BY teamid')->fetch_all(MYSQLI_ASSOC);
    $max = $db->query('SELECT COALESCE(MAX(id), 0) AS m FROM ibl_box_scores_teams')->fetch_assoc();
    $boxMaxId = (int) ($max['m'] ?? 0);

    // Each planted game is a copy of the seeded Metros at Stars game with a new date and new quarter scores.
    $insert = $db->prepare("INSERT INTO ibl_box_scores_teams
            (game_date, name, game_of_that_day, visitor_teamid, home_teamid, attendance, capacity,
             visitor_wins, visitor_losses, home_wins, home_losses,
             visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points, visitor_ot_points,
             home_q1_points, home_q2_points, home_q3_points, home_q4_points, home_ot_points,
             game_min, game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
             game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf)
        SELECT ?, name, game_of_that_day, visitor_teamid, home_teamid, attendance, capacity,
             visitor_wins, visitor_losses, home_wins, home_losses,
             ?, ?, ?, ?, 0,
             ?, ?, ?, ?, 0,
             game_min, game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
             game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf
        FROM ibl_box_scores_teams
        WHERE game_date = '2026-02-20' AND visitor_teamid = 1 AND home_teamid = 2
        ORDER BY id");

    // Metros (the visitor) win the first 45 games of 2024 and the first 50 of 2025.
    foreach (['2023-11-01' => 45, '2024-11-01' => 50] as $firstDate => $metrosWins) {
        for ($i = 0; $i < $games; $i++) {
            $date = (new DateTimeImmutable($firstDate))->modify("+$i days")->format('Y-m-d');
            $visitor = $i < $metrosWins ? 25 : 22;
            $home = $i < $metrosWins ? 22 : 25;
            $insert->bind_param('siiiiiiii', $date, $visitor, $visitor, $visitor, $visitor, $home, $home, $home, $home);
            $insert->execute();
            if ($insert->affected_rows !== 2) {
                $deleteTradition($boxMaxId);
                http_response_code(409);
                echo json_encode(['error' => 'tradition-plant: the seeded Metros at Stars game of 2026-02-20 is missing']);
                $db->close();
                exit;
            }
        }
    }
    $insert->close();

    $counts = $db->query("SELECT currentname, year, wins, losses FROM ibl_team_win_loss
        WHERE currentname IN ('Metros', 'Stars') AND year IN (2024, 2025)")->fetch_all(MYSQLI_ASSOC);
    $complete = array_filter($counts, static fn (array $row): bool => (int) $row['wins'] + (int) $row['losses'] === $games);
    if (count($complete) !== 4) {
        $deleteTradition($boxMaxId);
        http_response_code(409);
        echo json_encode(['error' => "tradition-plant: the view does not show $games games for both teams", 'counts' => $counts]);
        $db->close();
        exit;
    }

    echo json_encode(['previous' => $previous, 'boxMaxId' => $boxMaxId]);
    $db->close();
    exit;
}

// DELETE ?action=tradition-restore&w1=&l1=&w2=&l2=&boxAfterId=N — remove the planted seasons
// (only box scores above id N) and write the averages back.
if ($method === 'DELETE' && $action === 'tradition-restore') {
    $averages = [];
    foreach (['w1', 'l1', 'w2', 'l2', 'boxAfterId'] as $key) {
        $value = $_GET[$key] ?? '';
        if (!is_string($value) || !ctype_digit($value)) {
            http_response_code(400);
            echo json_encode(['error' => "tradition-restore requires integer $key"]);
            $db->close();
            exit;
        }
        $averages[$key] = (int) $value;
    }

    $deleted = $deleteTradition($averages['boxAfterId']);

    $stmt = $db->prepare('UPDATE ibl_team_info SET contract_avg_w = ?, contract_avg_l = ? WHERE teamid = ?');
    foreach ([1, 2] as $teamid) {
        $stmt->bind_param('iii', $averages["w$teamid"], $averages["l$teamid"], $teamid);
        $stmt->execute();
    }
    $stmt->close();

    echo json_encode(['deleted' => $deleted]);
    $db->close();
    exit;
}

// POST ?action=trade-readback-plant: offer 9050 between Metros and pid 6's team,
// with Metros approving. pid 6 and 100 cash go to Metros, draft pick 1 goes out.
// Keep this id below 9101. Planting 9101 to 9103 (the fixtures around this one) moves
// the table's auto-increment to 9104, so a later real offer could take a higher id.
if ($method === 'POST' && $action === 'trade-readback-plant') {
    $offerId = 9050;
    $pid = 6;
    $pickId = 1;
    $cash = 100;
    $metrosId = 1;

    $offer = $db->query('SELECT id FROM ibl_trade_offers WHERE id = 9050')->fetch_assoc();
    $player = $db->query(
        'SELECT p.teamid, p.dc_teamid, t.team_name FROM ibl_plr p JOIN ibl_team_info t ON t.teamid = p.teamid
         WHERE p.pid = 6'
    )->fetch_assoc();
    $pick = $db->query('SELECT owner_teamid FROM ibl_draft_picks WHERE pickid = 1')->fetch_assoc();
    $metros = $db->query('SELECT team_name FROM ibl_team_info WHERE teamid = 1')->fetch_assoc();

    if ($offer !== null || !is_array($player) || (int) $player['teamid'] === $metrosId
        || $player['dc_teamid'] !== $player['teamid'] || !is_array($pick) || (int) $pick['owner_teamid'] !== $metrosId
        || !is_array($metros)
    ) {
        http_response_code(409);
        echo json_encode(['error' => 'trade-readback-plant: offer 9050, pid 6 or pick 1 is not in the seeded state']);
        $db->close();
        exit;
    }

    $partnerName = (string) $player['team_name'];
    $metrosName = (string) $metros['team_name'];

    $stmt = $db->prepare('INSERT INTO ibl_trade_offers (id) VALUES (?)');
    $stmt->bind_param('i', $offerId);
    $stmt->execute();
    $stmt->close();

    $stmt = $db->prepare(
        'INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval)
         VALUES (?, ?, ?, ?, ?, ?)'
    );
    $items = [
        [$pid, '1', $partnerName, $metrosName],
        [$pickId, '0', $metrosName, $partnerName],
        [$offerId, 'cash', $partnerName, $metrosName],
    ];
    foreach ($items as [$itemId, $itemType, $from, $to]) {
        $stmt->bind_param('iissss', $offerId, $itemId, $itemType, $from, $to, $metrosName);
        $stmt->execute();
    }
    $stmt->close();

    $stmt = $db->prepare(
        'INSERT INTO ibl_trade_cash (trade_offer_id, sending_team, receiving_team, salary_yr1)
         VALUES (?, ?, ?, ?)'
    );
    $stmt->bind_param('issi', $offerId, $partnerName, $metrosName, $cash);
    $stmt->execute();
    $stmt->close();

    $max = $db->query('SELECT COALESCE(MAX(id), 0) AS m FROM ibl_cash_considerations')->fetch_assoc();
    $maxStory = $db->query('SELECT COALESCE(MAX(sid), 0) AS m FROM nuke_stories')->fetch_assoc();
    echo json_encode([
        'offerId' => $offerId,
        'pid' => $pid,
        'pickId' => $pickId,
        'partnerTeamid' => (int) $player['teamid'],
        'cash' => $cash,
        'cashMaxId' => (int) ($max['m'] ?? 0),
        'storyMaxId' => (int) ($maxStory['m'] ?? 0),
    ]);
    $db->close();
    exit;
}

// DELETE ?action=trade-readback-restore&cashAfterId=N[&storyAfterId=M]: undo
// trade-readback-plant, accepted or not. Succeeds when nothing is planted.
// It deletes only what the fixture made: offer 9050, that offer's
// cash rows above id N, and news stories above id M. Without storyAfterId it deletes no story.
if ($method === 'DELETE' && $action === 'trade-readback-restore') {
    $raw = $_GET['cashAfterId'] ?? null;
    if (!is_string($raw) || !ctype_digit($raw)) {
        http_response_code(400);
        echo json_encode(['error' => 'trade-readback-restore requires an integer cashAfterId']);
        $db->close();
        exit;
    }
    $cashAfterId = (int) $raw;
    $rawStory = $_GET['storyAfterId'] ?? null;
    if ($rawStory !== null && (!is_string($rawStory) || !ctype_digit($rawStory))) {
        http_response_code(400);
        echo json_encode(['error' => 'trade-readback-restore requires storyAfterId to be an integer']);
        $db->close();
        exit;
    }
    $storyAfterId = $rawStory === null ? null : (int) $rawStory;

    $items = $db->query(
        'SELECT i.itemid, i.itemtype, i.trade_from, t.teamid AS from_teamid
         FROM ibl_trade_info i JOIN ibl_team_info t ON t.team_name = i.trade_from
         WHERE i.tradeofferid = 9050'
    )->fetch_all(MYSQLI_ASSOC);

    foreach ($items as $item) {
        $itemId = (int) $item['itemid'];
        $fromId = (int) $item['from_teamid'];
        $fromName = (string) $item['trade_from'];
        if ($item['itemtype'] === '1') {
            // The accept clears dc_teamid. The plant requires it to equal teamid, so both go back.
            $stmt = $db->prepare('UPDATE ibl_plr SET teamid = ?, dc_teamid = ? WHERE pid = ?');
            $stmt->bind_param('iii', $fromId, $fromId, $itemId);
            $stmt->execute();
            $stmt->close();
        } elseif ($item['itemtype'] === '0') {
            $stmt = $db->prepare('UPDATE ibl_draft_picks SET ownerofpick = ?, owner_teamid = ? WHERE pickid = ?');
            $stmt->bind_param('sii', $fromName, $fromId, $itemId);
            $stmt->execute();
            $stmt->close();
        }
    }

    $stmt = $db->prepare('DELETE FROM ibl_cash_considerations WHERE id > ? AND trade_offer_id = 9050');
    $stmt->bind_param('i', $cashAfterId);
    $stmt->execute();
    $stmt->close();

    $player = $db->query('SELECT name FROM ibl_plr WHERE pid = 6')->fetch_assoc();
    if ($storyAfterId !== null && $items !== [] && is_array($player)) {
        $pattern = '%' . (string) $player['name'] . '%';
        $stmt = $db->prepare('DELETE FROM nuke_stories WHERE sid > ? AND catid = 2 AND hometext LIKE ?');
        $stmt->bind_param('is', $storyAfterId, $pattern);
        $stmt->execute();
        $stmt->close();
    }

    $db->query('DELETE FROM ibl_trade_cash WHERE trade_offer_id = 9050');
    $db->query('DELETE FROM ibl_trade_info WHERE tradeofferid = 9050');
    $db->query('DELETE FROM ibl_trade_offers WHERE id = 9050');
    echo json_encode(['restored' => count($items)]);
    $db->close();
    exit;
}

// POST   ?action=trade-readback-story: add a trade story that names pid 6, standing in
//        for real trade history. Returns its sid.
// DELETE ?action=trade-readback-story&sid=N: delete that story, and no other.
if ($action === 'trade-readback-story' && ($method === 'POST' || $method === 'DELETE')) {
    $title = 'E2E older trade story';
    if ($method === 'POST') {
        $stmt = $db->prepare(
            "INSERT INTO nuke_stories (catid, aid, title, time, hometext, topic, informant, counter, alanguage)
             SELECT 2, 'E2E', ?, NOW(), CONCAT('An older trade sent ', name, ' away.'), 31, 'E2E', 0, 'english'
             FROM ibl_plr WHERE pid = 6"
        );
        $stmt->bind_param('s', $title);
        $stmt->execute();
        $response = ['sid' => (int) $stmt->insert_id];
    } else {
        $sid = (int) ($_GET['sid'] ?? 0);
        $stmt = $db->prepare('DELETE FROM nuke_stories WHERE sid = ? AND title = ?');
        $stmt->bind_param('is', $sid, $title);
        $stmt->execute();
        $response = ['deleted' => (int) $stmt->affected_rows];
    }
    $stmt->close();
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=waived-trade-offer&present=0|1 — a pending offer holding a player
// who was waived after it was made. Uses its own throwaway player (pid 200002545).
// Returns both players' teams so a test can prove neither moved.
if ($method === 'DELETE' && $action === 'waived-trade-offer') {
    $present = (int)($_GET['present'] ?? -1);
    if ($present !== 0 && $present !== 1) {
        http_response_code(400);
        echo json_encode(['error' => 'waived-trade-offer requires present=0|1']);
        $db->close();
        exit;
    }
    $teamOf = static function (int $pid) use ($db): ?int {
        $result = $db->query("SELECT teamid FROM ibl_plr WHERE pid = " . $pid);
        $row = $result instanceof mysqli_result ? $result->fetch_assoc() : null;
        return is_array($row) ? (int)$row['teamid'] : null;
    };
    $teams = ['waived' => $teamOf(200002545), 'other' => $teamOf(27)];
    $db->query("DELETE FROM ibl_trade_info WHERE tradeofferid = 9102");
    $db->query("DELETE FROM ibl_trade_offers WHERE id = 9102");
    $db->query("DELETE FROM ibl_plr WHERE pid = 200002545");
    if ($present === 1) {
        $db->query("INSERT INTO ibl_plr (pid, name, age, teamid, pos, stamina, exp, bird, cy, cyt,
            salary_yr1, salary_yr2, retired, ordinal, droptime, uuid) VALUES
            (200002545, 'Waived Trade Target', 27, 2, 'PG', 80, 5, 3, 1, 3,
            100, 100, 0, 1000, 0, 'test-200002545-0000-000000000001')");
        $db->query("INSERT INTO ibl_trade_offers (id) VALUES (9102)");
        $db->query("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
            (9102, 200002545, '1', 'Stars', 'Metros', 'Metros'),
            (9102, 27, '1', 'Metros', 'Stars', 'Metros')");
        $teams = ['waived' => $teamOf(200002545), 'other' => $teamOf(27)];
    }
    echo json_encode(['offer' => $present === 1 ? 'inserted' : 'removed', 'teams' => $teams]);
    $db->close();
    exit;
}

// GET ?action=get-awards&year=N — list ibl_awards and ibl_gm_awards rows for a
// year, ordered by table_id. The awards button E2E takes a snapshot before the
// click and diffs it after.
if ($method === 'GET' && $action === 'get-awards') {
    $year = (int)($_GET['year'] ?? 0);
    if ($year < 1900 || $year > 2200) {
        http_response_code(400);
        echo json_encode(['error' => 'get-awards requires a valid year']);
        $db->close();
        exit;
    }
    $out = [];
    foreach (['awards' => 'ibl_awards', 'gm_awards' => 'ibl_gm_awards'] as $key => $table) {
        $pidColumn = $table === 'ibl_awards' ? ', pid' : '';
        $stmt = $db->prepare("SELECT table_id, Award, name{$pidColumn} FROM {$table} WHERE year = ? ORDER BY table_id");
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $result = $stmt->get_result();
        $out[$key] = [];
        if ($result) {
            while ($row = $result->fetch_assoc()) {
                $out[$key][] = [
                    'table_id' => (int)$row['table_id'],
                    'award' => (string)$row['Award'],
                    'name' => (string)$row['name'],
                    'pid' => isset($row['pid']) ? (int)$row['pid'] : null,
                ];
            }
            $result->free();
        }
        $stmt->close();
    }
    echo json_encode($out);
    $db->close();
    exit;
}

// DELETE ?action=delete-awards-after&year=N&award_id=X&gm_id=Y — delete rows of
// that year with table_id above X (ibl_awards) or Y (ibl_gm_awards). The awards
// button writes real player names, so cleanup goes by row id. That leaves rows
// that were there before the test alone. Both ids are required digit strings: a
// missing id gives 400 and never defaults to 0, so a bad call cannot wipe a year.
if ($method === 'DELETE' && $action === 'delete-awards-after') {
    $year = (int)($_GET['year'] ?? 0);
    $awardIdRaw = $_GET['award_id'] ?? null;
    $gmIdRaw = $_GET['gm_id'] ?? null;
    if (
        $year < 1900 || $year > 2200
        || !is_string($awardIdRaw) || !ctype_digit($awardIdRaw)
        || !is_string($gmIdRaw) || !ctype_digit($gmIdRaw)
    ) {
        http_response_code(400);
        echo json_encode(['error' => 'delete-awards-after requires a valid year and digit-only award_id and gm_id']);
        $db->close();
        exit;
    }
    $awardId = (int)$awardIdRaw;
    $gmId = (int)$gmIdRaw;
    $stmt = $db->prepare('DELETE FROM ibl_awards WHERE year = ? AND table_id > ?');
    $stmt->bind_param('ii', $year, $awardId);
    $stmt->execute();
    $awardsDeleted = $stmt->affected_rows;
    $stmt->close();
    $stmt = $db->prepare('DELETE FROM ibl_gm_awards WHERE year = ? AND table_id > ?');
    $stmt->bind_param('ii', $year, $gmId);
    $stmt->execute();
    $gmAwardsDeleted = $stmt->affected_rows;
    $stmt->close();
    echo json_encode(['awards_deleted' => $awardsDeleted, 'gm_awards_deleted' => $gmAwardsDeleted]);
    $db->close();
    exit;
}

// GET ?action=get-plr-snapshots&pid=N&year=Y — list the snapshot phases saved for
// one player in a year, plus the row count for every player in that year. The
// updater snapshot E2E reads both before and after it presses the button.
if ($method === 'GET' && $action === 'get-plr-snapshots') {
    $pid = (int)($_GET['pid'] ?? 0);
    $year = (int)($_GET['year'] ?? 0);
    if ($pid <= 0 || $year < 1900 || $year > 2200) {
        http_response_code(400);
        echo json_encode(['error' => 'get-plr-snapshots requires a valid pid and year']);
        $db->close();
        exit;
    }
    $phases = [];
    $stmt = $db->prepare('SELECT snapshot_phase FROM ibl_plr_snapshots WHERE pid = ? AND season_year = ? ORDER BY snapshot_phase');
    $stmt->bind_param('ii', $pid, $year);
    $stmt->execute();
    foreach ($stmt->get_result()->fetch_all(MYSQLI_ASSOC) as $row) {
        $phases[] = (string)$row['snapshot_phase'];
    }
    $stmt->close();
    $stmt = $db->prepare('SELECT COUNT(*) AS total FROM ibl_plr_snapshots WHERE season_year = ?');
    $stmt->bind_param('i', $year);
    $stmt->execute();
    $total = (int)($stmt->get_result()->fetch_assoc()['total'] ?? 0);
    $stmt->close();
    echo json_encode(['phases' => $phases, 'year_total' => $total]);
    $db->close();
    exit;
}

// DELETE ?action=delete-planted-player&pid=N — delete a player that a spec planted
// through a made-up IBL5.plr, with the rows the updater saved for them. Only pids
// 990000-999999 are accepted, so a bad call cannot delete a seed player.
if ($method === 'DELETE' && $action === 'delete-planted-player') {
    $pid = (int)($_GET['pid'] ?? 0);
    if ($pid < 990000 || $pid > 999999) {
        http_response_code(400);
        echo json_encode(['error' => 'delete-planted-player requires a pid in 990000-999999']);
        $db->close();
        exit;
    }
    $deleted = [];
    foreach (['ibl_plr_snapshots', 'ibl_hist', 'ibl_plr'] as $table) {
        $stmt = $db->prepare("DELETE FROM {$table} WHERE pid = ?");
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $deleted[$table] = $stmt->affected_rows;
        $stmt->close();
    }
    echo json_encode(['deleted' => $deleted]);
    $db->close();
    exit;
}

// DELETE ?action=set-offseason-step-log&year=N&present=1|0 — insert or remove a
// champion_award row in ibl_offseason_step_log for E2E testing of the Offseason
// Checklist "last run" cell. The row carries the '__e2e_test' summary sentinel
// so present=0 removes only rows this harness inserted.
if ($method === 'DELETE' && $action === 'set-offseason-step-log') {
    $year = (int)($_GET['year'] ?? 0);
    $present = (int)($_GET['present'] ?? -1);
    if ($year < 1900 || $year > 2200 || ($present !== 0 && $present !== 1)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-offseason-step-log requires valid year and present=0|1']);
        $db->close();
        exit;
    }
    if ($present === 1) {
        $stmt = $db->prepare("INSERT INTO ibl_offseason_step_log (step_key, season_year, actor, summary) VALUES ('champion_award', ?, NULL, '__e2e_test')");
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $stmt->close();
    } else {
        $stmt = $db->prepare("DELETE FROM ibl_offseason_step_log WHERE summary = '__e2e_test'");
        $stmt->execute();
        $stmt->close();
    }
    echo json_encode(['step_log' => $present === 1 ? 'inserted' : 'removed']);
    $db->close();
    exit;
}

// Draft pick rollover fixture for flows/pick-rollover-press.spec.ts.
//   DELETE ?action=set-pick-rollover-fixture&present=1  plant a finished draft and five picks
//   DELETE ?action=set-pick-rollover-fixture&present=0  remove them and every row the press wrote
//   GET    ?action=get-pick-rollover                    read the pick, history and step log rows
// The years are fixed here, so a request can never point the deletes at real picks.
// present=1 clears first, so a run that crashed before its cleanup does no harm.
if (($method === 'DELETE' && $action === 'set-pick-rollover-fixture') || ($method === 'GET' && $action === 'get-pick-rollover')) {
    $year = 2044;
    $otherYear = 2045;
    $futureYear = 2050;
    $stepKey = 'draft_pick_rollover';
    $marker = '__e2e_rollover';
    $present = (int)($_GET['present'] ?? -1);
    if ($action === 'set-pick-rollover-fixture' && $present !== 0 && $present !== 1) {
        http_response_code(400);
        echo json_encode(['error' => 'set-pick-rollover-fixture requires present=0 or present=1']);
        $db->close();
        exit;
    }
    $run = static function (string $sql, string $types, int|string ...$params) use ($db): void {
        $stmt = $db->prepare($sql);
        $stmt->bind_param($types, ...$params);
        $stmt->execute();
        $stmt->close();
    };
    $read = static function (string $sql, string $types, int|string ...$params) use ($db): array {
        $stmt = $db->prepare($sql);
        $stmt->bind_param($types, ...$params);
        $stmt->execute();
        $rows = $stmt->get_result()->fetch_all(MYSQLI_ASSOC);
        $stmt->close();

        return $rows;
    };

    try {
        if ($action === 'get-pick-rollover') {
            $columns = 'pickid, ownerofpick, owner_teamid, teampick, teampick_teamid, year, round, notes';
            $response = [
                'live' => $read("SELECT {$columns} FROM ibl_draft_picks WHERE year IN (?, ?, ?) ORDER BY pickid", 'iii', $year, $otherYear, $futureYear),
                'history' => $read("SELECT {$columns} FROM ibl_draft_picks_history WHERE year IN (?, ?, ?) ORDER BY pickid", 'iii', $year, $otherYear, $futureYear),
                'step_log' => $read('SELECT season_year, summary FROM ibl_offseason_step_log WHERE step_key = ? AND season_year = ? ORDER BY id', 'si', $stepKey, $year),
                'real_team_ids' => array_column(
                    $read('SELECT teamid FROM ibl_team_info WHERE teamid BETWEEN 1 AND ? ORDER BY teamid', 'i', \League\League::MAX_REAL_TEAMID),
                    'teamid',
                ),
            ];
        } else {
            $db->begin_transaction();
            foreach (['ibl_draft_picks', 'ibl_draft_picks_history'] as $table) {
                $run("DELETE FROM {$table} WHERE year IN (?, ?, ?)", 'iii', $year, $otherYear, $futureYear);
            }
            $run('DELETE FROM ibl_draft WHERE year = ? AND team = ?', 'is', $year, $marker);
            $run('DELETE FROM ibl_offseason_step_log WHERE step_key = ? AND season_year = ?', 'si', $stepKey, $year);

            if ($present === 1) {
                // One slot, already used, so the draft counts as finished.
                $run("INSERT INTO ibl_draft (year, team, teamid, player, round, pick) VALUES (?, ?, 1, 'E2E Rollover Pick', 1, 1)", 'is', $year, $marker);
                // [owner teamid, original teamid, year, round]
                $picks = [
                    [2, 1, $year, 1],       // traded: team 2 owns team 1's pick
                    [2, 2, $year, 1],
                    [1, 1, $year, 2],
                    [1, 1, $otherYear, 1],  // another year, must stay live
                    [2, 1, $futureYear, 1], // already traded, must not be added again
                ];
                foreach ($picks as [$owner, $original, $pickYear, $round]) {
                    $run(
                        'INSERT INTO ibl_draft_picks (ownerofpick, owner_teamid, teampick, teampick_teamid, year, round, notes)
                         SELECT o.team_name, o.teamid, t.team_name, t.teamid, ?, ?, ?
                         FROM ibl_team_info o JOIN ibl_team_info t ON t.teamid = ? WHERE o.teamid = ?',
                        'iisii',
                        $pickYear,
                        $round,
                        $marker,
                        $original,
                        $owner,
                    );
                }
            }
            $db->commit();
            $response = ['pick_rollover_fixture' => $present === 1 ? 'inserted' : 'removed'];
        }
    } catch (Throwable $e) {
        http_response_code(500);
        $response = ['error' => $action . ': ' . $e->getMessage()];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=set-eoy-votes&count=N — set N teams as having voted for E2E
// testing of the updater awards step. Teams 1..count get a non-default vote,
// teams (count+1)..28 get reset to 'No Vote'.
if ($method === 'DELETE' && $action === 'set-eoy-votes') {
    $count = (int)($_GET['count'] ?? -1);
    if ($count < 0 || $count > 28) {
        http_response_code(400);
        echo json_encode(['error' => 'set-eoy-votes count must be 0-28']);
        $db->close();
        exit;
    }
    if ($count > 0) {
        $stmt = $db->prepare("UPDATE ibl_team_info SET eoy_vote = NOW() WHERE teamid BETWEEN 1 AND ?");
        $stmt->bind_param('i', $count);
        $stmt->execute();
        $stmt->close();
    }
    if ($count < 28) {
        $next = $count + 1;
        $stmt = $db->prepare("UPDATE ibl_team_info SET eoy_vote = 'No Vote' WHERE teamid BETWEEN ? AND 28");
        $stmt->bind_param('i', $next);
        $stmt->execute();
        $stmt->close();
    }
    echo json_encode(['set' => $count]);
    $db->close();
    exit;
}

// GET ?action=get-votes&team=X — query ASG/EOY vote status for a team
if ($method === 'GET' && $action === 'get-votes') {
    $team = $_GET['team'] ?? '';
    if ($team === '') {
        http_response_code(400);
        echo json_encode(['error' => 'get-votes requires team parameter']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('SELECT asg_vote, eoy_vote FROM ibl_team_info WHERE team_name = ?');
    $stmt->bind_param('s', $team);
    $stmt->execute();
    $result = $stmt->get_result();
    $row = $result->fetch_assoc();
    $stmt->close();
    if ($row === null) {
        http_response_code(404);
        echo json_encode(['error' => "Team not found: $team"]);
        $db->close();
        exit;
    }
    echo json_encode([
        'asg_vote' => $row['asg_vote'],
        'eoy_vote' => $row['eoy_vote'],
        'asg_voted' => $row['asg_vote'] !== 'No Vote' && $row['asg_vote'] !== '',
        'eoy_voted' => $row['eoy_vote'] !== 'No Vote' && $row['eoy_vote'] !== '',
    ]);
    $db->close();
    exit;
}

// DELETE ?action=reset-vote&team=X&type=asg|eoy[&ballot=1] — reset a team's vote flag.
// ballot=1 blanks the saved ballot too. Only a caller that submits a new one may ask.
if ($method === 'DELETE' && $action === 'reset-vote') {
    $team = $_GET['team'] ?? '';
    $type = $_GET['type'] ?? '';
    if ($team === '' || !in_array($type, ['asg', 'eoy'], true)) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-vote requires team and type=asg|eoy']);
        $db->close();
        exit;
    }
    $column = $type === 'asg' ? 'asg_vote' : 'eoy_vote';
    $stmt = $db->prepare("UPDATE ibl_team_info SET $column = 'No Vote' WHERE team_name = ?");
    $stmt->bind_param('s', $team);
    $stmt->execute();
    $affected = $stmt->affected_rows;
    $stmt->close();

    // A later read-back then starts from empty slots.
    $ballotSql = [
        'asg' => "UPDATE ibl_votes_ASG
                  SET east_f1 = '', east_f2 = '', east_f3 = '', east_f4 = '',
                      east_b1 = '', east_b2 = '', east_b3 = '', east_b4 = '',
                      west_f1 = '', west_f2 = '', west_f3 = '', west_f4 = '',
                      west_b1 = '', west_b2 = '', west_b3 = '', west_b4 = ''
                  WHERE team_name = ?",
        'eoy' => "UPDATE ibl_votes_EOY
                  SET mvp_1 = '', mvp_2 = '', mvp_3 = '', six_1 = '', six_2 = '', six_3 = '',
                      roy_1 = '', roy_2 = '', roy_3 = '', gm_1 = '', gm_2 = '', gm_3 = ''
                  WHERE team_name = ?",
    ];
    if (($_GET['ballot'] ?? '') === '1') {
        $stmt = $db->prepare($ballotSql[$type]);
        $stmt->bind_param('s', $team);
        $stmt->execute();
        $stmt->close();
    }
    echo json_encode(['reset' => $column, 'team' => $team, 'affected' => $affected]);
    $db->close();
    exit;
}

// DELETE ?action=clear-fa-offers — wipe ibl_fa_offers without re-inserting
if ($method === 'DELETE' && $action === 'clear-fa-offers') {
    $db->query('DELETE FROM ibl_fa_offers');
    echo json_encode(['cleared' => $db->affected_rows]);
    $db->close();
    exit;
}

// DELETE ?action=reset-fa-offers[&pid=N] — wipe and re-insert the seed FA offer
// rows. With no pid, all three seed rows (pid 10/11/12, all on Metros) are
// inserted. With ?pid=N, only that pid's row is inserted — the other Metros
// offers count against the team's soft cap (FreeAgencyCapCalculator sums pending
// offers), so a max-contract test for one pid needs the other two offers gone to
// leave enough cap room for a non-exception max offer.
if ($method === 'DELETE' && $action === 'reset-fa-offers') {
    $seedRows = [
        10 => "('FA Guard',   10, 'Metros', 1, 700, 770, 840, 0, 0, 0,  1.0, 0.5, 1000.0, 0, 0, 0)",
        11 => "('FA Center',  11, 'Metros', 1, 480, 528, 0,   0, 0, 0,  1.0, 0.5, 600.0,  0, 0, 0)",
        12 => "('FA Forward', 12, 'Metros', 1, 380, 418, 460, 0, 0, 0,  1.0, 0.5, 550.0,  0, 0, 0)",
    ];
    $onlyPid = isset($_GET['pid']) ? (int) $_GET['pid'] : 0;
    if ($onlyPid !== 0 && isset($seedRows[$onlyPid])) {
        $rows = [$seedRows[$onlyPid]];
    } else {
        $rows = array_values($seedRows);
    }
    $db->query('DELETE FROM ibl_fa_offers');
    $db->query(
        'INSERT INTO ibl_fa_offers (name, pid, team, teamid, offer1, offer2, offer3, offer4, offer5, offer6,
                                    modifier, random, perceivedvalue, mle, lle, offer_type) VALUES '
        . implode(', ', $rows)
    );
    echo json_encode(['reset' => $db->affected_rows]);
    $db->close();
    exit;
}

// DELETE ?action=reset-demands — wipe and re-insert the three seed demand rows
if ($method === 'DELETE' && $action === 'reset-demands') {
    $db->query('DELETE FROM ibl_demands');
    $db->query(
        "INSERT INTO ibl_demands (name, pid, dem1, dem2, dem3, dem4, dem5, dem6) VALUES
          ('FA Guard',   10, 800, 880, 960, 1040, 0, 0),
          ('FA Center',  11, 500, 550, 600, 0, 0, 0),
          ('FA Forward', 12, 400, 440, 480, 520, 560, 600)"
    );
    echo json_encode(['reset' => $db->affected_rows]);
    $db->close();
    exit;
}

// GET ?action=count-fa-stories — return row count for FA assign news stories
// (title LIKE '2006 IBL Free Agency, Days %') so the duplicate-submit E2E can
// verify no second row was inserted after an already-processed re-submit.
if ($method === 'GET' && $action === 'count-fa-stories') {
    $result = $db->query("SELECT COUNT(*) AS cnt FROM nuke_stories WHERE title LIKE '2006 IBL Free Agency, Days %'");
    $row = $result ? $result->fetch_assoc() : null;
    echo json_encode(['count' => $row !== null ? (int) $row['cnt'] : 0]);
    $db->close();
    exit;
}

// GET ?action=count-demands — return current row count for ibl_demands
if ($method === 'GET' && $action === 'count-demands') {
    $result = $db->query('SELECT COUNT(*) AS cnt FROM ibl_demands');
    $row = $result ? $result->fetch_assoc() : null;
    echo json_encode(['count' => $row !== null ? (int) $row['cnt'] : 0]);
    $db->close();
    exit;
}

// GET ?action=engine-binary-ready — whether the jsbsim binary is installed and
// executable in this image. The detached-spawn E2E skips when it is absent (the
// prebaked :latest image may predate the binary — cf. prebaked-image rebuild lag).
if ($method === 'GET' && $action === 'engine-binary-ready') {
    $binary = __DIR__ . '/bin/jsbsim';
    echo json_encode(['ready' => is_file($binary) && is_executable($binary)]);
    $db->close();
    exit;
}

// GET ?action=count-shadow-rows — return row counts for the engine shadow tables,
// so the detached-spawn E2E can poll until the background run lands rows.
if ($method === 'GET' && $action === 'count-shadow-rows') {
    $players = $db->query('SELECT COUNT(*) AS cnt FROM ibl_box_scores_engine_shadow');
    $teams = $db->query('SELECT COUNT(*) AS cnt FROM ibl_box_scores_engine_shadow_teams');
    $playersRow = $players ? $players->fetch_assoc() : null;
    $teamsRow = $teams ? $teams->fetch_assoc() : null;
    echo json_encode([
        'players' => $playersRow !== null ? (int) $playersRow['cnt'] : 0,
        'teams' => $teamsRow !== null ? (int) $teamsRow['cnt'] : 0,
    ]);
    $db->close();
    exit;
}

// GET ?action=shadow-log&offset=N — read-only view of the detached engine-shadow
// run's log. ShadowProcessLauncher appends the run's STDOUT/STDERR to this fixed
// path (scripts/updateAllTheThings.php). `offset` is the byte size the caller
// recorded before triggering the updater: only bytes after it come back, capped
// at the last 8192 so the terminal line is always included. `enabled` repeats the
// spawn gate from updateAllTheThings.php, so the E2E can tell "shadow is off on
// this stack" apart from "the spawn never happened".
if ($method === 'GET' && $action === 'shadow-log') {
    $offsetRaw = $_GET['offset'] ?? '0';
    if (!is_string($offsetRaw) || !ctype_digit($offsetRaw)) {
        http_response_code(400);
        echo json_encode(['error' => 'offset must be a non-negative integer']);
        $db->close();
        exit;
    }
    $logPath = sys_get_temp_dir() . '/ibl5-engine-shadow.log';
    clearstatcache(true, $logPath);
    $fileSize = is_file($logPath) ? filesize($logPath) : false;
    $size = $fileSize === false ? 0 : $fileSize;
    $offset = (int) $offsetRaw;
    if ($offset > $size) {
        $offset = 0; // the log was truncated or replaced after the caller read its size
    }
    $start = max($offset, $size - 8192);
    $tail = '';
    if ($size > $start) {
        $read = file_get_contents($logPath, false, null, $start, $size - $start);
        $tail = $read === false ? '' : $read;
    }
    $shadowFlag = getenv('ENGINE_SHADOW_ENABLED');
    echo json_encode(
        [
            'enabled' => filter_var($shadowFlag === false ? '' : $shadowFlag, FILTER_VALIDATE_BOOLEAN),
            'size' => $size,
            'tail' => $tail,
        ],
        JSON_INVALID_UTF8_SUBSTITUTE,
    );
    $db->close();
    exit;
}

// DELETE ?action=reset-allstar-names — delete and re-insert the ASG seed rows
// (delete+insert is idempotent even after partial renames)
if ($method === 'DELETE' && $action === 'reset-allstar-names') {
    $db->query(
        "DELETE FROM ibl_box_scores_teams
         WHERE visitor_teamid = 50 AND home_teamid = 51 AND game_date = '2026-02-15'"
    );
    $deleted = $db->affected_rows;
    $db->query(
        "INSERT INTO ibl_box_scores_teams (game_date, visitor_teamid, home_teamid, game_of_that_day, name,
          game_2gm, game_2ga, game_ftm, game_fta, game_3gm, game_3ga,
          game_orb, game_drb, game_ast, game_stl, game_tov, game_blk, game_pf,
          visitor_q1_points, visitor_q2_points, visitor_q3_points, visitor_q4_points,
          home_q1_points, home_q2_points, home_q3_points, home_q4_points) VALUES
          ('2026-02-15', 50, 51, 1, 'Team Away',
           30, 60, 18, 22, 12, 28, 10, 28, 24, 8, 10, 5, 16,
           28, 26, 27, 24, 24, 25, 24, 25),
          ('2026-02-15', 50, 51, 1, 'Team Home',
           28, 58, 20, 25, 10, 25, 9, 26, 22, 7, 12, 4, 17,
           28, 26, 27, 24, 24, 25, 24, 25)"
    );
    echo json_encode(['reset' => $deleted]);
    $db->close();
    exit;
}

// GET ?action=get-allstar-name&id=N — read back a single row's name from ibl_box_scores_teams
if ($method === 'GET' && $action === 'get-allstar-name') {
    $id = (int) ($_GET['id'] ?? 0);
    if ($id <= 0) {
        http_response_code(400);
        echo json_encode(['error' => 'get-allstar-name requires a positive id']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare('SELECT name FROM ibl_box_scores_teams WHERE id = ?');
    $stmt->bind_param('i', $id);
    $stmt->execute();
    $result = $stmt->get_result();
    $row = $result->fetch_assoc();
    $stmt->close();
    echo json_encode(['name' => $row !== null ? $row['name'] : null]);
    $db->close();
    exit;
}

// GET ?action=get-allstar-ids — return ids for ASG seed rows with default names
if ($method === 'GET' && $action === 'get-allstar-ids') {
    $result = $db->query(
        "SELECT id, name FROM ibl_box_scores_teams
         WHERE visitor_teamid = 50 AND home_teamid = 51
           AND game_date = '2026-02-15'
           AND name IN ('Team Away', 'Team Home')
         ORDER BY id ASC"
    );
    $ids = [];
    if ($result) {
        while ($row = $result->fetch_assoc()) {
            $ids[] = ['id' => (int) $row['id'], 'name' => $row['name']];
        }
        $result->free();
    }
    echo json_encode(['rows' => $ids]);
    $db->close();
    exit;
}

// GET ?action=render-allstar-rename&away=N&home=M — render BoxscoreView's real
// All-Star rename card for two box-score team rows (any current name) as an HTML
// page. The view mints per-record CSRF tokens into the caller's app session, so
// E2E can read data-csrf-token and click the real Rename button.
if ($method === 'GET' && $action === 'render-allstar-rename') {
    $awayId = (int) ($_GET['away'] ?? 0);
    $homeId = (int) ($_GET['home'] ?? 0);
    if ($awayId <= 0 || $homeId <= 0) {
        http_response_code(400);
        echo json_encode(['error' => 'render-allstar-rename requires positive away and home ids']);
        $db->close();
        exit;
    }
    $pendingRenames = [];
    foreach ([[$awayId, 'Away (Visitor)'], [$homeId, 'Home']] as [$recordId, $teamLabel]) {
        $stmt = $db->prepare('SELECT game_date, name FROM ibl_box_scores_teams WHERE id = ?');
        $stmt->bind_param('i', $recordId);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        if (!is_array($row)) {
            continue;
        }
        $gameDate = (string) $row['game_date'];
        $pendingRenames[] = [
            'id' => $recordId,
            'date' => $gameDate,
            'name' => (string) $row['name'],
            'seasonYear' => (int) substr($gameDate, 0, 4),
            'teamLabel' => $teamLabel,
            'players' => [],
        ];
    }
    $db->close();
    if (session_status() === PHP_SESSION_NONE) {
        // Same cookie params as Bootstrap\SessionBootstrap::boot(); http-only test stack.
        session_set_cookie_params([
            'lifetime' => 15552000,
            'path' => '/',
            'domain' => '',
            'secure' => false,
            'httponly' => true,
            'samesite' => 'Lax',
        ]);
        session_start();
    }
    header('Content-Type: text/html; charset=utf-8');
    echo '<!DOCTYPE html><html><head><meta charset="utf-8"><title>All-Star rename (E2E)</title></head><body>'
        . (new \Boxscore\BoxscoreView())->renderAllStarRenameUI($pendingRenames)
        . '</body></html>';
    exit;
}

// DELETE ?action=waived-contract-player&pid=N&waived=0|1 — put a contract fixture on
// waivers, or take him off, and keep his team. The ordinal is shifted by a fixed
// amount, so waived=0 restores the seed value exactly and repeating a call is a no-op.
if ($method === 'DELETE' && $action === 'waived-contract-player') {
    $pid = (int)($_GET['pid'] ?? 0);
    $waived = (int)($_GET['waived'] ?? -1);
    if (!in_array($pid, [30, 200000032], true) || ($waived !== 0 && $waived !== 1)) {
        http_response_code(400);
        echo json_encode(['error' => 'waived-contract-player requires pid=30|200000032 and waived=0|1']);
        $db->close();
        exit;
    }
    $limit = \League\JsbConstants::WAIVERS_ORDINAL;
    $shift = $limit + 1;
    $sql = $waived === 1
        ? "UPDATE ibl_plr SET ordinal = ordinal + ? WHERE pid = ? AND ordinal <= ?"
        : "UPDATE ibl_plr SET ordinal = ordinal - ? WHERE pid = ? AND ordinal > ?";
    $stmt = $db->prepare($sql);
    $stmt->bind_param('iii', $shift, $pid, $limit);
    $stmt->execute();
    $changed = $stmt->affected_rows;
    $stmt->close();
    echo json_encode(['changed' => $changed]);
    $db->close();
    exit;
}

// DELETE ?action=reset-waiver-player&pid=N — restore the dedicated waivable
// player after a waive/drop submission test. WaiversRepository::dropPlayerToWaivers
// sets ordinal='1000' + droptime=time() on ibl_plr; this restores the seed ordinal
// (20) and droptime (0) and deletes the "make waiver cuts" news story so news is
// idempotent. pid=11 is the seeded free agent the add tests sign; signing writes a
// contract and a team, so his reset clears those too. Refuses any other pid
// (allowlist, mirroring reset-extension's pid=30 guard). See
// tests/e2e/fixtures/ci-seed.sql.
if ($method === 'DELETE' && $action === 'reset-waiver-player') {
    $pid = (int)($_GET['pid'] ?? 0);
    $resetSql = match ($pid) {
        11 => "UPDATE ibl_plr SET ordinal = 0, droptime = 0, teamid = 0, bird = 0, cy = 0, cyt = 0, salary_yr1 = 0, salary_yr2 = 0, salary_yr3 = 0, salary_yr4 = 0, salary_yr5 = 0, salary_yr6 = 0, fa_signing_flag = 0, dc_teamid = NULL WHERE pid = ?",
        200000031 => "UPDATE ibl_plr SET ordinal = 20, droptime = 0, teamid = 1 WHERE pid = ?",
        default => null,
    };
    if ($resetSql === null) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-waiver-player only supports pid=200000031 (Waive Target seed) and pid=11 (FA Center seed)']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare($resetSql);
    $stmt->bind_param('i', $pid);
    $stmt->execute();
    $reset = $stmt->affected_rows > 0 ? 1 : 0;
    $stmt->close();
    // Delete the news stories a waive and an add write.
    $db->query("DELETE FROM nuke_stories WHERE title IN ('Metros make waiver cuts', 'Metros make waiver additions')");
    echo json_encode(['reset' => $reset, 'stories_deleted' => $db->affected_rows]);
    $db->close();
    exit;
}

// DELETE ?action=reset-rookie-option&pid=N — restore the rookie-option player's
// contract after a successful option exercise. RookieOptionRepository writes
// salary_yr4 (round 1) for this round-1 fixture; restore salary_yr3=500 (final
// rookie year) and salary_yr4=0 (option year) and delete the news story the
// controller inserts on success. Refuses any pid other than 200000032 and
// 200000034 (allowlist).
if ($method === 'DELETE' && $action === 'reset-rookie-option') {
    $pid = (int)($_GET['pid'] ?? 0);
    if (!in_array($pid, [200000032, 200000034], true)) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-rookie-option only supports pid=200000032 or 200000034 (rookie option seeds)']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare("UPDATE ibl_plr SET salary_yr3 = 500, salary_yr4 = 0 WHERE pid = ?");
    $stmt->bind_param('i', $pid);
    $stmt->execute();
    $reset = $stmt->affected_rows > 0 ? 1 : 0;
    $stmt->close();
    // RookieOptionController inserts a story titled "{playerName} extends their
    // contract with the {teamName}"; scope the delete to this fixture's title.
    $titlePattern = ($pid === 200000034 ? 'Rookie Option Rival Target' : 'Rookie Option Target')
        . ' extends their contract%';
    $stmt = $db->prepare('DELETE FROM nuke_stories WHERE title LIKE ?');
    $stmt->bind_param('s', $titlePattern);
    $stmt->execute();
    $storiesDeleted = $stmt->affected_rows;
    $stmt->close();
    echo json_encode(['reset' => $reset, 'stories_deleted' => $storiesDeleted]);
    $db->close();
    exit;
}

// GET ?action=saved-rows&of=KEY[&param=...]: read back the rows a control saved.
// `of` only selects a constant query. Every request value is bound.
if ($method === 'GET' && $action === 'saved-rows') {
    $savedRowQueries = [
        'player' => ['SELECT pid, name, teamid, cy, cyt, bird, fa_signing_flag, salary_yr1, salary_yr2, salary_yr3,
                             salary_yr4, salary_yr5, salary_yr6 FROM ibl_plr WHERE pid = ?', 'i', ['pid']],
        'player-by-name' => ['SELECT pid, name, teamid FROM ibl_plr WHERE name = ?', 's', ['name']],
        'draft-pick' => ['SELECT player, teamid FROM ibl_draft WHERE year = ? AND round = ? AND pick = ?',
                         'iii', ['year', 'round', 'pick']],
        'demands' => ['SELECT name, pid, dem1, dem2, dem3, dem4, dem5, dem6 FROM ibl_demands ORDER BY pid', '', []],
        'trade-items' => ['SELECT id, tradeofferid, itemid, itemtype, trade_from, trade_to, approval
                           FROM ibl_trade_info WHERE tradeofferid = ? ORDER BY id', 'i', ['offer']],
        'pick-owner' => ['SELECT ownerofpick, owner_teamid FROM ibl_draft_picks WHERE pickid = ?', 'i', ['pick']],
        'cash-considerations' => ['SELECT * FROM ibl_cash_considerations ORDER BY id', '', []],
        'trade-stories' => ["SELECT s.sid, s.title FROM nuke_stories s JOIN ibl_plr p ON p.pid = ?
                             WHERE s.catid = 2 AND s.hometext LIKE CONCAT('%', p.name, '%') ORDER BY s.sid", 'i', ['pid']],
        'draft-class-row' => ['SELECT * FROM ibl_draft_class WHERE name = ?', 's', ['name']],
        'asg-ballot' => ['SELECT * FROM ibl_votes_ASG WHERE team_name = ?', 's', ['team']],
        'eoy-ballot' => ['SELECT * FROM ibl_votes_EOY WHERE team_name = ?', 's', ['team']],
        'tradition' => ['SELECT teamid, team_name, contract_avg_w, contract_avg_l FROM ibl_team_info ORDER BY teamid', '', []],
        'standings' => ['SELECT teamid, conference, division, wins, losses, pct, league_record, conf_gb, div_gb,
                                clinched_league, clinched_conference, clinched_division, clinched_playoffs
                         FROM ibl_standings ORDER BY teamid', '', []],
        'schedule-between' => ['SELECT visitor_teamid, visitor_score, home_teamid, home_score FROM ibl_schedule
                                WHERE game_date BETWEEN ? AND ? ORDER BY id', 'ss', ['from', 'to']],
        'auth-user' => ['SELECT username, verified FROM auth_users WHERE username = ?', 's', ['username']],
        'schedule-date' => ['SELECT * FROM ibl_schedule WHERE game_date = ? ORDER BY id', 's', ['date']],
        'box-score-teams-date' => ['SELECT * FROM ibl_box_scores_teams WHERE game_date = ? ORDER BY id', 's', ['date']],
        'box-score-players-date' => ['SELECT * FROM ibl_box_scores WHERE game_date = ? ORDER BY id', 's', ['date']],
        'player-hist' => ['SELECT * FROM ibl_hist WHERE pid = ? ORDER BY year DESC LIMIT 1', 'i', ['pid']],
    ];
    $of = $_GET['of'] ?? '';
    if (!is_string($of) || !isset($savedRowQueries[$of])) {
        http_response_code(400);
        echo json_encode(['error' => 'saved-rows: unknown key']);
        $db->close();
        exit;
    }
    [$sql, $types, $names] = $savedRowQueries[$of];
    $values = [];
    foreach ($names as $i => $name) {
        $raw = $_GET[$name] ?? null;
        $isInt = $types[$i] === 'i';
        if (!is_string($raw) || $raw === '' || ($isInt && !ctype_digit($raw))) {
            http_response_code(400);
            echo json_encode(['error' => 'saved-rows: missing or invalid ' . $name]);
            $db->close();
            exit;
        }
        $values[] = $isInt ? (int) $raw : $raw;
    }
    $stmt = $db->prepare($sql);
    if ($values !== []) {
        $stmt->bind_param($types, ...$values);
    }
    $stmt->execute();
    echo json_encode(['rows' => $stmt->get_result()->fetch_all(MYSQLI_ASSOC)]);
    $stmt->close();
    $db->close();
    exit;
}

// GET ?action=contract-state&pid=N: read-only contract columns, extension flags and
// news story count for the fixtures of the rookie option and extension submit specs.
if ($method === 'GET' && $action === 'contract-state') {
    $pid = (int)($_GET['pid'] ?? 0);
    if (!in_array($pid, [30, 111, 200000032, 200000034], true)) {
        http_response_code(400);
        echo json_encode(['error' => 'contract-state only supports pid=30, 111, 200000032 or 200000034']);
        $db->close();
        exit;
    }
    $stmt = $db->prepare(
        'SELECT p.name, p.salary_yr1, p.salary_yr2, p.salary_yr3, p.salary_yr4, p.salary_yr5, p.salary_yr6,
                p.cy, p.cyt, t.used_extension_this_chunk, t.used_extension_this_season
         FROM ibl_plr p JOIN ibl_team_info t ON t.teamid = p.teamid
         WHERE p.pid = ?'
    );
    $stmt->bind_param('i', $pid);
    $stmt->execute();
    $row = $stmt->get_result()->fetch_assoc();
    $stmt->close();
    if (!is_array($row)) {
        http_response_code(404);
        echo json_encode(['error' => 'contract-state: player or team not found']);
        $db->close();
        exit;
    }
    $namePattern = '%' . (string)$row['name'] . '%';
    $stmt = $db->prepare('SELECT COUNT(*) AS stories FROM nuke_stories WHERE title LIKE ?');
    $stmt->bind_param('s', $namePattern);
    $stmt->execute();
    $stories = (int)($stmt->get_result()->fetch_assoc()['stories'] ?? 0);
    $stmt->close();
    unset($row['name']);
    $state = array_map('intval', $row);
    $state['stories'] = $stories;
    echo json_encode($state);
    $db->close();
    exit;
}

// DELETE ?action=set-season-draft-pick&year=N&present=0|open|1 — remove the planted
// slot (0), plant it with no player (open), or make a pick in it (1), in a season
// from before the league existed. A spec can then make the draft read as started
// without writing any real season's slots. The pick is an UPDATE of the open slot,
// as a real pick is. The year limit keeps the action away from every real season.
if ($method === 'DELETE' && $action === 'set-season-draft-pick') {
    $year = (int)($_GET['year'] ?? 0);
    $present = $_GET['present'] ?? '';
    if ($year < 1900 || $year > 1979 || !in_array($present, ['0', 'open', '1'], true)) {
        http_response_code(400);
        echo json_encode(['error' => 'set-season-draft-pick requires year 1900-1979 and present=0|open|1']);
        $db->close();
        exit;
    }
    $run = static function (string $sql) use ($db, $year): int {
        $stmt = $db->prepare($sql);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $affected = (int) $stmt->affected_rows;
        $stmt->close();

        return $affected;
    };
    // `1` keeps a slot that is already planted, so the pick updates that row.
    if ($present !== '1') {
        $run("DELETE FROM ibl_draft WHERE year = ? AND team = 'E2E Guard'");
    }
    if ($present !== '0') {
        $run("INSERT INTO ibl_draft (year, team, teamid, player, round, pick)
              SELECT y.year, 'E2E Guard', 1, '', 1, 1 FROM (SELECT ? AS year) y
              WHERE NOT EXISTS (SELECT 1 FROM ibl_draft d WHERE d.year = y.year AND d.team = 'E2E Guard')");
    }
    if ($present === '1') {
        $picked = $run("UPDATE ibl_draft SET player = 'E2E Guard Pick', `date` = NOW()
                        WHERE year = ? AND round = 1 AND pick = 1 AND team = 'E2E Guard' AND player = ''");
        if ($picked !== 1) {
            http_response_code(409);
            echo json_encode(['error' => 'set-season-draft-pick found no open slot to pick']);
            $db->close();
            exit;
        }
    }
    echo json_encode(['present' => $present]);
    $db->close();
    exit;
}

// Draft class fixtures. The import replaces the whole table, so a spec that presses
// Import saves the rows first and puts them back afterwards.

// GET ?action=get-draft-class — the saved rows, oldest first.
if ($method === 'GET' && $action === 'get-draft-class') {
    $result = $db->query('SELECT name, pos, age, college, drafted FROM ibl_draft_class ORDER BY id');
    $rows = [];
    while ($row = $result->fetch_assoc()) {
        $rows[] = [
            'name' => $row['name'],
            'pos' => $row['pos'],
            'age' => (int) $row['age'],
            'college' => $row['college'],
            'drafted' => (int) $row['drafted'],
        ];
    }
    echo json_encode(['rows' => $rows]);
    $db->close();
    exit;
}

// DELETE ?action=snapshot-draft-class — copy the table aside. A copy left by a run
// that died holds the original rows, so it is kept and not overwritten.
if ($method === 'DELETE' && $action === 'snapshot-draft-class') {
    if ($db->query("SHOW TABLES LIKE 'ibl\\_draft\\_class\\_e2e\\_backup'")->num_rows === 0) {
        // Filled under another name first, so a half-made copy is never restored.
        $db->query('DROP TABLE IF EXISTS ibl_draft_class_e2e_partial');
        $db->query('CREATE TABLE ibl_draft_class_e2e_partial LIKE ibl_draft_class');
        $db->query('INSERT INTO ibl_draft_class_e2e_partial SELECT * FROM ibl_draft_class');
        $db->query('RENAME TABLE ibl_draft_class_e2e_partial TO ibl_draft_class_e2e_backup');
    }
    echo json_encode(['snapshot' => true]);
    $db->close();
    exit;
}

// DELETE ?action=restore-draft-class — put the copied rows back and drop the copy.
if ($method === 'DELETE' && $action === 'restore-draft-class') {
    $found = $db->query("SHOW TABLES LIKE 'ibl\\_draft\\_class\\_e2e\\_backup'")->num_rows === 1;
    if ($found) {
        $db->begin_transaction();
        $db->query('DELETE FROM ibl_draft_class');
        $db->query('INSERT INTO ibl_draft_class SELECT * FROM ibl_draft_class_e2e_backup');
        $db->commit();
        $db->query('DROP TABLE ibl_draft_class_e2e_backup');
    }
    echo json_encode(['restored' => $found]);
    $db->close();
    exit;
}

// DELETE ?action=reset-draft-pick&round=N&pick=N&year=N — make the draft-selection
// submission test idempotent. A successful op=select writes UPDATE ibl_draft SET
// player=?,date=? WHERE round=? AND pick=?, sets ibl_draft_class.drafted='1' for
// the picked prospect (by name), and INSERTs a new ibl_plr row (dynamic pid). This
// reads the slot's stored player name, un-drafts that prospect, deletes the created
// ibl_plr row(s), and clears the slot. Distinct scope from reset-draft-order (which
// does DELETE FROM ibl_draft WHERE year=? for the ProjectedDraftOrder save flow):
// this targets a single (round,pick) row. draft.spec.ts and
// projected-draft-order-submission.spec.ts are separate serial files.
if ($method === 'DELETE' && $action === 'reset-draft-pick') {
    $round = (int)($_GET['round'] ?? 0);
    $pick = (int)($_GET['pick'] ?? 0);
    $year = (int)($_GET['year'] ?? 0);
    if ($round < 1 || $round > 12 || $pick < 1 || $pick > 60 || $year < 1900 || $year > 2200) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-draft-pick requires valid round (1-12), pick (1-60), year (1900-2200)']);
        $db->close();
        exit;
    }
    // Read the player name currently stored in the slot.
    $sel = $db->prepare('SELECT player FROM ibl_draft WHERE round = ? AND pick = ? AND year = ? LIMIT 1');
    $sel->bind_param('iii', $round, $pick, $year);
    $sel->execute();
    $row = $sel->get_result()->fetch_assoc();
    $sel->close();
    $draftedName = ($row !== null && is_string($row['player'])) ? $row['player'] : '';

    $undrafted = 0;
    $playersDeleted = 0;
    if ($draftedName !== '') {
        // Reset the draft-class prospect so it is selectable again.
        $u = $db->prepare("UPDATE ibl_draft_class SET drafted = '0' WHERE name = ?");
        $u->bind_param('s', $draftedName);
        $u->execute();
        $undrafted = $u->affected_rows;
        $u->close();
        // Remove the ibl_plr row(s) the draft created for this prospect. Draft
        // class prospect names never match a seeded ibl_plr player, so a
        // name-scoped delete is safe.
        $d = $db->prepare('DELETE FROM ibl_plr WHERE name = ? AND teamid BETWEEN 1 AND 30');
        $d->bind_param('s', $draftedName);
        $d->execute();
        $playersDeleted = $d->affected_rows;
        $d->close();
    }
    // Clear the slot. `date` is a nullable datetime — NULL means "no pick made";
    // an empty string is rejected under MySQL strict mode (Incorrect datetime value).
    $c = $db->prepare("UPDATE ibl_draft SET player = '', date = NULL WHERE round = ? AND pick = ? AND year = ?");
    $c->bind_param('iii', $round, $pick, $year);
    $c->execute();
    $cleared = $c->affected_rows;
    $c->close();

    echo json_encode([
        'cleared' => $cleared,
        'undrafted' => $undrafted,
        'players_deleted' => $playersDeleted,
        'player' => $draftedName,
    ]);
    $db->close();
    exit;
}

// A draft-class prospect for flows/draft.spec.ts whose name is 32 characters and ends
// in a two-byte letter, so a byte-wise cut of the saved name would break it.
//   DELETE ?action=draft-prospect-plant    add him to the draft class
//   GET    ?action=draft-prospect-read     the ibl_plr names saved for him
//   DELETE ?action=draft-prospect-remove   take him out of the draft class
if (($method === 'DELETE' && ($action === 'draft-prospect-plant' || $action === 'draft-prospect-remove'))
    || ($method === 'GET' && $action === 'draft-prospect-read')
) {
    $prefix = 'E2E Accented Prospect Thirty Re';
    $name = $prefix . "\u{00E9}";
    if ($action === 'draft-prospect-read') {
        $stmt = $db->prepare("SELECT name FROM ibl_plr WHERE name LIKE CONCAT(?, '%') AND teamid BETWEEN 1 AND 30");
        $stmt->bind_param('s', $prefix);
        $stmt->execute();
        $response = ['names' => array_column($stmt->get_result()->fetch_all(MYSQLI_ASSOC), 'name')];
    } else {
        $stmt = $db->prepare('DELETE FROM ibl_draft_class WHERE name = ?');
        $stmt->bind_param('s', $name);
        $stmt->execute();
        if ($action === 'draft-prospect-plant') {
            $stmt = $db->prepare("INSERT INTO ibl_draft_class (name, pos, age, team, oo, r_drive_off, po, r_trans_off, od, dd, pd, td, talent, skill, intangibles, drafted, stamina) VALUES (?, 'SF', 20, '', 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 0, 70)");
            $stmt->bind_param('s', $name);
            $stmt->execute();
        }
        $response = ['name' => $name];
    }
    echo json_encode($response);
    $db->close();
    exit;
}

// DELETE ?action=reset-saved-dc-names&teamid=N — restore the Monarchs (tid=8)
// saved-DC fixture after rename / rename-active mutations. id=10/11 names are
// reset to their seed values; any active-DC row that rename-active inserted
// (is_active=1) is deleted (the seed has no active row for tid=8). Refuses any
// teamid other than 8 (allowlist). See tests/e2e/fixtures/ci-seed.sql.
if ($method === 'DELETE' && $action === 'reset-saved-dc-names') {
    $teamid = (int)($_GET['teamid'] ?? 0);
    if ($teamid !== 8) {
        http_response_code(400);
        echo json_encode(['error' => 'reset-saved-dc-names only supports teamid=8 (Monarchs DC test team)']);
        $db->close();
        exit;
    }
    $db->query("UPDATE ibl_saved_depth_charts SET name = 'DC Test Offense' WHERE id = 10 AND teamid = 8");
    $db->query("UPDATE ibl_saved_depth_charts SET name = 'DC Test Defense' WHERE id = 11 AND teamid = 8");
    // Delete any active snapshot row rename-active created (seed has none).
    $db->query("DELETE FROM ibl_saved_depth_charts WHERE teamid = 8 AND is_active = 1");
    echo json_encode(['reset' => 'ok', 'active_deleted' => $db->affected_rows]);
    $db->close();
    exit;
}

// DELETE ?action=clear-trade-offers — delete ALL non-REST trade offers so the
// trade-review empty-state can be observed. Spares ids 7-8 (reserved for
// api-v1-rest.spec.ts) — ci-seed seeds 7-8 as non-Metros trades (Spurs/Flames,
// Minutemen/Royals), so they do NOT appear on the Metros Trade Review page.
// Uses NOT IN (7,8) rather than IN (1-6) because trading-submission.spec.ts
// creates dynamic offers during the same run that also block the empty-state.
// Paired with reset-trade-offers.
if ($method === 'DELETE' && $action === 'clear-trade-offers') {
    $db->query('DELETE FROM ibl_trade_info WHERE tradeofferid NOT IN (7,8)');
    $infoDeleted = $db->affected_rows;
    $db->query('DELETE FROM ibl_trade_offers WHERE id NOT IN (7,8)');
    $offersDeleted = $db->affected_rows;
    echo json_encode(['info_deleted' => $infoDeleted, 'offers_deleted' => $offersDeleted]);
    $db->close();
    exit;
}

// DELETE ?action=reset-trade-offers — restore the seeded review offers (1-6)
// exactly as tests/e2e/fixtures/ci-seed.sql so the offers-present tests see seed
// state again. Also restores REST spec offers 7-8 back to 'test' approval so
// the api-v1-rest.spec.ts sees the expected pending state. Idempotent.
if ($method === 'DELETE' && $action === 'reset-trade-offers') {
    $db->query('DELETE FROM ibl_trade_info WHERE tradeofferid IN (1,2,3,4,5,6)');
    $db->query('DELETE FROM ibl_trade_offers WHERE id IN (1,2,3,4,5,6)');
    $db->query("UPDATE ibl_trade_info SET approval = 'test' WHERE tradeofferid IN (7,8)");
    // An accept test moves the offered players and picks. An offer whose sender no
    // longer holds them is auto-rejected, so put them back on their ci-seed owners.
    $db->query('UPDATE ibl_plr SET teamid = 1 WHERE pid IN (2, 10, 20, 21, 22, 27)');
    $db->query('UPDATE ibl_plr SET teamid = 2 WHERE pid IN (4, 5)');
    $db->query('UPDATE ibl_plr SET teamid = 14 WHERE pid IN (6, 7)');
    $db->query('UPDATE ibl_plr SET teamid = 3 WHERE pid IN (23, 24)');
    $db->query("UPDATE ibl_draft_picks SET ownerofpick = 'Metros', owner_teamid = 1 WHERE pickid = 1");
    $db->query('INSERT INTO ibl_trade_offers (id) VALUES (1), (2), (3), (4), (5), (6)');
    $db->query(
        "INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES
          (1, 4, '1', 'Stars', 'Metros', 'Metros'),
          (1, 2, '1', 'Metros', 'Stars', 'Metros'),
          (2, 6, '1', 'Phoenixes', 'Metros', 'Metros'),
          (2, 1, '0', 'Metros', 'Phoenixes', 'Metros'),
          (3, 23, '1', 'Cougars', 'Metros', 'Metros'),
          (3, 21, '1', 'Metros', 'Cougars', 'Metros'),
          (4, 5, '1', 'Stars', 'Metros', 'Metros'),
          (4, 20, '1', 'Metros', 'Stars', 'Metros'),
          (5, 7, '1', 'Phoenixes', 'Metros', 'Metros'),
          (5, 22, '1', 'Metros', 'Phoenixes', 'Metros'),
          (6, 24, '1', 'Cougars', 'Metros', 'Metros'),
          (6, 27, '1', 'Metros', 'Cougars', 'Metros')"
    );
    echo json_encode(['reset' => $db->affected_rows]);
    $db->close();
    exit;
}

// DELETE ?action=reset-fa-signings — restore state after a block.php
// assign_free_agents test. FreeAgencyAdminRepository::updatePlayerContract moves
// signed players (pids 10/11/12) onto the bidding team and writes cy/cyt/salary_yr1-6
// + fa_signing_flag=1, and may clear ibl_team_info.has_mle/has_lle. This restores
// the three FA players to their pre-signing ibl_plr seed state, restores Metros'
// exceptions, deletes the inserted news story (title '2006 IBL Free Agency, Days %'),
// and re-seeds ibl_fa_offers (same rows as reset-fa-offers). Returns counts.
if ($method === 'DELETE' && $action === 'reset-fa-signings') {
    // Restore the three FA players to seed teamid + bird + zeroed contract columns.
    $db->query("UPDATE ibl_plr SET teamid = 1, bird = 4, cy = 0, cyt = 0, salary_yr1 = 0, salary_yr2 = 0, salary_yr3 = 0, salary_yr4 = 0, salary_yr5 = 0, salary_yr6 = 0, fa_signing_flag = 0 WHERE pid = 10");
    $db->query("UPDATE ibl_plr SET teamid = 0, bird = 0, cy = 0, cyt = 0, salary_yr1 = 0, salary_yr2 = 0, salary_yr3 = 0, salary_yr4 = 0, salary_yr5 = 0, salary_yr6 = 0, fa_signing_flag = 0 WHERE pid = 11");
    $db->query("UPDATE ibl_plr SET teamid = 2, bird = 2, cy = 0, cyt = 0, salary_yr1 = 0, salary_yr2 = 0, salary_yr3 = 0, salary_yr4 = 0, salary_yr5 = 0, salary_yr6 = 0, fa_signing_flag = 0 WHERE pid = 12");
    // Restore Metros' MLE/LLE exceptions (executeSignings may consume them).
    $db->query("UPDATE ibl_team_info SET has_mle = 1, has_lle = 1 WHERE teamid = 1");
    // Delete the FA assign news story.
    $db->query("DELETE FROM nuke_stories WHERE title LIKE '2006 IBL Free Agency, Days %'");
    $storiesDeleted = $db->affected_rows;
    $db->query("DELETE FROM ibl_fa_days_processed WHERE league = 'ibl'");
    $markersDeleted = $db->affected_rows;
    // Re-seed ibl_fa_offers (same three rows as reset-fa-offers).
    $db->query('DELETE FROM ibl_fa_offers');
    $db->query(
        "INSERT INTO ibl_fa_offers (name, pid, team, teamid, offer1, offer2, offer3, offer4, offer5, offer6,
                                    modifier, random, perceivedvalue, mle, lle, offer_type) VALUES
          ('FA Guard',   10, 'Metros', 1, 700, 770, 840, 0, 0, 0,  1.0, 0.5, 1000.0, 0, 0, 0),
          ('FA Center',  11, 'Metros', 1, 480, 528, 0,   0, 0, 0,  1.0, 0.5, 600.0,  0, 0, 0),
          ('FA Forward', 12, 'Metros', 1, 380, 418, 460, 0, 0, 0,  1.0, 0.5, 550.0,  0, 0, 0)"
    );
    echo json_encode(['reset' => 'ok', 'stories_deleted' => $storiesDeleted, 'markers_deleted' => $markersDeleted]);
    $db->close();
    exit;
}

$settingsLeague = is_string($_GET['league'] ?? null) ? $_GET['league'] : 'ibl';

// Auto-rejected trade offer actions. Each test makes its own player and offer.
//   DELETE ?action=trade-note-create-offer&sender=X&receiver=Y&waived=0|1
//   DELETE ?action=trade-note-create-rival&offer=N  (second offer for a player in offer N, to a team outside it)
//   DELETE ?action=trade-note-waive-player&pid=N
//   GET    ?action=trade-note-state&offer=N&pid=N
//   DELETE ?action=trade-note-cleanup&offer=N&pid=N
if (str_starts_with($action, 'trade-note-') && $method === ($action === 'trade-note-state' ? 'GET' : 'DELETE')) {
    $offerId = (int) ($_GET['offer'] ?? 0);
    $pid = (int) ($_GET['pid'] ?? 0);
    $waivedOrdinal = \League\JsbConstants::WAIVERS_ORDINAL + 1;

    if ($action === 'trade-note-create-offer') {
        $sender = (string) ($_GET['sender'] ?? '');
        $receiver = (string) ($_GET['receiver'] ?? '');
        $ordinal = ($_GET['waived'] ?? '0') === '1' ? $waivedOrdinal : 1;

        $teamStmt = $db->prepare('SELECT teamid FROM ibl_team_info WHERE team_name = ?');
        $teamStmt->bind_param('s', $sender);
        $teamStmt->execute();
        $team = $teamStmt->get_result()->fetch_assoc();
        $teamStmt->close();
        if ($team === null || $receiver === '') {
            http_response_code(400);
            echo json_encode(['error' => 'trade-note-create-offer requires a known sender and a receiver']);
            $db->close();
            exit;
        }
        $teamId = (int) $team['teamid'];

        $maxResult = $db->query('SELECT MAX(pid) AS max_pid FROM ibl_plr');
        $max = $maxResult instanceof mysqli_result ? $maxResult->fetch_assoc() : null;
        $pid = (int) ($max['max_pid'] ?? 0) + random_int(1, 100000);
        $name = 'E2E Note ' . random_int(100000, 999999);

        $stmt = $db->prepare("INSERT INTO ibl_plr (pid, name, age, peak, teamid, pos, ordinal, cy, cyt, salary_yr1, salary_yr2, retired, exp, uuid)
            VALUES (?, ?, 20, 25, ?, 'PG', ?, 1, 2, 100, 100, 0, 1, UUID())");
        $stmt->bind_param('isii', $pid, $name, $teamId, $ordinal);
        $stmt->execute();
        $stmt->close();

        $db->query('INSERT INTO ibl_trade_offers () VALUES ()');
        $offerId = (int) $db->insert_id;
        $stmt = $db->prepare("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES (?, ?, '1', ?, ?, ?)");
        $stmt->bind_param('iisss', $offerId, $pid, $sender, $receiver, $receiver);
        $stmt->execute();
        $stmt->close();

        echo json_encode(['offerId' => $offerId, 'pid' => $pid, 'name' => $name]);
    } elseif ($action === 'trade-note-create-rival') {
        $stmt = $db->prepare("SELECT i.itemid, i.trade_from, p.name,
                (SELECT t.team_name FROM ibl_team_info t
                 WHERE t.teamid BETWEEN 1 AND ? AND t.team_name NOT IN (i.trade_from, i.trade_to)
                 ORDER BY t.teamid LIMIT 1) AS receiver
            FROM ibl_trade_info i JOIN ibl_plr p ON p.pid = i.itemid
            WHERE i.tradeofferid = ? AND i.itemtype = '1' AND i.approval <> 'completed' LIMIT 1");
        $maxTeamId = \League\League::MAX_REAL_TEAMID;
        $stmt->bind_param('ii', $maxTeamId, $offerId);
        $stmt->execute();
        $held = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        if ($held === null || $held['receiver'] === null) {
            http_response_code(400);
            echo json_encode(['error' => 'trade-note-create-rival requires a pending offer that holds a player']);
            $db->close();
            exit;
        }

        $db->query('INSERT INTO ibl_trade_offers () VALUES ()');
        $rivalId = (int) $db->insert_id;
        $stmt = $db->prepare("INSERT INTO ibl_trade_info (tradeofferid, itemid, itemtype, trade_from, trade_to, approval) VALUES (?, ?, '1', ?, ?, ?)");
        $stmt->bind_param('iisss', $rivalId, $held['itemid'], $held['trade_from'], $held['receiver'], $held['receiver']);
        $stmt->execute();
        $stmt->close();

        echo json_encode(['offerId' => $rivalId, 'pid' => (int) $held['itemid'], 'name' => $held['name'], 'teams' => [$held['trade_from'], $held['receiver']]]);
    } elseif ($action === 'trade-note-waive-player') {
        $stmt = $db->prepare("UPDATE ibl_plr SET ordinal = ? WHERE pid = ? AND name LIKE 'E2E Note %'");
        $stmt->bind_param('ii', $waivedOrdinal, $pid);
        $stmt->execute();
        echo json_encode(['updated' => $stmt->affected_rows]);
        $stmt->close();
    } elseif ($action === 'trade-note-state') {
        $stmt = $db->prepare('SELECT COUNT(*) AS total FROM ibl_trade_info WHERE tradeofferid = ?');
        $stmt->bind_param('i', $offerId);
        $stmt->execute();
        $offerRows = (int) ($stmt->get_result()->fetch_assoc()['total'] ?? 0);
        $stmt->close();

        $stmt = $db->prepare('SELECT teamid FROM ibl_plr WHERE pid = ?');
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $player = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        $stmt = $db->prepare('SELECT t.team_name FROM ibl_trade_notes n JOIN ibl_team_info t ON t.teamid = n.teamid WHERE n.tradeofferid = ? ORDER BY t.team_name');
        $stmt->bind_param('i', $offerId);
        $stmt->execute();
        $noteTeams = array_column($stmt->get_result()->fetch_all(MYSQLI_ASSOC), 'team_name');
        $stmt->close();

        echo json_encode([
            'offerRows' => $offerRows,
            'playerTeamId' => $player === null ? null : (int) $player['teamid'],
            'noteTeams' => $noteTeams,
        ]);
    } else {
        foreach ([
            'DELETE FROM ibl_trade_info WHERE tradeofferid = ?',
            'DELETE FROM ibl_trade_cash WHERE trade_offer_id = ?',
            'DELETE FROM ibl_trade_offers WHERE id = ?',
            'DELETE FROM ibl_trade_notes WHERE tradeofferid = ?',
        ] as $sql) {
            $stmt = $db->prepare($sql);
            $stmt->bind_param('i', $offerId);
            $stmt->execute();
            $stmt->close();
        }
        $stmt = $db->prepare("DELETE FROM ibl_plr WHERE pid = ? AND name LIKE 'E2E Note %'");
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $stmt->close();
        echo json_encode(['cleaned' => true]);
    }
    $db->close();
    exit;
}

if ($method === 'GET') {
    $stmt = $db->prepare('SELECT setting_key, setting_value FROM ibl_settings WHERE league = ?');
    $stmt->bind_param('s', $settingsLeague);
    $stmt->execute();
    $result = $stmt->get_result();
    $settings = [];
    if ($result) {
        while ($row = $result->fetch_assoc()) {
            $settings[$row['setting_key']] = $row['setting_value'];
        }
        $result->free();
    }
    $stmt->close();
    echo json_encode($settings);
    $db->close();
    exit;
}

if ($method === 'POST') {
    $input = json_decode(file_get_contents('php://input'), true);
    if (!is_array($input) || $input === []) {
        http_response_code(400);
        echo json_encode(['error' => 'Invalid JSON body — expected {"Setting Name": "value"}']);
        $db->close();
        exit;
    }

    // Validate all keys against allowlist
    $invalidKeys = array_diff(array_keys($input), $ALLOWLIST);
    if ($invalidKeys !== []) {
        http_response_code(400);
        echo json_encode(['error' => 'Unknown settings: ' . implode(', ', $invalidKeys)]);
        $db->close();
        exit;
    }

    // Read previous values
    $previous = [];
    $applied = [];

    $selectStmt = $db->prepare('SELECT setting_value FROM ibl_settings WHERE setting_key = ? AND league = ?');
    $upsertStmt = $db->prepare(
        'INSERT INTO ibl_settings (setting_key, setting_value, league) VALUES (?, ?, ?) ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)'
    );

    foreach ($input as $name => $value) {
        // Get current value
        $selectStmt->bind_param('ss', $name, $settingsLeague);
        $selectStmt->execute();
        $result = $selectStmt->get_result();
        $row = $result->fetch_assoc();
        $previous[$name] = $row !== null ? $row['setting_value'] : null;

        // Upsert new value
        $upsertStmt->bind_param('sss', $name, $value, $settingsLeague);
        $upsertStmt->execute();

        $applied[$name] = $value;
    }

    $selectStmt->close();
    $upsertStmt->close();

    echo json_encode(['previous' => $previous, 'applied' => $applied]);
    $db->close();
    exit;
}

http_response_code(405);
echo json_encode(['error' => 'Method not allowed']);
$db->close();
