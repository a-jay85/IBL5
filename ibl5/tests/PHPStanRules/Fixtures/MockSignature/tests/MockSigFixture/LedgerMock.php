<?php

declare(strict_types=1);

namespace Tests\MockSigFixture;

class LedgerMock
{
    public static function find(string $teamname, \MockSigFixture\Dep\Connection $db): string
    {
        return '';
    }
}
