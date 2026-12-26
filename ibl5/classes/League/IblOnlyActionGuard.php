<?php

declare(strict_types=1);

namespace League;

/**
 * Refuses pages and actions that only make sense in the IBL.
 *
 * Trade tables and ibl_fa_offers have no Olympics copy, so an Olympics
 * request would change IBL rows (a-jay85/IBL5-backlog#2713).
 */
class IblOnlyActionGuard
{
    public const REFUSAL_TEXT = 'Free agency and trades are only available in the IBL. You are viewing the Olympics, so nothing was changed. Switch to the IBL and try again.';

    private LeagueContext $leagueContext;

    public function __construct(?LeagueContext $leagueContext = null)
    {
        $this->leagueContext = $leagueContext ?? new LeagueContext();
    }

    public function isRefused(): bool
    {
        return $this->leagueContext->isOlympics();
    }

    public function refusalHtml(): string
    {
        return '<div class="ibl-alert ibl-alert--warning" role="status">' . self::REFUSAL_TEXT . '</div>';
    }

    /** Full site page, for routes served by modules.php. */
    public function renderPage(): void
    {
        \PageLayout\PageLayout::header();
        $this->renderNotice();
        \PageLayout\PageLayout::footer();
    }

    /** Notice plus a home link, for scripts under modules/ where relative asset URLs break. */
    public function renderNotice(): void
    {
        $responder = new \Api\Response\HtmlResponder();
        $responder->html($this->refusalHtml() . '<p><a href="/ibl5/index.php">Back to the home page</a></p>');
    }
}
