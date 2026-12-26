<?php

declare(strict_types=1);

require_once __DIR__ . '/vendor/autoload.php';

// In git worktrees, vendor/ is symlinked to the main repo. Prepend the worktree's
// classes/ directory so modified files are used at runtime.
if (is_link(__DIR__ . '/vendor')) {
    $worktreeClasses = realpath(__DIR__ . '/classes');
    if ($worktreeClasses !== false) {
        spl_autoload_register(static function (string $class) use ($worktreeClasses): void {
            $file = $worktreeClasses . '/' . str_replace('\\', '/', $class) . '.php';
            if (file_exists($file)) {
                require $file;
            }
        }, true, true);
    }
}

$app = \Bootstrap\ApiApplicationFactory::build(__DIR__);

// Register controller factory in the entry point (composition root)
$app->getContainer()->set('api.controllerFactory', static function (): \Closure {
    return static function (string $controllerClass): \Api\Contracts\ControllerInterface {
        /** @var \mysqli $db */
        $db = $GLOBALS['mysqli_db'];

        if ($controllerClass === \Api\Controller\HealthController::class) {
            return new \Api\Controller\HealthController(new \Api\Repository\HealthRepository($db));
        }

        // Group A — ApiGameRepository
        if (in_array($controllerClass, [
            \Api\Controller\GameBoxscoreController::class,
            \Api\Controller\GameDetailController::class,
            \Api\Controller\GameListController::class,
        ], true)) {
            return new $controllerClass(new \Api\Repository\ApiGameRepository($db));
        }

        if ($controllerClass === \Api\Controller\InjuriesController::class) {
            return new \Api\Controller\InjuriesController(new \Api\Repository\ApiInjuriesRepository($db));
        }
        if ($controllerClass === \Api\Controller\LeadersController::class) {
            return new \Api\Controller\LeadersController(new \Api\Repository\ApiLeadersRepository($db));
        }

        // Group A — ApiPlayerRepository
        if (in_array($controllerClass, [
            \Api\Controller\PlayerDetailController::class,
            \Api\Controller\PlayerExportController::class,
            \Api\Controller\PlayerListController::class,
            \Api\Controller\TeamRosterController::class,
        ], true)) {
            return new $controllerClass(new \Api\Repository\ApiPlayerRepository($db));
        }

        // Group A — ApiPlayerStatsRepository
        if (in_array($controllerClass, [
            \Api\Controller\PlayerHistoryController::class,
            \Api\Controller\PlayerStatsController::class,
        ], true)) {
            return new $controllerClass(new \Api\Repository\ApiPlayerStatsRepository($db));
        }

        if ($controllerClass === \Api\Controller\StandingsController::class) {
            return new \Api\Controller\StandingsController(new \Api\Repository\ApiStandingsRepository($db));
        }

        // Group A — ApiTeamRepository
        if (in_array($controllerClass, [
            \Api\Controller\TeamDetailController::class,
            \Api\Controller\TeamListController::class,
        ], true)) {
            return new $controllerClass(new \Api\Repository\ApiTeamRepository($db));
        }

        // Group B — SeasonController
        if ($controllerClass === \Api\Controller\SeasonController::class) {
            return new \Api\Controller\SeasonController(\Season\SharedSeason::get($db));
        }

        // Group C — TradeAcceptController
        if ($controllerClass === \Api\Controller\TradeAcceptController::class) {
            $commonRepo = new \Repositories\TeamIdentityRepository($db);
            $offerRepo = new \Trading\TradeOfferRepository($db);
            return new \Api\Controller\TradeAcceptController(
                $commonRepo,
                $offerRepo,
                new \Trading\TradeExecutionService(
                    $offerRepo,
                    new \Trading\TradeProcessor($db, $commonRepo),
                    new \Trading\TradeValidator($db),
                    new \Repositories\SalaryCapRepository($db),
                    $commonRepo,
                    new \Trading\TradeCashRepository($db),
                    \Season\SharedSeason::get($db),
                    \Trading\TradeAutoRejectService::fromDb($db, $commonRepo)
                ),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        // Group C — TradeDeclineController
        if ($controllerClass === \Api\Controller\TradeDeclineController::class) {
            $commonRepo = new \Repositories\TeamIdentityRepository($db);
            return new \Api\Controller\TradeDeclineController(
                $commonRepo,
                new \Trading\TradeOfferRepository($db),
                new \Api\Repository\ApiKeyRepository($db),
                \Trading\TradeAutoRejectService::fromDb($db, $commonRepo)
            );
        }

        if ($controllerClass === \Api\Controller\EnqueueController::class) {
            return new \Api\Controller\EnqueueController(
                new \BugPipeline\BugReportRepository($db),
                new \Repositories\TeamIdentityRepository($db),
                new \BugPipeline\AttachmentInputValidator(),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        if ($controllerClass === \Api\Controller\WakeController::class) {
            return new \Api\Controller\WakeController(
                new \BugPipeline\BugReportRepository($db),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        if ($controllerClass === \Api\Controller\SourceUpdatedController::class) {
            return new \Api\Controller\SourceUpdatedController(
                new \BugPipeline\BugReportRepository($db),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        if ($controllerClass === \Api\Controller\SourceDeletedController::class) {
            return new \Api\Controller\SourceDeletedController(
                new \BugPipeline\BugReportRepository($db),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        if ($controllerClass === \Api\Controller\SimRecapPublishClaimController::class) {
            return new \Api\Controller\SimRecapPublishClaimController(
                new \SimRecap\SimPublishProgressRepository($db),
                new \SimRecap\PublishScriptBuilder(
                    new \SimRecap\SimSummaryRepository($db),
                    new \SimRecap\SimRecapContextRepository($db),
                    new \SimRecap\MentionMapBuilder(new \Repositories\TeamIdentityRepository($db)),
                    new \Season\SeasonQueryRepository($db)
                ),
                new \Api\Repository\ApiKeyRepository($db),
                new \SimRecap\PostingSwitch(new \LeagueControlPanel\LeagueControlPanelRepository($db))
            );
        }

        if ($controllerClass === \Api\Controller\SimRecapPublishEnabledController::class) {
            return new \Api\Controller\SimRecapPublishEnabledController(
                new \SimRecap\PostingSwitch(new \LeagueControlPanel\LeagueControlPanelRepository($db)),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        if (in_array($controllerClass, [
            \Api\Controller\SimRecapPublishProgressController::class,
            \Api\Controller\SimRecapPublishFinishController::class,
        ], true)) {
            return new $controllerClass(
                new \SimRecap\SimPublishProgressRepository($db),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        $bugPipelineControllers = [
            \Api\Controller\ThreadReplyController::class,
            \Api\Controller\LastSeenController::class,
            \Api\Controller\PipelineStateController::class,
            \Api\Controller\ThreadByPrController::class,
        ];
        if (in_array($controllerClass, $bugPipelineControllers, true)) {
            return new $controllerClass(
                new \BugPipeline\BugReportRepository($db),
                new \Api\Repository\ApiKeyRepository($db)
            );
        }

        /** @var class-string<\Api\Contracts\ControllerInterface> $controllerClass */
        return new $controllerClass($db);
    };
});

$app->boot();
if ($app->isTerminated()) {
    exit;
}
