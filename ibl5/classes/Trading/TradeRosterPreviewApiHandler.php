<?php

declare(strict_types=1);

namespace Trading;

use Team\TeamRepository;
use Team\TeamTableService;
use Trading\Contracts\TradeAssetRepositoryInterface;
use Trading\Contracts\TradeRosterPreviewCashRowBuilderInterface;
use Trading\Contracts\TradeRosterPreviewParamValidatorInterface;
use UI\Components\TableViewDropdown;
use Team\Team;
use Season\Season;
use Team\Contracts\TeamRepositoryInterface;

/**
 * AJAX JSON endpoint handler for trade roster preview panel
 *
 * Returns a full-roster table showing what a team's roster would look like
 * post-trade, with players added/removed based on the proposed trade.
 * Reuses TeamTableService rendering and TableViewDropdown for dropdown wrapping.
 */
class TradeRosterPreviewApiHandler
{
    private \mysqli $db;
    private TradeAssetRepositoryInterface $tradeAssetRepository;
    private TradeRosterPreviewParamValidatorInterface $paramValidator;
    private TradeRosterPreviewCashRowBuilderInterface $cashRowBuilder;

    /**
     * The logged-in user's team ID, used to decide whether eligibility action
     * links (Rookie Option / Contract Extension) are clickable. When viewing
     * another GM's roster the links render as non-clickable labels.
     */
    private int $loggedInTeamID;
    /**
     * Optional injected Season. When null, methods fall back to SharedSeason::get($db) (one shared instance per web request when armed).
     */
    private ?Season $season = null;

    public function __construct(\mysqli $db, TradeAssetRepositoryInterface $tradeAssetRepository, int $loggedInTeamID = 0, ?Season $season = null, ?TradeRosterPreviewParamValidatorInterface $paramValidator = null, ?TradeRosterPreviewCashRowBuilderInterface $cashRowBuilder = null)
    {
        $this->db = $db;
        $this->tradeAssetRepository = $tradeAssetRepository;
        $this->loggedInTeamID = $loggedInTeamID;
        $this->season = $season;
        $this->paramValidator = $paramValidator ?? new TradeRosterPreviewParamValidator();
        $this->cashRowBuilder = $cashRowBuilder ?? new TradeRosterPreviewCashRowBuilder($this->paramValidator);
    }

    public function handle(): void
    {
        header('Content-Type: application/json; charset=utf-8');
        $responder = new \Api\Response\HtmlResponder();

        $teamid = $this->paramValidator->validateTeamID();
        if ($teamid === 0) {
            $responder->json(['html' => '']);
            return;
        }

        $addPids = $this->paramValidator->validatePidList('addPids');
        if ($addPids === null) {
            $responder->json(['html' => '']);
            return;
        }

        $removePids = $this->paramValidator->validatePidList('removePids');
        if ($removePids === null) {
            $responder->json(['html' => '']);
            return;
        }

        $display = $this->paramValidator->validateDisplay();

        // Resolve the split parameter when display is 'split' (shared allow-list gate)
        $splitRepo = new \Team\SplitStatsRepository($this->db);
        [$display, $split] = $splitRepo->resolveDisplayAndSplit($display, $_GET['split'] ?? null);

        $bufferLevel = ob_get_level();

        try {
            $teamRepository = new TeamRepository($this->db);
            $teamTableService = new TeamTableService($this->db, $teamRepository);

            $rosterData = $this->buildPreviewRoster($teamTableService, $teamid, $addPids, $display);
            $roster = $rosterData['roster'];
            $starterPids = $rosterData['starterPids'];

            $team = Team::initialize($this->db, $teamid);
            $season = $this->season ?? \Season\SharedSeason::get($this->db);

            $rosterPids = $this->collectRosterPids($roster);

            // Only expose clickable eligibility links when rendering the
            // logged-in user's own roster. Opponent rosters in the trade
            // preview render the markers as non-clickable labels.
            $showActionLinks = $this->loggedInTeamID !== 0 && $teamid === $this->loggedInTeamID;

            $tableHtml = $this->renderTable($display, $roster, $team, $season, $starterPids, $rosterPids, $split, $teamTableService, $removePids, $showActionLinks, $rosterData['incomingPidsByTeam']);

            $wrappedHtml = $this->wrapWithDropdown($tableHtml, $teamTableService, $teamRepository, $teamid, $display, $split, $season);

            $responder->json(['html' => $wrappedHtml]);
        } catch (\Throwable) {
            // Clean up any output buffers left open by rendering code
            while (ob_get_level() > $bufferLevel) {
                ob_end_clean();
            }
            $responder->json(['html' => '']);
        }
    }

