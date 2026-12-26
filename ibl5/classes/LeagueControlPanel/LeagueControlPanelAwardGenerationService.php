<?php

declare(strict_types=1);

namespace LeagueControlPanel;

use JsbParser\LeadersHtmParser;
use JsbParser\PlayerNameNormalizer;
use LeagueControlPanel\Contracts\LeagueControlPanelAwardGenerationServiceInterface;
use LeagueControlPanel\Contracts\LeagueControlPanelRepositoryInterface;
use Voting\Contracts\VotingResultsServiceInterface;
use Voting\VotingRepository;
use Voting\VotingResultsService;

/**
 * Orchestrates generation of season awards from votes and JSB Leaders.htm data.
 *
 * @see LeagueControlPanelAwardGenerationServiceInterface
 *
 * @phpstan-type AwardWinner array{name: string, pid: ?int, matches: int, source: string}
 */
class LeagueControlPanelAwardGenerationService implements LeagueControlPanelAwardGenerationServiceInterface
{
    /** @var array<string, string> Maps vote category titles to DB award prefixes */
    private const VOTE_AWARD_MAP = [
        'Most Valuable Player' => 'Most Valuable Player',
        'Sixth Man of the Year' => '6th Man Award',
        'Rookie of the Year' => 'Rookie of the Year',
    ];

    /** @var list<string> Rank suffixes for individual awards (1st through 5th) */
    private const RANK_SUFFIXES = ['(1st)', '(2nd)', '(3rd)', '(4th)', '(5th)'];

    /** @var array<string, list<string>> Maps vote category to team award names for fill logic */
    private const TEAM_FROM_VOTES = [
        'Most Valuable Player' => [
            'All-League First Team',
            'All-League Second Team',
            'All-League Third Team',
        ],
        'Rookie of the Year' => [
            'All-Rookie Team (1st)',
            'All-Rookie Team (2nd)',
            'All-Rookie Team (3rd)',
        ],
    ];

    /** @var list<string> All-Defensive team award names, filled entirely from Leaders.htm */
    private const ALL_DEFENSIVE_TEAMS = [
        'All-Defensive Team (1st)',
        'All-Defensive Team (2nd)',
        'All-Defensive Team (3rd)',
    ];

    private LeagueControlPanelRepositoryInterface $repository;
    private VotingResultsServiceInterface $votingResultsService;

    public function __construct(
        LeagueControlPanelRepositoryInterface $repository,
        VotingResultsServiceInterface $votingResultsService,
    ) {
        $this->repository = $repository;
        $this->votingResultsService = $votingResultsService;
    }

    /**
     * @see LeagueControlPanelAwardGenerationServiceInterface::generateSeasonAwards()
     */
    public function generateSeasonAwards(int $year, string $leadersHtmPath): array
    {
        try {
            $leadersData = LeadersHtmParser::parseFile($leadersHtmPath);
        } catch (\RuntimeException $e) {
            return [
                'success' => false,
                'message' => 'Failed to parse Leaders.htm: ' . $e->getMessage(),
                'inserted' => 0,
                'skipped' => 0,
            ];
        }

        $voteResults = $this->votingResultsService->getEndOfYearResults();
        /** @var array<string, list<array{name: string, votes: int, pid: int}>> $votesByCategory */
        $votesByCategory = [];
        foreach ($voteResults as $category) {
            $votesByCategory[$category['title']] = $category['rows'];
        }

        // A rerun can delete a misspelled row, so that delete and the saves after it must succeed or fail together.
        [$inserted, $skipped, $notes] = $this->repository->runInTransaction(
            fn (): array => $this->saveAwards($year, $votesByCategory, $leadersData),
        );
        $total = $inserted + $skipped;
        $message = "Season awards generated: {$inserted} inserted, {$skipped} already existed. Total: {$total}.";
        foreach ($notes as $note) {
            $message .= ' ' . $note;
        }
        return [
            'success' => true,
            'message' => $message,
            'inserted' => $inserted,
            'skipped' => $skipped,
        ];
    }

