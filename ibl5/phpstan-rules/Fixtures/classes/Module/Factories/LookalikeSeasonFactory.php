<?php

declare(strict_types=1);

namespace PHPStanRules\Fixtures\classes\Module\Factories;

final class LookalikeSeasonFactory
{
    public function build(): Season
    {
        return new Season();
    }
}

/** Shares the short name only; resolves to this fixture namespace. */
final class Season
{
}
