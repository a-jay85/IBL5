<?php

declare(strict_types=1);

namespace LeagueControlPanel;

use JsbParser\LeadersHtmParser;
use League\LeagueContext;
use LeagueControlPanel\Contracts\LeagueControlPanelAwardGenerationServiceInterface;
use LeagueControlPanel\Contracts\LeagueControlPanelProcessorInterface;
use LeagueControlPanel\Contracts\LeagueControlPanelRepositoryInterface;
use Maintenance\Contracts\MaintenanceRepositoryInterface;
use Discord\Discord;

/**
 * @see LeagueControlPanelProcessorInterface
 */
class LeagueControlPanelProcessor implements LeagueControlPanelProcessorInterface
{
    private const VALID_PHASES = [
        'Preseason',
        'HEAT',
        'Regular Season',
        'Playoffs',
        'Draft',
        'Free Agency',
    ];

    private const VALID_YES_NO = ['Yes', 'No'];
    private const VALID_ON_OFF = ['On', 'Off'];

    private const SIM_LENGTH_MIN = 1;
    private const SIM_LENGTH_MAX = 180;

    private const OLYMPICS_ALLOWED_ACTIONS = ['set_sim_length', 'set_season_phase'];

    private LeagueControlPanelRepositoryInterface $repository;
    private LeagueControlPanelAwardGenerationServiceInterface $awardGenerationService;
    private string $league;
    private ?MaintenanceRepositoryInterface $maintenanceRepository;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('admin').
     */
    private \Psr\Log\LoggerInterface $logger;

    public function __construct(
        LeagueControlPanelRepositoryInterface $repository,
        LeagueControlPanelAwardGenerationServiceInterface $awardGenerationService,
        string $league = LeagueContext::LEAGUE_IBL,
        ?MaintenanceRepositoryInterface $maintenanceRepository = null,
        ?\Psr\Log\LoggerInterface $logger = null,
    ) {
        $this->repository = $repository;
        $this->awardGenerationService = $awardGenerationService;
        $this->league = $league;
        $this->maintenanceRepository = $maintenanceRepository;
        $this->logger = $logger ?? \Logging\LoggerFactory::getChannel('admin');
    }

