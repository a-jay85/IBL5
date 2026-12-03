<?php

declare(strict_types=1);

namespace Tests\MockSigFixture;

class CleanWidgetMock
{
    public function __construct(object $db)
    {
    }

    public function label(mixed $x = null): string
    {
        return '';
    }

    public function tag($c): void
    {
    }

    public function maybe(?\MockSigFixture\Dep\Connection $c): void
    {
    }

    public function connection(): \MockSigFixture\Dep\Connection
    {
        return new \MockSigFixture\Dep\Connection();
    }

    public function extra(int $a, ?int $b = null): void
    {
    }
}
