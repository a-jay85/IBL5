<?php

declare(strict_types=1);

namespace Tests\SimRecap;

use PHPUnit\Framework\TestCase;
use SimRecap\DispatchResult;
use SimRecap\QueuedAnnouncement;

final class QueuedAnnouncementTest extends TestCase
{
    public function testLineWithRunIdLinksToRun(): void
    {
        self::assertSame(
            'Sim 753 recap is queued on GitHub Actions. It usually starts within a few minutes. Watch it: https://github.com/a-jay85/IBL5/actions/runs/46956379176',
            QueuedAnnouncement::line(753, DispatchResult::withRun(46956379176), 'a-jay85/IBL5'),
        );
    }

    public function testLineWithoutRunIdHasNoLink(): void
    {
        $line = QueuedAnnouncement::line(753, DispatchResult::dispatched(), 'a-jay85/IBL5');

        self::assertSame('Sim 753 recap is queued on GitHub Actions. It usually starts within a few minutes.', $line);
        self::assertStringNotContainsString('Watch it:', $line);
    }

    public function testFailureLineNamesScheduledCheck(): void
    {
        self::assertSame(
            "Sim 753 recap is queued. GitHub didn't start a run, so the next scheduled check will pick it up.",
            QueuedAnnouncement::line(753, DispatchResult::failed(), 'a-jay85/IBL5'),
        );
    }

    public function testNoLineContainsAtSign(): void
    {
        $results = [DispatchResult::withRun(46956379176), DispatchResult::dispatched(), DispatchResult::failed()];
        foreach ($results as $result) {
            self::assertStringNotContainsString('@', QueuedAnnouncement::line(753, $result, 'a-jay85/IBL5'));
        }
    }

    public function testRunUrlRejectsNearMissRepoSlugs(): void
    {
        self::assertSame(
            'https://github.com/a-jay85/IBL5/actions/runs/7',
            QueuedAnnouncement::runUrl('a-jay85/IBL5', 7),
        );
        self::assertNull(QueuedAnnouncement::runUrl('a-jay85/IBL5/extra', 7));
        self::assertNull(QueuedAnnouncement::runUrl('a-jay85', 7));
        self::assertNull(QueuedAnnouncement::runUrl('a-jay85/IBL5"x', 7));
        self::assertNull(QueuedAnnouncement::runUrl("a-jay85/IBL5\n", 7));
        self::assertNull(QueuedAnnouncement::runUrl('a-jay85/IBL5', 0));
    }
}
