<?php

declare(strict_types=1);

namespace Tests\MockSigFixture;

class ChildMock
{
    public function fromBase(): int
    {
        return 0;
    }

    public function own(): string
    {
        return '';
    }
}
