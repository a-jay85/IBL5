<?php

declare(strict_types=1);

namespace Module\Factories;

use Module\Contracts\ModuleFactoryInterface;
use Module\ModuleServices;

/**
 * Composition root for modules/Waivers/index.php.
 */
final class WaiversFactory implements ModuleFactoryInterface
{
    public function __construct(private readonly ModuleServices $services)
    {
    }

    public function controller(): \Waivers\WaiversController
    {
        $db = $this->services->db();
        $teamIdentityRepo = $this->services->teamIdentity();
        $leagueContext = $this->services->leagueContext();

        $repo = new \Waivers\WaiversRepository($db);
        $validator = new \Waivers\WaiversValidator();
        $newsService = new \Topics\News\NewsRepository($db, $leagueContext);
        $processor = new \Waivers\WaiversProcessor(
            $repo,
            $teamIdentityRepo,
            $this->services->playerLookup(),
            $validator,
            $newsService,
            $db,
            \Trading\TradeAutoRejectService::fromDb($db, $teamIdentityRepo)
        );
        $view = new \Waivers\WaiversView();
        $teamQueryRepo = new \Team\TeamQueryRepository($db, $leagueContext);
        $service = new \Waivers\WaiversService($teamIdentityRepo, $processor, $teamQueryRepo, $db);

        return new \Waivers\WaiversController(
            $service,
            $processor,
            $view,
            $teamIdentityRepo,
            $this->services->salaryCap(),
            $this->services->nukeCompat(),
            $db,
            $this->services->auth(),
            $this->services->request(),
            $leagueContext,
            teamQueryRepo: $teamQueryRepo
        );
    }
}
