<?php

declare(strict_types=1);

namespace Trading\Contracts;
use Season\Season;


/**
 * Interface for rendering Trading module pages
 *
 * Pure renderer that receives pre-computed data from TradingService.
 * All methods return HTML strings via output buffering.
 *
 * @phpstan-import-type TradeNote from \Trading\Contracts\TradeNoteRepositoryInterface
 */
interface TradingViewInterface
{
    /**
     * Render the two-team trade offer form
     *
     * Displays both teams' rosters with checkboxes, cap totals,
     * cash exchange inputs, and submit button.
     *
     * @param array<string, mixed> $pageData Pre-computed data from TradingService::getTradeOfferPageData()
     * @return string Complete HTML for trade offer form
     */
    public function renderTradeOfferForm(array $pageData): string;

    /**
     * Render the trade review page with pending offers
     *
     * Displays pending trade offer cards with item details and
     * accept/reject buttons, plus team selection links and waivers links.
     *
     * @param array<string, mixed> $pageData Pre-computed data from TradingService::getTradeReviewPageData()
     * @return string Complete HTML for trade review page
     */
    public function renderTradeReview(array $pageData): string;

    /**
     * Render the "trades not allowed" message
     *
     * The GM's auto-reject notes and the result alert show above the message.
     *
     * @param Season $season Season object for checking waiver status
     * @param array<int, TradeNote> $tradeNotes Keyed by trade offer ID
     * @param string|null $result Alert code from the URL
     * @param string|null $error Error text from the URL
     * @return string HTML message about trading being closed
     */
    public function renderTradesClosed(Season $season, array $tradeNotes = [], ?string $result = null, ?string $error = null): string;

    /**
     * Render team selection links for trading partner selection
     *
     * @param list<array{name: string, city: string, fullName: string, teamid: int, color1: string, color2: string, mobileOrder: int}> $teams Conference-split, sorted, interleaved team data from TradingService::buildTeamList()
     * @return string HTML table of team links
     */
    public function renderTeamSelectionLinks(array $teams): string;
}
