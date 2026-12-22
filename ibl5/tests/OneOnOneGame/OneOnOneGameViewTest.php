<?php

declare(strict_types=1);

namespace Tests\OneOnOneGame;

use PHPUnit\Framework\TestCase;
use OneOnOneGame\OneOnOneGameView;
use OneOnOneGame\OneOnOneGameResult;

/**
 * Tests for OneOnOneGameView
 */
final class OneOnOneGameViewTest extends TestCase
{
    private OneOnOneGameView $view;

    protected function setUp(): void
    {
        $this->view = new OneOnOneGameView();
    }

    // ========== Pinned markup ==========

    public function testPlayerSelectionFormIsPinnedWithSelections(): void
    {
        $players = [
            ['pid' => 3, 'name' => "Pat O'Brien"],
            ['pid' => 7, 'name' => 'Jane Roe'],
        ];

        $html = $this->view->renderPlayerSelectionForm($players, 3, 7);
        $html = (string) preg_replace('/<input type="hidden" name="_csrf_token" value="[^"]*">/', '<CSRF>', $html);

        $this->assertSame(
            "<form name=\"OneOnOneGame\" method=\"post\" action=\"modules.php?name=OneOnOneGame\" class=\"d-card d-card-border bg-base-200 p-4 mb-6\">\n"
            . "<CSRF>\n"
            . "<div class=\"flex flex-wrap items-center justify-center gap-4\">\n"
            . "<div class=\"flex items-center gap-2\">\n"
            . "<label class=\"d-label\" for=\"pid1\">Player One</label>\n"
            . "<select name=\"pid1\" id=\"pid1\" class=\"d-select w-auto\">\n"
            . "<option value=\"3\" selected>Pat O&apos;Brien</option>\n"
            . "<option value=\"7\">Jane Roe</option>\n"
            . "</select>\n"
            . "</div>\n"
            . "<div class=\"flex items-center gap-2\">\n"
            . "<label class=\"d-label\" for=\"pid2\">Player Two</label>\n"
            . "<select name=\"pid2\" id=\"pid2\" class=\"d-select w-auto\">\n"
            . "<option value=\"3\">Pat O&apos;Brien</option>\n"
            . "<option value=\"7\" selected>Jane Roe</option>\n"
            . "</select>\n"
            . "</div>\n"
            . "<button type=\"submit\" class=\"d-btn d-btn-primary\">Begin One-on-One Match</button>\n"
            . "</div>\n"
            . "</form>\n",
            $html
        );
    }

    public function testPlayerSelectionFormIsPinnedWithNoPlayers(): void
    {
        $html = $this->view->renderPlayerSelectionForm([], null, null);
        $html = (string) preg_replace('/<input type="hidden" name="_csrf_token" value="[^"]*">/', '<CSRF>', $html);

        $this->assertSame(
            "<form name=\"OneOnOneGame\" method=\"post\" action=\"modules.php?name=OneOnOneGame\" class=\"d-card d-card-border bg-base-200 p-4 mb-6\">\n"
            . "<CSRF>\n"
            . "<div class=\"flex flex-wrap items-center justify-center gap-4\">\n"
            . "<div class=\"flex items-center gap-2\">\n"
            . "<label class=\"d-label\" for=\"pid1\">Player One</label>\n"
            . "<select name=\"pid1\" id=\"pid1\" class=\"d-select w-auto\">\n"
            . "</select>\n"
            . "</div>\n"
            . "<div class=\"flex items-center gap-2\">\n"
            . "<label class=\"d-label\" for=\"pid2\">Player Two</label>\n"
            . "<select name=\"pid2\" id=\"pid2\" class=\"d-select w-auto\">\n"
            . "</select>\n"
            . "</div>\n"
            . "<button type=\"submit\" class=\"d-btn d-btn-primary\">Begin One-on-One Match</button>\n"
            . "</div>\n"
            . "</form>\n",
            $html
        );
    }

    public function testGameReplayHtmlIsPinned(): void
    {
        $gameData = [
            'gameid' => 789,
            'playbyplay' => '<p>Play</p>',
            'winner' => "Winner O'Neal",
            'loser' => 'Loser & Co',
            'winscore' => 21,
            'lossscore' => 18,
            'owner' => 'Game <Owner>',
        ];

        $html = $this->view->renderGameReplay($gameData);

        $this->assertSame(
            '<div class="ibl-card"><div class="ibl-card__header"><h2 class="ibl-card__title">Replay of Game Number 789</h2></div><div class="ibl-card__body"><div class="text-center mb-4"><strong>Winner O&apos;Neal 21, Loser &amp; Co 18</strong><br><small>(Game played by Game &lt;Owner&gt;)</small></div><p>Play</p></div></div>',
            $html
        );
    }

    public function testRenderHeaderIsPinned(): void
    {
        $html = $this->view->renderHeader();

        $this->assertSame(
            '<h1 class="ibl-title">One-on-One Match</h1>',
            $html
        );
    }

