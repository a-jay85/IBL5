<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint;

interface WidgetRepositoryInterface
{
    /** @return array<string, mixed>|null */
    public function find(int $id): ?array;
}
