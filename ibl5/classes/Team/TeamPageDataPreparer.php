<?php

declare(strict_types=1);

namespace Team;

use League\League;
use Standings\Contracts\StandingsRepositoryInterface;
use Standings\StandingsRepository;
use Standings\StandingsTiebreakerResolver;
use Team\Contracts\TeamRepositoryInterface;
use Team\Contracts\TeamQueryRepositoryInterface;

/**
 * Extracts pure data-preparation responsibilities from TeamService.
 *
 * All methods return typed-array shapes (no HTML). The results are consumed by
 * TeamCardRenderer (view instantiation) and by TeamService (orchestration only).
 *
 * @phpstan-import-type BannerData from Contracts\TeamServiceInterface
 * @phpstan-import-type BannerItemData from Contracts\TeamServiceInterface
 * @phpstan-import-type BannerGroupData from Contracts\TeamServiceInterface
 * @phpstan-import-type PlayoffData from Contracts\TeamServiceInterface
 * @phpstan-import-type PlayoffRoundData from Contracts\TeamServiceInterface
 * @phpstan-import-type PlayoffResultItem from Contracts\TeamServiceInterface
 * @phpstan-import-type WinLossHistoryData from Contracts\TeamServiceInterface
 * @phpstan-import-type WinLossRecord from Contracts\TeamServiceInterface
 * @phpstan-import-type CurrentSeasonData from Contracts\TeamServiceInterface
 * @phpstan-import-type DraftPickItemData from Contracts\TeamServiceInterface
 * @phpstan-import-type FranchiseSeasonRow from Contracts\TeamRepositoryInterface
 * @phpstan-import-type PlayoffResultRow from Contracts\TeamRepositoryInterface
 * @phpstan-import-type GMTenureRow from Contracts\TeamRepositoryInterface
 * @phpstan-import-type GMAwardRow from Contracts\TeamRepositoryInterface
 * @phpstan-import-type TeamAwardRow from Contracts\TeamRepositoryInterface
 * @phpstan-import-type TeamInfoRow from \Repositories\Contracts\TeamIdentityRepositoryInterface
 * @phpstan-import-type StandingsRow from \Standings\Contracts\StandingsRepositoryInterface
 * @phpstan-import-type BulkStandingsRow from \Standings\Contracts\StandingsRepositoryInterface
 *
 * @phpstan-type AwardsData array{tenures: list<GMTenureRow>, gmAwards: list<GMAwardRow>, teamAccomplishments: list<TeamAwardRow>}
 */
class TeamPageDataPreparer
{
    private \mysqli $db;
    private TeamRepositoryInterface $repository;
    private TeamQueryRepositoryInterface $teamQueryRepository;
    private League $league;
    private ?TeamAccomplishmentsCache $accomplishmentsCache;
    private StandingsRepositoryInterface $standingsRepository;
    private StandingsTiebreakerResolver $tiebreakerResolver;

    /** @var array<int, array<int, array{wins: int, losses: int}>>|null */
    private ?array $seriesMatrix = null;

    /** @var list<BulkStandingsRow>|null */
    private ?array $allStandings = null;

    public function __construct(
        \mysqli $db,
        TeamRepositoryInterface $repository,
        TeamQueryRepositoryInterface $teamQueryRepository,
        League $league,
        ?TeamAccomplishmentsCache $accomplishmentsCache = null,
        ?StandingsRepositoryInterface $standingsRepository = null,
    ) {
        $this->accomplishmentsCache = $accomplishmentsCache;
        $this->standingsRepository = $standingsRepository ?? new StandingsRepository($db);
        $this->tiebreakerResolver = new StandingsTiebreakerResolver();
        $this->db = $db;
        $this->repository = $repository;
        $this->teamQueryRepository = $teamQueryRepository;
        $this->league = $league;
    }

