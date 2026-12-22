<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\TestCase;
use Trading\TestApproval;

final class TestApprovalTest extends TestCase
{
    private string|false $savedE2eTesting = false;

    protected function setUp(): void
    {
        $this->savedE2eTesting = getenv('E2E_TESTING');
    }

    protected function tearDown(): void
    {
        if ($this->savedE2eTesting === false) {
            putenv('E2E_TESTING');
        } else {
            putenv('E2E_TESTING=' . $this->savedE2eTesting);
        }
    }

    public function testHonoredWhenE2eTestingIsOne(): void
    {
        putenv('E2E_TESTING=1');

        self::assertTrue(TestApproval::isHonored('test'));
    }

    public function testNotHonoredWhenE2eTestingUnset(): void
    {
        putenv('E2E_TESTING');

        self::assertFalse(TestApproval::isHonored('test'));
    }

    public function testNotHonoredWhenE2eTestingEmpty(): void
    {
        putenv('E2E_TESTING=');

        self::assertFalse(TestApproval::isHonored('test'));
    }

    public function testNotHonoredWhenE2eTestingIsZero(): void
    {
        putenv('E2E_TESTING=0');
        self::assertFalse(TestApproval::isHonored('test'));

        putenv('E2E_TESTING=true');
        self::assertFalse(TestApproval::isHonored('test'));
    }

    /**
     * Only the exact stored literal counts. These cases go red if the compare is
     * loosened to strtolower(trim($approval)).
     */
    public function testNearMissApprovalNeverHonored(): void
    {
        putenv('E2E_TESTING=1');

        foreach (['TEST', 'test ', ' test', 'Lakers', ''] as $approval) {
            self::assertFalse(TestApproval::isHonored($approval), var_export($approval, true));
        }
    }
}
