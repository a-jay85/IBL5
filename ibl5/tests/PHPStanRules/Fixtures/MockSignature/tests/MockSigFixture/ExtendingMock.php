<?php

declare(strict_types=1);

namespace Tests\MockSigFixture;

class ExtendingMock extends \MockSigFixture\Widget
{
    public function extraHelper(): void
    {
    }
}
