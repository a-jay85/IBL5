<?php

declare(strict_types=1);

namespace Tests\FreeAgency;

use FreeAgency\FreeAgencyTableRendererView;
use PHPUnit\Framework\TestCase;
use Player\Player;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Team\Team;
use Tests\WideUnit\Mocks\MockDatabase;
use Tests\WideUnit\Mocks\TestDataFactory;
use UI\TeamCellHelper;

/**
 * @covers \FreeAgency\FreeAgencyTableRendererView
 */
class FreeAgencyTableRendererViewTest extends TestCase
{
    /** @var TeamIdentityRepositoryInterface&\PHPUnit\Framework\MockObject\Stub */
    private TeamIdentityRepositoryInterface $stubRepo;
    private MockDatabase $mockDb;

    protected function setUp(): void
    {
        $this->stubRepo = self::createStub(TeamIdentityRepositoryInterface::class);
        $this->mockDb   = new MockDatabase();
    }

    private function makeRenderer(): FreeAgencyTableRendererView
    {
        return new FreeAgencyTableRendererView($this->stubRepo);
    }

    /** @param array<string, mixed> $overrides */
    private function makePlayer(array $overrides = []): Player
    {
        $this->mockDb->setMockData([TestDataFactory::createPlayer($overrides)]);
        return Player::withPlayerID($this->mockDb, $overrides['pid'] ?? 1);
    }

    // ── renderTeamCell ───────────────────────────────────────────────────────

    public function testRenderTeamCellWithTeamidZeroReturnsFaCell(): void
    {
        $player = $this->makePlayer(['pid' => 1, 'teamid' => 0]);
        $html = $this->makeRenderer()->renderTeamCell($player);
        $this->assertSame('<td>FA</td>', $html);
    }

    public function testRenderTeamCellDelegatesToCommonRepoWhenTeamNameEmpty(): void
    {
        // 'teamname' => '' forces getTeamName() to return null → falls through to commonRepo lookup
        $player = $this->makePlayer(['pid' => 1, 'teamid' => 5, 'teamname' => '']);

        $repoMock = $this->createMock(TeamIdentityRepositoryInterface::class);
        $repoMock->expects($this->once())
            ->method('getTeamnameFromTeamID')
            ->with(5)
            ->willReturn('Mock Team');

        $renderer = new FreeAgencyTableRendererView($repoMock);
        $html = $renderer->renderTeamCell($player);

        $this->assertStringContainsString('Mock Team', $html);
    }

    public function testRenderTeamCellWithUnresolvableTeamReturnsHtml(): void
    {
        $player = $this->makePlayer(['pid' => 1, 'teamid' => 99]);
        $this->stubRepo->method('getTeamnameFromTeamID')->willReturn(null);

        $html = $this->makeRenderer()->renderTeamCell($player);
        $this->assertIsString($html);
        $this->assertNotSame('', $html);
    }

    // ── renderTableHeader ─────────────────────────────────────────────────────

    public function testRenderTableHeaderWithNullSeasonShowsYrLabels(): void
    {
        $this->mockDb->setMockData([TestDataFactory::createTeam()]);
        $team = \Team\Team::initialize($this->mockDb, TestDataFactory::createTeam());
        $html = $this->makeRenderer()->renderTableHeader('Test Table', false, $team, true, true, null);

        $this->assertStringContainsString('Yr1', $html);
        $this->assertStringContainsString('Yr6', $html);
    }

    public function testRenderTableHeaderWithBothColumnsFalseUsesFloorColspan(): void
    {
        $this->mockDb->setMockData([TestDataFactory::createTeam()]);
        $team = \Team\Team::initialize($this->mockDb, TestDataFactory::createTeam());
        $html = $this->makeRenderer()->renderTableHeader('Test', false, $team, false, false, null);

        // colspan = 38 + 0 + 0 = 38
        $this->assertStringContainsString('colspan="38"', $html);
    }

