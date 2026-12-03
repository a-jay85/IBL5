<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint;

// Decorator shape (CachedSeasonHighsRepository): implements the read interface, adds warm-up methods.
final class CachedWidgetRepository implements WidgetRepositoryInterface
{
    public function find(int $id): ?array
    {
        return null;
    }

    public function warm(): void
    {
    }
}
