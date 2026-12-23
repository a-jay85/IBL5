<?php

declare(strict_types=1);

require __DIR__ . '/mainfile.php';

use CollegeLookup\CollegeLookupRepository;
use Security\CsrfGuard;
use Security\HtmlSanitizer;

/** @var mysqli $mysqli_db */

// Admin-only access: refuse before any read or write.
if (!is_admin()) {
    http_response_code(403);
    die('Access denied. Administrator privileges required.');
}

/** CSRF form name. One raw token serves every row form on the page. */
const COLLEGE_LOOKUP_CSRF_FORM = 'college_lookup_review';

const COLLEGE_LOOKUP_PAGE_URL = '/ibl5/collegeLookupReview.php';

/** Fixed notices keyed by the PRG `result` parameter. The parameter itself is never echoed. */
const COLLEGE_LOOKUP_NOTICES = [
    'approved' => ['Approved. The college was saved to the player.', 'success'],
    'approved_prospect' => ['Approved. The college was saved to the draft class prospect. No player was changed.', 'success'],
    'approved_later' => ['Approved, but nobody with that name was found, so the college is not saved to anyone yet. The next .plr import or draft class upload saves it only if exactly one person has the name.', 'success'],
    'shared' => ['The college was not saved to a player: two or more people from that draft share the name. Set the college by pid for the right player, then reject this row to clear it.', 'error'],
    'unmatched' => ['No player was changed: that player is gone or already has a college. Reject this row to clear it.', 'error'],
    'rejected' => ['Rejected. No player was changed.', 'success'],
    'invalid' => ['That was invalid: nothing was saved. Use up to 40 letters, digits, spaces and . , \' & ( ) -', 'error'],
    'stale' => ['That row was already reviewed or is still being looked up. Nothing was saved.', 'error'],
    'expired' => ['This page expired: nothing was saved. Reload the page and try again.', 'error'],
];

/** @var \mysqli $mysqli_db */
$repository = new CollegeLookupRepository($mysqli_db);

$method = isset($_SERVER['REQUEST_METHOD']) && is_string($_SERVER['REQUEST_METHOD'])
    ? $_SERVER['REQUEST_METHOD']
    : 'GET';

if ($method === 'POST') {
    // CSRF first: a missing or bad token changes nothing.
    $result = 'expired';
    if (CsrfGuard::validateSubmittedToken(COLLEGE_LOOKUP_CSRF_FORM)) {
        $result = 'invalid';
        $action = isset($_POST['action']) && is_string($_POST['action']) ? $_POST['action'] : '';
        $idRaw = isset($_POST['id']) && is_string($_POST['id']) ? $_POST['id'] : '';

        if (in_array($action, ['approve', 'reject'], true) && $idRaw !== '' && strlen($idRaw) <= 9 && ctype_digit($idRaw)) {
            $id = (int) $idRaw;
            if ($action === 'approve') {
                $college = isset($_POST['college']) && is_string($_POST['college']) ? trim($_POST['college']) : '';
                // approve() runs SuggestionValidator::isValidCollege() before any write.
                // The class year is the one uploadDraftClass.php queues the class under.
                $classYear = (new \Season\Season($mysqli_db))->endingYear;
                $result = $repository->approve($id, $college, $classYear);
            } else {
                $result = $repository->reject($id) ? 'rejected' : 'stale';
            }
        }
    }

    header('Location: ' . COLLEGE_LOOKUP_PAGE_URL . '?result=' . rawurlencode($result));
    exit;
}

// GET. Generating the token also starts the session.
$csrfField = CsrfGuard::generateToken(COLLEGE_LOOKUP_CSRF_FORM);

$notice = null;
if (isset($_GET['result']) && is_string($_GET['result']) && array_key_exists($_GET['result'], COLLEGE_LOOKUP_NOTICES)) {
    $notice = COLLEGE_LOOKUP_NOTICES[$_GET['result']];
}

$counts = $repository->countByStatus();
$rows = $repository->listForReview();

/**
 * Render a cell value from a DB row as escaped text.
 *
 * @param array<string, mixed> $row
 */
function collegeLookupCell(array $row, string $key): string
{
    $value = $row[$key] ?? null;
    if (is_string($value)) {
        return HtmlSanitizer::e($value);
    }
    if (is_int($value)) {
        return HtmlSanitizer::e((string) $value);
    }

    return '';
}

?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Review College Lookups</title>
    <link rel="stylesheet" href="themes/IBL/style/style.css">
    <link rel="stylesheet" href="design/components/csv-import.css?v=<?= HtmlSanitizer::e((string) (filemtime(__DIR__ . '/design/components/csv-import.css') ?: 0)) ?>">
</head>
<body>
<div class="csv-import csv-import--preview">
    <h1 class="ibl-title">Review College Lookups</h1>

