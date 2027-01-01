<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;

/**
 * DB characterization pin for Trading\TradeRosterPreviewApiHandler.
 *
 * Each test runs inside DatabaseTestCase's rolled-back transaction — no commit
 * is ever called, so no production data is mutated. The seeded fixture is a
 * synthetic team (teamid 99, sole occupant of CharTestConf/CharTestDiv) with
 * one player 'Preview Pinner' whose cy (1) !== cyt (3), making the row survive
 * both getRosterUnderContract() and getFreeAgencyRoster() regardless of season
 * phase.
 *
 * DISCIPLINE: Tests 5-8 assert empty HTML. Those assertions are load-bearing
 * ONLY because tests 1-4 prove the same fixture ('Preview Pinner' on team 99)
 * yields non-empty HTML for valid requests. The handler's catch(\Throwable)
 * block swallows all crashes as '' — so if tests 1-4 are weakened, tests 5-8
 * lose all signal. Do NOT relax the assertStringContainsString('Preview Pinner')
 * assertions in tests 1-4 to a bare assertNotSame('', $html).
 */
#[Group('database')]
final class TradeRosterPreviewApiCharacterizationTest extends DatabaseTestCase
{
    private const TEAM_ID = 99;
    private const PID     = 200140101;
    private const PLAYER  = 'Preview Pinner';

    private const OTHER_TEAM_ID = 98;
    private const INCOMING_PID  = self::PID + 1;
    private const TEAMMATE_PID  = self::PID + 2;

    protected function setUp(): void
    {
        parent::setUp();

        // Three inserts copied verbatim from
        // TeamServicePageDataCharacterizationTest::seedCharTeam()
        $this->insertRow('ibl_team_info', [
            'teamid'      => self::TEAM_ID,
            'team_city'   => 'Testville',
            'team_name'   => 'CharTest',
            'color1'      => '102030',
            'color2'      => 'A0B0C0',
            'arena'       => 'Test Arena',
            'capacity'    => 18000,
            'owner_name'  => 'Test Owner',
            'owner_email' => 'owner@test.local',
            'gm_username' => 'char_gm',
        ]);

        $this->insertRow('ibl_standings', [
            'teamid'         => self::TEAM_ID,
            'team_name'      => 'CharTest',
            'pct'            => 0.600,
            'league_record'  => '12-8',
            'wins'           => 12,
            'losses'         => 8,
            'conference'     => 'CharTestConf',
            'conf_record'    => '7-5',
            'conf_gb'        => 0.0,
            'division'       => 'CharTestDiv',
            'div_record'     => '4-2',
            'div_gb'         => 0.0,
            'home_record'    => '8-2',
            'away_record'    => '4-6',
            'games_unplayed' => 62,
        ]);

        $this->insertRow('ibl_power', [
            'teamid'        => self::TEAM_ID,
            'ranking'       => 5,
            'last_win'      => 3,
            'last_loss'     => 1,
            'streak_type'   => 'W',
            'streak'        => 2,
            'sos'           => 0.500,
            'remaining_sos' => 0.510,
        ]);

        // cy (1) !== cyt (3) deliberately — survives both roster query paths
        $this->insertTestPlayer(self::PID, self::PLAYER, [
            'teamid'     => self::TEAM_ID,
            'cy'         => 1,
            'cyt'        => 3,
            'salary_yr1' => 100,
            'salary_yr2' => 100,
            'ordinal'    => 1,
        ]);

        $this->insertRow('ibl_team_info', [
            'teamid'      => self::OTHER_TEAM_ID,
            'team_city'   => 'Otherville',
            'team_name'   => 'CharPartner',
            'color1'      => '102030',
            'color2'      => 'A0B0C0',
            'arena'       => 'Partner Arena',
            'capacity'    => 18000,
            'owner_name'  => 'Partner Owner',
            'owner_email' => 'partner@test.local',
            'gm_username' => 'partner_gm',
        ]);

        $this->insertRow('ibl_standings', [
            'teamid'         => self::OTHER_TEAM_ID,
            'team_name'      => 'CharPartner',
            'pct'            => 0.400,
            'league_record'  => '8-12',
            'wins'           => 8,
            'losses'         => 12,
            'conference'     => 'CharTestConf',
            'conf_record'    => '5-7',
            'conf_gb'        => 2.0,
            'division'       => 'CharTestDiv',
            'div_record'     => '2-4',
            'div_gb'         => 2.0,
            'home_record'    => '6-4',
            'away_record'    => '2-8',
            'games_unplayed' => 62,
        ]);

        $this->insertRow('ibl_power', [
            'teamid'        => self::OTHER_TEAM_ID,
            'ranking'       => 6,
            'last_win'      => 1,
            'last_loss'     => 3,
            'streak_type'   => 'L',
            'streak'        => 2,
            'sos'           => 0.500,
            'remaining_sos' => 0.510,
        ]);

        foreach ([self::INCOMING_PID => 'Incoming Pinner', self::TEAMMATE_PID => 'Teammate Pinner'] as $pid => $name) {
            $this->insertTestPlayer($pid, $name, [
                'teamid'     => self::OTHER_TEAM_ID,
                'cy'         => 1,
                'cyt'        => 3,
                'salary_yr1' => 100,
                'salary_yr2' => 100,
                'ordinal'    => 1,
            ]);
        }

        $_GET = [];
    }

