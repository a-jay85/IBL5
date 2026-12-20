<?php

declare(strict_types=1);

namespace Tests\LeagueControlPanel;

use LeagueControlPanel\LeagueControlPanelView;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * @covers \LeagueControlPanel\LeagueControlPanelView
 */
class LeagueControlPanelViewTest extends TestCase
{
    private LeagueControlPanelView $view;

    protected function setUp(): void
    {
        $this->view = new LeagueControlPanelView();
    }

    public function testRenderContainsLeagueSwitcher(): void
    {
        $html = $this->renderWithDefaults();

        $this->assertStringContainsString('league-switcher-admin', $html);
        $this->assertStringContainsString('league-badge', $html);
    }

    public function testLeagueBadgeCarriesChipClass(): void
    {
        $html = $this->renderWithDefaults();

        $this->assertStringContainsString('class="ibl-chip league-badge ', $html);
    }

    public function testRenderShowsSeasonPhaseDropdownForIbl(): void
    {
        $html = $this->renderWithDefaults(['currentLeague' => 'ibl']);

        $this->assertStringContainsString('name="SeasonPhase"', $html);
        $this->assertStringContainsString('Set Season Phase', $html);
    }

    public function testRenderHidesSeasonPhaseForOlympics(): void
    {
        $html = $this->renderWithDefaults(['currentLeague' => 'olympics']);

        $this->assertStringNotContainsString('name="SeasonPhase"', $html);
    }