    /**
     * Run every award step in order.
     *
     * @param array<string, list<array{name: string, votes: int, pid: int}>> $votesByCategory
     * @param array{individual: array<string, list<array{name: string, team: string}>>, stat_leaders: array<string, list<array{name: string, team: string, stat: string}>>, teams: array<string, list<array{name: string, team: string}>>} $leadersData
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function saveAwards(int $year, array $votesByCategory, array $leadersData): array
    {
        $teams = array_map(fn (array $rows): array => $this->leaderWinners($year, $rows), $leadersData['teams']);
        $leaders = array_merge(...array_values($teams));

        /** @var list<array{0: int, 1: int, 2: list<string>}> $counts */
        $counts = [];
        $counts[] = $this->insertVoteAwards($year, $votesByCategory);
        $counts[] = $this->insertGmOfTheYear($year, $votesByCategory);
        $counts[] = $this->insertDefensivePlayerOfTheYear($year, $leadersData['individual']);
        $counts[] = $this->insertStatLeaders($year, $leadersData['stat_leaders']);
        $counts[] = $this->insertAllLeagueTeams($year, $votesByCategory, $teams, $leaders);
        $counts[] = $this->insertAllRookieTeams($year, $votesByCategory, $teams, $leaders);
        $counts[] = $this->saveTeams(
            $year,
            self::ALL_DEFENSIVE_TEAMS,
            array_intersect_key($teams, array_flip(self::ALL_DEFENSIVE_TEAMS)),
            $leaders,
        );

