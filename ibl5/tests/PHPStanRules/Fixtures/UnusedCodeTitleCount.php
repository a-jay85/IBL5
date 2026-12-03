<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

interface TitleCountRepositoryInterface
{
    public function getNumberOfTitles(int $teamId): int;
}

final class UnusedCodeTitleCount implements TitleCountRepositoryInterface
{
    public function getNumberOfTitles(int $teamId): int
    {
        return $teamId;
    }
}
