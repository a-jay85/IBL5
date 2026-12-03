<?php

declare(strict_types=1);

namespace MockSigFixture;

class Derived extends \ArrayObject
{
    public function own(): string
    {
        return '';
    }
}