    /**
     * Prepare banner data (championships, conference titles, division titles).
     *
     * @return BannerData
     */
    public function prepareBannerData(Team $team): array
    {
        $banners = $this->repository->getChampionshipBanners($team->name);

        /** @var list<BannerItemData> $champBanners */
        $champBanners = [];
        /** @var list<BannerItemData> $confBanners */
        $confBanners = [];
        /** @var list<BannerItemData> $divBanners */
        $divBanners = [];

        $champText = "";
        $confText = "";
        $divText = "";

        foreach ($banners as $banner) {
            $year = $banner['year'];
            $name = $banner['bannername'];
            $type = $banner['bannertype'];

            if ($type === 1) {
                $champBanners[] = [
                    'year' => $year,
                    'name' => $name,
                    'label' => 'IBL Champions',
                    'bgImage' => './images/banners/banner1.gif',
                ];
                $champText = $this->appendBannerYear($champText, $year, $name, $team->name);
            } elseif ($type === 2 || $type === 3) {
                $confLabel = $type === 2 ? 'Eastern Conf. Champions' : 'Western Conf. Champions';
                $confBanners[] = [
                    'year' => $year,
                    'name' => $name,
                    'label' => $confLabel,
                    'bgImage' => './images/banners/banner2.gif',
                ];
                $confText = $this->appendBannerYear($confText, $year, $name, $team->name);
            } elseif ($type >= 4 && $type <= 7) {
                $divLabel = match ($type) {
                    4 => 'Atlantic Div. Champions',
                    5 => 'Central Div. Champions',
                    6 => 'Midwest Div. Champions',
                    default => 'Pacific Div. Champions',
                };
                $divBanners[] = [
                    'year' => $year,
                    'name' => $name,
                    'label' => $divLabel,
                    'bgImage' => null,
                ];
                $divText = $this->appendBannerYear($divText, $year, $name, $team->name);
            }
        }

        return [
            'teamName' => $team->name,
            'color1' => $team->color1,
            'color2' => $team->color2,
            'championships' => ['banners' => $champBanners, 'textSummary' => $champText],
            'conferenceTitles' => ['banners' => $confBanners, 'textSummary' => $confText],
            'divisionTitles' => ['banners' => $divBanners, 'textSummary' => $divText],
        ];
    }

    /**
     * Prepare current season standings and team info.
     *
     * @return CurrentSeasonData|null
     */
    public function prepareCurrentSeasonData(Team $team): ?array
    {
        $powerData = $this->repository->getTeamPowerData($team->name);
        if ($powerData === null) {
            return null;
        }

        $divPos = $this->resolveRegionPosition($powerData['division'], false, $team);
        $confPos = $this->resolveRegionPosition($powerData['conference'], true, $team);

        $franchiseSeasons = $this->repository->getFranchiseSeasons($team->teamid);
        $fka = $this->buildFormerlyKnownAs($franchiseSeasons, $team->city, $team->name);

        return [
            'teamName' => $team->name,
            'fka' => $fka,
            'wins' => (int) $powerData['wins'],
            'losses' => (int) $powerData['losses'],
            'arena' => $team->arena,
            'capacity' => $team->capacity,
            'conference' => $powerData['conference'],
            'conferencePosition' => $confPos,
            'division' => $powerData['division'],
            'divisionPosition' => $divPos,
            'divisionGB' => (float) ($powerData['div_gb'] ?? 0.0),
            'home_record' => $powerData['home_record'],
            'away_record' => $powerData['away_record'],
            'lastWin' => $powerData['last_win'],
            'lastLoss' => $powerData['last_loss'],
        ];
    }

    /**
     * 1-based position of $team in $region, in the order the Standings page renders it.
     * Regions outside League::DIVISION_NAMES / League::CONFERENCE_NAMES (Olympics groups) rank by
     * StandingsTiebreakerResolver::rankRegionWithoutHeadToHead(). A blank region, or a team missing
     * from its region's rows, has no position: null, and the card then shows no ordinal.
     */
    private function resolveRegionPosition(string $region, bool $isConference, Team $team): ?int
    {
        if ($region === '') {
            return null;
        }

        $knownRegions = $isConference ? League::CONFERENCE_NAMES : League::DIVISION_NAMES;
        if (!in_array($region, $knownRegions, true)) {
            $this->allStandings ??= $this->standingsRepository->getAllStandings();
            $rows = $this->tiebreakerResolver->rankRegionWithoutHeadToHead($this->allStandings, $region, $isConference);
        } else {
            if ($this->seriesMatrix === null) {
                $this->seriesMatrix = $this->tiebreakerResolver->buildSeriesMatrix(
                    $this->standingsRepository->getSeriesRecords()
                );
            }
            $rows = $this->tiebreakerResolver->resolveH2HTiedGroups(
                $this->standingsRepository->getStandingsByRegion($region),
                $this->seriesMatrix,
            );
        }

        foreach ($rows as $index => $row) {
            if ($row['teamid'] === $team->teamid) {
                return $index + 1;
            }
        }
        return null;
    }

    /**
     * Prepare playoff series results grouped by round.
     *
     * @return PlayoffData
     */
    public function preparePlayoffData(Team $team): array
    {
        $teamName = $team->name;
        $playoffResults = $this->repository->getPlayoffResults($teamName);

        $roundsMap = self::emptyRoundsMap();

        foreach ($playoffResults as $playoff) {
            $round = $playoff['round'];

            if (!isset($roundsMap[$round])) {
                continue;
            }

            self::addSeriesToRound($roundsMap[$round], self::buildResultItem($playoff, $teamName));
        }

        return self::summarizeRounds($roundsMap);
    }

