<?php

declare(strict_types=1);

namespace Module\Factories;

use Module\Contracts\ModuleFactoryInterface;
use Module\ModuleServices;

/**
 * Composition root for modules/Player/index.php.
 *
 * index.php keeps the closures that RookieOptionController takes on
 * handleSubmission(), so the auth and CSRF checks stay at the boundary.
 * articles.php and extension.php compose through newsRepository() and extensionController().
 */
final class PlayerFactory implements ModuleFactoryInterface
{
    public function __construct(private readonly ModuleServices $services)
    {
    }

    public function actionController(): \Player\PlayerActionController
    {
        return new \Player\PlayerActionController(
            $this->services->db(),
            $this->services->teamIdentity(),
            $this->services->salaryCap()
        );
    }

    public function rookieOptionController(): \RookieOption\RookieOptionController
    {
        $db = $this->services->db();

        return new \RookieOption\RookieOptionController(
            $db,
            $this->services->teamIdentity(),
            new \RookieOption\RookieOptionRepository($db, $this->services->leagueContext()),
            new \Topics\News\NewsRepository($db, $this->services->leagueContext()),
            leagueContext: $this->services->leagueContext()
        );
    }

    public function pageController(): \Player\PlayerPageController
    {
        $db = $this->services->db();
        $commonRepo = $this->services->teamIdentity();

        return new \Player\PlayerPageController(
            $db,
            $commonRepo,
            new \Player\PlayerPageService(),
            $this->services->request()
        );
    }

    public function newsRepository(): \Topics\News\NewsRepository
    {
        return new \Topics\News\NewsRepository($this->services->db());
    }

    public function extensionController(string $serverName): \Extension\ExtensionController
    {
        return new \Extension\ExtensionController(
            $this->services->teamIdentity(),
            new \Extension\ExtensionService($this->services->db(), $serverName, negotiationService: $this->negotiationService()),
            leagueContext: $this->services->leagueContext(),
        );
    }

    /** Same wiring as PlayerActionController::renderNegotiation(). */
    private function negotiationService(): \Negotiation\NegotiationService
    {
        $db = $this->services->db();

        return new \Negotiation\NegotiationService(
            $db,
            new \Negotiation\NegotiationRepository($db, $this->services->salaryCap()),
            new \Negotiation\NegotiationValidator($db),
            new \Negotiation\ExtensionContractDemandCalculator($db, $this->services->salaryCap()),
            $this->services->teamIdentity(),
        );
    }
}
