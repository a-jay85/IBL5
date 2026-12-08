<?php

declare(strict_types=1);

namespace DepthChart;

use DepthChart\Contracts\DepthChartControllerInterface;
use DepthChart\Contracts\DepthChartRepositoryInterface;
use DepthChart\Contracts\DepthChartServiceInterface;
use DepthChart\Contracts\DepthChartSubmissionHandlerInterface;
use DepthChart\Contracts\DepthChartViewInterface;
use Http\HttpRequest;
use NextSim\NextSimService;
use NextSim\NextSimView;
use DepthChartSnapshot\DepthChartSnapshotService;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Standings\StandingsRepository;
use Team\Contracts\TeamTableServiceInterface;
use TeamSchedule\TeamScheduleRepository;
use UI\Components\TableViewDropdown;
use Team\Team;
use Season\Season;
use EventLog\EventLogger;

/**
 * @see DepthChartControllerInterface
 *
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 */
class DepthChartController implements DepthChartControllerInterface
{
    private \mysqli $db;
    private DepthChartRepositoryInterface $repository;
    private DepthChartViewInterface $view;
    private TeamIdentityRepositoryInterface $commonRepository;
    private TeamTableServiceInterface $teamTableService;
    private DepthChartServiceInterface $service;
    private DepthChartSubmissionHandlerInterface $submissionHandler;
    private HttpRequest $request;
    /**
     * Optional injected Season. When null, methods fall back to SharedSeason::get($db) (one shared instance per web request when armed).
     */
    private ?Season $season = null;

    public function __construct(
        \mysqli $db,
        TeamIdentityRepositoryInterface $commonRepository,
        DepthChartRepositoryInterface $repository,
        DepthChartServiceInterface $service,
        DepthChartViewInterface $view,
        TeamTableServiceInterface $teamTableService,
        DepthChartSubmissionHandlerInterface $submissionHandler,
        HttpRequest $request,
        ?Season $season = null
    ) {
        $this->db = $db;
        $this->request = $request;
        $this->season = $season;
        $this->repository = $repository;
        $this->service = $service;
        $this->view = $view;
        $this->commonRepository = $commonRepository;
        $this->teamTableService = $teamTableService;
        $this->submissionHandler = $submissionHandler;
    }

    /**
     * @see DepthChartControllerInterface::handleSubmit()
     * @param array<string, mixed> $postData
     */
    public function handleSubmit(array $postData, string $sessionUsername): void
    {
        $result = $this->submissionHandler->handleSubmission($postData, $sessionUsername);

        if ($result['success']) {
            EventLogger::setAction('depth_chart_saved');
            if ($result['fileOk']) {
                $_SESSION['flash_success'] = 'Depth chart saved and e-mailed successfully.';
            } else {
                $_SESSION['flash_success'] = 'Depth chart saved, but the file/email could not be sent. Please contact the commissioner.';
            }
        } else {
            $_SESSION['_ibl_depth_chart_flash'] = [
                'errors_html' => $result['errorsHtml'],
                'post_data' => $result['postData'],
            ];
        }

        \Utilities\HtmxHelper::redirect('modules.php?name=DepthChartEntry');
    }

    /**
     * @see DepthChartControllerInterface::displayForm()
     */
    public function displayForm(string $username): void
    {
        [$display, $split] = $this->resolveDisplayAndSplitFromRequest();

        $season = $this->season ?? \Season\SharedSeason::get($this->db);

        [$flashErrorsHtml, $override] = $this->consumeFailureFlash();

        $teamName = $this->commonRepository->getTeamnameFromUsername($username) ?? '';
        $teamid = $this->commonRepository->getTidFromTeamname($teamName) ?? 0;
        $team = Team::initialize($this->db, $teamid);

        \PageLayout\PageLayout::header();

        $responder = new \Api\Response\HtmlResponder();
        $responder->html('<h1 class="ibl-title">Depth Chart Entry</h1>');

        if ($flashErrorsHtml !== '') {
            $responder->html('<div role="alert" class="d-alert d-alert-error mb-4"><div class="[&_ul]:list-disc [&_ul]:pl-5">' . $flashErrorsHtml . '</div></div>');
        }

        $this->view->renderTeamLogo($teamid);
        $this->renderSavedDepthChartDropdown($teamid, $season);
        $this->view->renderHelpSection();

        $playersWithQuality = $this->buildPlayersWithQuality($this->repository->getPlayersOnTeam($teamid), $override);

        // Collect current roster PIDs for JS config
        $currentRosterPids = array_map(static fn(array $p): int => $p['pid'], $playersWithQuality);

        $this->renderPlayerForm($teamName, $teamid, $playersWithQuality);
        $this->renderRatingsTableAndScripts($responder, $teamid, $display, $split, $currentRosterPids);

        // NextSim position tables section
        $this->renderNextSimSection($teamid, $team, $season, $responder);

        \PageLayout\PageLayout::footer();
    }