    public function testRenderErrorsIsPinned(): void
    {
        $html = $this->view->renderErrors(['First error', 'Second <b> error']);

        $this->assertSame(
            "<div class=\"ibl-alert ibl-alert--error\">First error<br>\n"
            . "Second &lt;b&gt; error<br>\n"
            . "</div>",
            $html
        );
    }

    public function testRenderGameResultIsPinned(): void
    {
        $result = new OneOnOneGameResult();
        $result->playByPlay = '<p>Play</p>';

        $html = $this->view->renderGameResult($result, 456);

        $this->assertSame(
            '<div class="ibl-card"><div class="ibl-card__body"><p>Play</p><strong>GAME ID: 456</strong></div></div>',
            $html
        );
    }

    // ========== renderHeader Tests ==========

    public function testRenderHeaderReturnsHtmlString(): void
    {
        $html = $this->view->renderHeader();

        $this->assertIsString($html);
        $this->assertStringContainsString('One-on-One Match', $html);
        $this->assertStringContainsString('ibl-title', $html);
    }

    // ========== renderPlayerSelectionForm Tests ==========

    public function testRenderPlayerSelectionFormIncludesPlayers(): void
    {
        $players = [
            ['pid' => 1, 'name' => 'Michael Jordan'],
            ['pid' => 2, 'name' => 'LeBron James'],
        ];

        $html = $this->view->renderPlayerSelectionForm($players, null, null);

        $this->assertStringContainsString('Michael Jordan', $html);
        $this->assertStringContainsString('LeBron James', $html);
        $this->assertStringContainsString('value="1"', $html);
        $this->assertStringContainsString('value="2"', $html);
    }

    public function testRenderPlayerSelectionFormMarksSelectedPlayer1(): void
    {
        $players = [
            ['pid' => 1, 'name' => 'Player One'],
            ['pid' => 2, 'name' => 'Player Two'],
        ];

        $html = $this->view->renderPlayerSelectionForm($players, 1, null);

        // Player 1 should be selected in the first dropdown
        $this->assertStringContainsString('value="1" selected', $html);
    }

    public function testRenderPlayerSelectionFormMarksSelectedPlayer2(): void
    {
        $players = [
            ['pid' => 1, 'name' => 'Player One'],
            ['pid' => 2, 'name' => 'Player Two'],
        ];

        $html = $this->view->renderPlayerSelectionForm($players, null, 2);

        // Player 2 should be selected in the second dropdown
        $this->assertStringContainsString('value="2" selected', $html);
    }

    public function testRenderPlayerSelectionFormHasSubmitButton(): void
    {
        $html = $this->view->renderPlayerSelectionForm([], null, null);

        $this->assertStringContainsString('type="submit"', $html);
        $this->assertStringContainsString('Begin One-on-One Match', $html);
    }

    public function testRenderPlayerSelectionFormEscapesHtmlInPlayerNames(): void
    {
        $players = [
            ['pid' => 1, 'name' => 'Player <script>alert("xss")</script>'],
        ];

        $html = $this->view->renderPlayerSelectionForm($players, null, null);

        $this->assertStringNotContainsString('<script>', $html);
        $this->assertStringContainsString('&lt;script&gt;', $html);
    }

    public function testRenderPlayerSelectionFormUsesDesignSystem(): void
    {
        $html = $this->view->renderPlayerSelectionForm([], null, null);

        $this->assertStringContainsString("<form name=\"OneOnOneGame\" method=\"post\" action=\"modules.php?name=OneOnOneGame\" class=\"d-card d-card-border bg-base-200 p-4 mb-6\">\n", $html);
        $this->assertStringContainsString("<div class=\"flex flex-wrap items-center justify-center gap-4\">\n<div class=\"flex items-center gap-2\">\n<label class=\"d-label\" for=\"pid1\">Player One</label>\n<select name=\"pid1\" id=\"pid1\" class=\"d-select w-auto\">\n", $html);
        $this->assertStringContainsString("<div class=\"flex items-center gap-2\">\n<label class=\"d-label\" for=\"pid2\">Player Two</label>\n<select name=\"pid2\" id=\"pid2\" class=\"d-select w-auto\">\n", $html);
        $this->assertStringContainsString("<button type=\"submit\" class=\"d-btn d-btn-primary\">Begin One-on-One Match</button>\n</div>\n</form>\n", $html);
        $this->assertDoesNotMatchRegularExpression('/ibl-filter-(form|fieldset)/', $html);
        $this->assertStringNotContainsString('ibl-select', $html);
    }

    // ========== renderGameLookupForm Tests ==========

    public function testRenderGameLookupFormReturnsHtml(): void
    {
        $html = $this->view->renderGameLookupForm();

        $this->assertStringContainsString('Review Old Game', $html);
        $this->assertStringContainsString('gameid', $html);
        $this->assertStringContainsString('type="text"', $html);
    }