    /**
     * @see LeagueControlPanelProcessorInterface::dispatch()
     */
    public function dispatch(string $action, array $postData): array
    {
        if ($this->league !== LeagueContext::LEAGUE_IBL && !in_array($action, self::OLYMPICS_ALLOWED_ACTIONS, true)) {
            return ['success' => false, 'message' => 'Action not available for this league: ' . $action];
        }

        $result = match ($action) {
            'set_season_phase' => $this->setSeasonPhase($postData),
            'set_sim_length' => $this->setSimLength($postData),
            'set_allow_trades' => $this->setAllowTrades($postData),
            'set_allow_waivers' => $this->setAllowWaivers($postData),
            'set_show_draft_link' => $this->setShowDraftLink($postData),
            'toggle_fa_notifications' => $this->toggleFreeAgencyNotifications($postData),
            'set_sim_recap_posting' => $this->setSimRecapPosting($postData),
            'activate_trivia' => $this->activateTrivia(),
            'deactivate_trivia' => $this->deactivateTrivia(),
            'delete_draft_placeholders' => $this->deleteDraftPlaceholders(),
            'delete_outdated_buyouts_cash' => $this->deleteOutdatedBuyoutsAndCash(),
            'reset_contract_extensions' => $this->resetContractExtensions(),
            'reset_mles_lles' => $this->resetMlesLles(),
            'reset_asg_voting' => $this->resetAsgVoting(),
            'reset_eoy_voting' => $this->resetEoyVoting(),
            'set_waivers_to_free_agents' => $this->setWaiversToFreeAgents(),
            'set_fa_factors_pfw' => $this->setFaFactorsPfw($postData),
            'update_tradition' => $this->updateTradition(),
            'generate_awards' => $this->generateAwards(),
            'set_finals_mvp' => $this->setFinalsMvp($postData),
            default => ['success' => false, 'message' => 'Unknown action: ' . $action],
        };

        if ($result['success']) {
            $this->logger->info('admin_action', [
                'action' => $action,
                'message' => $result['message'],
            ]);
        }

        return $result;
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function setSeasonPhase(array $postData): array
    {
        $phase = $postData['SeasonPhase'] ?? null;
        if (!is_string($phase) || !in_array($phase, self::VALID_PHASES, true)) {
            return ['success' => false, 'message' => 'Invalid season phase.'];
        }

        $this->repository->setSeasonPhase($phase);

        $notice = $this->simRecapPollerNotice($phase);
        if ($notice !== null) {
            Discord::postToChannel('#admin-chat', $notice);
        }

        return ['success' => true, 'message' => 'Season Phase has been set to ' . $phase . '.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function setSimLength(array $postData): array
    {
        $raw = $postData['SimLengthInDays'] ?? null;
        if (!is_numeric($raw)) {
            return ['success' => false, 'message' => 'Sim length must be a number.'];
        }

        $days = (int) $raw;
        if ($days < self::SIM_LENGTH_MIN || $days > self::SIM_LENGTH_MAX) {
            return ['success' => false, 'message' => 'Sim length must be between ' . self::SIM_LENGTH_MIN . ' and ' . self::SIM_LENGTH_MAX . '.'];
        }

        $this->repository->setSimLengthInDays($days);

        return ['success' => true, 'message' => 'Sim Length in Days has been set to ' . $days . '.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function setAllowTrades(array $postData): array
    {
        $value = $postData['Trades'] ?? null;
        if (!is_string($value) || !in_array($value, self::VALID_YES_NO, true)) {
            return ['success' => false, 'message' => 'Invalid Allow Trades value.'];
        }

        $this->repository->setAllowTrades($value);

        return ['success' => true, 'message' => 'Allow Trades Status has been set to ' . $value . '.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function setAllowWaivers(array $postData): array
    {
        $value = $postData['Waivers'] ?? null;
        if (!is_string($value) || !in_array($value, self::VALID_YES_NO, true)) {
            return ['success' => false, 'message' => 'Invalid Allow Waivers value.'];
        }

        $this->repository->setAllowWaivers($value);

        return ['success' => true, 'message' => 'Allow Waiver Moves Status has been set to ' . $value . '.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function setShowDraftLink(array $postData): array
    {
        $value = $postData['ShowDraftLink'] ?? null;
        if (!is_string($value) || !in_array($value, self::VALID_ON_OFF, true)) {
            return ['success' => false, 'message' => 'Invalid Show Draft Link value.'];
        }

        $this->repository->setShowDraftLink($value);

        return ['success' => true, 'message' => 'Show Draft Link has been set to ' . $value . '.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    private function setSimRecapPosting(array $postData): array
    {
        $value = $postData['SimRecapPosting'] ?? null;
        if (!is_string($value) || !in_array($value, self::VALID_ON_OFF, true)) {
            return ['success' => false, 'message' => 'Invalid sim recap posting value.'];
        }

        $this->repository->setSimRecapPosting($value);

        return ['success' => true, 'message' => 'Sim recap Discord posting set to ' . $value . '.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function toggleFreeAgencyNotifications(array $postData): array
    {
        $value = $postData['FANotifs'] ?? null;
        if (!is_string($value) || !in_array($value, self::VALID_ON_OFF, true)) {
            return ['success' => false, 'message' => 'Invalid Free Agency Notifications value.'];
        }

        $this->repository->setFreeAgencyNotifications($value);

        $message = 'Free Agency Notifications are now ' . $value . '.';
        Discord::postToChannel('#free-agency', $message);

        return ['success' => true, 'message' => $message];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function activateTrivia(): array
    {
        $this->repository->activateTriviaMode();

        return ['success' => true, 'message' => 'Trivia Mode has been turned on. Player and Season Leaders modules are now hidden.'];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function deactivateTrivia(): array
    {
        $this->repository->deactivateTriviaMode();

        return ['success' => true, 'message' => 'Trivia Mode has been turned off. Player and Season Leaders modules are now accessible.'];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function deleteDraftPlaceholders(): array
    {
        $count = $this->repository->deleteDraftPlaceholders();

        return ['success' => true, 'message' => 'Deleted ' . $count . ' draft placeholder(s) from `ibl_plr`.'];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function deleteOutdatedBuyoutsAndCash(): array
    {
        $count = $this->repository->deleteOutdatedBuyoutsAndCash();

        return ['success' => true, 'message' => 'Deleted ' . $count . ' outdated buyout/cash consideration(s) from `ibl_cash_considerations`.'];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function resetContractExtensions(): array
    {
        $this->repository->resetAllContractExtensions();

        return ['success' => true, 'message' => "All teams' contract extensions have been reset."];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function resetMlesLles(): array
    {
        $this->repository->resetAllMlesAndLles();

        return ['success' => true, 'message' => "All teams' MLEs and LLEs have been reset."];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function resetAsgVoting(): array
    {
        $this->repository->resetAllStarVoting();

        return ['success' => true, 'message' => 'ASG Voting has been reset!'];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function resetEoyVoting(): array
    {
        $this->repository->resetEndOfYearVoting();

        return ['success' => true, 'message' => 'EOY Voting has been reset!'];
    }

    /**
     * @return array{success: bool, message: string}
     */
    public function setWaiversToFreeAgents(): array
    {
        $this->repository->setWaiversToFreeAgents();

        return ['success' => true, 'message' => 'All players currently on waivers have their teamname set to Free Agents and 0 Bird years.'];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    public function setFaFactorsPfw(array $postData): array
    {
        $currentPhase = $postData['current_phase'] ?? '';
        if (!is_string($currentPhase)) {
            $currentPhase = '';
        }

        if ($currentPhase !== 'Draft' && $currentPhase !== 'Free Agency') {
            return [
                'success' => false,
                'message' => "Sorry, that button can only be used during the Draft or Free Agency.\nThe FA demands formula requires the current season to be finished before calculating factors.",
            ];
        }

        $this->repository->setFreeAgencyFactorsForPfw();

        return ['success' => true, 'message' => "The columns that affect each team's Play For Winner demand factor have been updated."];
    }

    /**
     * @return array{success: bool, message: string}
     */
    private function generateAwards(): array
    {
        $currentPhase = $this->repository->getSetting('Current Season Phase') ?? '';

        if ($currentPhase !== 'Playoffs' && $currentPhase !== 'Draft') {
            return [
                'success' => false,
                'message' => 'Season awards can only be generated during Playoffs or Draft phase.',
            ];
        }

        // Resolve season year from settings
        $yearSetting = $this->repository->getSetting('Current Season Ending Year');
        if ($yearSetting === null) {
            return ['success' => false, 'message' => 'Current Season Ending Year setting not found.'];
        }
        $year = (int) $yearSetting;

        // Resolve Leaders.htm path
        $raw = defined('IBL5_ROOT') ? IBL5_ROOT : null;
        $leadersHtmPath = LeadersHtmParser::sitePath(is_string($raw) ? $raw : null);

        if (!file_exists($leadersHtmPath)) {
            return ['success' => false, 'message' => 'Leaders.htm not found at: ' . $leadersHtmPath];
        }

        $result = $this->awardGenerationService->generateSeasonAwards($year, $leadersHtmPath);

        return [
            'success' => $result['success'],
            'message' => $result['message'],
        ];
    }

    /**
     * @param array<string, mixed> $postData
     * @return array{success: bool, message: string}
     */
    private function setFinalsMvp(array $postData): array
    {
        $name = $postData['finals_mvp_name'] ?? '';
        if (!is_string($name)) {
            $name = '';
        }
        $name = trim($name);

        if ($name === '') {
            return ['success' => false, 'message' => 'Finals MVP name cannot be empty.'];
        }

        $yearSetting = $this->repository->getSetting('Current Season Ending Year');
        if ($yearSetting === null) {
            return ['success' => false, 'message' => 'Current Season Ending Year setting not found.'];
        }
        $year = (int) $yearSetting;

        $this->repository->upsertAward($year, 'IBL Finals MVP', $name);

        $message = 'IBL Finals MVP set to ' . $name . ' for ' . $year . '.';
        if ($this->repository->awardHasNoPid($year, 'IBL Finals MVP', $name)) {
            $matches = count($this->repository->findAwardPids($year, $name));
            if ($matches !== 1) {
                $message .= ' ' . LeagueControlPanelAwardGenerationService::unlinkedNote('IBL Finals MVP', $name, $matches);
            }
        }

        return ['success' => true, 'message' => $message];
    }

    /**
     * Returns a Discord notice to post to #admin-chat when the season phase is
     * changed to one that enables sim recaps, or null for phases that disable them.
     * The poller never unloads itself, so the notice is informational: it resumes
     * on its own on the first tick after the phase change.
     *
     * When the approver Discord ID is empty (unconfigured), the ping prefix is
     * omitted and the message is sent without a mention.
     */
    public function simRecapPollerNotice(string $phase): ?string
    {
        if (!\SimRecap\RecapPhasePolicy::isEnabled($phase)) {
            return null;
        }

        $approverId = Discord::getBugPipelineApproverDiscordId();
        $ping = $approverId !== '' ? "<@{$approverId}> " : '';

        return "{$ping}Season phase is now **{$phase}** — sim recaps are enabled. "
            . 'The poller picks this up on its own within about 5 minutes; no action needed.';
    }

    /**
     * Recompute and persist each team's free-agency tradition factors
     * (rounded average W/L over the last 5 complete seasons).
     *
     * @return array{success: bool, message: string}
     */
    private function updateTradition(): array
    {
        $maintenanceRepository = $this->maintenanceRepository;
        if ($maintenanceRepository === null) {
            return ['success' => false, 'message' => 'Tradition update is unavailable: maintenance repository not configured.'];
        }

        $yearSetting = $this->repository->getSetting('Current Season Ending Year');
        if ($yearSetting === null) {
            return ['success' => false, 'message' => 'Tradition update aborted: Current Season Ending Year setting not found.'];
        }
        $year = (int) $yearSetting;

        $collected = $this->collectTeamSeasons($maintenanceRepository, $year);

        if ($collected['anomalies'] !== []) {
            return [
                'success' => false,
                'message' => 'Tradition update aborted — unexpected game counts in ' . count($collected['anomalies']) . ' season(s): ' . implode('; ', $collected['anomalies']) . '. No tradition factors were changed; fix the boxscore data and re-run.',
            ];
        }

        $updated = $this->writeTraditionAverages($maintenanceRepository, $collected['seasons']);

        $message = 'Free agency tradition factors updated for ' . $updated . ' team(s).';
        if ($collected['skipped'] !== []) {
            $message .= ' Skipped (no completed seasons): ' . implode(', ', $collected['skipped']);
        }

        return ['success' => true, 'message' => $message];
    }

    /**
     * Gather each team's last five complete seasons and flag every season
     * whose game count is not 82. Writes nothing.
     *
     * @return array{seasons: array<string, array<int, array{year: int, wins: int, losses: int}>>, skipped: list<string>, anomalies: list<string>}
     */
    private function collectTeamSeasons(MaintenanceRepositoryInterface $maintenanceRepository, int $year): array
    {
        $anomalies = [];
        $skipped = [];
        /** @var array<string, array<int, array{year: int, wins: int, losses: int}>> $teamSeasons */
        $teamSeasons = [];

        $teams = $maintenanceRepository->getAllTeams();
        foreach ($teams as $team) {
            $teamName = $team['team_name'];
            $rows = $maintenanceRepository->getTeamSeasonRecords($teamName, $year, 5);

            // Drop an in-progress current season: newest row is the current year
            // but has fewer than 82 games played.
            if ($rows !== [] && $rows[0]['year'] === $year && ($rows[0]['wins'] + $rows[0]['losses']) < 82) {
                array_shift($rows);
            }

            $rows = array_slice($rows, 0, 5);

            if ($rows === []) {
                $skipped[] = $teamName;
                continue;
            }

            foreach ($rows as $row) {
                $games = $row['wins'] + $row['losses'];
                if ($games !== 82) {
                    $anomalies[] = "{$teamName} {$row['year']}: {$games} games";
                }
            }

            $teamSeasons[$teamName] = $rows;
        }

        return ['seasons' => $teamSeasons, 'skipped' => $skipped, 'anomalies' => $anomalies];
    }

    /**
     * Persist each team's rounded average W/L over the given seasons.
     * Called only after every season validated cleanly.
     *
     * @param array<string, array<int, array{year: int, wins: int, losses: int}>> $teamSeasons
     * @return int Number of teams written
     */
    private function writeTraditionAverages(MaintenanceRepositoryInterface $maintenanceRepository, array $teamSeasons): int
    {
        $updated = 0;
        foreach ($teamSeasons as $teamName => $seasons) {
            $seasonCount = count($seasons);
            $totalWins = 0;
            $totalLosses = 0;
            foreach ($seasons as $season) {
                $totalWins += $season['wins'];
                $totalLosses += $season['losses'];
            }

            $avgWins = (int) round($totalWins / $seasonCount);
            $avgLosses = (int) round($totalLosses / $seasonCount);
            $maintenanceRepository->updateTeamTradition($teamName, $avgWins, $avgLosses);
            $updated++;
        }

        return $updated;
    }
}