    public function testRenderSelectedOptionMatchesCurrentPhase(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'ibl',
            'panelData' => self::createPanelData(['phase' => 'Playoffs']),
        ]);

        $this->assertStringContainsString('value="Playoffs" selected', $html);
    }

    public function testRenderWrapsContentInMainLandmark(): void
    {
        $html = $this->renderWithDefaults();

        $this->assertStringContainsString('<main class="updater">', $html);
        $this->assertStringContainsString('</main>', $html);
    }

    /**
     * Structural companion to testRenderWrapsContentInMainLandmark: fails when
     * LeagueControlPanelView::render() emits any element or text outside <main>.
     */
    #[DataProvider('bodyLandmarkScenarioProvider')]
    public function testRenderPlacesEveryBodyNodeInsideMain(
        string $league,
        ?string $resultMessage,
        bool $resultSuccess,
        string $phase,
    ): void {
        $html = $this->renderWithDefaults([
            'currentLeague' => $league,
            'resultMessage' => $resultMessage,
            'resultSuccess' => $resultSuccess,
            'panelData' => self::createPanelData(['phase' => $phase]),
        ]);

        $this->assertSame([], self::findBodyNodesOutsideMain($html));

        $document = \Dom\HTMLDocument::createFromString($html, LIBXML_NOERROR);
        $this->assertSame(1, $document->querySelectorAll('main')->length);
    }

    /**
     * @return array<string, array{string, string|null, bool, string}>
     */
    public static function bodyLandmarkScenarioProvider(): array
    {
        return [
            'ibl, no flash, regular season' => ['ibl', null, false, 'Regular Season'],
            'ibl, success flash, regular season' => ['ibl', 'Phase updated.', true, 'Regular Season'],
            'ibl, error flash, free agency' => ['ibl', 'Something went wrong.', false, 'Free Agency'],
            'olympics, success flash, regular season' => ['olympics', 'Phase updated.', true, 'Regular Season'],
            'olympics, error flash, draft' => ['olympics', 'Something went wrong.', false, 'Draft'],
        ];
    }

    public function testOutsideMainDetectorFlagsStrayBodyContent(): void
    {
        $html = '<!DOCTYPE html><html lang="en"><head><title>t</title></head><body>'
            . '<main><h1>Inside</h1></main><p>stray</p>loose text</body></html>';

        $this->assertSame(['p', '#text'], self::findBodyNodesOutsideMain($html));

        $elementOnly = '<!DOCTYPE html><html lang="en"><head><title>t</title></head><body>'
            . '<main><h1>Inside</h1></main><p>stray</p></body></html>';

        $this->assertSame(['p'], self::findBodyNodesOutsideMain($elementOnly));
    }

    public function testOutsideMainDetectorIgnoresWhitespaceAndComments(): void
    {
        $html = "<!DOCTYPE html><html lang=\"en\"><head><title>t</title></head><body>\n"
            . "<main><h1>Inside</h1></main>\n<!-- trailing comment -->\n</body></html>";

        $this->assertSame([], self::findBodyNodesOutsideMain($html));
    }

    public function testRenderShowsSuccessFlashMessage(): void
    {
        $html = $this->renderWithDefaults([
            'resultMessage' => 'Phase updated successfully.',
            'resultSuccess' => true,
        ]);

        $this->assertStringContainsString('ibl-alert--success', $html);
        $this->assertStringContainsString('Phase updated successfully.', $html);
    }

    public function testRenderShowsErrorFlashMessage(): void
    {
        $html = $this->renderWithDefaults([
            'resultMessage' => 'Something went wrong.',
            'resultSuccess' => false,
        ]);

        $this->assertStringContainsString('ibl-alert--error', $html);
        $this->assertStringContainsString('Something went wrong.', $html);
    }

    public function testRenderNoFlashOnInitialLoad(): void
    {
        $html = $this->renderWithDefaults([
            'resultMessage' => null,
        ]);

        $this->assertStringNotContainsString('ibl-alert--success', $html);
        $this->assertStringNotContainsString('ibl-alert--error', $html);
    }

    public function testRenderPhaseControlsPreseason(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Preseason']),
        ]);

        $this->assertStringContainsString('Update All The Things', $html);
        $this->assertStringContainsString('formaction="/ibl5/scripts/updateAllTheThings.php"', $html);
        $this->assertStringContainsString('formmethod="post"', $html);
        // Regression lock: the unauthenticated-CSRF GET link must be gone.
        $this->assertStringNotContainsString('href="/ibl5/scripts/updateAllTheThings.php"', $html);
        $this->assertStringContainsString('value="set_allow_waivers"', $html);
        $this->assertStringContainsString('value="set_waivers_to_free_agents"', $html);
        $this->assertStringContainsString('value="reset_contract_extensions"', $html);
        $this->assertStringContainsString('value="reset_mles_lles"', $html);
    }

    public function testRenderPhaseControlsHeat(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'HEAT']),
        ]);

        $this->assertStringContainsString('Update All The Things', $html);
        $this->assertStringContainsString('name="SimLengthInDays"', $html);
        $this->assertStringContainsString('value="set_sim_length"', $html);
        $this->assertStringNotContainsString('value="set_allow_waivers"', $html);
    }

    public function testRenderPhaseControlsRegularSeasonIbl(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'ibl',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringContainsString('Update All The Things', $html);
        $this->assertStringContainsString('name="SimLengthInDays"', $html);
        $this->assertStringContainsString('value="set_sim_length"', $html);
        $this->assertStringContainsString('value="reset_asg_voting"', $html);
        $this->assertStringContainsString('value="reset_eoy_voting"', $html);
        $this->assertStringContainsString('value="set_allow_trades"', $html);
        $this->assertStringContainsString('value="set_show_draft_link"', $html);
    }

    public function testRenderPhaseControlsRegularSeasonOlympics(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringContainsString('name="SimLengthInDays"', $html);
        $this->assertStringNotContainsString('value="reset_asg_voting"', $html);
        $this->assertStringNotContainsString('value="set_allow_trades"', $html);
    }

    public function testRenderPhaseControlsPlayoffs(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Playoffs']),
        ]);

        $this->assertStringContainsString('Update All The Things', $html);
        $this->assertStringContainsString('name="SimLengthInDays"', $html);
        $this->assertStringContainsString('value="set_sim_length"', $html);
        $this->assertStringContainsString('value="reset_eoy_voting"', $html);
        $this->assertStringNotContainsString('value="set_allow_trades"', $html);
        $this->assertStringContainsString('value="set_show_draft_link"', $html);
    }

    public function testRenderPhaseControlsDraft(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Draft']),
        ]);

        $this->assertStringContainsString('value="set_allow_waivers"', $html);
    }

    public function testRenderPhaseControlsFreeAgency(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Free Agency']),
        ]);

        $this->assertStringContainsString('value="reset_contract_extensions"', $html);
        $this->assertStringContainsString('value="reset_mles_lles"', $html);
        $this->assertStringContainsString('value="set_fa_factors_pfw"', $html);
        $this->assertStringContainsString('value="update_tradition"', $html);
        $this->assertStringContainsString('value="toggle_fa_notifications"', $html);
        $this->assertStringContainsString('value="set_allow_waivers"', $html);
        $this->assertStringContainsString('value="set_waivers_to_free_agents"', $html);
    }

    public function testFreeAgencyShowsActivePlayersExportButton(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Free Agency']),
        ]);

        $this->assertStringContainsString('Export .csv of all non-retired players', $html);
        $this->assertMatchesRegularExpression('/<button type="button"[^>]*data-export="active_players" data-csrf-token="[0-9a-f]{64}"/', $html);
        $this->assertStringContainsString("method: 'POST'", $html);
    }

    public function testPreseasonShowsActivePlayersExportButton(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Preseason']),
        ]);

        $this->assertStringContainsString('data-export="active_players"', $html);
    }

    public function testActivePlayersExportButtonHiddenOutsidePreseasonAndFreeAgency(): void
    {
        foreach (['HEAT', 'Regular Season', 'Playoffs', 'Draft'] as $phase) {
            $html = $this->renderWithDefaults([
                'panelData' => self::createPanelData(['phase' => $phase]),
            ]);

            $this->assertStringNotContainsString('data-export="active_players"', $html, $phase);
        }
    }

    // --- Awards Controls ---

    public function testPlayoffsShowsGenerateAwardsButton(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Playoffs']),
        ]);

        $this->assertStringContainsString('value="generate_awards"', $html);
        $this->assertStringContainsString('Generate Season Awards', $html);
    }

    public function testDraftShowsGenerateAwardsButton(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Draft']),
        ]);

        $this->assertStringContainsString('value="generate_awards"', $html);
    }

    public function testRegularSeasonDoesNotShowGenerateAwardsButton(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringNotContainsString('value="generate_awards"', $html);
    }

    public function testFreeAgencyDoesNotShowGenerateAwardsButton(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Free Agency']),
        ]);

        $this->assertStringNotContainsString('value="generate_awards"', $html);
    }

    public function testPlayoffsShowsDraftClassUploadLink(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Playoffs']),
        ]);

        $this->assertStringContainsString('/ibl5/uploadDraftClass.php', $html);
        $this->assertStringContainsString('Draft Class CSV Uploader', $html);
    }

    public function testDraftShowsDraftClassUploadLink(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Draft']),
        ]);

        $this->assertStringContainsString('/ibl5/uploadDraftClass.php', $html);
        $this->assertStringContainsString('Draft Class CSV Uploader', $html);
    }

    public function testDraftShowsCollegeLookupReviewLink(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Draft']),
        ]);

        $this->assertStringContainsString('href="/ibl5/collegeLookupReview.php">Review College Lookups</a>', $html);
        $upload = strpos($html, '/ibl5/uploadDraftClass.php');
        $review = strpos($html, '/ibl5/collegeLookupReview.php');
        $this->assertNotFalse($upload);
        $this->assertNotFalse($review);
        $this->assertLessThan($review, $upload, 'the uploader link comes before the review link');
    }

    public function testOtherPhasesDoNotShowDraftClassUploadLink(): void
    {
        foreach (['Preseason', 'HEAT', 'Regular Season', 'Free Agency'] as $phase) {
            $html = $this->renderWithDefaults([
                'panelData' => self::createPanelData(['phase' => $phase]),
            ]);

            $this->assertStringNotContainsString(
                '/ibl5/uploadDraftClass.php',
                $html,
                "Draft class uploader link should be hidden for phase: $phase"
            );
        }
    }

    public function testPlayoffsShowsFinalsMvpInputWhenNotSet(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Playoffs', 'hasFinalsMvp' => false]),
        ]);

        $this->assertStringContainsString('name="finals_mvp_name"', $html);
        $this->assertStringContainsString('value="set_finals_mvp"', $html);
    }

    public function testPlayoffsHidesFinalsMvpInputWhenAlreadySet(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Playoffs', 'hasFinalsMvp' => true]),
        ]);

        $this->assertStringNotContainsString('name="finals_mvp_name"', $html);
        $this->assertStringNotContainsString('value="set_finals_mvp"', $html);
    }

    public function testDraftShowsFinalsMvpInputWhenNotSet(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Draft', 'hasFinalsMvp' => false]),
        ]);

        $this->assertStringContainsString('name="finals_mvp_name"', $html);
        $this->assertStringContainsString('value="set_finals_mvp"', $html);
    }

    public function testRenderXssProtectionOnPanelData(): void
    {
        $html = $this->renderWithDefaults([
            'resultMessage' => '<script>alert("xss")</script>',
            'resultSuccess' => true,
        ]);

        $this->assertStringNotContainsString('<script>', $html);
        $this->assertStringContainsString('&lt;script&gt;', $html);
    }

    public function testRenderTriviaButtonsAlwaysPresentForIbl(): void
    {
        foreach (['Preseason', 'Regular Season', 'Playoffs', 'Draft', 'Free Agency', 'HEAT'] as $phase) {
            $html = $this->renderWithDefaults([
                'currentLeague' => 'ibl',
                'panelData' => self::createPanelData(['phase' => $phase]),
            ]);

            $this->assertStringContainsString('value="activate_trivia"', $html, "Missing activate_trivia for phase: $phase");
            $this->assertStringContainsString('value="deactivate_trivia"', $html, "Missing deactivate_trivia for phase: $phase");
        }
    }

    public function testOlympicsHidesTriviaControls(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringNotContainsString('value="activate_trivia"', $html);
        $this->assertStringNotContainsString('value="deactivate_trivia"', $html);
    }

    public function testIblShowsOffseasonChecklistLink(): void
    {
        $html = $this->renderWithDefaults(['currentLeague' => 'ibl']);

        $this->assertStringContainsString('<a href="modules.php?name=LeagueControlPanel&amp;view=offseason">Offseason checklist</a>', $html);
    }

    public function testOlympicsHidesOffseasonChecklistLink(): void
    {
        $html = $this->renderWithDefaults(['currentLeague' => 'olympics']);

        $this->assertStringNotContainsString('view=offseason', $html);
    }

    public function testOlympicsHidesQuickLinks(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringNotContainsString('Quick Links', $html);
        $this->assertStringNotContainsString('Season Highs', $html);
    }

    public function testOlympicsRegularSeasonShowsUattAndSimLength(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringContainsString('updateAllTheThings', $html);
        $this->assertStringContainsString('value="set_sim_length"', $html);
    }

    public function testOlympicsRegularSeasonHidesTradesWaiversAsgEoy(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringNotContainsString('value="set_allow_trades"', $html);
        $this->assertStringNotContainsString('value="reset_asg_voting"', $html);
        $this->assertStringNotContainsString('value="reset_eoy_voting"', $html);
        $this->assertStringNotContainsString('value="set_show_draft_link"', $html);
    }

    public function testOlympicsPlayoffsHidesEoyAwardsAndDraftLink(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Playoffs']),
        ]);

        $this->assertStringNotContainsString('value="reset_eoy_voting"', $html);
        $this->assertStringNotContainsString('value="generate_awards"', $html);
        $this->assertStringNotContainsString('value="set_show_draft_link"', $html);
    }

    public function testOlympicsPlayoffsShowsUattAndSimLength(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Playoffs']),
        ]);

        $this->assertStringContainsString('updateAllTheThings', $html);
        $this->assertStringContainsString('value="set_sim_length"', $html);
    }

    public function testOlympicsDraftHidesAllControls(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Draft']),
        ]);

        $this->assertStringNotContainsString('Draft Operations', $html);
        $this->assertStringNotContainsString('value="set_allow_waivers"', $html);
        $this->assertStringNotContainsString('value="generate_awards"', $html);
    }

    public function testOlympicsFreeAgencyHidesAllControls(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Free Agency']),
        ]);

        $this->assertStringNotContainsString('Free Agency Operations', $html);
    }

    public function testOlympicsPreseasonHidesIblOnlyControls(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Preseason']),
        ]);

        $this->assertStringNotContainsString('value="set_allow_waivers"', $html);
        $this->assertStringNotContainsString('value="set_waivers_to_free_agents"', $html);
        $this->assertStringNotContainsString('value="reset_contract_extensions"', $html);
        $this->assertStringNotContainsString('value="reset_mles_lles"', $html);
        $this->assertStringContainsString('formaction="/ibl5/scripts/updateAllTheThings.php"', $html);
        $this->assertStringContainsString('formmethod="post"', $html);
        $this->assertStringNotContainsString('href="/ibl5/scripts/updateAllTheThings.php"', $html);
    }

    public function testRenderContainsCsrfTokenInPanelForm(): void
    {
        $html = $this->renderWithDefaults();

        $this->assertStringContainsString('name="_csrf_token"', $html);
    }

    public function testOlympicsRenderContainsLeagueHiddenInput(): void
    {
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Regular Season']),
        ]);

        $this->assertStringContainsString('name="league"', $html);
        $this->assertStringContainsString('value="olympics"', $html);
    }

    public function testIblRenderOmitsLeagueHiddenInput(): void
    {
        $html = $this->renderWithDefaults(['currentLeague' => 'ibl']);

        $this->assertStringNotContainsString('name="league"', $html);
    }

    public function testSimLengthInputSuppressesEnterSubmit(): void
    {
        // On the Olympics panel there is no "Set Season Phase" button, so the
        // destructive "Update All The Things" submit would otherwise be the form's
        // implicit default — Enter in the sim-length field could fire the full
        // updater. The number input must suppress Enter to block that.
        $html = $this->renderWithDefaults([
            'currentLeague' => 'olympics',
            'panelData' => self::createPanelData(['phase' => 'Preseason']),
        ]);

        $this->assertMatchesRegularExpression(
            '/name="SimLengthInDays"[^>]*data-ibl-no-enter/',
            $html,
        );
    }

    public function testRenderContainsHiddenCurrentPhase(): void
    {
        $html = $this->renderWithDefaults([
            'panelData' => self::createPanelData(['phase' => 'Draft']),
        ]);

        $this->assertStringContainsString('name="current_phase"', $html);
        $this->assertStringContainsString('value="Draft"', $html);
    }

    /**
     * Labels every direct child of <body> that axe `region` would flag:
     * an element other than <main> (its local name), or a text node
     * with non-whitespace content ('#text'). Comments and whitespace pass.
     *
     * @return list<string>
     */
    private static function findBodyNodesOutsideMain(string $html): array
    {
        $document = \Dom\HTMLDocument::createFromString($html, LIBXML_NOERROR);
        $body = $document->body;
        self::assertNotNull($body);

        $offenders = [];
        foreach ($body->childNodes as $node) {
            if ($node instanceof \Dom\Element) {
                if ($node->localName !== 'main') {
                    $offenders[] = $node->localName;
                }
            } elseif ($node instanceof \Dom\Text && trim($node->textContent) !== '') {
                $offenders[] = '#text';
            }
        }

        return $offenders;
    }

    /**
     * @param array<string, mixed> $overrides
     */
    private function renderWithDefaults(array $overrides = []): string
    {
        /** @var array{short_name: string, full_name: string} $leagueConfig */
        $leagueConfig = $overrides['leagueConfig'] ?? ['short_name' => 'ibl', 'full_name' => 'Internet Basketball League'];
        /** @var string $currentLeague */
        $currentLeague = $overrides['currentLeague'] ?? 'ibl';
        /** @var array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} $panelData */
        $panelData = $overrides['panelData'] ?? self::createPanelData();
        /** @var string|null $resultMessage */
        $resultMessage = array_key_exists('resultMessage', $overrides) ? $overrides['resultMessage'] : null;
        /** @var bool $resultSuccess */
        $resultSuccess = $overrides['resultSuccess'] ?? false;

        return $this->view->render($leagueConfig, $currentLeague, $panelData, $resultMessage, $resultSuccess);
    }

    /**
     * @param array<string, mixed> $overrides
     * @return array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool}
     */
    private static function createPanelData(array $overrides = []): array
    {
        /** @var array{phase: string, allowTrades: string, allowWaivers: string, showDraftLink: string, freeAgencyNotifications: string, simRecapPosting: string, triviaMode: string, simLengthInDays: int, seasonEndingYear: int, hasFinalsMvp: bool} */
        return array_merge([
            'phase' => 'Regular Season',
            'allowTrades' => 'Yes',
            'allowWaivers' => 'No',
            'showDraftLink' => 'Off',
            'freeAgencyNotifications' => 'Off',
            'simRecapPosting' => 'Off',
            'triviaMode' => 'Off',
            'simLengthInDays' => 3,
            'seasonEndingYear' => 2026,
            'hasFinalsMvp' => false,
        ], $overrides);
    }

    public function testSimRecapPostingSelectShowsCurrentState(): void
    {
        $on = $this->renderWithDefaults(['panelData' => self::createPanelData(['phase' => 'Regular Season', 'simRecapPosting' => 'On'])]);

        $this->assertStringContainsString('id="lcp-sim-recap-posting-row"', $on);
        $this->assertStringContainsString('<select name="SimRecapPosting" id="lcp-sim-recap-posting"', $on);
        $this->assertStringContainsString('<option value="On" selected>On</option>', $on);
        $this->assertStringContainsString('<option value="Off">Off</option>', $on);
        $this->assertStringContainsString('<span class="lcp-sim-recap-posting-state">Currently: On</span>', $on);
        $this->assertStringContainsString('value="set_sim_recap_posting"', $on);

        $off = $this->renderWithDefaults(['panelData' => self::createPanelData(['phase' => 'Regular Season', 'simRecapPosting' => 'Off'])]);

        $this->assertStringContainsString('<option value="On">On</option>', $off);
        $this->assertStringContainsString('<option value="Off" selected>Off</option>', $off);
        $this->assertStringContainsString('<span class="lcp-sim-recap-posting-state">Currently: Off</span>', $off);
    }

    public function testHeadContainsFontPreloadLinksAndStylesheet(): void
    {
        $html = $this->renderWithDefaults();

        $this->assertStringContainsString('<head>', $html);
        $this->assertStringContainsString('<meta charset="UTF-8">', $html);
        $this->assertStringContainsString('<title>IBLv5 Control Panel</title>', $html);
        $this->assertStringContainsString('<link rel="stylesheet" href="/ibl5/themes/IBL/style/style.css">', $html);
        $this->assertStringContainsString("</head>\n<body>", $html);
        $this->assertStringNotContainsString('&lt;link', $html);

        $siteCss = '<link rel="stylesheet" href="/ibl5/themes/IBL/style/style.css">';
        $preloads = \PageLayout\PageLayout::renderFontPreloadLinks();
        $this->assertStringContainsString($preloads, $html);
        $this->assertStringNotContainsString('fonts.googleapis.com', $html);
        $this->assertStringNotContainsString('fonts.gstatic.com', $html);

        $preloadsPos = strpos($html, $preloads);
        $siteCssPos = strpos($html, $siteCss);
        $this->assertNotFalse($preloadsPos);
        $this->assertNotFalse($siteCssPos);
        $this->assertLessThan($siteCssPos, $preloadsPos);
        $this->assertSame(1, substr_count($html, '<head>'));
    }

    public function testHeadLoadsUiActionsAfterStylesheetVersionedByItsMtime(): void
    {
        $script = __DIR__ . '/../../jslib/ui-actions.js';
        clearstatcache(true, $script);
        $originalMtime = (int) filemtime($script);
        touch($script, 1234567890);
        clearstatcache(true, $script);
        try {
            $html = $this->renderWithDefaults();
        } finally {
            touch($script, $originalMtime);
            clearstatcache(true, $script);
        }

        $this->assertStringContainsString(
            "<title>IBLv5 Control Panel</title>\n"
            . '    ' . \PageLayout\PageLayout::renderFontPreloadLinks() . "\n"
            . "    <link rel=\"stylesheet\" href=\"/ibl5/themes/IBL/style/style.css\">\n"
            . "    <script src=\"/ibl5/jslib/ui-actions.js?v=1234567890\" defer></script>\n"
            . "</head>\n",
            $html,
        );
    }
}
