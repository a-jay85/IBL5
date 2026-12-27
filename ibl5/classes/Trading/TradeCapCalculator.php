<?php

declare(strict_types=1);

namespace Trading;

use Repositories\Contracts\SalaryCapRepositoryInterface;
use Trading\Contracts\TradeCapCalculatorInterface;
use Season\Season;

/**
 * TradeCapCalculator - Salary-cap arithmetic for trade offers
 *
 * Holds the cap math extracted from {@see TradeOffer::calculateSalaryCapData()},
 * following the established
 * calculator-collaborator pattern of {@see \Team\TeamCapCalculator} and
 * {@see \FreeAgency\FreeAgencyCapCalculator} (ADR-0028).
 *
 * @phpstan-import-type TradeFormData from TradeCapCalculatorInterface
 *
 * @see TradeCapCalculatorInterface
 */
class TradeCapCalculator implements TradeCapCalculatorInterface
{
    public function __construct(
        private readonly SalaryCapRepositoryInterface $salaryCapRepository,
        private readonly Season $season,
        private readonly TradeValidator $validator,
    ) {
    }

    /**
     * @see TradeCapCalculatorInterface::calculateSalaryCapData()
     *
     * @param TradeFormData $tradeData
     * @return array{userCurrentSeasonCapTotal: int, partnerCurrentSeasonCapTotal: int, userCapSentToPartner: int, partnerCapSentToUser: int}
     */
    public function calculateSalaryCapData(array $tradeData): array
    {
        // Salaries come from the database, on the same basis Accept uses in
        // TradeExecutionService. The posted contract fields are browser input and are ignored.
        // vw_current_salary already includes the team's stored cash rows, so they are not added again.
        $useNextYearBasis = $this->season->advancesContractYears();
        $userCurrentSeasonCapTotal = $this->teamSalary($tradeData['offeringTeam'], $useNextYearBasis);
        $partnerCurrentSeasonCapTotal = $this->teamSalary($tradeData['listeningTeam'], $useNextYearBasis);
        $userCapSentToPartner = 0;
        $partnerCapSentToUser = 0;

        // Walk the posted rows, so a huge posted counter cannot drive extra salary lookups.
        // A player listed twice on one side is counted once, so repeats cannot lower a total.
        $counted = [];
        foreach ($tradeData['check'] as $row => $state) {
            if ($state !== 'on' || $row < 0) {
                continue;
            }
            if (TradeItemType::tryFrom($tradeData['type'][$row] ?? '0') !== TradeItemType::Player) {
                continue;
            }
            $isOfferingSide = $row < $tradeData['switchCounter'];
            if (!$isOfferingSide && $row >= $tradeData['fieldsCounter']) {
                continue;
            }
            $playerId = (int) ($tradeData['index'][$row] ?? '0');
            $key = ($isOfferingSide ? 'offering' : 'listening') . ':' . $playerId;
            if (isset($counted[$key])) {
                continue;
            }
            $counted[$key] = true;
            $salary = $this->playerSalary($playerId, $useNextYearBasis);
            if ($isOfferingSide) {
                $userCapSentToPartner += $salary;
            } else {
                $partnerCapSentToUser += $salary;
            }
        }

        // Add new cash considerations from this trade offer
        $cashConsiderations = $this->validator->getCurrentSeasonCashConsiderations(
            $tradeData['userSendsCash'],
            $tradeData['partnerSendsCash']
        );

        $userCurrentSeasonCapTotal += $cashConsiderations['cashSentToThem'];
        $userCurrentSeasonCapTotal -= $cashConsiderations['cashSentToMe'];
        $partnerCurrentSeasonCapTotal += $cashConsiderations['cashSentToMe'];
        $partnerCurrentSeasonCapTotal -= $cashConsiderations['cashSentToThem'];

        // Self-trade: both sides are the same team, so no players actually move.
        // Zero out sent/received to avoid double-counting.
        if ($tradeData['offeringTeam'] === $tradeData['listeningTeam']) {
            $userCapSentToPartner = 0;
            $partnerCapSentToUser = 0;
        }

        return [
            'userCurrentSeasonCapTotal' => $userCurrentSeasonCapTotal,
            'partnerCurrentSeasonCapTotal' => $partnerCurrentSeasonCapTotal,
            'userCapSentToPartner' => $userCapSentToPartner,
            'partnerCapSentToUser' => $partnerCapSentToUser
        ];
    }

    private function teamSalary(string $teamName, bool $useNextYearBasis): int
    {
        return $useNextYearBasis
            ? $this->salaryCapRepository->getTeamNextYearSalary($teamName)
            : $this->salaryCapRepository->getTeamTotalSalary($teamName);
    }

    private function playerSalary(int $playerId, bool $useNextYearBasis): int
    {
        return $useNextYearBasis
            ? $this->salaryCapRepository->getPlayerNextYearSalary($playerId)
            : $this->salaryCapRepository->getPlayerCurrentSalary($playerId);
    }
}