    protected function tearDown(): void
    {
        $_GET = [];
        parent::tearDown();
    }

    /**
     * Set $_GET, capture handle() JSON output, return decoded array.
     *
     * @param array<string, string|list<string>> $get
     * @return array<string, mixed>
     */
    private function invoke(array $get, ?\Season\Season $season = null): array
    {
        $_GET = $get;
        ob_start();
        $handler = new \Trading\TradeRosterPreviewApiHandler(
            $this->db,
            new \Trading\TradeAssetRepository($this->db),
            self::TEAM_ID,
            $season
        );
        $handler->handle();
        $json = (string) ob_get_clean();
        /** @var array<string, mixed> */
        return json_decode($json, true);
    }

    // ── Valid-request pins (tests 1-4 give 5-8 their signal) ───────

    public function testValidRatingsRequestRendersSeededPlayer(): void
    {
        $decoded = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertIsArray($decoded);
        $html = (string) ($decoded['html'] ?? '');
        self::assertNotSame('', $html);
        self::assertStringContainsString(self::PLAYER, $html);
    }

    public function testUnknownDisplayRendersIdenticalHtmlToRatings(): void
    {
        $bogus   = $this->invoke(['teamid' => '99', 'display' => 'bogus']);
        $ratings = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertSame($ratings['html'], $bogus['html']);
    }

    public function testInvalidSplitKeyRendersIdenticalHtmlToRatings(): void
    {
        $split   = $this->invoke(['teamid' => '99', 'display' => 'split', 'split' => 'not-a-key']);
        $ratings = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertSame($ratings['html'], $split['html']);
    }

    public function testValidSplitKeyRendersDifferentHtmlFromRatings(): void
    {
        $split   = $this->invoke(['teamid' => '99', 'display' => 'split', 'split' => 'home']);
        $ratings = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertNotSame($ratings['html'], $split['html']);
    }

    public function testMissingSplitKeyRendersIdenticalHtmlToRatings(): void
    {
        $split   = $this->invoke(['teamid' => '99', 'display' => 'split']);
        $ratings = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertSame($ratings['html'], $split['html']);
    }

    public function testArrayValuedSplitRendersIdenticalHtmlToRatings(): void
    {
        $split   = $this->invoke(['teamid' => '99', 'display' => 'split', 'split' => ['home']]);
        $ratings = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertSame($ratings['html'], $split['html']);
    }

    public function testSplitIsIgnoredForNonSplitDisplay(): void
    {
        $withSplit    = $this->invoke(['teamid' => '99', 'display' => 'total_s', 'split' => 'home']);
        $withoutSplit = $this->invoke(['teamid' => '99', 'display' => 'total_s']);

        self::assertSame($withoutSplit['html'], $withSplit['html']);
    }

    public function testContractsWithCashParamsRendersCashLabel(): void
    {
        $decoded = $this->invoke([
            'teamid'        => '99',
            'display'       => 'contracts',
            'userTeam'      => 'CharTest',
            'partnerTeam'   => 'Rivals',
            'userTeamId'    => '99',
            'cashStartYear' => '1',
            'cashEndYear'   => '2',
            'userCash1'     => '50',
        ]);

        $html = (string) ($decoded['html'] ?? '');
        self::assertStringContainsString('Cash to ', $html);
        self::assertStringContainsString('Rivals', $html);
        self::assertStringContainsString(self::PLAYER, $html);
    }

