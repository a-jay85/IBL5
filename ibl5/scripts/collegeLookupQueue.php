<?php

declare(strict_types=1);

/**
 * CLI-only queue driver for the college lookup pipeline.
 *
 * Usage: php ibl5/scripts/collegeLookupQueue.php <verb>
 *   Verbs: claim-next --year=YYYY --run=N | peek-next --year=YYYY --run=N
 *          | park --id=N --run=N --cause=C
 *          | store --id=N   (validated JSON payload on stdin, 4096 bytes max)
 *          | reclaim-stale | enqueue-backfill
 *   N for --run is the tick's run token (up to 18 digits);
 *   C is flaky|usage_limit|auth|transport|prompt.
 *   One JSON line goes to stdout. A usage error goes to stderr with exit 1;
 *   an invalid store payload exits 3; a store whose row is no longer
 *   generating exits 4.
 *
 * bin/college-lookup-tick reaches this script only through the
 * collegeLookupQueue branch of bin/sim-recap-ssh-gate, which never admits
 * enqueue-backfill; only an owner shell on prod runs that verb.
 *
 * Zero SQL is composed in this file; every statement stays bound inside
 * CollegeLookup\CollegeLookupRepository. Protected by both the PHP_SAPI guard
 * below (the first executable statement) and an ibl5/scripts/.htaccess
 * scoped deny.
 */

// ── CLI-only guard — must stay the FIRST executable statement: a web hit must
//    be refused before any resource (autoload, config, db) is touched.
if (PHP_SAPI !== 'cli') {
    http_response_code(403);
    exit('This script is CLI-only.');
}

// ── Minimal bootstrap (mirrors scripts/simRecapQueue.php) ─────────────────────
$_SERVER['PHP_SELF'] = 'collegeLookupQueue';
$_SERVER['SERVER_NAME'] = 'localhost';
$_SERVER['SCRIPT_FILENAME'] = __FILE__;

require_once __DIR__ . '/../vendor/autoload.php';

// Worktree fix: vendor/ symlinks to the main repo, so PSR-4 resolves classes/
// there; prepend the local classes/ loader so this worktree's code wins.
$localClassesDir = realpath(__DIR__ . '/../classes');
if ($localClassesDir !== false) {
    spl_autoload_register(static function (string $class) use ($localClassesDir): void {
        $path = $localClassesDir . '/' . str_replace('\\', '/', $class) . '.php';
        if (file_exists($path)) {
            require_once $path;
        }
    }, true, true);
}

require_once __DIR__ . '/../config.php';
require_once __DIR__ . '/../db/db.php';

try {
    \Logging\LoggerFactory::fromConfig('php://stderr');
} catch (\Throwable) {
    fwrite(STDERR, "collegeLookupQueue: logger config failed; error logs go to STDERR only\n");
}

/** @var \mysqli $mysqli_db */
$db = $mysqli_db;

/** @var list<string> $cliArgs */
$cliArgs = array_values(array_slice($argv ?? [], 1));

$stdin = '';
if (($cliArgs[0] ?? '') === 'store') {
    // Read one byte past the cap so QueueCli can refuse an oversize payload.
    $read = stream_get_contents(STDIN, \CollegeLookup\QueueCli::MAX_STDIN_BYTES + 1);
    $stdin = is_string($read) ? $read : '';
}

[$code, $output] = (new \CollegeLookup\QueueCli(new \CollegeLookup\CollegeLookupRepository($db)))
    ->run($cliArgs, $stdin);

if ($code === 1) {
    fwrite(STDERR, "collegeLookupQueue: {$output}\n");
} else {
    echo $output, "\n";
}
exit($code);