<?php if ($notice !== null): ?>
    <div role="<?= $notice[1] === 'success' ? 'status' : 'alert' ?>" class="d-alert <?= $notice[1] === 'success' ? 'd-alert-success' : 'd-alert-error' ?> mb-4"><?= HtmlSanitizer::e($notice[0]) ?></div>
<?php endif; ?>

    <p data-testid="college-lookup-counts">
        Queued: <span data-testid="count-queued"><?= HtmlSanitizer::e((string) (($counts['pending'] ?? 0) + ($counts['generating'] ?? 0))) ?></span>
        · Awaiting review: <span data-testid="count-suggested"><?= HtmlSanitizer::e((string) ($counts['suggested'] ?? 0)) ?></span>
        · Unresolved: <span data-testid="count-unresolved"><?= HtmlSanitizer::e((string) ($counts['unresolved'] ?? 0)) ?></span>
    </p>

<?php if ($rows === []): ?>
    <p>No lookups are waiting for review.</p>
<?php else: ?>
    <p>Nothing changes a player until you press Approve. Edit the box first to approve a different college. Unresolved rows have an empty box: type the college yourself.</p>
    <div class="table-scroll-wrapper"><div class="table-scroll-container">
<?php /* Below 768px each row stacks into a block, so Approve and Reject stay on screen. */ ?>
    <table class="ibl-data-table max-md:block" id="collegeLookupTable">
        <thead class="max-md:hidden">
            <tr>
                <th>Player</th>
                <th>Pos</th>
                <th>Draft year</th>
                <th>Source table</th>
                <th>Suggested</th>
                <th>Confidence</th>
                <th>Source link</th>
                <th>Action</th>
            </tr>
        </thead>
        <tbody class="max-md:block">
<?php foreach ($rows as $row):
    $id = $row['id'] ?? null;
    $idText = is_int($id) ? (string) $id : (is_string($id) ? $id : '');
    $status = is_string($row['status'] ?? null) ? $row['status'] : '';
    $suggested = is_string($row['suggested_college'] ?? null) ? $row['suggested_college'] : '';
    $prefill = $status === 'unresolved' ? '' : $suggested;
    $sourceUrl = is_string($row['source_url'] ?? null) ? $row['source_url'] : '';
    $kind = ($row['target_kind'] ?? '') === 'plr' ? 'player' : 'draft class';
    ?>
            <tr class="max-md:block max-md:p-3 max-md:text-left" data-lookup-id="<?= HtmlSanitizer::e($idText) ?>">
                <td class="max-md:block max-md:border-0 max-md:text-left max-md:font-bold"><?= collegeLookupCell($row, 'player_name') ?></td>
                <td class="max-md:inline-block max-md:border-0 max-md:w-auto"><?= collegeLookupCell($row, 'pos') ?></td>
                <td class="max-md:inline-block max-md:border-0 max-md:w-auto"><?= collegeLookupCell($row, 'draft_year') ?></td>
                <td class="max-md:inline-block max-md:border-0 max-md:w-auto"><?= HtmlSanitizer::e($kind) ?></td>
                <td class="max-md:block max-md:border-0 max-md:text-left max-md:before:content-['Suggested:_']"><?= HtmlSanitizer::e($suggested) ?></td>
                <td class="max-md:inline-block max-md:border-0 max-md:w-auto max-md:before:content-['Confidence:_']"><?= collegeLookupCell($row, 'confidence') ?></td>
                <td class="max-md:inline-block max-md:border-0 max-md:w-auto">
<?php if (str_starts_with($sourceUrl, 'https://') || str_starts_with($sourceUrl, 'http://')): ?>
                    <a href="<?= HtmlSanitizer::e($sourceUrl) ?>" rel="noopener noreferrer nofollow" target="_blank">source</a>
<?php else: ?>
                    <?= HtmlSanitizer::e($sourceUrl) ?>
<?php endif; ?>
                </td>
                <td class="max-md:block max-md:border-0">
                    <form method="post" action="<?= COLLEGE_LOOKUP_PAGE_URL ?>" class="m-0 border-0 bg-transparent p-0 gap-2 max-md:flex-wrap">
                        <?= HtmlSanitizer::trusted($csrfField) ?>
                        <input type="hidden" name="id" value="<?= HtmlSanitizer::e($idText) ?>">
                        <input type="text" name="college" maxlength="40" value="<?= HtmlSanitizer::e($prefill) ?>" aria-label="College for <?= collegeLookupCell($row, 'player_name') ?>" class="d-input d-input-sm w-60 shrink-0 max-md:w-72">
                        <button type="submit" name="action" value="approve" class="d-btn d-btn-primary d-btn-sm">Approve</button>
                        <button type="submit" name="action" value="reject" class="d-btn d-btn-ghost d-btn-sm">Reject</button>
                    </form>
                </td>
            </tr>
<?php endforeach; ?>
        </tbody>
    </table>
    </div></div>
<?php endif; ?>
</div>
</body>
</html>
