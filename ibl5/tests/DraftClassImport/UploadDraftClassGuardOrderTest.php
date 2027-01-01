<?php

declare(strict_types=1);

namespace Tests\DraftClassImport;

use PHPUnit\Framework\TestCase;

/**
 * Pins the order of the commit steps in uploadDraftClass.php. A check that runs before
 * begin_transaction() releases its lock before the wipe, and no behaviour test notices.
 */
final class UploadDraftClassGuardOrderTest extends TestCase
{
    public function testCommitChecksTheDraftInsideTheTransactionBeforeTheWipe(): void
    {
        // phpunit-hygiene-allow: the page requires mainfile.php and runs at top level, so the lock-before-wipe order can only be pinned as text
        $source = file_get_contents(dirname(__DIR__, 2) . '/uploadDraftClass.php');
        self::assertNotFalse($source, 'uploadDraftClass.php could not be read');

        self::assertMatchesRegularExpression(
            '~begin_transaction\(\);.*?hasDraftStarted\(\$seasonYear\).*?query\(\'DELETE FROM ibl_draft_class\'\)~s',
            $source
        );
    }
}
