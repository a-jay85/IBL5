<?php

declare(strict_types=1);

namespace Trading;

use Trading\Contracts\TradeAutoRejectServiceInterface;
use Trading\Contracts\TradeExecutionServiceInterface;
use Trading\Contracts\TradeOfferRepositoryInterface;
use Trading\Contracts\TradeProcessorInterface;
use Trading\Contracts\TradeValidatorInterface;
use Trading\Contracts\TradeCashRepositoryInterface;
use Repositories\Contracts\SalaryCapRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;

/**
 * TradeExecutionService - Policy/authz/validation layer for accepting trades.
 *
 * The orchestrator that sits between the controller and the low-level
 * {@see TradeProcessor}. It owns the accept path's policy: who may execute an
 * offer (authz/IDOR gate) and whether the offer is legal for *every* party's
 * resulting roster (cash limits plus N-party cap + roster validation). The trade's writes stay in
 * TradeProcessor::processTrade(), which owns their transaction. A dead offer is
 * removed instead, through TradeAutoRejectServiceInterface.
 *
 * The `Trade*` prefix (not `Trading*`) is correct per Trading/README.md: this is
 * a single-trade-scoped domain object, not a module-level entry point.
 *
 * @phpstan-import-type TradeInfoRow from \Trading\Contracts\TradeOfferRepositoryInterface
 */
class TradeExecutionService implements TradeExecutionServiceInterface
{
    private const NOT_AUTHORIZED_ERROR = 'You are not authorized to act on this trade.';

    /** processTrade() could not move an item and rolled the whole trade back. */
    private const ITEM_ERRORS = [
        TradeProcessorInterface::ASSET_NOT_OWNED_ERROR,
        TradeProcessorInterface::DRAFT_PICK_UNAVAILABLE_ERROR,
        TradeProcessorInterface::CASH_NOT_RECORDED_ERROR,
        TradeProcessorInterface::ITEM_NOT_PROCESSED_ERROR,
    ];

    public function __construct(
        private readonly TradeOfferRepositoryInterface $offerRepository,
        private readonly TradeProcessorInterface $processor,
        private readonly TradeValidatorInterface $validator,
        private readonly SalaryCapRepositoryInterface $salaryCapRepository,
        private readonly TeamIdentityRepositoryInterface $teamIdentityRepository,
        private readonly TradeCashRepositoryInterface $cashRepository,
        private readonly Season $season,
        private readonly TradeAutoRejectServiceInterface $autoReject,
    ) {
    }

    /**
     * @see TradeExecutionServiceInterface::deriveParties()
     */
    public function deriveParties(int $offerId): array
    {
        $rows = $this->offerRepository->getTradesByOfferId($offerId);

        $parties = [];
        foreach ($rows as $row) {
            foreach ([$row['trade_from'], $row['trade_to']] as $team) {
                if (!in_array($team, $parties, true)) {
                    $parties[] = $team;
                }
            }
        }

        return $parties;
    }

    /**
     * @see TradeExecutionServiceInterface::assertActingTeamIsParty()
     */
    public function assertActingTeamIsParty(int $offerId, string $actingTeam): bool
    {
        if ($actingTeam === '') {
            return false;
        }

        return in_array($actingTeam, $this->deriveParties($offerId), true);
    }

    /**
     * @see TradeExecutionServiceInterface::validateAndExecute()
     */
    public function validateAndExecute(int $offerId, string $actingTeam): array
    {
        return $this->keepOfferOnFault($offerId, $actingTeam, fn (): array => $this->authorizeThenProcess($offerId, $actingTeam));
    }