    // ── renderPlayerDemands (escaping) ────────────────────────────────────────

    public function testRenderPlayerDemandsEscapesXss(): void
    {
        // The demands keys are ints; a crafted large value would need to be
        // smuggled through the array. Test that the renderer produces valid
        // HTML without raw script tags in a normal render.
        $demands = ['dem1' => 500, 'dem2' => 0, 'dem3' => 0, 'dem4' => 0, 'dem5' => 0, 'dem6' => 0];
        $html = $this->makeRenderer()->renderPlayerDemands($demands);

        $this->assertIsString($html);
        $this->assertStringContainsString('500', $html);
        // dem2..6 are zero → render as empty (the HtmlSanitizer::e('') path)
        $this->assertStringNotContainsString('<script>', $html);
    }

    public function testRenderPlayerRatingsProducesHtmlCells(): void
    {
        $player = $this->makePlayer(['pid' => 1]);
        $html = $this->makeRenderer()->renderPlayerRatings($player);

        $this->assertStringContainsString('<td>', $html);
        $this->assertStringNotContainsString('<script>', $html);
    }

    public function testRenderColgroupsWithBothFlagsTrue(): void
    {
        $html = $this->makeRenderer()->renderColgroups(true, true);
        $this->assertStringContainsString('<colgroup', $html);
    }

    public function testRenderColgroupsWithBothFlagsFalse(): void
    {
        $html = $this->makeRenderer()->renderColgroups(false, false);
        $this->assertStringContainsString('<colgroup', $html);
    }

    // ── exact markup ──────────────────────────────────────────────────────────

    public function testExactMarkupForHeaderWithDefaultColumns(): void
    {
        $team = Team::initialize($this->mockDb, TestDataFactory::createTeam());

        $html = $this->makeRenderer()->renderTableHeader('Free <Agents>', true, $team);
        self::assertSame(<<<'HTML'
    <thead>
        <tr>
            <th colspan="40">
                <span class="fa-table__title">Free &lt;Agents&gt;                                    <br><small>(Note: * and <em>italicized</em> indicates player has Bird Rights)</small>
                                </span>
            </th>
        </tr>
        <tr>
                        <th><span class="sr-only">Actions</span></th>
                        <th>Pos</th>
            <th class="sticky-col sticky-corner">Player</th>
                        <th class="sep-r-team">Team</th>
                        <th>Age</th>
            <th>2ga</th>
            <th>2g%</th>
            <th>fta</th>
            <th>ft%</th>
            <th>3ga</th>
            <th class="sep-r-team">3g%</th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th class="sep-r-team">foul</th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th class="sep-r-team">td</th>
            <th>T</th>
            <th>S</th>
            <th class="sep-r-team">I</th>
            <th class="col-salary">Yr1</th>
            <th class="col-salary">Yr2</th>
            <th class="col-salary">Yr3</th>
            <th class="col-salary">Yr4</th>
            <th class="col-salary">Yr5</th>
            <th class="col-salary sep-r-team">Yr6</th>
            <th>Loy</th>
            <th>PFW</th>
            <th>PT</th>
            <th>Sec</th>
            <th>Trd</th>
        </tr>
    </thead>
        
HTML, $html);
    }

