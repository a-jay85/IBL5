<?php

declare(strict_types=1);

/**
 * FA Demands Generator (fa-demands.php). Admin-only. Computes ibl_demands dem1..dem6 for every
 * retired = 0 player from ratings, stamina and experience, shows a preview, and on a confirm POST
 * replaces every ibl_demands row in one transaction. Writes only in the Draft or Free Agency phase.
 * import-demands.php stays as the manual CSV override.
 * Tests: tests/FreeAgency/DemandGenerator/, tests/WideUnit/Scripts/FaDemandsPageGuardTest.php,
 * tests/e2e/smoke/fa-demands-admin.spec.ts. Runbook: ibl5/docs/OPERATIONS_RUNBOOK.md, section 10.
 */

require __DIR__ . '/mainfile.php';

use Security\HtmlSanitizer;

if (!is_admin()) {
    http_response_code(403);
    die('Forbidden');
}

/** @var \mysqli $mysqli_db */
\Database\StatementTimeout::disable($mysqli_db);

$phase = (new \Season\Season($mysqli_db))->phase;
$service = new \FreeAgency\DemandGenerator\DemandGeneratorService(
    new \FreeAgency\DemandGenerator\DemandGeneratorRepository($mysqli_db),
    new \FreeAgency\DemandGenerator\DemandFormulaCalculator()
);

$errorMessage = '';
$writtenCount = 0;

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    if (!\Security\CsrfGuard::validateSubmittedToken('fa_demands_generate')) {
        $errorMessage = 'Invalid or expired form submission. Please reload and try again.';
    } else {
        try {
            $writtenCount = $service->commit($phase);
        } catch (\DomainException $e) {
            $errorMessage = $e->getMessage();
        } catch (\Throwable $e) {
            $errorMessage = 'Database error: ' . $e->getMessage();
        }
    }
}

$canWrite = $service->canWrite($phase);
$previewRows = $service->buildPreview();
$csrfField = $canWrite ? \Security\CsrfGuard::generateToken('fa_demands_generate') : '';

?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Generate Free Agent Demands</title>
    <link rel="stylesheet" href="themes/IBL/style/style.css">
    <link rel="stylesheet" href="design/components/csv-import.css">
</head>
<body>
<div class="csv-import">
    <h1>Generate Free Agent Demands</h1>
    <p>Demands are computed from each active player's ratings, stamina and experience. Confirming replaces every <code>ibl_demands</code> row with the values below. <code>import-demands.php</code> remains available for a manual CSV override.</p>
    <p>Current phase: <strong><?= HtmlSanitizer::e($phase) ?></strong></p>

<?php if (!$canWrite): ?>
    <div class="alert alert-warning">Writing is only allowed during the Draft or Free Agency phase.</div>
<?php endif; ?>

<?php if ($errorMessage !== ''): ?>
    <div class="alert alert-error"><?= HtmlSanitizer::e($errorMessage) ?></div>
<?php endif; ?>

<?php if ($writtenCount > 0): ?>
    <div class="alert alert-success">Wrote <?= HtmlSanitizer::e((string) $writtenCount) ?> player demands to ibl_demands.</div>
<?php endif; ?>

<?php if ($canWrite): ?>
    <form method="post" id="fa-demands-confirm">
        <?= $csrfField ?>
        <button type="submit" name="confirm" value="1">Replace ibl_demands with these values</button>
    </form>
<?php endif; ?>

    <table class="fa-demands-preview">
        <tr>
            <th>Name</th><th>Team</th><th>Exp</th><th>Sta</th><th>Raw</th><th>Sta factor</th>
            <th>Dem1</th><th>Dem2</th><th>Dem3</th><th>Dem4</th><th>Dem5</th><th>Dem6</th>
            <th>Current Dem1</th><th>Current Dem2</th><th>Current Dem3</th><th>Current Dem4</th><th>Current Dem5</th><th>Current Dem6</th>
        </tr>
<?php foreach ($previewRows as $row): ?>
        <tr>
            <td><?= HtmlSanitizer::e($row['name']) ?></td>
            <td><?= HtmlSanitizer::e($row['teamname']) ?></td>
            <td><?= HtmlSanitizer::e((string) $row['exp']) ?></td>
            <td><?= HtmlSanitizer::e((string) $row['stamina']) ?></td>
            <td><?= HtmlSanitizer::e((string) $row['raw']) ?></td>
            <td><?= HtmlSanitizer::e(\BasketballStats\StatsFormatter::formatWithDecimals($row['staminaFactor'], 3)) ?></td>
    <?php foreach ($row['demands'] as $demand): ?>
            <td><?= HtmlSanitizer::e((string) $demand) ?></td>
    <?php endforeach; ?>
    <?php if ($row['current'] === null): ?>
            <td>-</td><td>-</td><td>-</td><td>-</td><td>-</td><td>-</td>
    <?php else: ?>
        <?php foreach ($row['current'] as $demand): ?>
            <td><?= HtmlSanitizer::e((string) $demand) ?></td>
        <?php endforeach; ?>
    <?php endif; ?>
        </tr>
<?php endforeach; ?>
    </table>
</div>
</body>
</html>
