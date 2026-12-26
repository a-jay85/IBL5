<?php

declare(strict_types=1);

namespace Waivers\Contracts;

/**
 * WaiversViewInterface - Contract for waiver wire UI rendering
 * 
 * Defines the presentation layer for waiver wire operations. Handles all
 * HTML rendering for the waiver wire forms, player selection dropdowns,
 * and status messages.
 * 
 * @package Waivers\Contracts
 */
interface WaiversViewInterface
{
    /**
     * Renders the waiver wire form
     *
     * Generates the complete waiver wire HTML form including team logo,
     * player selection dropdown, roster status, and submit button.
     * Uses PRG pattern: result/error parameters come from GET query params
     * after a redirect.
     *
     * @param string $teamName Team name for display and form submission
     * @param int $teamid Team ID for logo display
     * @param string $action Action type ('add' or 'waive')
     * @param array<int, array{playerID: int, playerName: string, contract: string}> $players Plain option data for the dropdown
     *   Each element is rendered through buildPlayerOption()
     * @param int $openRosterSpots Number of open roster spots (0-15)
     * @param int $healthyOpenRosterSpots Number of healthy open roster spots (0-15)
     * @param ?string $result PRG result key (e.g. 'player_added', 'player_dropped')
     * @param ?string $error PRG error message to display
     * @return string Complete HTML form string
     *
     * **HTML Structure:**
     * - Result/error banner (if applicable) via ibl-alert
     * - Team logo image
     * - Roster status header in ibl-card
     * - Player selection dropdown with ibl-select
     * - Hidden form fields (team name, action, roster counts)
     * - Submit button with double-click prevention
     *
     * **Security:**
     * - All output is HTML-escaped using HtmlSanitizer::safeHtmlOutput()
     * - Uses output buffering pattern for clean HTML
     */
    public function renderWaiverForm(
        string $teamName,
        int $teamid,
        string $action,
        array $players,
        int $openRosterSpots,
        int $healthyOpenRosterSpots,
        ?string $result = null,
        ?string $error = null
    ): string;

    /**
     * Builds player option HTML for dropdown selection
     * 
     * Creates a single <option> element for the player selection dropdown.
     * Used for both roster players (drop action) and waiver pool players (add action).
     * 
     * @param int $playerID Player ID for form value
     * @param string $playerName Player display name
     * @param string $contract Contract display string (from WaiversProcessor)
     * @return string HTML <option> element string
     * 
     * **Output Format:**
     * - `<option value="123">John Smith 500 450 400</option>`
     * 
     * **Security:**
     * - All text content is HTML-escaped
     * - Player ID is used as-is (integer)
     */
    public function buildPlayerOption(
        int $playerID,
        string $playerName,
        string $contract
    ): string;

    /**
     * Renders the waivers closed message
     * 
     * Displays a message indicating that waiver wire transactions are not
     * currently allowed based on the season phase.
     * 
     * @return string HTML message string
     */
    public function renderWaiversClosed(): string;

    /**
     * Renders the page shown in Olympics context, where waivers do not exist
     *
     * Takes no arguments, so no request value reaches the output.
     *
     * @return string HTML with the refusal banner and no form
     */
    public function renderOlympicsRefusal(): string;
}