    // ── Negative pins (load-bearing because tests 1-4 proved non-empty) ──

    public function testRejectedTeamIdReturnsEmptyHtml(): void
    {
        $decoded = $this->invoke(['teamid' => '0']);

        self::assertSame('', (string) ($decoded['html'] ?? ''));
    }

    public function testNonNumericAddPidsReturnsEmptyHtml(): void
    {
        $decoded = $this->invoke(['teamid' => '99', 'addPids' => '1,abc']);

        self::assertSame('', (string) ($decoded['html'] ?? ''));
    }

    // ── Boundary pin ────────────────────────────────────────────────

    public function testAddPidsAtAndAboveMaximum(): void
    {
        // 20 PIDs (at MAX_PIDS) — validation passes; seeded player still renders
        $twentyPids = implode(
            ',',
            array_map(
                static fn (int $i): string => (string) (200200000 + $i),
                range(1, 20)
            )
        );
        $atMax    = $this->invoke(['teamid' => '99', 'addPids' => $twentyPids]);
        $htmlAtMax = (string) ($atMax['html'] ?? '');
        self::assertNotSame('', $htmlAtMax);
        self::assertStringContainsString(self::PLAYER, $htmlAtMax);

        // 21 PIDs (exceeds MAX_PIDS) — validation fails; returns ''
        $twentyOnePids = implode(
            ',',
            array_map(
                static fn (int $i): string => (string) (200200000 + $i),
                range(1, 21)
            )
        );
        $aboveMax = $this->invoke(['teamid' => '99', 'addPids' => $twentyOnePids]);
        self::assertSame('', (string) ($aboveMax['html'] ?? ''));
    }

    // ── Response shape pin ───────────────────────────────────────────

    public function testResponseCarriesOnlyTheHtmlKey(): void
    {
        $decoded = $this->invoke(['teamid' => '99', 'display' => 'ratings']);

        self::assertSame(['html'], array_keys($decoded));
    }

    // ── Incoming players in the stat views ──────────────────────────

    /**
     * Insert one game on a date the given view reads: every pinned player plays
     * at home against team 1. Returns the game date.
     */
    private function seedStatGame(string $view): string
    {
        $season = new \Season\Season($this->db);
        $date = match ($view) {
            'chunk'    => $season->lastSimStartDate,
            'playoffs' => (string) $season->playoffsStartDate?->format('Y-m-d'),
            default    => sprintf('%d-01-15', $season->endingYear),
        };
        self::assertNotSame('', $date, "No game date for the {$view} view");

        $this->insertPlayerBoxscoreRow($date, self::PID, self::PLAYER, 'PG', 1, self::TEAM_ID, self::TEAM_ID, 30);
        $this->insertPlayerBoxscoreRow($date, self::INCOMING_PID, 'Incoming Pinner', 'PG', 1, self::OTHER_TEAM_ID, self::OTHER_TEAM_ID, 37);
        $this->insertPlayerBoxscoreRow($date, self::TEAMMATE_PID, 'Teammate Pinner', 'PG', 1, self::OTHER_TEAM_ID, self::OTHER_TEAM_ID, 22);

        return $date;
    }

    /**
     * Render one stat view of team 99, optionally with incoming players.
     *
     * @param array<string, string> $view
     */
    private function statViewHtml(array $view, ?int $addPid = null): string
    {
        $get = ['teamid' => (string) self::TEAM_ID] + $view;
        if ($addPid !== null) {
            $get['addPids'] = (string) $addPid;
        }
        $html = (string) ($this->invoke($get)['html'] ?? '');
        self::assertNotSame('', $html);

        return $html;
    }

    /**
     * @return list<string> every `<tr>` that links to the given player
     */
    private function rowsForPid(string $html, int $pid): array
    {
        preg_match_all('#<tr[^>]*>.*?</tr>#s', $html, $matches);

        return array_values(array_filter(
            $matches[0],
            static fn (string $row): bool => str_contains($row, 'pid=' . $pid . '"')
        ));
    }

    private function footerOf(string $html): string
    {
        self::assertSame(1, preg_match('#<tfoot>.*?</tfoot>#s', $html, $matches));

        return $matches[0];
    }