    /**
     * Assemble the post-trade roster: the team's current roster, the incoming
     * players appended, and (contracts display only) existing cash
     * considerations plus the synthetic cash rows for the in-progress trade.
     *
     * @param list<int> $addPids Incoming player PIDs
     * @return array{roster: list<array<string, mixed>>, starterPids: list<int>, incomingPidsByTeam: array<int, non-empty-list<int>>}
     */
    private function buildPreviewRoster(TeamTableService $teamTableService, int $teamid, array $addPids, string $display): array
    {
        // Get the base roster and starters
        $rosterData = $teamTableService->getRosterAndStarters($teamid);
        /** @var list<array<string, mixed>> $roster */
        $roster = $rosterData['roster'];
        /** @var list<int> $starterPids */
        $starterPids = $rosterData['starterPids'];

        // Outgoing players stay in the roster — JS grays them out and
        // moves them to the bottom. We only need to append incoming players.

        $incomingPidsByTeam = [];

        // Fetch and append incoming players
        if ($addPids !== []) {
            $incomingPlayers = $this->tradeAssetRepository->getPlayersByIds($addPids);
            foreach ($incomingPlayers as $incoming) {
                $roster[] = $incoming;
            }

            // The stat views query each incoming player against his current team.
            foreach ($roster as $row) {
                $pid = $row['pid'] ?? null;
                $playerTeamid = $row['teamid'] ?? null;
                if (is_int($pid) && $pid > 0 && in_array($pid, $addPids, true)
                    && is_int($playerTeamid) && $playerTeamid > 0
                    && $playerTeamid !== $teamid
                ) {
                    $incomingPidsByTeam[$playerTeamid][] = $pid;
                }
            }
        }

        // Append cash rows when viewing contracts
        if ($display === 'contracts') {
            // Existing cash entries from the database
            $cashRepo = new BuyoutLedgerRepository($this->db);
            $existingCash = $cashRepo->getTeamCashConsiderations($teamid);
            foreach ($existingCash as $cashRow) {
                $roster[] = \Team\TeamTableService::cashConsiderationToRosterRow($cashRow);
            }

            // Synthetic cash rows for the in-progress trade. cashStartYear and
            // cashEndYear are contract-year indices (1–6), so the ceiling is the
            // horizon constant directly — no Season access needed.
            $tradeCashRows = $this->cashRowBuilder->buildCashRows(
                $teamid,
                TradeRosterPreviewCashRowBuilder::CASH_YEAR_FORWARD_HORIZON
            );
            foreach ($tradeCashRows as $cashRow) {
                $roster[] = $cashRow;
            }
        }

        return ['roster' => $roster, 'starterPids' => $starterPids, 'incomingPidsByTeam' => $incomingPidsByTeam];
    }

    /**
     * Build the PID list for aggregate views (cash rows carry pid 0 and are skipped).
     *
     * @param list<array<string, mixed>> $roster
     * @return list<int>
     */
    private function collectRosterPids(array $roster): array
    {
        /** @var list<int> $rosterPids */
        $rosterPids = [];
        foreach ($roster as $row) {
            $pid = $row['pid'] ?? null;
            if (is_int($pid) && $pid > 0) {
                $rosterPids[] = $pid;
            }
        }

        return $rosterPids;
    }

    /**
     * Wrap the rendered table with the view dropdown, using the team's colors
     * when the team row is present and the black/white defaults otherwise.
     */
    private function wrapWithDropdown(string $tableHtml, TeamTableService $teamTableService, TeamRepositoryInterface $teamRepository, int $teamid, string $display, ?string $split, Season $season): string
    {
        $dropdownGroups = $teamTableService->buildDropdownGroups($season);
        $activeValue = ($display === 'split' && $split !== null) ? 'split:' . $split : $display;
        $teamData = $teamRepository->getTeam($teamid);
        $color1 = is_string($teamData['color1'] ?? null) ? $teamData['color1'] : '000000';
        $color2 = is_string($teamData['color2'] ?? null) ? $teamData['color2'] : 'FFFFFF';
        $dropdown = new TableViewDropdown($dropdownGroups, $activeValue, '', $color1, $color2);

        return $dropdown->wrap($tableHtml);
    }

    /**
     * Render the appropriate table for the given display mode
     *
     * @param list<array<string, mixed>> $roster Modified roster
     * @param list<int> $starterPids Starter PIDs from original roster
     * @param list<int> $rosterPids All PIDs in the modified roster (for aggregate queries)
     * @param list<int> $removePids Outgoing player PIDs to exclude from cap totals
     * @param bool $showActionLinks When false, Contracts table hides clickable eligibility links
     * @param array<int, non-empty-list<int>> $incomingPidsByTeam Incoming player PIDs keyed by their current team ID
     */
    private function renderTable(string $display, array $roster, Team $team, Season $season, array $starterPids, array $rosterPids, ?string $split, TeamTableService $teamTableService, array $removePids = [], bool $showActionLinks = true, array $incomingPidsByTeam = []): string
    {
        switch ($display) {
            case 'contracts':
                return \UI\Tables\Contracts::render($this->db, $roster, $team, $season, $starterPids, $removePids, $showActionLinks);
            case 'chunk':
                return \BasketballStats\Tables\PeriodAverages::render($this->db, $team, $season, null, null, $starterPids, $rosterPids, $incomingPidsByTeam);
            case 'playoffs':
                return \BasketballStats\Tables\PeriodAverages::render($this->db, $team, $season, $season->playoffsStartDate, $season->playoffsEndDate, $starterPids, $rosterPids, $incomingPidsByTeam);
            case 'split':
                $splitRepo = new \Team\SplitStatsRepository($this->db);
                $splitKey = $split ?? 'home';
                $rows = $splitRepo->getSplitStats($team->teamid, $season->endingYear, $splitKey);
                $rows = array_values(array_filter($rows, static fn (array $r): bool => in_array($r['pid'], $rosterPids, true)));
                foreach ($incomingPidsByTeam as $incomingTeamid => $incomingPids) {
                    foreach ($splitRepo->getSplitStats($incomingTeamid, $season->endingYear, $splitKey) as $incomingRow) {
                        if (in_array($incomingRow['pid'], $incomingPids, true)) {
                            $rows[] = $incomingRow;
                        }
                    }
                }
                $splitLabel = $splitRepo->getSplitLabel($splitKey);
                return \BasketballStats\Tables\SplitStats::render($rows, $team, $splitLabel, $starterPids);
            default:
                return $teamTableService->renderTableForDisplay($display, $roster, $team, null, $season, $starterPids, $split);
        }
    }
}