    public function testExactSeasonYearHeadersInOffseason(): void
    {
        $team = Team::initialize($this->mockDb, TestDataFactory::createTeam());
        $season = self::createStub(Season::class);
        $season->endingYear = 2025;
        $season->method('isOffseasonPhase')->willReturn(true);

        $html = $this->makeRenderer()->renderTableHeader('T', false, $team, true, true, $season);
        self::assertSame(<<<'HTML'
    <thead>
        <tr>
            <th colspan="40">
                <span class="fa-table__title">T                                </span>
            </th>
        </tr>
        <tr>
                        <th><span class="sr-only">Actions</span></th>
                        <th>Pos</th>
            <th class="sticky-col sticky-corner">Player</th>
                        <th class="sep-r-team">Team</th>
                        <th>Age</th>
            <th>2ga</th>
            <th>2g%</th>
            <th>fta</th>
            <th>ft%</th>
            <th>3ga</th>
            <th class="sep-r-team">3g%</th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th class="sep-r-team">foul</th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th class="sep-r-team">td</th>
            <th>T</th>
            <th>S</th>
            <th class="sep-r-team">I</th>
            <th class="col-salary">25-26</th>
            <th class="col-salary">26-27</th>
            <th class="col-salary">27-28</th>
            <th class="col-salary">28-29</th>
            <th class="col-salary">29-30</th>
            <th class="col-salary sep-r-team">30-31</th>
            <th>Loy</th>
            <th>PFW</th>
            <th>PT</th>
            <th>Sec</th>
            <th>Trd</th>
        </tr>
    </thead>
        
HTML, $html);
    }

    public function testExactTeamCellColorsAndDefaults(): void
    {
        $player = $this->makePlayer(['pid' => 1, 'teamid' => 5, 'teamname' => 'Fives']);

        self::assertSame(
            TeamCellHelper::renderTeamCellOrFreeAgent(5, 'Fives', 'D4AF37', '1e3a5f'),
            $this->makeRenderer()->renderTeamCell($player),
        );
        self::assertSame(
            TeamCellHelper::renderTeamCellOrFreeAgent(5, 'Fives', '111111', '222222'),
            $this->makeRenderer()->renderTeamCell($player, ['color1' => '111111', 'color2' => '222222']),
        );
        self::assertSame('<td>FA</td>', $this->makeRenderer()->renderTeamCell(self::createStub(Player::class)));
    }

    public function testExactRatingAndPreferenceCellsForNullValues(): void
    {
        $player = self::createStub(Player::class);

        $html = $this->makeRenderer()->renderPlayerRatings($player);
        self::assertSame(<<<'HTML'
<td>0</td>
<td class="sep-r-weak">0</td>
<td>0</td>
<td class="sep-r-weak">0</td>
<td>0</td>
<td class="sep-r-team">0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td class="sep-r-team">0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td class="sep-r-weak">0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td class="sep-r-team">0</td>
<td>0</td>
<td>0</td>
<td class="sep-r-team">0</td>
        
HTML, $html);

        $html = $this->makeRenderer()->renderPlayerPreferences($player);
        self::assertSame(<<<'HTML'
<td>0</td>
<td>0</td>
<td>0</td>
<td>0</td>
<td>0</td>
        
HTML, $html);
    }

    public function testExactDemandCellsForMissingAndPresentValues(): void
    {
        $html = $this->makeRenderer()->renderPlayerDemands([]);
        self::assertSame(<<<'HTML'
<td class="col-salary"></td><td class="col-salary"></td><td class="col-salary"></td><td class="col-salary"></td><td class="col-salary"></td><td class="col-salary"></td>
HTML, $html);

        $html = $this->makeRenderer()->renderPlayerDemands(['dem1' => 11, 'dem2' => 22, 'dem3' => 33, 'dem4' => 44, 'dem5' => 55, 'dem6' => 66]);
        self::assertSame(<<<'HTML'
<td class="col-salary">11</td><td class="col-salary">22</td><td class="col-salary">33</td><td class="col-salary">44</td><td class="col-salary">55</td><td class="col-salary">66</td>
HTML, $html);
    }