        return [
            array_sum(array_column($counts, 0)),
            array_sum(array_column($counts, 1)),
            array_merge(...array_column($counts, 2)),
        ];
    }

    /**
     * Step 1: individual awards from votes (MVP, 6th Man, ROY, top 5 each).
     *
     * @param array<string, list<array{name: string, votes: int, pid: int}>> $votesByCategory
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertVoteAwards(int $year, array $votesByCategory): array
    {
        $inserted = 0;
        $skipped = 0;
        $notes = [];
        foreach (self::VOTE_AWARD_MAP as $voteTitle => $dbPrefix) {
            $voters = $votesByCategory[$voteTitle] ?? [];
            [$i, $s, $n] = $this->insertRankedAwards($year, $dbPrefix, $this->voteWinners($year, $voters));
            $inserted += $i;
            $skipped += $s;
            $notes = array_merge($notes, $n);
        }
        return [$inserted, $skipped, $notes];
    }

    /**
     * Step 2: GM of the Year from votes (top 1 into ibl_gm_awards).
     *
     * @param array<string, list<array{name: string, votes: int, pid: int}>> $votesByCategory
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertGmOfTheYear(int $year, array $votesByCategory): array
    {
        $gmVoters = $votesByCategory['GM of the Year'] ?? [];
        if ($gmVoters === []) {
            return [0, 0, []];
        }
        $gmName = VotingResultsService::extractPlayerName($gmVoters[0]['name']);
        $affected = $this->repository->upsertGmAward($year, $gmName);
        return $affected === 1 ? [1, 0, []] : [0, 1, []];
    }

    /**
     * Step 3: Defensive Player of the Year from Leaders.htm (5 players).
     *
     * @param array<string, list<array{name: string, team: string}>> $individual
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertDefensivePlayerOfTheYear(int $year, array $individual): array
    {
        $prefix = 'Defensive Player of the Year';
        $awards = array_map(static fn (string $suffix): string => $prefix . ' ' . $suffix, self::RANK_SUFFIXES);
        $winners = $this->leaderWinners($year, $individual[$prefix] ?? []);
        $playersByAward = [];
        foreach ($awards as $i => $award) {
            $playersByAward[$award] = array_slice($winners, $i, 1);
        }
        $this->mergeMisspelledRows($year, $awards, $playersByAward, $winners);
        return $this->insertRankedAwards($year, $prefix, $winners);
    }

    /**
     * Step 4: stat leaders from Leaders.htm (5 categories x 5 ranks).
     *
     * @param array<string, list<array{name: string, team: string, stat: string}>> $statLeaders
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertStatLeaders(int $year, array $statLeaders): array
    {
        $inserted = 0;
        $skipped = 0;
        $notes = [];
        foreach ($statLeaders as $category => $leaders) {
            [$i, $s, $n] = $this->insertRankedAwards($year, $category, $this->leaderWinners($year, $leaders));
            $inserted += $i;
            $skipped += $s;
            $notes = array_merge($notes, $n);
        }
        return [$inserted, $skipped, $notes];
    }

    /**
     * Step 5: All-League Teams (votes + JSB fill).
     *
     * @param array<string, list<array{name: string, votes: int, pid: int}>> $votesByCategory
     * @param array<string, list<AwardWinner>> $jsbTeams
     * @param list<AwardWinner> $leaders Every Leaders.htm team winner
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertAllLeagueTeams(int $year, array $votesByCategory, array $jsbTeams, array $leaders): array
    {
        $mvpVoters = $votesByCategory['Most Valuable Player'] ?? [];
        return $this->insertTeamAwards(
            $year,
            $this->voteWinners($year, $mvpVoters),
            self::TEAM_FROM_VOTES['Most Valuable Player'],
            $jsbTeams,
            $leaders,
        );
    }

    /**
     * Step 6: All-Rookie Teams (votes + JSB fill).
     *
     * @param array<string, list<array{name: string, votes: int, pid: int}>> $votesByCategory
     * @param array<string, list<AwardWinner>> $jsbTeams
     * @param list<AwardWinner> $leaders Every Leaders.htm team winner
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertAllRookieTeams(int $year, array $votesByCategory, array $jsbTeams, array $leaders): array
    {
        $royVoters = $votesByCategory['Rookie of the Year'] ?? [];
        return $this->insertTeamAwards(
            $year,
            $this->voteWinners($year, $royVoters),
            self::TEAM_FROM_VOTES['Rookie of the Year'],
            $jsbTeams,
            $leaders,
        );
    }

    /**
     * Insert ranked individual awards (e.g., "MVP (1st)" through "(5th)").
     *
     * @param list<AwardWinner> $winners Winners in rank order
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertRankedAwards(int $year, string $prefix, array $winners): array
    {
        $inserted = 0;
        $skipped = 0;
        $notes = [];
        $maxRanks = min(count($winners), 5);
        for ($i = 0; $i < $maxRanks; $i++) {
            $awardName = $prefix . ' ' . self::RANK_SUFFIXES[$i];
            [$in, $s, $n] = $this->storeWinner($year, $awardName, $winners[$i]);
            $inserted += $in;
            $skipped += $s;
            $notes = array_merge($notes, $n);
        }
        return [$inserted, $skipped, $notes];
    }

    /**
     * Insert team awards using vote-getters first, then filling from Leaders.htm.
     *
     * @param list<AwardWinner> $voteGetters All vote-getters in ranked order
     * @param list<string> $teamNames DB team award names [1st, 2nd, 3rd]
     * @param array<string, list<AwardWinner>> $jsbTeams Leaders.htm team winners
     * @param list<AwardWinner> $leaders Every Leaders.htm team winner
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function insertTeamAwards(
        int $year,
        array $voteGetters,
        array $teamNames,
        array $jsbTeams,
        array $leaders,
    ): array {
        $notes = [];
        /** @var array<string, list<?int>> $assigned */
        $assigned = [];
        $teamSize = 5;

        // Build teams from vote-getters
        /** @var list<list<AwardWinner>> $teams */
        $teams = [[], [], []];

        foreach ($voteGetters as $index => $winner) {
            $teamIndex = intdiv($index, $teamSize);
            if ($teamIndex >= 3) {
                break;
            }
            if (count($teams[$teamIndex]) >= $teamSize) {
                continue;
            }
            $teams[$teamIndex][] = $winner;
            $assigned[self::nameKey($winner)][] = $winner['pid'];
        }

        // Fill remaining spots from Leaders.htm
        $higherJsbPlayers = [];
        for ($t = 0; $t < 3; $t++) {
            // Votes can push a player off a higher JSB team; fill from those last, never from lower teams
            $ownJsbPlayers = $jsbTeams[$teamNames[$t]] ?? [];
            $jsbPlayers = array_merge($ownJsbPlayers, $higherJsbPlayers);
            $higherJsbPlayers = array_merge($higherJsbPlayers, $ownJsbPlayers);

            if (count($teams[$t]) >= $teamSize) {
                continue;
            }

            foreach ($jsbPlayers as $index => $winner) {
                if (self::isAssigned($assigned, $winner)) {
                    if ($winner['matches'] > 1 && $index < count($ownJsbPlayers)) {
                        $notes[] = "{$winner['name']} was skipped for {$teamNames[$t]} because two players share that name and one already has a spot.";
                    }
                    continue;
                }
                if ($this->holdsAnotherTeam($year, $teamNames, $teamNames[$t], $winner, $leaders)) {
                    continue;
                }
                $teams[$t][] = $winner;
                $assigned[self::nameKey($winner)][] = $winner['pid'];
                if (count($teams[$t]) >= $teamSize) {
                    break;
                }
            }
        }

        [$inserted, $skipped, $saveNotes] = $this->saveTeams($year, $teamNames, array_combine($teamNames, $teams), $leaders);
        return [$inserted, $skipped, array_merge($notes, $saveNotes)];
    }

    /**
     * Whether an earlier run already saved this player on another team in the group.
     *
     * Their row stays, so filling a spot with them would list them on two teams.
     *
     * @param list<string> $teamNames DB team award names [1st, 2nd, 3rd]
     * @param AwardWinner $winner
     * @param list<AwardWinner> $leaders Every Leaders.htm team winner
     */
    private function holdsAnotherTeam(int $year, array $teamNames, string $teamName, array $winner, array $leaders): bool
    {
        $held = $this->repository->findHeldAwards($year, $teamNames, $winner['name'], $winner['pid']);
        if ($held === []) {
            $spellings = [];
            foreach ($leaders as $leader) {
                if ($leader['name'] === $winner['name']) {
                    $spellings[$leader['source']] = true;
                }
            }
            foreach (array_keys($spellings) as $spelling) {
                $held = array_merge($held, $this->repository->findHeldAwards($year, $teamNames, (string) $spelling, $winner['pid']));
            }
            // Skipping the player for a lone misspelled row makes mergeMisspelledRows() rename it where it is.
            // Two or more rows cannot all stay, so the player may take this spot and those rows are deleted.
            if (count($held) > 1) {
                return false;
            }
        }
        return $held !== [] && !in_array($teamName, $held, true);
    }

    /**
     * Save one group of three team awards.
     *
     * @param list<string> $teamNames DB team award names [1st, 2nd, 3rd]
     * @param array<string, list<AwardWinner>> $playersByTeam Players this run gives each team in this group only
     * @param list<AwardWinner> $leaders Every Leaders.htm team winner
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function saveTeams(int $year, array $teamNames, array $playersByTeam, array $leaders): array
    {
        $this->mergeMisspelledRows($year, $teamNames, $playersByTeam, $leaders);
        $inserted = 0;
        $skipped = 0;
        $notes = [];
        foreach ($teamNames as $teamName) {
            foreach ($playersByTeam[$teamName] ?? [] as $winner) {
                [$i, $s, $n] = $this->storeWinner($year, $teamName, $winner);
                $inserted += $i;
                $skipped += $s;
                $notes = array_merge($notes, $n);
            }
        }
        return [$inserted, $skipped, $notes];
    }

    /**
     * An earlier run may have saved the Leaders.htm spelling. Fix those rows, or a rerun would list the player twice.
     *
     * A player gets one row per award group. When the right spelling already has a row in the group, the
     * misspelled rows are deleted. When this run gives the player an award in the group, only a misspelled row
     * under that award is renamed and the rest are deleted. With no award in this run, the highest row is renamed.
     * A row linked to another player ID is never touched. When two players fit the name, only unlinked rows are.
     *
     * @param list<string> $awards One award group, highest award first
     * @param array<string, list<AwardWinner>> $playersByAward Players this run gives each award in this group only
     * @param list<AwardWinner> $leaders
     */
    private function mergeMisspelledRows(int $year, array $awards, array $playersByAward, array $leaders): void
    {
        foreach ($leaders as $leader) {
            ['name' => $resolved, 'source' => $name] = $leader;
            if ($resolved !== $name) {
                // 0 matches unlinked rows only; null matches every row.
                $pid = $leader['matches'] === 0 ? null : ($leader['pid'] ?? 0);
                $misspelled = $this->repository->findHeldAwards($year, $awards, $name, $pid);
                $keep = $this->repository->findHeldAwards($year, $awards, $resolved, $pid) === []
                    ? $this->chooseRowToRename($misspelled, $playersByAward, $leader)
                    : null;
                foreach ($misspelled as $award) {
                    if ($award === $keep) {
                        $this->repository->renameAward($year, $award, $name, $resolved, $pid);
                    } else {
                        $this->repository->deleteAward($year, $award, $name, $pid);
                    }
                }
            }
        }
    }

    /**
     * Pick the misspelled row that stays when the right spelling has no row in the group.
     *
     * @param list<string> $misspelled Awards saved under the misspelled name, highest first
     * @param array<string, list<AwardWinner>> $playersByAward Players this run gives each award in this group only
     * @param AwardWinner $player
     * @return string|null Null when none should stay, because this run saves the player under another award
     */
    private function chooseRowToRename(array $misspelled, array $playersByAward, array $player): ?string
    {
        foreach ($playersByAward as $award => $winners) {
            $assigned = [];
            foreach ($winners as $winner) {
                $assigned[self::nameKey($winner)][] = $winner['pid'];
            }
            if (self::isAssigned($assigned, $player)) {
                return in_array($award, $misspelled, true) ? $award : null;
            }
        }
        return $misspelled[0] ?? null;
    }

    /**
     * Whether a Leaders.htm player already has a spot. Only two different known pids make
     * two players of one name.
     *
     * @param array<string, list<?int>> $assigned
     * @param AwardWinner $winner
     */
    private static function isAssigned(array $assigned, array $winner): bool
    {
        foreach ($assigned[self::nameKey($winner)] ?? [] as $pid) {
            if ($pid === null || $winner['pid'] === null || $pid === $winner['pid']) {
                return true;
            }
        }
        return false;
    }

    /** @param AwardWinner $winner */
    private static function nameKey(array $winner): string
    {
        return mb_strtolower(PlayerNameNormalizer::matchKey($winner['name']));
    }

    /**
     * Say why a saved award has no player ID.
     *
     * @param int $matches How many players the name fits
     */
    public static function unlinkedNote(string $award, string $name, int $matches): string
    {
        $reason = $matches > 1 ? 'two players share that name' : 'no player has that name';

        return "{$award} for {$name} is not linked to a player because {$reason}.";
    }

    /**
     * Save one winner. One player holds each stat-leader spot, so a filled one is skipped,
     * unless his own row there still lacks a pid.
     *
     * @param AwardWinner $winner
     * @return array{0: int, 1: int, 2: list<string>} [inserted, skipped, notes]
     */
    private function storeWinner(int $year, string $award, array $winner): array
    {
        // The .awa importer may have filled this spot under another spelling of the name.
        if (
            str_contains($award, ' Leader (')
            && $this->repository->leaderSpotIsFilled($year, $award)
            && !$this->repository->awardHasNoPid($year, $award, $winner['name'])
        ) {
            return [0, 1, []];
        }
        $affected = $this->repository->upsertAward($year, $award, $winner['name'], $winner['pid']);
        $notes = [];
        if ($winner['matches'] !== 1 && $this->repository->awardHasNoPid($year, $award, $winner['name'])) {
            $notes[] = self::unlinkedNote($award, $winner['name'], $winner['matches']);
        }
        return $affected === 1 ? [1, 0, $notes] : [0, 1, $notes];
    }

    /**
     * Turn vote rows into winners, filtering out blank ballots.
     *
     * Vote names are stored as "Player Name, Team".
     *
     * @param list<array{name: string, votes: int, pid: int}> $voters
     * @return list<AwardWinner>
     */
    private function voteWinners(int $year, array $voters): array
    {
        $winners = [];
        foreach ($voters as $voter) {
            if ($voter['name'] === VotingRepository::BLANK_BALLOT_LABEL) {
                continue;
            }
            $name = VotingResultsService::extractPlayerName($voter['name']);
            $winners[] = $voter['pid'] > 0
                ? ['name' => $name, 'pid' => $voter['pid'], 'matches' => 1, 'source' => $name]
                : $this->lookupWinner($year, $name, VotingResultsService::extractTeamName($voter['name']));
        }
        return $winners;
    }

    /**
     * @param list<array{name: string, team: string, stat?: string}> $rows Leaders.htm rows
     * @return list<AwardWinner>
     */
    private function leaderWinners(int $year, array $rows): array
    {
        $winners = [];
        foreach ($rows as $row) {
            $winners[] = $this->lookupWinner($year, $row['name'], $row['team']);
        }
        return $winners;
    }

    /**
     * Find the player a name means and give it the spelling ibl_plr has. Every award whose source
     * has only a name passes through here, because Leaders.htm can drop an apostrophe.
     *
     * @return AwardWinner
     */
    private function lookupWinner(int $year, string $name, string $team): array
    {
        $pids = $this->repository->findAwardPids($year, $name, $team);
        $pid = count($pids) === 1 ? $pids[0] : null;

        return [
            'name' => $this->repository->findPlayerName($name, $pid) ?? $name,
            'pid' => $pid,
            'matches' => count($pids),
            'source' => $name,
        ];
    }
}