    /**
     * @return array<string, array{array<string, string>}>
     */
    public static function statViewProvider(): array
    {
        return [
            'last sim'   => [['display' => 'chunk']],
            'playoffs'   => [['display' => 'playoffs']],
            'home split' => [['display' => 'split', 'split' => 'home']],
        ];
    }

    /**
     * @param array<string, string> $view
     */
    #[DataProvider('statViewProvider')]
    public function testOwnRosterStatRowIsUnchangedByAnIncomingPlayer(array $view): void
    {
        $this->seedStatGame($view['display']);

        $without = $this->rowsForPid($this->statViewHtml($view), self::PID);
        $with = $this->rowsForPid($this->statViewHtml($view, self::INCOMING_PID), self::PID);

        self::assertCount(1, $without);
        self::assertSame($without, $with);
    }

    /**
     * @param array<string, string> $view
     */
    #[DataProvider('statViewProvider')]
    public function testIncomingPlayerAppearsInStatViews(array $view): void
    {
        $this->seedStatGame($view['display']);

        $html = $this->statViewHtml($view, self::INCOMING_PID);
        $incoming = $this->rowsForPid($html, self::INCOMING_PID);
        $own = $this->rowsForPid($html, self::PID);

        self::assertCount(1, $incoming);
        self::assertCount(1, $own);
        self::assertStringContainsString('37.0', $incoming[0]);
        self::assertGreaterThan(strpos($html, $own[0]), strpos($html, $incoming[0]));
    }

    /**
     * @param array<string, string> $view
     */
    #[DataProvider('statViewProvider')]
    public function testTeammateOfIncomingPlayerStaysOutOfStatViews(array $view): void
    {
        $this->seedStatGame($view['display']);

        $html = $this->statViewHtml($view, self::INCOMING_PID);

        self::assertCount(1, $this->rowsForPid($html, self::INCOMING_PID));
        self::assertSame([], $this->rowsForPid($html, self::TEAMMATE_PID));
    }

    /**
     * @param array<string, string> $view
     */
    #[DataProvider('statViewProvider')]
    public function testOwnPlayerInAddPidsIsListedOnce(array $view): void
    {
        $this->seedStatGame($view['display']);

        $without = $this->rowsForPid($this->statViewHtml($view), self::PID);
        $with = $this->rowsForPid($this->statViewHtml($view, self::PID), self::PID);

        self::assertCount(1, $with);
        self::assertSame($without, $with);
    }

    public function testIncomingPlayerIsMissingFromASplitHeHasNoGamesIn(): void
    {
        $this->seedStatGame('split');

        $html = $this->statViewHtml(['display' => 'split', 'split' => 'road'], self::INCOMING_PID);

        self::assertSame([], $this->rowsForPid($html, self::INCOMING_PID));
    }

    /**
     * @return array<string, array{array<string, string>}>
     */
    public static function footerViewProvider(): array
    {
        return [
            'last sim' => [['display' => 'chunk']],
            'playoffs' => [['display' => 'playoffs']],
        ];
    }

    /**
     * @param array<string, string> $view
     */
    #[DataProvider('footerViewProvider')]
    public function testTeamFooterIgnoresIncomingPlayer(array $view): void
    {
        $date = $this->seedStatGame($view['display']);
        $season = new \Season\Season($this->db);
        $this->insertFranchiseSeasonRow(self::TEAM_ID, $season->endingYear, 'CharTest');
        $this->insertFranchiseSeasonRow(self::OTHER_TEAM_ID, $season->endingYear, 'CharPartner');
        // Both teams get team totals, so a footer built from the wrong team would differ.
        $this->insertTeamBoxscoreRow($date, 'Visitor', 1, 1, self::TEAM_ID);
        $this->insertTeamBoxscoreRow($date, 'CharTest', 1, 1, self::TEAM_ID);
        $this->insertTeamBoxscoreRow($date, 'Visitor', 2, 1, self::OTHER_TEAM_ID);
        $this->insertTeamBoxscoreRow($date, 'CharPartner', 2, 1, self::OTHER_TEAM_ID);

        $without = $this->footerOf($this->statViewHtml($view));
        $with = $this->footerOf($this->statViewHtml($view, self::INCOMING_PID));

        self::assertStringContainsString('CharTest Offense', $without);
        self::assertSame($without, $with);
    }