    /**
     * The four playoff rounds keyed by round number, with zeroed tallies.
     *
     * @return array<int, PlayoffRoundData>
     */
    private static function emptyRoundsMap(): array
    {
        return [
            1 => ['name' => 'First Round', 'gameWins' => 0, 'gameLosses' => 0, 'seriesWins' => 0, 'seriesLosses' => 0, 'results' => []],
            2 => ['name' => 'Conference Semis', 'gameWins' => 0, 'gameLosses' => 0, 'seriesWins' => 0, 'seriesLosses' => 0, 'results' => []],
            3 => ['name' => 'Conference Finals', 'gameWins' => 0, 'gameLosses' => 0, 'seriesWins' => 0, 'seriesLosses' => 0, 'results' => []],
            4 => ['name' => 'IBL Finals', 'gameWins' => 0, 'gameLosses' => 0, 'seriesWins' => 0, 'seriesLosses' => 0, 'results' => []],
        ];
    }

    /**
     * Shape one repository row into a view-ready result item.
     *
     * The year and both historical team names are escaped here and nowhere
     * else; the view layer renders these strings as-is.
     *
     * @param PlayoffResultRow $playoff
     * @return PlayoffResultItem
     */
    private static function buildResultItem(array $playoff, string $teamName): array
    {
        $winner = $playoff['winner'];
        $isWin = ($winner === $teamName);

        $year = \Security\HtmlSanitizer::safeHtmlOutput((string) $playoff['year']);
        $winnerSafe = \Security\HtmlSanitizer::safeHtmlOutput($playoff['winner_name_that_year']);
        $loserSafe = \Security\HtmlSanitizer::safeHtmlOutput($playoff['loser_name_that_year']);
        $winnerGames = $playoff['winner_games'];
        $loserGames = $playoff['loser_games'];

        return [
            'year' => $year,
            'winner' => $winnerSafe,
            'loser' => $loserSafe,
            'winnerGames' => $winnerGames,
            'loserGames' => $loserGames,
            'isWin' => $isWin,
        ];
    }

    /**
     * Fold one series into its round's tallies.
     *
     * Game columns are from this team's point of view: on a loss the
     * winner's games count as this team's game losses.
     *
     * @param PlayoffRoundData $round
     * @param PlayoffResultItem $item
     */
    private static function addSeriesToRound(array &$round, array $item): void
    {
        $round['results'][] = $item;

        if ($item['isWin']) {
            $round['gameWins'] += $item['winnerGames'];
            $round['gameLosses'] += $item['loserGames'];
            $round['seriesWins']++;
        } else {
            $round['gameLosses'] += $item['winnerGames'];
            $round['gameWins'] += $item['loserGames'];
            $round['seriesLosses']++;
        }
    }

    /**
     * Flatten the rounds map into PlayoffData and derive the grand totals
     * from the per-round tallies.
     *
     * @param array<int, PlayoffRoundData> $roundsMap
     * @return PlayoffData
     */
    private static function summarizeRounds(array $roundsMap): array
    {
        $rounds = array_values($roundsMap);

        $totalGameWins = 0;
        $totalGameLosses = 0;
        $totalSeriesWins = 0;
        $totalSeriesLosses = 0;
        foreach ($rounds as $round) {
            $totalGameWins += $round['gameWins'];
            $totalGameLosses += $round['gameLosses'];
            $totalSeriesWins += $round['seriesWins'];
            $totalSeriesLosses += $round['seriesLosses'];
        }

        return [
            'rounds' => $rounds,
            'totalGameWins' => $totalGameWins,
            'totalGameLosses' => $totalGameLosses,
            'totalSeriesWins' => $totalSeriesWins,
            'totalSeriesLosses' => $totalSeriesLosses,
        ];
    }

    /**
     * Prepare win/loss history for regular season or HEAT.
     *
     * @param string $type 'regular' or 'heat'
     * @return WinLossHistoryData
     */
    public function prepareWinLossHistoryData(Team $team, string $type): array
    {
        if ($type === 'heat') {
            $history = $this->repository->getHEATHistory($team->name);
            $urlYearOffset = 1;
        } else {
            $history = $this->repository->getRegularSeasonHistory($team->name);
            $urlYearOffset = 0;
        }

        $totalWins = 0;
        $totalLosses = 0;

        $bestPct = -1.0;
        $bestWins = -1;
        $bestIndex = -1;
        foreach ($history as $index => $record) {
            $w = (int) $record['wins'];
            $l = (int) $record['losses'];
            $total = $w + $l;
            if ($total > 0) {
                $pct = $w / $total;
                if ($pct > $bestPct) {
                    $bestPct = $pct;
                    $bestWins = $w;
                    $bestIndex = $index;
                } elseif ($pct === $bestPct && $w > $bestWins) {
                    $bestWins = $w;
                    $bestIndex = $index;
                }
            }
        }

        /** @var list<WinLossRecord> $records */
        $records = [];
        foreach ($history as $index => $record) {
            $yearwl = $record['year'];
            $wins = (int) $record['wins'];
            $losses = (int) $record['losses'];
            $totalWins += $wins;
            $totalLosses += $losses;

            $name = \Security\HtmlSanitizer::safeHtmlOutput($record['namethatyear']);
            if ($type === 'heat') {
                $label = $yearwl . ' ' . $name;
            } else {
                $prevYear = $yearwl - 1;
                $label = $prevYear . '-' . $yearwl . ' ' . $name;
            }

            $records[] = [
                'year' => $yearwl,
                'label' => $label,
                'wins' => $wins,
                'losses' => $losses,
                'urlYear' => $yearwl + $urlYearOffset,
                'isBest' => ($index === $bestIndex),
            ];
        }

        return [
            'records' => $records,
            'totalWins' => $totalWins,
            'totalLosses' => $totalLosses,
            'teamid' => $team->teamid,
        ];
    }

