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
<div class="csv-import csv-import--preview">
<?php /* The preview drops the 700px measure so the table can widen; this box keeps the prose at it. */ ?>
<div class="max-w-[700px] mx-auto">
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

</div>

<?php /* 18 columns overflow the 700px prose measure, so the table rides the design
         system's scroll wrapper pair, as uploadDraftClass.php's preview does. Year
         headers stay short (Yr1..Yr6) under a group header; the title says which. */ ?>
    <div class="table-scroll-wrapper" id="faDemandsTableWrapper"><div class="table-scroll-container" tabindex="0" role="region" aria-label="Free agent demands preview">
    <table class="ibl-data-table fa-demands-preview">
        <thead>
            <tr>
                <th rowspan="2">Name</th><th rowspan="2">Team</th><th rowspan="2">Exp</th><th rowspan="2">Sta</th><th rowspan="2">Raw</th><th rowspan="2" class="sep-r-team" title="Stamina factor">Sta factor</th>
                <th colspan="6" class="sep-r-team">New demands</th>
                <th colspan="6">Current demands</th>
            </tr>
            <tr>
<?php for ($year = 1; $year <= 6; $year++): ?>
                <th<?= $year === 6 ? ' class="sep-r-team"' : '' ?> title="New demand, year <?= $year ?>">Yr<?= $year ?></th>
<?php endfor; ?>
<?php for ($year = 1; $year <= 6; $year++): ?>
                <th title="Current demand, year <?= $year ?>">Yr<?= $year ?></th>
<?php endfor; ?>
            </tr>
        </thead>
        <tbody>
<?php foreach ($previewRows as $row): ?>
        <tr>
            <td><?= HtmlSanitizer::e($row['name']) ?></td>
            <td><?= HtmlSanitizer::e($row['teamname']) ?></td>
            <td><?= HtmlSanitizer::e((string) $row['exp']) ?></td>
            <td><?= HtmlSanitizer::e((string) $row['stamina']) ?></td>
            <td><?= HtmlSanitizer::e((string) $row['raw']) ?></td>
            <td class="sep-r-team"><?= HtmlSanitizer::e(\BasketballStats\StatsFormatter::formatWithDecimals($row['staminaFactor'], 3)) ?></td>
    <?php foreach ($row['demands'] as $index => $demand): ?>
            <td<?= $index === array_key_last($row['demands']) ? ' class="sep-r-team"' : '' ?>><?= HtmlSanitizer::e((string) $demand) ?></td>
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
        </tbody>
    </table>
    </div></div>

    <?php /* This standalone page does not load jslib/responsive-tables.js, so it toggles
             the wrapper's right-edge scroll shadow itself, as uploadDraftClass.php does. */ ?>
    <script>
    (function () {
        var wrapper = document.getElementById('faDemandsTableWrapper');
        var container = wrapper.querySelector('.table-scroll-container');

        function updateScrollIndicator() {
            var isAtEnd = container.scrollLeft + container.clientWidth >= container.scrollWidth - 5;
            wrapper.classList.toggle('scrolled-end', isAtEnd);
        }

        container.addEventListener('scroll', updateScrollIndicator);
        window.addEventListener('resize', updateScrollIndicator);
        updateScrollIndicator();
    })();
    </script>
</div>
</body>
</html>
