<?php

declare(strict_types=1);

namespace PHPStanRules\Fixtures\classes\Module\Factories;

use Season\Season;
use Season\Season as LeagueSeason;

final class DirectSeasonImportedFactory
{
    public function imported(\mysqli $db): Season
    {
        return new Season($db);
    }

    public function aliased(\mysqli $db): Season
    {
        return new LeagueSeason($db);
    }
}
