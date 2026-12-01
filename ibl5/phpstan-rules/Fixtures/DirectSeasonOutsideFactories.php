<?php

declare(strict_types=1);

namespace PHPStanRules\Fixtures;

final class DirectSeasonOutsideFactories
{
    public function build(\mysqli $db): \Season\Season
    {
        return new \Season\Season($db);
    }
}
