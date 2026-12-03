<?php

declare(strict_types=1);

namespace Fixtures\UnusedImport;

use Q\Widget;
use Q\Gadget;
use const I\MAX;
use N\{Used, Unused};
use function O\neverCalled;

final class UnusedImportNearMisses
{
    public function run(): string
    {
        $Gadget = 'x';
        $used = new Used();
        $lower = max(1, 2);

        return 'Widget' . $Gadget;
    }
}