    /**
     * @return array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string}
     */
    private function authorizeThenProcess(int $offerId, string $actingTeam): array
    {
        // Authz / IDOR gate FIRST — the acting GM's team must be a party.
        if (!$this->assertActingTeamIsParty($offerId, $actingTeam)) {
            // A swept offer has no rows, so a stale tab lands here. The note is keyed to the acting team.
            $error = $this->autoReject->hasNote($offerId, $actingTeam)
                ? self::OFFER_AUTO_REJECTED_ERROR
                : self::NOT_AUTHORIZED_ERROR;

            return ['success' => false, 'error' => $error];
        }

        $rows = $this->pendingRows($offerId);
        if ($rows === []) {
            return ['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR];
        }

        // Approval gate: only the team named in the pending rows' `approval` column
        // (the listening team) may accept. The offering GM is a party, so the party
        // gate above lets them through; this check refuses them.
        if (!$this->approvalAllowsActingTeam($rows, $actingTeam)) {
            return ['success' => false, 'error' => self::NOT_AUTHORIZED_ERROR];
        }

        return $this->validateThenProcess($offerId, $rows, $actingTeam);
    }

    /**
     * @see TradeExecutionServiceInterface::executeAuthorizedOffer()
     */
    public function executeAuthorizedOffer(int $offerId): array
    {
        $acceptingTeam = null;

        return $this->keepOfferOnFault($offerId, $acceptingTeam, function () use ($offerId, &$acceptingTeam): array {
            $rows = $this->pendingRows($offerId);
            if ($rows === []) {
                return ['success' => false, 'error' => TradeProcessorInterface::NO_TRADE_DATA_ERROR];
            }

            $acceptingTeam = $rows[0]['approval'];

            return $this->validateThenProcess($offerId, $rows, $acceptingTeam);
        });
    }

    /**
     * Completed rows are preserved for TRN export, so an unfiltered read is non-empty
     * for an already-accepted offer. Drop them to match processTrade()'s pending-only
     * lock query; otherwise cap/roster checks run against players who already moved.
     *
     * @return list<TradeInfoRow>
     */
    private function pendingRows(int $offerId): array
    {
        return array_values(array_filter(
            $this->offerRepository->getTradesByOfferId($offerId),
            static fn (array $row): bool => $row['approval'] !== 'completed'
        ));
    }

    /**
     * The only route to processTrade(): both accept entry points pass through here,
     * so neither can execute a trade that breaks a cash, cap or roster limit.
     *
     * processTrade() owns the trade's transaction. The auto-reject
     * calls and sweepAfterTrade() open their own, before and after it, never inside it.
     *
     * @param list<TradeInfoRow> $rows pending rows only, non-empty
     * @param string $acceptingTeam the team a cash error calls "your team"
     * @return array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string}
     */
    private function validateThenProcess(int $offerId, array $rows, string $acceptingTeam): array
    {
        // Before the cap check, so a dead offer is never reported as a cap problem.
        $reasons = $this->autoReject->rejectIfDead($offerId);
        if ($reasons !== null) {
            return $this->autoRejectedResult($reasons);
        }

        $capValidation = $this->validateParties($offerId, $rows, $acceptingTeam);
        if ($capValidation['valid'] !== true) {
            return ['success' => false, 'errors' => $capValidation['errors']];
        }

        $result = $this->processor->processTrade($offerId);

        if (in_array($result['error'] ?? null, self::ITEM_ERRORS, true)) {
            // The trade rolled back. Find the cause again with the offer locked.
            $reasons = $this->autoReject->rejectAfterFailedAccept($offerId);
            if ($reasons !== null) {
                return $this->autoRejectedResult($reasons);
            }

            // Nothing is wrong with the offer, or another request ended it first.
            return $this->pendingRows($offerId) === [] ? $this->offerGoneResult($offerId, $acceptingTeam) : $result;
        }

        if (($result['error'] ?? null) === TradeProcessorInterface::NO_TRADE_DATA_ERROR) {
            return $this->offerGoneResult($offerId, $acceptingTeam);
        }

        if ($result['success']) {
            $this->sweepAfterTrade();
        }

        return $result;
    }

    /**
     * @param list<string> $reasons
     * @return array{success: false, error: string, notice: string}
     */
    private function autoRejectedResult(array $reasons): array
    {
        return ['success' => false, 'error' => self::OFFER_AUTO_REJECTED_ERROR, 'notice' => TradeDiscordText::calledOff($reasons)];
    }

    /**
     * Another request accepted, declined or called off this offer first. The team's note tells which.
     *
     * @return array{success: false, error: string}
     */
    private function offerGoneResult(int $offerId, ?string $team): array
    {
        return [
            'success' => false,
            'error' => $team !== null && $this->autoReject->hasNote($offerId, $team)
                ? self::OFFER_AUTO_REJECTED_ERROR
                : TradeProcessorInterface::NO_TRADE_DATA_ERROR,
        ];
    }

    /**
     * A thrown fault says nothing about the offer itself, so it must never call the offer off.
     *
     * @param string|null $team The accepting team, once it is known
     * @param \Closure(): array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string} $accept
     * @return array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string}
     */
    private function keepOfferOnFault(int $offerId, ?string &$team, \Closure $accept): array
    {
        try {
            return $accept();
        } catch (\Throwable $e) {
            \Logging\LoggerFactory::getChannel('trade')->error('Trade accept failed on a fault', ['offer_id' => $offerId, 'exception' => $e]);
        }

        try {
            // The fault may have come after the offer ended, and then it is not open to try again.
            if ($this->pendingRows($offerId) === []) {
                return $this->offerGoneResult($offerId, $team);
            }
        } catch (\Throwable) {
            // The database is still down. The transaction rolled back with its connection.
        }

        return ['success' => false, 'error' => self::TRY_AGAIN_ERROR];
    }

    /**
     * Ends other offers that hold a player or pick this trade just moved. The
     * trade has committed, so a failed sweep must not report a failed trade.
     */
    private function sweepAfterTrade(): void
    {
        try {
            $this->autoReject->sweep();
        } catch (\Throwable $e) {
            \Logging\LoggerFactory::getChannel('trade')->error('Trade sweep after accepted trade failed', ['exception' => $e]);
        }
    }

    /**
     * TradeOffer writes the listening team into `approval` on every row, so the
     * acting team must equal that single value. An offer with 'test' on every row
     * is open to any party only when TestApproval honors it (E2E runs). Fails
     * closed: an empty value or mixed values refuse.
     *
     * @param list<TradeInfoRow> $rows pending rows only, non-empty
     */
    private function approvalAllowsActingTeam(array $rows, string $actingTeam): bool
    {
        $approvals = array_unique(array_map(
            static fn (array $row): string => $row['approval'],
            $rows
        ));

        return $approvals === [$actingTeam] || (count($approvals) === 1 && TestApproval::isHonored($approvals[0]));
    }

    /**
     * Refuse an offer that names an unknown team, then check its saved cash
     * amounts, build per-party cap + roster deltas from its trade_info rows and
     * run both N-party validators. Read-only.
     *
     * @param list<TradeInfoRow> $rows
     * @return array{valid: bool, errors: list<string>}
     */
    private function validateParties(int $offerId, array $rows, string $acceptingTeam): array
    {
        $parties = $this->deriveParties($offerId);

        // Offers store team names, so a team renamed while its offer is pending
        // matches no row. Refuse before the cap math: an unknown name has no
        // payroll or roster to check, and teamid 0 means free agents.
        $teamIds = [];
        $unknownTeamErrors = [];
        foreach ($parties as $party) {
            $teamId = $this->teamIdentityRepository->getTidFromTeamname($party);
            if ($teamId === null) {
                $unknownTeamErrors[] = 'This trade names a team that does not exist: "' . $party . '". The team may have been renamed after the offer was made.';
                continue;
            }
            $teamIds[$party] = $teamId;
        }
        if ($unknownTeamErrors !== []) {
            return ['valid' => false, 'errors' => $unknownTeamErrors];
        }

        // Player cap basis: during phases that advance contract years
        // (Playoffs/Draft/Free Agency) the current-season basis is
        // vw_current_salary.next_year_salary, otherwise current_salary — the SAME
        // basis the matching getTeam*Salary() call sums, so post = current - sent
        // + received stays internally consistent, and the SAME predicate
        // currentSeasonCashForLeg() uses. Both legs below MUST read this one local;
        // evaluating the predicate twice is how the two legs drift onto different
        // bases (the bug this fix closes).
        $useNextYearBasis = $this->season->advancesContractYears();
        $capSent = array_fill_keys($parties, 0);
        $capReceived = array_fill_keys($parties, 0);
        $playersSent = array_fill_keys($parties, 0);
        $playersReceived = array_fill_keys($parties, 0);

        foreach ($rows as $row) {
            $from = $row['trade_from'];
            $to = $row['trade_to'];

            if ($row['itemtype'] === TradeItemType::Player->value) {
                $pid = (int) $row['itemid'];
                $salary = $useNextYearBasis
                    ? $this->salaryCapRepository->getPlayerNextYearSalary($pid)
                    : $this->salaryCapRepository->getPlayerCurrentSalary($pid);
                $capSent[$from] += $salary;
                $capReceived[$to] += $salary;
                $playersSent[$from]++;
                $playersReceived[$to]++;
            } elseif ($row['itemtype'] === TradeItemType::Cash->value) {
                // League cap convention (mirrors TradeOffer::calculateSalaryCapData):
                // cash you SEND adds to your cap, cash you RECEIVE subtracts. Expressed
                // in the post = current - sent + received model that means the sender's
                // cap rises (capReceived) and the receiver's cap falls (capSent).
                $cash = $this->currentSeasonCashForLeg($offerId, $from);
                $capReceived[$from] += $cash;
                $capSent[$to] += $cash;
            }
            // Draft picks carry no salary-cap or roster-count impact.
        }

        $capDeltas = [];
        $rosterDeltas = [];
        foreach ($parties as $party) {
            $capDeltas[] = [
                'teamName' => $party,
                'currentSeasonCapTotal' => $useNextYearBasis
                    ? $this->salaryCapRepository->getTeamNextYearSalary($party)
                    : $this->salaryCapRepository->getTeamTotalSalary($party),
                'capSent' => $capSent[$party],
                'capReceived' => $capReceived[$party],
            ];
            $rosterDeltas[] = [
                'teamId' => $teamIds[$party],
                'teamName' => $party,
                'playersSent' => $playersSent[$party],
                'playersReceived' => $playersReceived[$party],
            ];
        }

        $capResult = $this->validator->validateSalaryCapsForParties($capDeltas);
        $rosterResult = $this->validator->validateRosterLimitsForParties($rosterDeltas);

        $errors = array_merge($this->cashAmountErrors($offerId, $rows, $acceptingTeam), $capResult->getErrorMessages(), $rosterResult->getErrorMessages());

        return ['valid' => $errors === [], 'errors' => $errors];
    }

    /**
     * Check the saved cash of every season against the same limits an offer meets when
     * it is made, because an offer saved before a limit existed can still be pending.
     *
     * @param list<TradeInfoRow> $rows
     * @return list<string>
     */
    private function cashAmountErrors(int $offerId, array $rows, string $acceptingTeam): array
    {
        $acceptingTeamCash = [];
        $otherTeamsCash = [];
        foreach ($rows as $row) {
            if ($row['itemtype'] !== TradeItemType::Cash->value) {
                continue;
            }
            $cashRow = $this->cashRepository->getCashTransactionByOffer($offerId, $row['trade_from']);
            foreach (['salary_yr1', 'salary_yr2', 'salary_yr3', 'salary_yr4', 'salary_yr5', 'salary_yr6'] as $column) {
                $amount = $cashRow[$column] ?? 0;
                if ($row['trade_from'] === $acceptingTeam) {
                    $acceptingTeamCash[] = $amount;
                } else {
                    $otherTeamsCash[] = $amount;
                }
            }
        }

        if ($acceptingTeamCash === [] && $otherTeamsCash === []) {
            return [];
        }

        return $this->validator->validateMinimumCashAmounts($acceptingTeamCash, $otherTeamsCash)->getErrors();
    }

    /**
     * Current-season cash amount for one (offer, sending team) cash leg.
     *
     * Mirrors the offer-time basis ({@see TradeValidator::getCurrentSeasonCashConsiderations()}):
     * during phases that advance contract years (Playoffs/Draft/Free Agency) the
     * current-season obligation is salary_yr2, otherwise salary_yr1. Without this
     * branch the accept-time cap check would disagree with the offer-time check for
     * any cash leg accepted during an offseason phase.
     */
    private function currentSeasonCashForLeg(int $offerId, string $sendingTeam): int
    {
        $cashRow = $this->cashRepository->getCashTransactionByOffer($offerId, $sendingTeam);
        if ($cashRow === null) {
            return 0;
        }

        $column = $this->season->advancesContractYears() ? 'salary_yr2' : 'salary_yr1';

        return (int) ($cashRow[$column] ?? 0);
    }
}