    /**
     * @see DepthChartControllerInterface::getTableOutput()
     */
    public function getTableOutput(int $teamid, string $display, ?string $split = null): string
    {
        $season = $this->season ?? \Season\SharedSeason::get($this->db);
        $team = Team::initialize($this->db, $teamid);

        // Delegate roster + starters to TeamService (single source of truth)
        $rosterData = $this->teamTableService->getRosterAndStarters($teamid);

        $groups = $this->teamTableService->buildDropdownGroups($season);

        $activeValue = ($display === 'split' && $split !== null) ? 'split:' . $split : $display;
        $baseUrl = 'modules.php?name=DepthChartEntry';
        $apiUrl = 'modules.php?name=DepthChartEntry&op=tab-api&teamid=' . $teamid;
        $dropdown = new TableViewDropdown($groups, $activeValue, $baseUrl, $team->color1, $team->color2, $apiUrl);
        $tableHtml = $this->teamTableService->renderTableForDisplay($display, $rosterData['roster'], $team, null, $season, $rosterData['starterPids'], $split);

        return $dropdown->wrap($tableHtml);
    }

    /**
     * Read `display` from the request (default `ratings`) and run it through the
     * shared allow-list gate with the raw `split` value.
     *
     * @return array{string, ?string}
     */
    private function resolveDisplayAndSplitFromRequest(): array
    {
        $display = 'ratings';
        $rawDisplay = $this->request->request('display');
        if (is_string($rawDisplay)) {
            $display = $rawDisplay;
        }

        // Resolve the split parameter when display=split (shared allow-list gate)
        $splitRepo = new \Team\SplitStatsRepository($this->db);
        return $splitRepo->resolveDisplayAndSplit($display, $this->request->request('split'));
    }

    /**
     * Consume the PRG failure flash if present. Stashed by the submission
     * handler (`_ibl_depth_chart_flash`) on validation failure or empty
     * team name so the redirected GET can (1) surface validator errors
     * above the form and (2) re-populate fields from the user's submitted
     * POST rather than the DB — preserving in-flight edits.
     *
     * @return array{string, array<int, array{dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int}>}
     */
    private function consumeFailureFlash(): array
    {
        $flashErrorsHtml = '';
        $override = [];
        if (isset($_SESSION['_ibl_depth_chart_flash']) && is_array($_SESSION['_ibl_depth_chart_flash'])) {
            $flash = $_SESSION['_ibl_depth_chart_flash'];
            unset($_SESSION['_ibl_depth_chart_flash']);
            if (isset($flash['errors_html']) && is_string($flash['errors_html'])) {
                $flashErrorsHtml = $flash['errors_html'];
            }
            if (isset($flash['post_data']) && is_array($flash['post_data'])) {
                $override = $this->service->buildFormOverride($flash['post_data']);
            }
        }

        return [$flashErrorsHtml, $override];
    }

    private function renderSavedDepthChartDropdown(int $teamid, Season $season): void
    {
        // Render saved depth chart dropdown
        $savedDcService = new DepthChartSnapshotService($this->db);
        $dropdownOptions = $savedDcService->getDropdownOptions($teamid, $season);
        $currentLiveLabel = $savedDcService->buildCurrentLiveLabel($teamid, $season);
        $this->view->renderSavedDepthChartDropdown($dropdownOptions, $currentLiveLabel);
    }