    public function testRenderGameLookupFormUsesDesignSystem(): void
    {
        $html = $this->view->renderGameLookupForm();

        $this->assertSame(
            "<form name=\"LookUpOldGame\" method=\"post\" action=\"modules.php?name=OneOnOneGame\" class=\"d-card d-card-border bg-base-200 p-4 mb-6\">\n"
            . "<div class=\"flex flex-wrap items-center justify-center gap-4\">\n"
            . "<div class=\"flex items-center gap-2\">\n"
            . "<label class=\"d-label\" for=\"gameid\">Review Old Game (Game ID)</label>\n"
            . "<input type=\"text\" name=\"gameid\" id=\"gameid\" class=\"d-input w-40\">\n"
            . "</div>\n"
            . "<button type=\"submit\" class=\"d-btn d-btn-primary\">Review Old Game</button>\n"
            . "</div>\n"
            . "</form>\n",
            $html
        );
    }

    // ========== renderErrors Tests ==========

    public function testRenderErrorsReturnsEmptyStringWhenNoErrors(): void
    {
        $html = $this->view->renderErrors([]);

        $this->assertSame('', $html);
    }

    public function testRenderErrorsDisplaysAllErrors(): void
    {
        $errors = [
            'Error message one',
            'Error message two',
        ];

        $html = $this->view->renderErrors($errors);

        $this->assertStringContainsString('Error message one', $html);
        $this->assertStringContainsString('Error message two', $html);
    }

    public function testRenderErrorsEscapesHtmlInErrors(): void
    {
        $errors = ['<script>alert("xss")</script>'];

        $html = $this->view->renderErrors($errors);

        $this->assertStringNotContainsString('<script>', $html);
        $this->assertStringContainsString('&lt;script&gt;', $html);
    }

    public function testRenderErrorsUsesAlertStyling(): void
    {
        $html = $this->view->renderErrors(['Test error']);

        $this->assertStringContainsString('ibl-alert', $html);
        $this->assertStringContainsString('ibl-alert--error', $html);
    }

    // ========== renderGameResult Tests ==========

    public function testRenderGameResultIncludesPlayByPlay(): void
    {
        $result = new OneOnOneGameResult();
        $result->playByPlay = 'Test play by play content';

        $html = $this->view->renderGameResult($result, 123);

        $this->assertStringContainsString('Test play by play content', $html);
    }

    public function testRenderGameResultIncludesGameId(): void
    {
        $result = new OneOnOneGameResult();

        $html = $this->view->renderGameResult($result, 456);

        $this->assertStringContainsString('GAME ID: 456', $html);
    }

    public function testRenderGameResultUsesCardStyling(): void
    {
        $result = new OneOnOneGameResult();

        $html = $this->view->renderGameResult($result, 1);

        $this->assertStringContainsString('ibl-card', $html);
        $this->assertStringContainsString('ibl-card__body', $html);
    }

    // ========== renderGameReplay Tests ==========

    public function testRenderGameReplayIncludesGameInfo(): void
    {
        $gameData = [
            'gameid' => 789,
            'playbyplay' => 'Old game play by play',
            'winner' => 'Winner Name',
            'loser' => 'Loser Name',
            'winscore' => 21,
            'lossscore' => 18,
            'owner' => 'Game Owner',
        ];

        $html = $this->view->renderGameReplay($gameData);

        $this->assertStringContainsString('Replay of Game Number 789', $html);
        $this->assertStringContainsString('Winner Name', $html);
        $this->assertStringContainsString('Loser Name', $html);
        $this->assertStringContainsString('21', $html);
        $this->assertStringContainsString('18', $html);
        $this->assertStringContainsString('Game Owner', $html);
        $this->assertStringContainsString('Old game play by play', $html);
    }

    public function testRenderGameReplayEscapesHtmlInPlayerNames(): void
    {
        $gameData = [
            'gameid' => 1,
            'playbyplay' => '',
            'winner' => '<script>alert("xss")</script>',
            'loser' => 'Normal Name',
            'winscore' => 21,
            'lossscore' => 18,
            'owner' => 'Owner',
        ];

        $html = $this->view->renderGameReplay($gameData);

        $this->assertStringNotContainsString('<script>alert("xss")</script>', $html);
        $this->assertStringContainsString('&lt;script&gt;', $html);
    }

    public function testRenderGameReplayUsesCardStyling(): void
    {
        $gameData = [
            'gameid' => 1,
            'playbyplay' => '',
            'winner' => 'Winner',
            'loser' => 'Loser',
            'winscore' => 21,
            'lossscore' => 18,
            'owner' => 'Owner',
        ];

        $html = $this->view->renderGameReplay($gameData);

        $this->assertStringContainsString('ibl-card', $html);
        $this->assertStringContainsString('ibl-card__header', $html);
        $this->assertStringContainsString('ibl-card__title', $html);
        $this->assertStringContainsString('ibl-card__body', $html);
    }
}
