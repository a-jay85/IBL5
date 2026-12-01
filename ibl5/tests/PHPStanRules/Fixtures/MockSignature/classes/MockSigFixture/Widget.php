<?php

declare(strict_types=1);

namespace MockSigFixture;

use MockSigFixture\Dep\Connection;

class Widget
{
    public function __construct(Connection $db, ?string $label = null)
    {
    }

    public function lookupName(string $team, Connection $db): string
    {
        return '';
    }

    public function post(string $channelName, string $messageContent): void
    {
    }

    public function render(): string
    {
        return '';
    }

    public function count(int $limit = 10): int
    {
        return 0;
    }

    public function seed(int $value): void
    {
    }
}
