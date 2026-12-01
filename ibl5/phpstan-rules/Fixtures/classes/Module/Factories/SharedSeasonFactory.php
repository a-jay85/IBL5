<?php

declare(strict_types=1);

namespace PHPStanRules\Fixtures\classes\Module\Factories;

final class SharedSeasonFactory
{
    public function __construct(private readonly \Module\ModuleServices $services)
    {
    }

    public function leagueSeason(): \Season\Season
    {
        return \Season\SharedSeason::get($this->services->db(), $this->services->leagueContext());
    }

    public function iblSeason(): \Season\Season
    {
        return $this->services->season();
    }

    public function queryRepository(): \Season\SeasonQueryRepository
    {
        return new \Season\SeasonQueryRepository($this->services->db(), $this->services->leagueContext());
    }
}
