<?php

declare(strict_types=1);

namespace Tests\MockSigFixture;

class WidgetMock
{
    public function __construct(object $db)
    {
    }

    public function lookupName(string $team): string
    {
        return '';
    }

    public function post(string $channel, string $messageContent): void
    {
    }

    public function render(): bool
    {
        return true;
    }

    public function count(int $limit): int
    {
        return 0;
    }

    public function seed(string $value): void
    {
    }

    public function debugDump(): string
    {
        return '';
    }
}
