<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

final class UnusedCodeNearMissesFirst
{
    public function nearMissDeclared(): void
    {
    }
}

final class UnusedCodeNearMissesSecond
{
    public function nearMissDeclared(): void
    {
    }

    // The bare word nearMissComment appears only in this comment.
    public function nearMissComment(): void
    {
    }

    public function nearMissVariable(): void
    {
    }

    private function holdVariable(): int
    {
        $nearMissVariable = 1;

        return $nearMissVariable;
    }
}
