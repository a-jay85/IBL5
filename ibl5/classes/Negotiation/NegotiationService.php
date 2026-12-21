<?php

declare(strict_types=1);

namespace Negotiation;

use Negotiation\Contracts\ExtensionContractDemandCalculatorInterface;
use Negotiation\Contracts\NegotiationRepositoryInterface;
use Negotiation\Contracts\NegotiationServiceInterface;
use Negotiation\Contracts\NegotiationValidatorInterface;
use Negotiation\Views\DemandsBreakdownView;
use Player\Player;
use Repositories\Contracts\TeamIdentityRepositoryInterface;

/**
 * @see NegotiationServiceInterface
 *
 * @phpstan-import-type TeamFactors from ExtensionContractDemandCalculatorInterface
 */
class NegotiationService implements NegotiationServiceInterface
{
    public function __construct(
        private readonly \mysqli $db,
        private readonly NegotiationRepositoryInterface $repository,
        private readonly NegotiationValidatorInterface $validator,
        private readonly ExtensionContractDemandCalculatorInterface $demandCalculator,
        private readonly TeamIdentityRepositoryInterface $teamRepo,
    ) {}
    
    public function processNegotiation(int $playerID, string $userTeamName, string $prefix, bool $bypassOwnership = false): string
    {
        try {
            $player = Player::withPlayerID($this->db, $playerID);
        } catch (\Exception|\TypeError $e) {
            return self::wrapInFormContainer(NegotiationOfferView::renderError('Player not found.'));
        }

        $output = NegotiationOfferView::renderHeader($player);

        if ($bypassOwnership) {
            $freeAgencyValidation = $this->validator->validateFreeAgencyNotActive();
            if (!$freeAgencyValidation->isValid()) {
                return self::wrapInFormContainer($output . NegotiationOfferView::renderError($freeAgencyValidation->getError() ?? ''));
            }
            $eligibilityValidation = $this->validator->validateRenegotiationEligibility($player);
            if (!$eligibilityValidation->isValid()) {
                return self::wrapInFormContainer($output . NegotiationOfferView::renderError($eligibilityValidation->getError() ?? ''));
            }
            $teamFactors = $this->getTeamFactors($player->getTeamName() ?? '', $player->getPosition() ?? '', $playerID);
            $breakdown = $this->demandCalculator->calculateDemandsWithBreakdown($player, $teamFactors);
            $output .= DemandsBreakdownView::render($breakdown);
            return self::wrapInFormContainer($output);
        }

        $terms = $this->resolveExtensionDemands($player, $userTeamName);
        if (!$terms['valid']) {
            return self::wrapInFormContainer($output . NegotiationOfferView::renderError($terms['error']));
        }
        $demands = $terms['demands'];
        $capSpace = $this->repository->getTeamCapSpaceNextSeason($userTeamName);
        $maxYearOneSalary = \League\ContractRules::getMaxContractSalary($player->getYearsOfExperience() ?? 0);

        // Trading card (mirrors PlayerPageController::renderPage assembly)
        $playerRepository = new \Player\PlayerRepository($this->db);
        $playerName = $player->getName() ?? '';
        $asg = $playerRepository->getAllStarGameCount($playerName);
        $threepointcontests = $playerRepository->getThreePointContestCount($playerName);
        $dunkcontests = $playerRepository->getDunkContestCount($playerName);
        $rooksoph = $playerRepository->getRookieSophChallengeCount($playerName);
        $playerStats = \Player\Stats\PlayerStats::withPlayerID($this->db, $playerID);
        $contractDisplay = implode('/', $player->getRemainingContractArray());
        $cardHtml = \Player\Views\PlayerTradingCardFlipView::render(
            $player,
            $playerStats,
            $playerID,
            $contractDisplay,
            $asg,
            $threepointcontests,
            $dunkcontests,
            $rooksoph,
            \Player\TeamColorSchemeResolver::forTeam($this->teamRepo, $player->getTeamid() ?? 0)
        );

        $output .= (new NegotiationOfferView())->renderNegotiationForm(
            $player,
            $demands,
            $capSpace,
            $maxYearOneSalary,
            $cardHtml
        );

        // Flip card script (must come after card HTML so elements exist for init).
        // Kept outside the form container, mirroring the rookieoption page assembly.
        return self::wrapInFormContainer($output)
            . \Player\Views\PlayerTradingCardFlipView::getFlipStyles()
            . '<script src="jslib/offer-salary-hints.js"></script>';
    }

    public function resolveExtensionDemands(Player $player, string $userTeamName): array
    {
        $freeAgencyCheck = $this->validator->validateFreeAgencyNotActive();
        if (!$freeAgencyCheck->isValid()) {
            return ['valid' => false, 'error' => $freeAgencyCheck->getError() ?? ''];
        }

        $eligibilityCheck = $this->validator->validateNegotiationEligibility($player, $userTeamName);
        if (!$eligibilityCheck->isValid()) {
            return ['valid' => false, 'error' => $eligibilityCheck->getError() ?? ''];
        }

        $teamFactors = $this->getTeamFactors($userTeamName, $player->getPosition() ?? '', $player->getPlayerID() ?? 0);

        return ['valid' => true, 'demands' => $this->demandCalculator->calculateDemands($player, $teamFactors)];
    }

    /**
     * Constrain page content width, mirroring the rookieoption page's .ibl-form-container wrapper.
     */
    private static function wrapInFormContainer(string $content): string
    {
        return '<div class="ibl-form-container">' . $content . '</div>';
    }
    
    /** @return TeamFactors */
    private function getTeamFactors(string $teamName, string $playerPosition, int $playerID): array
    {
        $teamData = $this->repository->getTeamPerformance($teamName);
        $moneyCommitted = $this->repository->getPositionSalaryCommitment($teamName, $playerPosition, $playerID);
        
        return [
            'wins' => $teamData['contract_wins'],
            'losses' => $teamData['contract_losses'],
            'tradition_wins' => $teamData['contract_avg_w'],
            'tradition_losses' => $teamData['contract_avg_l'],
            'money_committed_at_position' => $moneyCommitted
        ];
    }
    
}