    public function testIncomingPlayerCountsOnlyGamesInvolvingHisCurrentTeam(): void
    {
        $this->seedStatGame('split');
        $view = ['display' => 'split', 'split' => 'home'];
        $before = $this->rowsForPid($this->statViewHtml($view, self::INCOMING_PID), self::INCOMING_PID);

        $season = new \Season\Season($this->db);
        // A game for a former team: team 98 is not on the floor.
        $this->insertPlayerBoxscoreRow(
            sprintf('%d-01-16', $season->endingYear),
            self::INCOMING_PID,
            'Incoming Pinner',
            'PG',
            self::TEAM_ID,
            1,
            1,
            11
        );
        $after = $this->rowsForPid($this->statViewHtml($view, self::INCOMING_PID), self::INCOMING_PID);

        self::assertCount(1, $before);
        self::assertSame($before, $after);
    }

    // ── Caption view dropdown (moved into the preview panel by the client) ──

    /**
     * Render one preview request and return its single view dropdown.
     *
     * @param array<string, string> $view
     */
    private function captionSelectFor(array $view, ?\Season\Season $season = null): \DOMElement
    {
        $html = (string) ($this->invoke(['teamid' => (string) self::TEAM_ID] + $view, $season)['html'] ?? '');
        self::assertNotSame('', $html);

        $document = new \DOMDocument();
        $previous = libxml_use_internal_errors(true);
        $document->loadHTML('<?xml encoding="UTF-8">' . $html);
        libxml_clear_errors();
        libxml_use_internal_errors($previous);
        $xpath = new \DOMXPath($document);

        $dropdowns = $xpath->query(
            "//caption[contains(concat(' ', @class, ' '), ' team-table-caption ')]"
            . "//div[contains(concat(' ', @class, ' '), ' ibl-view-dropdown ')]"
        );
        self::assertInstanceOf(\DOMNodeList::class, $dropdowns);
        self::assertSame(1, $dropdowns->length);

        $selects = $xpath->query(
            ".//select[contains(concat(' ', @class, ' '), ' ibl-view-select ')]",
            $dropdowns->item(0)
        );
        self::assertInstanceOf(\DOMNodeList::class, $selects);
        self::assertSame(1, $selects->length);
        $select = $selects->item(0);
        self::assertInstanceOf(\DOMElement::class, $select);

        return $select;
    }

    /**
     * @return list<string>
     */
    private function optionValues(\DOMElement $select): array
    {
        $values = [];
        foreach ($select->getElementsByTagName('option') as $option) {
            $values[] = $option->getAttribute('value');
        }

        return $values;
    }

    private function selectedValue(\DOMElement $select): string
    {
        $selected = [];
        foreach ($select->getElementsByTagName('option') as $option) {
            if ($option->hasAttribute('selected')) {
                $selected[] = $option->getAttribute('value');
            }
        }
        self::assertCount(1, $selected);

        return $selected[0];
    }

    public function testCaptionCarriesExactlyOneViewDropdown(): void
    {
        $values = $this->optionValues($this->captionSelectFor(['display' => 'ratings']));

        foreach (['ratings', 'total_s', 'avg_s', 'per36mins', 'chunk', 'contracts'] as $expected) {
            self::assertContains($expected, $values);
        }
        self::assertNotSame([], array_filter(
            $values,
            static fn (string $value): bool => str_starts_with($value, 'split:')
        ));
    }

    /**
     * The preview panel has no other way to reach these five views. The page's
     * own dropdown offers them too, before the first answer and after a failed one.
     */
    #[DataProvider('everyPhaseProvider')]
    public function testEveryPhaseOffersTheFiveMainViews(string $phase): void
    {
        $season = new \Season\Season($this->db);
        $season->phase = $phase;

        $served = $this->optionValues($this->captionSelectFor(['display' => 'ratings'], $season));
        $page = \Trading\TradePreviewViewDropdownView::render('view', '102030', 'A0B0C0');

        foreach (['ratings', 'total_s', 'avg_s', 'per36mins', 'contracts'] as $view) {
            self::assertContains($view, $served);
            self::assertStringContainsString('<option value="' . $view . '">', $page);

            $select = $this->captionSelectFor(['display' => $view], $season);
            self::assertSame($view, $this->selectedValue($select));
        }
    }