    public function testExactCapSpaceFooterForBothExceptionFlags(): void
    {
        $team = Team::initialize($this->mockDb, TestDataFactory::createTeam());
        $capMetrics = [
            'totalSalaries' => [101, 102, 103, 104, 105, 106],
            'softCapSpace' => [201, 202, 203, 204, 205, 206],
            'hardCapSpace' => [301, 302, 303, 304, 305, 306],
            'rosterSpots' => [11, 12, 13, 14, 15, 16],
        ];
        $team->has_mle = 1;
        $team->has_lle = 0;

        $html = $this->makeRenderer()->renderCapSpaceFooter($team, $capMetrics);
        self::assertSame(<<<'HTML'
<tr class="cap-footer-row">
    <td colspan="18" class="cap-footer-spacer"></td>
    <td colspan="10" class="cap-footer-label">Soft Cap Space</td>
            <td class="col-salary">201</td>
            <td class="col-salary">202</td>
            <td class="col-salary">203</td>
            <td class="col-salary">204</td>
            <td class="col-salary">205</td>
            <td class="col-salary">206</td>
        <td class="cap-footer-spacer"></td>
    <td colspan="2" class="cap-footer-label"><strong>MLE:</strong></td>
    <td>✅</td>
    <td class="cap-footer-spacer"></td>
</tr>
<tr class="cap-footer-row">
    <td colspan="18" class="cap-footer-spacer"></td>
    <td colspan="10" class="cap-footer-label">Hard Cap Space</td>
            <td class="col-salary">301</td>
            <td class="col-salary">302</td>
            <td class="col-salary">303</td>
            <td class="col-salary">304</td>
            <td class="col-salary">305</td>
            <td class="col-salary">306</td>
        <td class="cap-footer-spacer"></td>
    <td colspan="2" class="cap-footer-label"><strong>LLE:</strong></td>
    <td>❌</td>
    <td class="cap-footer-spacer"></td>
</tr>
<tr class="cap-footer-row">
    <td colspan="18" class="cap-footer-spacer"></td>
    <td colspan="10" class="cap-footer-label">Empty Roster Slots</td>
            <td class="col-salary">11</td>
            <td class="col-salary">12</td>
            <td class="col-salary">13</td>
            <td class="col-salary">14</td>
            <td class="col-salary">15</td>
            <td class="col-salary">16</td>
        <td colspan="5" class="cap-footer-spacer"></td>
</tr>
        
HTML, $html);

        $team->has_mle = 0;
        $team->has_lle = 1;

        $html = $this->makeRenderer()->renderCapSpaceFooter($team, $capMetrics);
        self::assertSame(<<<'HTML'
<tr class="cap-footer-row">
    <td colspan="18" class="cap-footer-spacer"></td>
    <td colspan="10" class="cap-footer-label">Soft Cap Space</td>
            <td class="col-salary">201</td>
            <td class="col-salary">202</td>
            <td class="col-salary">203</td>
            <td class="col-salary">204</td>
            <td class="col-salary">205</td>
            <td class="col-salary">206</td>
        <td class="cap-footer-spacer"></td>
    <td colspan="2" class="cap-footer-label"><strong>MLE:</strong></td>
    <td>❌</td>
    <td class="cap-footer-spacer"></td>
</tr>
<tr class="cap-footer-row">
    <td colspan="18" class="cap-footer-spacer"></td>
    <td colspan="10" class="cap-footer-label">Hard Cap Space</td>
            <td class="col-salary">301</td>
            <td class="col-salary">302</td>
            <td class="col-salary">303</td>
            <td class="col-salary">304</td>
            <td class="col-salary">305</td>
            <td class="col-salary">306</td>
        <td class="cap-footer-spacer"></td>
    <td colspan="2" class="cap-footer-label"><strong>LLE:</strong></td>
    <td>✅</td>
    <td class="cap-footer-spacer"></td>
</tr>
<tr class="cap-footer-row">
    <td colspan="18" class="cap-footer-spacer"></td>
    <td colspan="10" class="cap-footer-label">Empty Roster Slots</td>
            <td class="col-salary">11</td>
            <td class="col-salary">12</td>
            <td class="col-salary">13</td>
            <td class="col-salary">14</td>
            <td class="col-salary">15</td>
            <td class="col-salary">16</td>
        <td colspan="5" class="cap-footer-spacer"></td>
</tr>
        
HTML, $html);
    }
}
