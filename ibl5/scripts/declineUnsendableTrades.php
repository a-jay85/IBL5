<?php

declare(strict_types=1);

/**
 * CLI-only prod cron worker: declines pending trade offers a team can no longer send.
 *
 * Usage: php ibl5/scripts/declineUnsendableTrades.php <one flag>
 *   --dry-run       List dead offers; delete nothing and send nothing.
 *   --live          Decline dead offers and DM every party. Production host only.
 *   --print-cron    Print the crontab line for this script and exit 0.
 *   --help          Print usage and exit 0.
 *
 * Exit codes: 0 ok, 1 an offer failed, the database was unavailable or --live was
 * refused on this host, 2 bad arguments.
 */

// CLI-only guard: must stay the FIRST executable statement.
if (PHP_SAPI !== 'cli') {
    http_response_code(403);
    exit('This script is CLI-only.');
}

function declineUsage(): string
{
    return "Usage: php declineUnsendableTrades.php --dry-run|--live|--print-cron|--help\n"
        . "--live is for the production host only: it deletes offers and messages real GMs.\n";
}

// Argument validation and --print-cron run BEFORE the DB bootstrap.
global $argv; // @phpstan-ignore ibl.unguardedArgvFlag (hand-guarded: unknown flag prints usage, exit 2)
/** @var list<string> $argv */
$modes = [];
foreach (array_slice($argv, 1) as $arg) {
    if (!in_array($arg, ['--dry-run', '--live', '--print-cron', '--help'], true)) {
        fwrite(STDERR, declineUsage());
        exit(2);
    }
    $modes[] = $arg;
}
if (count($modes) !== 1) {
    fwrite(STDERR, declineUsage());
    exit(2);
}
// Anything except exactly --live lists offers and changes nothing.
$dryRun = $modes !== ['--live'];

if ($modes === ['--help']) {
    fwrite(STDOUT, declineUsage());
    exit(0);
}

if ($modes === ['--print-cron']) {
    $scriptPath = realpath(__FILE__);
    $logDir = realpath(__DIR__ . '/../logs');
    if ($scriptPath === false) {
        fwrite(STDERR, "declineUnsendableTrades: cannot resolve script path\n");
        exit(1);
    }
    if ($logDir === false) {
        $logDir = dirname(__DIR__) . '/logs';
    }
    fwrite(STDOUT, '*/5 * * * * ' . PHP_BINARY . ' ' . $scriptPath . ' --live >> ' . $logDir . "/trade-auto-decline.log 2>&1\n");
    exit(0);
}

// Overlap guard: a second run exits quietly while one holds the lock.
$lockHandle = fopen(sys_get_temp_dir() . '/ibl5-trade-auto-decline.lock', 'c');
if ($lockHandle === false) {
    // Not an overlap: every run would skip the sweep, so report it.
    fwrite(STDERR, "declineUnsendableTrades: cannot open the lock file\n");
    exit(1);
}
if (!flock($lockHandle, LOCK_EX | LOCK_NB)) {
    fwrite(STDOUT, "already running\n");
    exit(0);
}

// Minimal bootstrap (mirrors scripts/googleSheetRefreshTick.php).
$_SERVER['PHP_SELF'] = 'declineUnsendableTrades';
$_SERVER['SERVER_NAME'] = 'localhost';
$_SERVER['SCRIPT_FILENAME'] = __FILE__;

require_once __DIR__ . '/../vendor/autoload.php';

// Worktree fix: vendor/ symlinks to the main repo, so PSR-4 resolves classes/
// there; register the local classes/ dir so this worktree's code is used.
$localClassesDir = realpath(__DIR__ . '/../classes');
if ($localClassesDir !== false) {
    spl_autoload_register(static function (string $class) use ($localClassesDir): void {
        $path = $localClassesDir . '/' . str_replace('\\', '/', $class) . '.php';
        if (file_exists($path)) {
            require_once $path;
        }
    }, true, true);
}

try {
    // Inside the try: a failed connect throws, and must exit 1 without a trace.
    require_once __DIR__ . '/../config.php';
    require_once __DIR__ . '/../db/db.php';

    /** @var \mysqli $mysqli_db */
    $db = $mysqli_db;

    \Logging\LoggerFactory::fromConfig();

    if (!$dryRun) {
        $rawHost = defined('IBL5_CANONICAL_HOST') ? constant('IBL5_CANONICAL_HOST') : '';
        $host = is_string($rawHost) ? $rawHost : '';
        if (!\Trading\UnsendableTradeOfferSweeper::isDeliveryHost($host)) {
            fwrite(STDERR, "refusing --live: Discord would drop every message on this host\n");
            exit(1);
        }
        // Discord reads only this value. Without it the sweep declines offers and tells nobody.
        \Discord\Discord::init($host);
    }

    $result = \Trading\UnsendableTradeOfferSweeper::fromDb(
        $db,
        new \Repositories\TeamIdentityRepository($db),
    )->sweep(
        $dryRun,
        static function (string $line): void {
            fwrite(STDOUT, $line . "\n");
        }
    );
} catch (\Throwable $e) {
    // The exception class only, never a message that could carry a DSN.
    fwrite(STDERR, 'declineUnsendableTrades: ' . get_class($e) . "\n");

    try {
        // A memory CLI stream keeps the record, and its message, off the console.
        \Logging\LoggerFactory::fromConfig('php://memory');
        $context = ['exception' => get_class($e), 'file' => $e->getFile(), 'line' => $e->getLine()];
        // A connect failure message names the database user and host.
        if (!$e instanceof \mysqli_sql_exception) {
            $context['error'] = $e->getMessage();
        }
        \Logging\LoggerFactory::getChannel('trade')->error('unsendable_trade_offer_sweep_failed', $context);
    } catch (\Throwable $logFailure) {
        fwrite(STDERR, 'declineUnsendableTrades: cannot log: ' . get_class($logFailure) . "\n");
    }
    exit(1);
}

exit($result['failed'] > 0 ? 1 : 0);
