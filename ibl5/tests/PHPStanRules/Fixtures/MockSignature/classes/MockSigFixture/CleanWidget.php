<?php

declare(strict_types=1);

namespace MockSigFixture;

use MockSigFixture\Dep\Connection;

class CleanWidget
{
    public function __construct(Connection $db)
    {
    }

    public function label(?string $x = null): string
    {
        return '';
    }

    public function tag(Connection $c): void
    {
    }

    public function maybe(Connection $c): void
    {
    }

    public function connection(): Connection
    {
        return new Connection();
    }

    public function extra(int $a): void
    {
    }

    public function productionOnly(): void
    {
    }
}
