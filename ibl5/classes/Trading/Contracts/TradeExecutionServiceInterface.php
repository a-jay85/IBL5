<?php

declare(strict_types=1);

namespace Trading\Contracts;

/**
 * TradeExecutionServiceInterface - Policy/authz/validation layer for accepting trades
 *
 * Owns the atomic accept path: derives the set of party teams from an offer's
 * trade_info rows, enforces that the acting GM's team is a party (the authz/IDOR
 * gate), runs N-party cap + roster validation against each party's *resulting*
 * roster, and only then delegates the write to the low-level
 * {@see TradeProcessorInterface::processTrade()} executor. A dead offer is removed
 * through {@see TradeAutoRejectServiceInterface} and never reaches the executor.
 *
 * Works identically for 2-party and 3-party (N-party) trades.
 */
interface TradeExecutionServiceInterface
{
    public const OFFER_AUTO_REJECTED_ERROR = 'This trade offer was called off because part of it can no longer be sent.';

    /** A passing fault, such as a deadlock or a lost connection. The trade rolled back and the offer is still pending. */
    public const TRY_AGAIN_ERROR = 'The site had a temporary problem and could not finish this trade. Nothing in this offer moved between the teams, and the offer is still open. Please try again.';

    /**
     * Derive the distinct set of party team names for an offer.
     *
     * Union of every trade_info row's trade_from and trade_to, in first-seen
     * order. Reused by both the authz gate and the per-party validation.
     *
     * @param int $offerId Trade offer ID
     * @return list<string> Distinct party team names
     */
    public function deriveParties(int $offerId): array;

    /**
     * Authz / IDOR gate: is the acting GM's team a party to this offer?
     *
     * @param int $offerId Trade offer ID
     * @param string $actingTeam Team name resolved from the authenticated session (never POST)
     * @return bool True if $actingTeam is among the offer's parties
     */
    public function assertActingTeamIsParty(int $offerId, string $actingTeam): bool;

    /**
     * Run authz + N-party validation, then execute the trade atomically.
     *
     * Sequence: authz gate -> approval gate (only the team in the pending rows'
     * `approval` column may accept) -> reject a dead offer -> check the saved cash
     * against the per-season limits -> build per-party cap/roster deltas from the offer's
     * trade_info rows -> validate every party's resulting cap and roster -> on
     * success call processTrade() (which owns the write transaction). When a check
     * refuses, processTrade() is never entered. When processTrade() cannot move an
     * item, the offer is called off. A thrown fault keeps the offer and returns
     * TRY_AGAIN_ERROR.
     *
     * @param int $offerId Trade offer ID
     * @param string $actingTeam Team name resolved from the authenticated session
     * @return array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string}
     */
    public function validateAndExecute(int $offerId, string $actingTeam): array;

    /**
     * Run cash limit and N-party cap + roster validation, then execute the trade atomically.
     *
     * Does NO authorization. The caller must already have proved that the acting
     * user may accept this offer (TradeAcceptController does so by Discord ID).
     * Session-based callers use validateAndExecute() instead.
     *
     * A cash, cap or roster refusal returns `errors`; every other failure returns `error`.
     *
     * @param int $offerId Trade offer ID
     * @return array{success: bool, error?: string, errors?: list<string>, notice?: string, storytext?: string, storytitle?: string}
     */
    public function executeAuthorizedOffer(int $offerId): array;
}