    /**
     * Compute quality scores and apply any flash override so the form
     * re-renders with the user's last submitted values after a validation
     * failure, not the stale DB values.
     *
     * A traded player's row keeps his old team's dc_* values here on purpose.
     * The GM sees them before submitting, and the submit stamps dc_teamid.
     * Readers with no GM review step mask them through StaleDepthChartSql (backlog#2124).
     *
     * @param list<PlayerRow> $playersResult
     * @param array<int, array{dc_pg_depth: int, dc_sg_depth: int, dc_sf_depth: int, dc_pf_depth: int, dc_c_depth: int, dc_can_play_in_game: int, dc_minutes: int}> $override
     * @return list<PlayerRow>
     */
    private function buildPlayersWithQuality(array $playersResult, array $override): array
    {
        return array_map(
            function (array $player) use ($override): array {
                $player['quality_score'] = $this->service->computeQualityScore($player);
                $pid = $player['pid'];
                if (isset($override[$pid])) {
                    $player = array_merge($player, $override[$pid]);
                }
                return $player;
            },
            $playersResult
        );
    }

    /**
     * @param list<PlayerRow> $playersWithQuality
     */
    private function renderPlayerForm(string $teamName, int $teamid, array $playersWithQuality): void
    {
        $slotNames = \League\JsbConstants::PLAYER_POSITIONS;

        $this->view->renderLineupPreview();
        $this->view->renderFormHeader($teamName, $teamid, $slotNames);

        $depthCount = 1;
        foreach ($playersWithQuality as $player) {
            $this->view->renderPlayerRow($player, $depthCount);
            $depthCount++;
        }

        $this->view->renderFormFooter();
        $this->view->renderMobileView($playersWithQuality, $slotNames);
    }

    /**
     * @param list<int> $currentRosterPids
     */
    private function renderRatingsTableAndScripts(\Api\Response\HtmlResponder $responder, int $teamid, string $display, ?string $split, array $currentRosterPids): void
    {
        $responder->html('<div class="table-scroll-wrapper"><div class="table-scroll-container" tabindex="0" role="region" aria-label="Player ratings">');
        $responder->html($this->getTableOutput($teamid, $display, $split));
        $responder->html('</div></div>');

        // Output JS configuration for saved depth charts
        $jsConfig = json_encode([
            'teamId' => $teamid,
            'apiBaseUrl' => 'modules.php?name=DepthChartEntry&op=api',
            'currentRosterPids' => $currentRosterPids,
        ], JSON_THROW_ON_ERROR);
        $responder->html('<script>window.IBL_DEPTH_CHART_CONFIG = ' . $jsConfig . ';</script>');
        $responder->html('<script src="jslib/depth-chart-changes.js"></script>');
        $responder->html('<script src="jslib/depth-chart-lineup-preview.js"></script>');
        $responder->html('<script src="jslib/saved-depth-charts.js"></script>');
        $responder->html('<script src="jslib/depth-chart-mobile.js"></script>');
        $responder->html('<script src="jslib/contract-hint.js"></script>');
    }

    private function renderNextSimSection(int $teamid, Team $team, Season $season, \Api\Response\HtmlResponder $responder): void
    {
        // Load power rankings for SOS tier indicators
        $standingsRepo = new StandingsRepository($this->db);
        $allStreakData = $standingsRepo->getAllStreakData();
        /** @var array<int, float> $teamPowerRankings */
        $teamPowerRankings = [];
        foreach ($allStreakData as $rankedTeamid => $data) {
            $teamPowerRankings[$rankedTeamid] = (float) $data['ranking'];
        }

        $teamScheduleRepository = new TeamScheduleRepository($this->db);
        $nextSimService = new NextSimService($this->db, $teamScheduleRepository, $teamPowerRankings);
        $nextSimView = new NextSimView($season);

        $games = $nextSimService->getNextSimGames($teamid, $season);
        $userStarters = $nextSimService->getUserStartingLineup($team);

        $responder->html('<div class="next-sim-depth-chart-section">');
        $responder->html('<h2 class="ibl-title">Next Sim</h2>');

        if ($games === []) {
            $responder->html('<div class="next-sim-empty">No games projected next sim!</div>');
        } else {
            $responder->html($nextSimView->renderScheduleStrip($games));
            $responder->html('<div class="nextsim-tab-container">');
            $responder->html($nextSimView->renderTabbedPositionTable($games, 'PG', $team, $userStarters));
            $responder->html('</div>');
            $responder->html($nextSimView->renderColumnHighlightScript());
        }

        $responder->html('</div>');
    }

}
