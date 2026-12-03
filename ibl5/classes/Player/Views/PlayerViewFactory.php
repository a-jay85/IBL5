<?php

declare(strict_types=1);

namespace Player\Views;

use Player\PlayerPageType;
use Player\Contracts\PlayerRepositoryInterface;
use Player\Stats\Contracts\PlayerStatsRepositoryInterface;
use Player\Stats\Views\PlayerHeatAveragesView;
use Player\Stats\Views\PlayerHeatTotalsView;
use Player\Stats\Views\PlayerOlympicAveragesView;
use Player\Stats\Views\PlayerOlympicTotalsView;
use Player\Stats\Views\PlayerPlayoffAveragesView;
use Player\Stats\Views\PlayerPlayoffTotalsView;
use Player\Stats\Views\PlayerSeasonTableRenderer;
use Player\Stats\Views\PlayerRatingsAndSalaryView;
use Player\Stats\Views\PlayerRegularSeasonAveragesView;
use Player\Stats\Views\PlayerRegularSeasonTotalsView;
use Player\Stats\Views\PlayerSimStatsView;
use Player\Contracts\PlayerViewInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;

/**
 * PlayerViewFactory - Creates view instances with repository injection
 * 
 * Factory pattern for consistent view instantiation with dependencies.
 * Supports creation of all Player module views via createView() method
 * which accepts PlayerPageType constants.
 */
class PlayerViewFactory
{
    private PlayerRepositoryInterface $repository;
    private PlayerStatsRepositoryInterface $statsRepository;
    private TeamIdentityRepositoryInterface $commonRepository;
    private PlayerSeasonTableRenderer $seasonTableRenderer;

    public function __construct(
        PlayerRepositoryInterface $repository,
        PlayerStatsRepositoryInterface $statsRepository,
        TeamIdentityRepositoryInterface $commonRepository
    ) {
        $this->repository = $repository;
        $this->statsRepository = $statsRepository;
        $this->commonRepository = $commonRepository;
        $this->seasonTableRenderer = new PlayerSeasonTableRenderer();
    }

    /**
     * Create a view based on PlayerPageType constant
     * 
     * @param int|null $pageType One of the PlayerPageType constants
     * @return PlayerViewInterface|object The view instance
     */
    // @phpstan-ignore ibl.bareObjectType (returns one of 13 view classes with no shared supertype)
    public function createView(?int $pageType): object
    {
        return match ($pageType) {
            PlayerPageType::OVERVIEW => $this->createOverviewView(),
            PlayerPageType::AWARDS_AND_NEWS => $this->createAwardsAndNewsView(),
            PlayerPageType::ONE_ON_ONE => $this->createOneOnOneView(),
            PlayerPageType::REGULAR_SEASON_TOTALS => $this->createRegularSeasonTotalsView(),
            PlayerPageType::REGULAR_SEASON_AVERAGES => $this->createRegularSeasonAveragesView(),
            PlayerPageType::PLAYOFF_TOTALS => $this->createPlayoffTotalsView(),
            PlayerPageType::PLAYOFF_AVERAGES => $this->createPlayoffAveragesView(),
            PlayerPageType::HEAT_TOTALS => $this->createHeatTotalsView(),
            PlayerPageType::HEAT_AVERAGES => $this->createHeatAveragesView(),
            PlayerPageType::RATINGS_AND_SALARY => $this->createRatingsAndSalaryView(),
            PlayerPageType::SIM_STATS => $this->createSimStatsView(),
            PlayerPageType::OLYMPIC_TOTALS => $this->createOlympicTotalsView(),
            PlayerPageType::OLYMPIC_AVERAGES => $this->createOlympicAveragesView(),
            default => $this->createOverviewView(),
        };
    }

    /**
     * Create PlayerOverviewView instance
     */
    public function createOverviewView(): PlayerOverviewView
    {
        return new PlayerOverviewView($this->statsRepository, $this->commonRepository);
    }

    /**
     * Create PlayerSimStatsView instance
     */
    public function createSimStatsView(): PlayerSimStatsView
    {
        return new PlayerSimStatsView($this->statsRepository);
    }

    /**
     * Create PlayerRegularSeasonTotalsView instance
     */
    public function createRegularSeasonTotalsView(): PlayerRegularSeasonTotalsView
    {
        return new PlayerRegularSeasonTotalsView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerRegularSeasonAveragesView instance
     */
    public function createRegularSeasonAveragesView(): PlayerRegularSeasonAveragesView
    {
        return new PlayerRegularSeasonAveragesView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerPlayoffTotalsView instance
     */
    public function createPlayoffTotalsView(): PlayerPlayoffTotalsView
    {
        return new PlayerPlayoffTotalsView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerPlayoffAveragesView instance
     */
    public function createPlayoffAveragesView(): PlayerPlayoffAveragesView
    {
        return new PlayerPlayoffAveragesView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerHeatTotalsView instance
     */
    public function createHeatTotalsView(): PlayerHeatTotalsView
    {
        return new PlayerHeatTotalsView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerHeatAveragesView instance
     */
    public function createHeatAveragesView(): PlayerHeatAveragesView
    {
        return new PlayerHeatAveragesView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerOlympicTotalsView instance
     */
    public function createOlympicTotalsView(): PlayerOlympicTotalsView
    {
        return new PlayerOlympicTotalsView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerOlympicAveragesView instance
     */
    public function createOlympicAveragesView(): PlayerOlympicAveragesView
    {
        return new PlayerOlympicAveragesView($this->statsRepository, $this->seasonTableRenderer);
    }

    /**
     * Create PlayerRatingsAndSalaryView instance
     */
    public function createRatingsAndSalaryView(): PlayerRatingsAndSalaryView
    {
        return new PlayerRatingsAndSalaryView($this->statsRepository);
    }

    /**
     * Create PlayerAwardsAndNewsView instance
     */
    public function createAwardsAndNewsView(): PlayerAwardsAndNewsView
    {
        return new PlayerAwardsAndNewsView($this->repository);
    }

    /**
     * Create PlayerOneOnOneView instance
     */
    public function createOneOnOneView(): PlayerOneOnOneView
    {
        return new PlayerOneOnOneView($this->repository);
    }

}
