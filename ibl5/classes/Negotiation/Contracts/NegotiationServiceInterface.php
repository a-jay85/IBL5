<?php

declare(strict_types=1);

namespace Negotiation\Contracts;

/**
 * NegotiationServiceInterface — Contract for the contract-negotiation workflow.
 *
 * Renders the negotiation offer flow for a player: header, free-agency and
 * eligibility validation, demand calculation, and the negotiation form (or a
 * renegotiation demands breakdown when ownership is bypassed).
 *
 * @package Negotiation\Contracts
 *
 * @phpstan-import-type DemandResult from ExtensionContractDemandCalculatorInterface
 */
interface NegotiationServiceInterface
{
    /**
     * Builds the full negotiation offer output for a player as rendered HTML.
     *
     * All failure paths (player not found, free agency active, ineligible) are
     * caught internally and returned as rendered error views — this method does
     * not throw.
     *
     * @param int    $playerID        Player ID to negotiate with (positive integer)
     * @param string $userTeamName    Name of the negotiating team
     * @param string $prefix          Form action/route prefix used by the rendered form
     * @param bool   $bypassOwnership When true, runs the renegotiation path
     *                                (skips ownership check, renders demands breakdown)
     * @return string Rendered HTML: header plus either an error view, the
     *                negotiation form, or the renegotiation demands breakdown
     */
    public function processNegotiation(int $playerID, string $userTeamName, string $prefix, bool $bypassOwnership = false): string;

    /**
     * Run the negotiate page's eligibility checks for $userTeamName and compute the
     * player's extension demands. The negotiate page and the extension submit both call this.
     *
     * @return array{valid: true, demands: DemandResult}|array{valid: false, error: string}
     */
    public function resolveExtensionDemands(\Player\Player $player, string $userTeamName): array;
}
