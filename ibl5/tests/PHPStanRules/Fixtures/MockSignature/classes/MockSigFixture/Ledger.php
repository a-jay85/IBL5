<?php

declare(strict_types=1);

namespace MockSigFixture;

use MockSigFixture\Dep\Connection;

class Ledger
{
    public function find(string $teamname, Connection $db): string
    {
        return '';
    }
}
