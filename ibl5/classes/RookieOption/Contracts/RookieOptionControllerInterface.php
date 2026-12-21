<?php

declare(strict_types=1);

namespace RookieOption\Contracts;

/**
 * RookieOptionControllerInterface - Contract for rookie option controller operations
 *
 * Defines the main entry point for processing rookie option exercises.
 * Handles the complete workflow including validation, database updates,
 * notifications, and news story creation.
 *
 * @package RookieOption\Contracts
 */
interface RookieOptionControllerInterface
{
    /**
     * Main entry point for processing rookie option exercise
     *
     * Processes a team's request to exercise a rookie option on one of their players.
     * Validates eligibility, updates contract, sends notifications, and creates news.
     *
     * @param string $teamName Team name exercising the option
     * @param int $playerID Player ID of the rookie
     * @param string|null $sessionTeam Team name resolved from the logged-in user's session
     *                                 (TeamIdentityRepositoryInterface::getTeamnameFromUsername()); null when unresolved
     * @return array{success: bool, type: string, message: string, playerID: int, teamid?: int, emailSuccess?: bool}
     *
     * **Validation:**
     * - Ownership: $sessionTeam must be non-null, must not be League::FREE_AGENTS_TEAM_NAME,
     *   and must equal $teamName; otherwise type=ownership_error, no DB access
     * - $teamName and $playerID must be non-empty/non-zero; otherwise
     *   type=validation_error "Invalid request. Missing required parameters.", no DB access
     * - Player must be on the session team
     * - Player must pass canRookieOption() check and have a non-zero final-year salary
     * - Player must be a first or second round draft pick
     *
     * **Processing Steps:**
     * 1. Load player from database
     * 2. Verify the player is on the session team and eligible (RookieOptionValidator)
     *    The option amount is computed on the server; no posted amount is read.
     * 3. Update player's contract (salary_yr3 or salary_yr4 depending on draft round)
     * 4. Send Discord notification to #rookie-options
     * 5. Send email notification to commissioner
     * 6. Create news story if email succeeded
     * 7. Return result array for PRG redirect
     *
     * **Return Values:**
     * - success=true: Option exercised, includes teamid and emailSuccess
     * - success=false: Validation or database error, includes error message
     */
    public function processRookieOption(string $teamName, int $playerID, ?string $sessionTeam): array;

    /**
     * Run the rookie-option POST gates in order and return the PRG target.
     *
     * Gate order (do not reorder): $isUser -> $csrfValid -> $resolveUsername
     * -> session-team lookup -> processRookieOption(). A failing gate never
     * invokes a later one.
     *
     * @param \Closure(): bool $isUser Auth gate (is_user)
     * @param \Closure(): bool $csrfValid CSRF gate (CsrfGuard 'rookie_option')
     * @param \Closure(): string $resolveUsername cookiedecode() + current username
     * @param array<array-key, mixed> $post Raw POST body
     * @return string|null Redirect URL, or null when the caller must render loginbox()
     */
    public function handleSubmission(\Closure $isUser, \Closure $csrfValid, \Closure $resolveUsername, array $post): ?string;
}
