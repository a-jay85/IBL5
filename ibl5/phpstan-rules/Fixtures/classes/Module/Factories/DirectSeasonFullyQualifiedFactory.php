<?php

declare(strict_types=1);

namespace PHPStanRules\Fixtures\classes\Module\Factories;

final class DirectSeasonFullyQualifiedFactory
{
    private ?\Season\Season $season = null;

    public function __construct(private readonly \Module\ModuleServices $services)
    {
    }

    /** The HeadToHeadRecordsFactory occurrence. */
    public function headToHeadRecords(): int
    {
        $db = $this->services->db();
        $season = new \Season\Season($db, $this->services->leagueContext());

        return $season->endingYear;
    }

    public function memoized(): \Season\Season
    {
        return $this->season ??= new \Season\Season($this->services->db());
    }

    public function lowercased(): \Season\Season
    {
        return new \season\season($this->services->db());
    }
}