    /**
     * @return array<string, array{string}>
     */
    public static function everyPhaseProvider(): array
    {
        return [
            'Preseason' => ['Preseason'],
            'HEAT' => ['HEAT'],
            'Regular Season' => ['Regular Season'],
            'Playoffs' => ['Playoffs'],
            'Draft' => ['Draft'],
            'Free Agency' => ['Free Agency'],
        ];
    }

    /** Every team's dropdown text has to be readable on that team's color. */
    public function testDropdownTextIsReadableOnEveryTeamColor(): void
    {
        $result = $this->db->query('SELECT team_name, color1, color2 FROM ibl_team_info');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $teams = $result->fetch_all(MYSQLI_ASSOC);
        self::assertGreaterThan(28, count($teams));

        foreach ($teams as $team) {
            $color = \UI\TableStyles::sanitizeColor((string) $team['color1']);
            $text = \Trading\TradePreviewViewDropdownView::textColor((string) $team['color1'], (string) $team['color2']);

            self::assertGreaterThanOrEqual(
                4.5,
                self::contrastRatio($color, $text),
                $team['team_name'] . ": #{$text} on #{$color}"
            );
        }
    }

    /** WCAG 2 contrast, worked out here so the test does not trust the helper. */
    private static function contrastRatio(string $hexA, string $hexB): float
    {
        $luminance = static function (string $hex): float {
            $channels = array_map(
                static function (string $pair): float {
                    $value = hexdec($pair) / 255;

                    return $value <= 0.04045 ? $value / 12.92 : (($value + 0.055) / 1.055) ** 2.4;
                },
                str_split($hex, 2)
            );

            return 0.2126 * $channels[0] + 0.7152 * $channels[1] + 0.0722 * $channels[2];
        };
        $a = $luminance($hexA);
        $b = $luminance($hexB);

        return (max($a, $b) + 0.05) / (min($a, $b) + 0.05);
    }

    public function testSplitRequestSelectsItsOwnOption(): void
    {
        $splits = array_values(array_filter(
            $this->optionValues($this->captionSelectFor(['display' => 'ratings'])),
            static fn (string $value): bool => str_starts_with($value, 'split:')
        ));
        self::assertNotSame([], $splits);
        $key = substr($splits[0], strlen('split:'));

        $select = $this->captionSelectFor(['display' => 'split', 'split' => $key]);

        self::assertSame('split:' . $key, $this->selectedValue($select));
    }

    public function testInvalidSplitSelectsRatings(): void
    {
        $select = $this->captionSelectFor(['display' => 'split', 'split' => 'not-a-split']);

        self::assertSame('ratings', $this->selectedValue($select));
    }

    // ── Cash lands under the season it was offered for ─────────────

    #[DataProvider('cashYearPhaseProvider')]
    public function testCashShowsUnderItsOwnSeasonInEveryPhase(string $phase, string $startYear, string $expected): void
    {
        $season = new \Season\Season($this->db);
        $season->phase = $phase;

        $decoded = $this->invoke([
            'teamid' => '99',
            'display' => 'contracts',
            'userTeam' => 'CharTest',
            'partnerTeam' => 'CharPartner',
            'userTeamId' => '99',
            'cashStartYear' => $startYear,
            'cashEndYear' => '6',
            'userCash2' => '100',
            'userCash3' => '33',
        ], $season);

        self::assertSame(1, preg_match('~<tr[^>]*data-cash-row.*?</tr>~s', (string) ($decoded['html'] ?? ''), $row));
        preg_match_all('~<td class="[^"]*col-salary[^"]*">([^<]*)~', $row[0], $cells);
        self::assertSame($expected, implode(',', $cells[1]));
    }

    /**
     * The Draft and Free Agency table starts at next season, so year 2 is its first column.
     *
     * @return array<string, array{string, string, string}>
     */
    public static function cashYearPhaseProvider(): array
    {
        return [
            'Regular Season' => ['Regular Season', '1', '0,100,33,0,0,0'],
            'Playoffs' => ['Playoffs', '2', '0,100,33,0,0,0'],
            'Draft' => ['Draft', '2', '100,33,0,0,0,0'],
            'Free Agency' => ['Free Agency', '2', '100,33,0,0,0,0'],
        ];
    }
}