    /**
     * Prepare draft picks owned by the team.
     *
     * @return list<DraftPickItemData>
     */
    public function prepareDraftPicksData(Team $team): array
    {
        $resultPicks = $this->teamQueryRepository->getDraftPicks($team->teamid);

        $allTeamsResult = $this->league->getAllTeamsResult();

        /** @var array<string, Team> $teamsArray */
        $teamsArray = [];
        foreach ($allTeamsResult as $teamRow) {
            /** @var TeamInfoRow $teamRow */
            $teamRowName = $teamRow['team_name'];
            $teamsArray[$teamRowName] = Team::initialize($this->db, $teamRow);
        }

        /** @var list<DraftPickItemData> $draftPicks */
        $draftPicks = [];

        foreach ($resultPicks as $draftPickRow) {
            $draftPick = new \Draft\DraftPick($draftPickRow);

            $originalTeam = $teamsArray[$draftPick->originalTeam] ?? null;

            $draftPicks[] = [
                'originalTeamID' => $originalTeam !== null ? $originalTeam->teamid : 0,
                'originalTeamCity' => $originalTeam !== null ? $originalTeam->city : '',
                'originalTeamName' => $draftPick->originalTeam,
                'year' => (string) $draftPick->year,
                'round' => $draftPick->round,
                'notes' => $draftPick->notes,
            ];
        }

        return $draftPicks;
    }

    /**
     * Fetch raw awards data (GM tenures, GM awards, team accomplishments).
     *
     * @return AwardsData
     */
    public function prepareAwardsData(Team $team): array
    {
        return [
            'tenures' => $this->repository->getGMTenures($team->teamid),
            'gmAwards' => $this->repository->getGMAwards($team->ownerName),
            'teamAccomplishments' => $this->accomplishmentsCache !== null
                ? $this->accomplishmentsCache->get($team->name)
                : $this->repository->getTeamAccomplishments($team->name),
        ];
    }

    /**
     * Build a "formerly known as" string from franchise season history.
     *
     * @param list<FranchiseSeasonRow> $franchiseSeasons
     */
    private function buildFormerlyKnownAs(array $franchiseSeasons, string $currentCity, string $currentName): ?string
    {
        if ($franchiseSeasons === []) {
            return null;
        }

        /** @var list<array{city: string, name: string, startYear: int, endYear: int}> $eras */
        $eras = [];

        foreach ($franchiseSeasons as $season) {
            $city = $season['team_city'];
            $name = $season['team_name'];
            $lastIndex = count($eras) - 1;

            if ($lastIndex >= 0 && $eras[$lastIndex]['city'] === $city && $eras[$lastIndex]['name'] === $name) {
                $eras[$lastIndex] = [
                    'city' => $eras[$lastIndex]['city'],
                    'name' => $eras[$lastIndex]['name'],
                    'startYear' => $eras[$lastIndex]['startYear'],
                    'endYear' => $season['season_ending_year'],
                ];
            } else {
                $eras[] = [
                    'city' => $city,
                    'name' => $name,
                    'startYear' => $season['season_year'],
                    'endYear' => $season['season_ending_year'],
                ];
            }
        }

        $parts = [];
        foreach ($eras as $era) {
            if ($era['city'] === $currentCity && $era['name'] === $currentName) {
                continue;
            }
            $parts[] = $era['city'] . ' ' . $era['name'] . ' (' . $era['startYear'] . '-' . $era['endYear'] . ')';
        }

        return $parts !== [] ? implode(', ', $parts) : null;
    }

    /**
     * Append a banner year to the accumulating text, noting the franchise name if different.
     */
    private function appendBannerYear(string $text, int|string $year, string $bannerName, string $currentName): string
    {
        if ($text === '') {
            $text = (string) $year;
        } else {
            $text .= ", $year";
        }
        if ($bannerName !== $currentName) {
            $text .= " (as $bannerName)";
        }
        return $text;
    }
}
