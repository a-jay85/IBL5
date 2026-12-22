<?php

declare(strict_types=1);

/**
 * Prints the stop verdict SeasonRolloverDetector gives each real save when that save
 * is the newest one in the current season's backup folder.
 *
 * Not a PHPUnit test (no Test.php suffix). Run it against two class trees and diff the output.
 *
 * Usage: php corpus-stop-verdicts.php <classesDir> <backupsRoot>
 * Output: <NN-NN>/<archive>\t<STOP|GO>\t<outcome name>
 */

$args       = is_array($_SERVER['argv'] ?? null) ? array_values($_SERVER['argv']) : [];
$classesArg = $args[1] ?? null;
$backupsArg = $args[2] ?? null;

if (
    count($args) !== 3
    || !is_string($classesArg)
    || !is_string($backupsArg)
    || !is_dir($classesArg)
    || !is_dir($backupsArg)
) {
    fwrite(STDERR, "usage: corpus-stop-verdicts.php <classesDir> <backupsRoot>\n");
    exit(2);
}

$classesDir = realpath($classesArg);
$backupsDir = realpath($backupsArg);
if ($classesDir === false || $backupsDir === false) {
    fwrite(STDERR, "usage: corpus-stop-verdicts.php <classesDir> <backupsRoot>\n");
    exit(2);
}

require __DIR__ . '/../../../vendor/autoload.php';

// Registered after composer's autoloader and prepended, so it wins over composer's own prepend.
$loader = static function (string $class) use ($classesDir): void {
    $file = $classesDir . '/' . str_replace('\\', '/', $class) . '.php';
    if (is_file($file)) {
        require $file;
    }
};
spl_autoload_register($loader, true, true);

$loadedFrom = (new ReflectionClass(\Updater\SeasonRollover\SeasonRolloverDetector::class))->getFileName();
if ($loadedFrom === false || !str_starts_with($loadedFrom, $classesDir)) {
    fwrite(STDERR, 'detector loaded from ' . ($loadedFrom === false ? 'unknown' : $loadedFrom) . ', expected ' . $classesDir . "\n");
    exit(3);
}

$extractor = new \BulkImport\ArchiveExtractor();
$locator   = new \BulkImport\BackupArchiveLocator($extractor);

$printed = 0;
$folders = glob($backupsDir . '/*', GLOB_ONLYDIR);
if ($folders === false) {
    $folders = [];
}
sort($folders);

foreach ($folders as $folder) {
    $name = basename($folder);
    if (preg_match('/^\d{2}-\d{2}$/', $name) !== 1) {
        continue;
    }

    $yy    = (int) substr($name, 0, 2);
    $begin = $yy >= 50 ? 1900 + $yy : 2000 + $yy;
    $end   = $begin + 1;
    $label = \BulkImport\BackupArchiveLocator::seasonLabel($begin, $end);

    $archives = glob($folder . '/*.{zip,rar}', GLOB_BRACE);
    if ($archives === false) {
        continue;
    }
    sort($archives);

    foreach ($archives as $archive) {
        $tmp = sys_get_temp_dir() . '/corpus-stop-' . bin2hex(random_bytes(6));
        $dir = $tmp . '/backups/' . $label;
        mkdir($dir, 0777, true);
        $link = $dir . '/' . basename($archive);
        symlink($archive, $link);

        $detector = new \Updater\SeasonRollover\SeasonRolloverDetector($locator, $extractor, $tmp, 'IBL5');
        $result   = $detector->detect($begin, $end, 'Regular Season');

        echo $name . '/' . basename($archive) . "\t" . ($result->stopsRun ? 'STOP' : 'GO') . "\t" . $result->outcome->name . "\n";
        $printed++;

        unlink($link);
        rmdir($dir);
        rmdir($tmp . '/backups');
        rmdir($tmp);
    }
}

if ($printed === 0) {
    fwrite(STDERR, 'no archives under ' . $backupsDir . "\n");
    exit(4);
}
