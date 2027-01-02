<?php

declare(strict_types=1);

namespace Module\Factories;

use Module\Contracts\ModuleFactoryInterface;
use Module\ModuleServices;

/**
 * Composition root for modules/Trading/index.php.
 *
 * maketradeoffer.php, accepttradeoffer.php and rejecttradeoffer.php call iblOnlyGuard() and controller().
 * dismisstradenote.php calls controller().
 */
final class TradingFactory implements ModuleFactoryInterface
{
    public function __construct(private readonly ModuleServices $services)
    {
    }

    /** Built apart from controller() so a refused request constructs no trade objects. */
    public function iblOnlyGuard(): \League\IblOnlyActionGuard
    {
        return new \League\IblOnlyActionGuard($this->services->leagueContext());
    }

    public function controller(): \Trading\TradingController
    {
        $db = $this->services->db();
        $teamIdentityRepo = $this->services->teamIdentity();
        $offerRepo = new \Trading\TradeOfferRepository($db);
        $assetRepo = new \Trading\TradeAssetRepository($db);
        $formRepo = new \Trading\TradeFormRepository($db);
        $cashRepo = new \Trading\TradeCashRepository($db);
        $offerGrouper = new \Trading\TradeOfferGrouper($assetRepo, $cashRepo);
        $futureSalaryCalc = new \Trading\FutureSalaryCalculator();
        $service = new \Trading\TradingService($offerRepo, $formRepo, $teamIdentityRepo, $db, $offerGrouper, $futureSalaryCalc);
        $processor = new \Trading\TradeProcessor($db, $teamIdentityRepo, $offerRepo, $assetRepo);
        $salaryCapRepo = $this->services->salaryCap();
        $tradeOffer = new \Trading\TradeOffer($db, $teamIdentityRepo, salaryCapRepository: $salaryCapRepo);
        $view = new \Trading\TradingView();
        $nukeCompat = $this->services->nukeCompat();
        $validator = new \Trading\TradeValidator($db);
        $season = $this->services->season();
        $executionService = new \Trading\TradeExecutionService(
            $offerRepo,
            $processor,
            $validator,
            $salaryCapRepo,
            $teamIdentityRepo,
            $cashRepo,
            $season,
            \Trading\TradeAutoRejectService::fromDb($db, $teamIdentityRepo)
        );

        return new \Trading\TradingController(
            $service,
            $offerRepo,
            $tradeOffer,
            $view,
            $teamIdentityRepo,
            $nukeCompat,
            $db,
            $executionService,
            $this->services->auth()
        );
    }
}
