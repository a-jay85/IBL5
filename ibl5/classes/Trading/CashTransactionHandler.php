<?php

declare(strict_types=1);

namespace Trading;

use Trading\Contracts\CashTransactionHandlerInterface;
use Trading\Contracts\BuyoutLedgerRepositoryInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;

/**
 * CashTransactionHandler - Handles cash considerations in trades
 *
 * Manages the creation of cash entries in trades, inserting paired
 * positive/negative records into `ibl_cash_considerations`.
 *
 * @see CashTransactionHandlerInterface
 */
class CashTransactionHandler implements CashTransactionHandlerInterface
{
    protected \mysqli $db;
    protected BuyoutLedgerRepositoryInterface $cashConsiderationRepository;
    protected TradeCashRepositoryInterface $cashRepository;
    protected TeamIdentityRepositoryInterface $commonRepository;

    public function __construct(
        \mysqli $db,
        TeamIdentityRepositoryInterface $commonRepository,
        ?BuyoutLedgerRepositoryInterface $cashConsiderationRepository = null,
        ?TradeCashRepositoryInterface $cashRepository = null
    ) {
        $this->db = $db;
        $this->commonRepository = $commonRepository;
        $this->cashConsiderationRepository = $cashConsiderationRepository ?? new BuyoutLedgerRepository($db);
        $this->cashRepository = $cashRepository ?? new TradeCashRepository($db);
    }

    /**
     * @see CashTransactionHandlerInterface::calculateContractTotalYears()
     */
    public function calculateContractTotalYears(array $cashYear): int
    {
        if ((int) ($cashYear[6] ?? 0) !== 0) {
            return 6;
        } elseif ((int) ($cashYear[5] ?? 0) !== 0) {
            return 5;
        } elseif ((int) ($cashYear[4] ?? 0) !== 0) {
            return 4;
        } elseif ((int) ($cashYear[3] ?? 0) !== 0) {
            return 3;
        } elseif ((int) ($cashYear[2] ?? 0) !== 0) {
            return 2;
        } else {
            return 1;
        }
    }

    /**
     * @see CashTransactionHandlerInterface::formatCashTradeText()
     */
    public static function formatCashTradeText(array $cashYear, string $from, string $to, int $seasonEndingYear): string
    {
        $lines = '';
        for ($y = 1; $y <= 6; $y++) {
            $amount = (int) ($cashYear[$y] ?? 0);
            if ($amount === 0) {
                continue;
            }
            $startYear = $seasonEndingYear - 2 + $y;
            $endYear = $seasonEndingYear - 1 + $y;
            $lines .= "The {$from} send {$amount} in cash to the {$to} for {$startYear}-{$endYear}.<br>";
        }
        return $lines;
    }

    /**
     * @see CashTransactionHandlerInterface::createCashTransaction()
     */
    public function createCashTransaction(string $offeringTeamName, string $listeningTeamName, array $cashYear, int $seasonEndingYear, ?int $tradeOfferId = null): array
    {
        $offeringTeamId = $this->requireTeamId($offeringTeamName);
        $listeningTeamId = $this->requireTeamId($listeningTeamName);

        $salaryYr1 = (int) ($cashYear[1] ?? 0);
        $salaryYr2 = (int) ($cashYear[2] ?? 0);
        $salaryYr3 = (int) ($cashYear[3] ?? 0);
        $salaryYr4 = (int) ($cashYear[4] ?? 0);
        $salaryYr5 = (int) ($cashYear[5] ?? 0);
        $salaryYr6 = (int) ($cashYear[6] ?? 0);

        $contractCurrentYear = 1;
        $contractTotalYears = $this->calculateContractTotalYears($cashYear);

        // Insert positive cash row (sending team's cap hit)
        $affectedRowsPositive = $this->cashConsiderationRepository->insertCashConsideration([
            'teamid' => $offeringTeamId,
            'type' => 'cash',
            'label' => "Cash to $listeningTeamName",
            'counterparty_teamid' => $listeningTeamId,
            'trade_offer_id' => $tradeOfferId,
            'cy' => $contractCurrentYear,
            'cyt' => $contractTotalYears,
            'salary_yr1' => $salaryYr1,
            'salary_yr2' => $salaryYr2,
            'salary_yr3' => $salaryYr3,
            'salary_yr4' => $salaryYr4,
            'salary_yr5' => $salaryYr5,
            'salary_yr6' => $salaryYr6,
        ]);

        if ($affectedRowsPositive <= 0) {
            throw new \RuntimeException("Cash trade stopped: no ledger row was written for {$offeringTeamName}.");
        }

        // Insert negative cash row (receiving team's cap relief)
        $affectedRowsNegative = $this->cashConsiderationRepository->insertCashConsideration([
            'teamid' => $listeningTeamId,
            'type' => 'cash',
            'label' => "Cash from $offeringTeamName",
            'counterparty_teamid' => $offeringTeamId,
            'trade_offer_id' => $tradeOfferId,
            'cy' => $contractCurrentYear,
            'cyt' => $contractTotalYears,
            'salary_yr1' => -$salaryYr1,
            'salary_yr2' => -$salaryYr2,
            'salary_yr3' => -$salaryYr3,
            'salary_yr4' => -$salaryYr4,
            'salary_yr5' => -$salaryYr5,
            'salary_yr6' => -$salaryYr6,
        ]);

        if ($affectedRowsNegative <= 0) {
            throw new \RuntimeException("Cash trade stopped: no ledger row was written for {$listeningTeamName}.");
        }

        $tradeLine = self::formatCashTradeText($cashYear, $offeringTeamName, $listeningTeamName, $seasonEndingYear);

        return [
            'success' => true,
            'tradeLine' => $tradeLine
        ];
    }

    /**
     * @throws \RuntimeException when no team has this name
     */
    private function requireTeamId(string $teamName): int
    {
        $teamId = $this->commonRepository->getTidFromTeamname($teamName);
        if ($teamId === null) {
            throw new \RuntimeException("Cash trade stopped: no team named '{$teamName}'.");
        }

        return $teamId;
    }

    /**
     * @see CashTransactionHandlerInterface::insertCashTradeData()
     */
    public function insertCashTradeData(int $tradeOfferId, string $offeringTeamName, string $listeningTeamName, array $cashAmounts): bool
    {
        $salaryYr1 = (int) ($cashAmounts[1] ?? 0);
        $salaryYr2 = (int) ($cashAmounts[2] ?? 0);
        $salaryYr3 = (int) ($cashAmounts[3] ?? 0);
        $salaryYr4 = (int) ($cashAmounts[4] ?? 0);
        $salaryYr5 = (int) ($cashAmounts[5] ?? 0);
        $salaryYr6 = (int) ($cashAmounts[6] ?? 0);

        $affectedRows = $this->cashRepository->insertCashTradeOffer(
            $tradeOfferId,
            $offeringTeamName,
            $listeningTeamName,
            $salaryYr1,
            $salaryYr2,
            $salaryYr3,
            $salaryYr4,
            $salaryYr5,
            $salaryYr6
        );

        return $affectedRows > 0;
    }

    /**
     * @see CashTransactionHandlerInterface::hasCashInTrade()
     */
    public function hasCashInTrade(array $cashAmounts): bool
    {
        for ($savedYear = 1; $savedYear <= 6; $savedYear++) {
            if ((int) ($cashAmounts[$savedYear] ?? 0) !== 0) {
                return true;
            }
        }
        return false;
    }
}
