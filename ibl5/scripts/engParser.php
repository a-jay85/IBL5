<?php

declare(strict_types=1);

/**
 * Energy File Parser Script
 *
 * Parses the .eng file from JSB simulation to read player energy values.
 */

require __DIR__ . '/../vendor/autoload.php';
require_once __DIR__ . '/../classes/Bootstrap/LocalClassLoader.php';
\Bootstrap\LocalClassLoader::register(__DIR__ . '/../classes');
include __DIR__ . '/../config.php';
include __DIR__ . '/../db/db.php';

use Maintenance\MaintenanceRepository;

/** @var \mysqli $mysqli_db */
$repository = new MaintenanceRepository($mysqli_db);

$leagueFileName = $repository->getSetting('League File Name');
if ($leagueFileName === null) {
    die("Unable to find League File Name setting");
}

$engFilePath = __DIR__ . "/../$leagueFileName.eng";
if (!file_exists($engFilePath)) {
    die("Energy file not found: $engFilePath");
}

$engFile = fopen($engFilePath, "rb");
if ($engFile === false) {
    throw new \RuntimeException("Cannot open energy file: $engFilePath");
}
$engArray = [];

while (!feof($engFile)) {
    $line = fgets($engFile);
    if ($line !== false && preg_match('/^\s{3}/', $line) !== 1) {
        if (preg_match('/(.*), (.*)/', $line, $matches) === 1) {
            $key = $matches[1];
            $value = (int) $matches[2];
            $engArray[$key] = $value;
        }
    }
}

fclose($engFile);

$requestUri = $_SERVER['REQUEST_URI'] ?? null;
if (is_string($requestUri) && strpos($requestUri, 'engParser.php') !== false) {
    var_dump($engArray);
}
