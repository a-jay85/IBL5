<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint;

final class LooseRepository
{
    public function find(int $id): ?array
    {
        return null;
    }
}
