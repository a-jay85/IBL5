<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

final class UnusedCodeUncalledMethods
{
    public function toArray(): array
    {
        return [];
    }

    public function reset(): void
    {
    }

    public function keptMethod(): void
    {
    }

    private function runKept(): void
    {
        $this->keptMethod();
    }
}
