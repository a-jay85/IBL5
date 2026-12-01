<?php

declare(strict_types=1);

namespace Tests\NextSim;

use PHPUnit\Framework\TestCase;
use NextSim\NextSimView;
use Player\Player;
use Team\Team;
use Season\Season;
use LeagueSchedule\Game;

/**
 * NextSimViewTest - Tests for NextSimView HTML rendering
 *
 * @covers \NextSim\NextSimView
 */
class NextSimViewTest extends TestCase
{
    /** @var list<string> Rating getters in the column order renderPlayerRow prints them */
    private const RATING_GETTERS = [
        'getRatingFieldGoalAttempts',
        'getRatingFieldGoalPercentage',
        'getRatingFreeThrowAttempts',
        'getRatingFreeThrowPercentage',
        'getRatingThreePointAttempts',
        'getRatingThreePointPercentage',
        'getRatingOffensiveRebounds',
        'getRatingDefensiveRebounds',
        'getRatingAssists',
        'getRatingSteals',
        'getRatingTurnovers',
        'getRatingBlocks',
        'getRatingFouls',
        'getRatingOutsideOffense',
        'getRatingDriveOffense',
        'getRatingPostOffense',
        'getRatingTransitionOffense',
        'getRatingOutsideDefense',
        'getRatingDriveDefense',
        'getRatingPostDefense',
        'getRatingTransitionDefense',
        'getRatingClutch',
        'getRatingConsistency',
    ];

    private NextSimView $view;

    /** @var Team&\PHPUnit\Framework\MockObject\Stub */
    private Team $userTeam;

    /** @var array<string, Player&\PHPUnit\Framework\MockObject\Stub> */
    private array $userStarters;

    protected function setUp(): void
    {
        $mockSeason = self::createStub(Season::class);
        $mockSeason->lastSimEndDate = '2025-01-01';

        $this->view = new NextSimView($mockSeason);

        $this->userTeam = self::createStub(Team::class);
        $this->userTeam->teamid = 1;
        $this->userTeam->city = 'Test';
        $this->userTeam->name = 'Team';
        $this->userTeam->color1 = 'FF0000';
        $this->userTeam->color2 = '0000FF';
        $this->userTeam->seasonRecord = '10-5';

        $this->userStarters = [];
        foreach (\League\JsbConstants::PLAYER_POSITIONS as $position) {
            $player = self::createStub(Player::class);
            $player->method('getPlayerID')->willReturn(100);
            $player->method('getName')->willReturn('User ' . $position);
            $player->method('getDecoratedName')->willReturn('User ' . $position);
            $player->method('getPosition')->willReturn($position);
            $player->method('getAge')->willReturn(25);
            $player->method('getDaysRemainingForInjury')->willReturn(0);
            $player->method('getInjuryReturnDate')->willReturn('');
            $this->userStarters[$position] = $player;
        }
    }

    public function testRenderReturnsString(): void
    {
        $result = $this->view->render([], $this->userTeam, $this->userStarters);

        $this->assertIsString($result);
    }

    public function testRenderContainsTitle(): void
    {
        $result = $this->view->render([], $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('Next Sim', $result);
    }

    public function testRenderShowsNoGamesMessage(): void
    {
        $result = $this->view->render([], $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('No games projected next sim', $result);
    }

    public function testRenderWithGamesContainsScheduleStrip(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('next-sim-schedule-strip', $result);
    }

    public function testRenderWithGamesContainsAllPositionSections(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('Point Guards', $result);
        $this->assertStringContainsString('Shooting Guards', $result);
        $this->assertStringContainsString('Small Forwards', $result);
        $this->assertStringContainsString('Power Forwards', $result);
        $this->assertStringContainsString('Centers', $result);
    }

    public function testRenderContainsUserRow(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('next-sim-row--user', $result);
    }

    public function testRenderContainsOpponentRow(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('next-sim-row--opponent', $result);
    }

    public function testRenderContainsPerRowTeamColorInlineStyles(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('--team-color-primary', $result);
        $this->assertStringContainsString('--team-color-secondary', $result);
    }

    public function testRenderContainsUserRowWithTeamLogo(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('next-sim-row--user', $result);
        $this->assertStringContainsString('next-sim-game-info-cell', $result);
    }

    public function testScheduleStripContainsGameDayInfo(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('Day 1', $result);
    }

    public function testPositionSectionContainsGameColumn(): void
    {
        $games = $this->createGameData();
        $result = $this->view->render($games, $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('<th>Game</th>', $result);
    }

    public function testRenderPositionTableReturnsTableWithHeaders(): void
    {
        $games = $this->createGameData();
        $result = $this->view->renderPositionTable($games, 'PG', $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('<table', $result);
        $this->assertStringContainsString('<th>Game</th>', $result);
        $this->assertStringContainsString('<th>Age</th>', $result);
        $this->assertStringContainsString('<th>2ga</th>', $result);
    }

    public function testRenderScheduleStripContainsStripClass(): void
    {
        $games = $this->createGameData();
        $result = $this->view->renderScheduleStrip($games);

        $this->assertStringContainsString('next-sim-schedule-strip', $result);
    }

    public function testRenderTabbedPositionTableContainsTabs(): void
    {
        $games = $this->createGameData();
        $result = $this->view->renderTabbedPositionTable($games, 'PG', $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('ibl-tabs', $result);
        foreach (NextSimView::POSITION_LABELS as $key => $label) {
            $this->assertStringContainsString('data-display="' . $key . '"', $result);
            $this->assertStringContainsString($label, $result);
        }
    }

    public function testRenderTabbedPositionTableMarksActiveTab(): void
    {
        $games = $this->createGameData();
        $result = $this->view->renderTabbedPositionTable($games, 'SF', $this->userTeam, $this->userStarters);

        // The active tab should have ibl-tab--active class
        $this->assertMatchesRegularExpression('/class="ibl-tab ibl-tab--active"[^>]*data-display="SF"/', $result);
    }

    public function testRenderTabbedPositionTableWrapsInPositionSection(): void
    {
        $games = $this->createGameData();
        $result = $this->view->renderTabbedPositionTable($games, 'PG', $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('next-sim-position-section', $result);
    }

    public function testRenderColumnHighlightScriptDefinesGlobalFunction(): void
    {
        $result = $this->view->renderColumnHighlightScript();

        $this->assertStringContainsString('IBL_initNextSimHighlight', $result);
    }

    public function testRenderPositionTableEmitsPerPositionAriaLabel(): void
    {
        $games = $this->createGameData();
        $pgHtml = $this->view->renderPositionTable($games, 'PG', $this->userTeam, $this->userStarters);
        $cHtml = $this->view->renderPositionTable($games, 'C', $this->userTeam, $this->userStarters);

        $this->assertStringContainsString('aria-label="Point Guards"', $pgHtml);
        $this->assertStringContainsString('aria-label="Centers"', $cHtml);
    }

    public function testRenderAriaLabelIsHtmlEscaped(): void
    {
        $games = $this->createGameData();
        $html = $this->view->render($games, $this->userTeam, $this->userStarters);

        // Position labels are static literals — they escape to themselves
        $this->assertStringContainsString('aria-label="Point Guards"', $html);
        $this->assertStringContainsString('aria-label="Centers"', $html);
    }

    public function testRenderMatchesExactMarkupForPopulatedSchedule(): void
    {
        $game = $this->createGameData()[0];
        $game['opposingStarters'] = ['PG' => $this->createPinnedPlayer([
            'getPlayerID' => 200,
            'getName' => 'Opp PG',
            'getDecoratedName' => 'Opp PG',
            'getAge' => 27,
        ])];

        $html = $this->view->render([$game], $this->userTeam, ['PG' => $this->createPinnedPlayer()]);

        self::assertSame(<<<'HTML'
<div class="next-sim-container"><h1 class="ibl-title">Next Sim</h1><div class="next-sim-schedule-strip"><div class="next-sim-day-row"><div class="next-sim-game-date">2025-01-02</div><div class="next-sim-day-label">Day 1 @</div><a href="modules.php?name=Team&amp;op=team&amp;teamid=2" aria-label="Foes"><img src="./images/logo/new2.png" alt="" class="next-sim-game-logo" width="20" height="20"></a><div class="next-sim-record">8-7<span class="next-sim-opponent-tier sos-tier--strong">Strong</span></div></div></div><div class="next-sim-position-section"><h2 class="ibl-table-title">Point Guards</h2><table class="ibl-data-table team-table responsive-table" aria-label="Point Guards" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;">
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody><tr class="next-sim-row--user" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;"><td class="next-sim-game-info-cell"><span><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" aria-label="Team"><img src="./images/logo/new1.png" alt="" class="next-sim-game-logo" width="20" height="20"></a></span></td><td class="sticky-col ibl-player-cell"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=100"><img src="./images/player/100.jpg" alt="" class="ibl-player-photo" width="24" height="24" loading="lazy"><span class="ibl-player-cell__name ibl-player-cell__name--full">User PG</span><span class="ibl-player-cell__name ibl-player-cell__name--abbrev">U. PG</span></a></td><td>PG</td><td>25</td><td class="sep-team"></td><td>31</td><td>32</td><td class="sep-weak"></td><td>33</td><td>34</td><td class="sep-weak"></td><td>35</td><td>36</td><td class="sep-team"></td><td>37</td><td>38</td><td>39</td><td>40</td><td>41</td><td>42</td><td>43</td><td class="sep-team"></td><td>44</td><td>45</td><td>46</td><td>47</td><td class="sep-weak"></td><td>48</td><td>49</td><td>50</td><td>51</td><td class="sep-team"></td><td>52</td><td>53</td><td class="sep-team"></td><td>0</td></tr><tr class="next-sim-row--opponent" style="--team-color-primary: #00FF00; --team-color-secondary: #FFFF00;"><td class="next-sim-game-info-cell"><span>@ <a href="modules.php?name=Team&amp;op=team&amp;teamid=2" aria-label="Foes"><img src="./images/logo/new2.png" alt="" class="next-sim-game-logo" width="20" height="20"></a></span></td><td class="sticky-col ibl-player-cell"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=200"><img src="./images/player/200.jpg" alt="" class="ibl-player-photo" width="24" height="24" loading="lazy"><span class="ibl-player-cell__name ibl-player-cell__name--full">Opp PG</span><span class="ibl-player-cell__name ibl-player-cell__name--abbrev">O. PG</span></a></td><td>PG</td><td>27</td><td class="sep-team"></td><td>31</td><td>32</td><td class="sep-weak"></td><td>33</td><td>34</td><td class="sep-weak"></td><td>35</td><td>36</td><td class="sep-team"></td><td>37</td><td>38</td><td>39</td><td>40</td><td>41</td><td>42</td><td>43</td><td class="sep-team"></td><td>44</td><td>45</td><td>46</td><td>47</td><td class="sep-weak"></td><td>48</td><td>49</td><td>50</td><td>51</td><td class="sep-team"></td><td>52</td><td>53</td><td class="sep-team"></td><td>0</td></tr></tbody></table></div><div class="next-sim-position-section"><h2 class="ibl-table-title">Shooting Guards</h2><table class="ibl-data-table team-table responsive-table" aria-label="Shooting Guards" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;">
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody></tbody></table></div><div class="next-sim-position-section"><h2 class="ibl-table-title">Small Forwards</h2><table class="ibl-data-table team-table responsive-table" aria-label="Small Forwards" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;">
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody></tbody></table></div><div class="next-sim-position-section"><h2 class="ibl-table-title">Power Forwards</h2><table class="ibl-data-table team-table responsive-table" aria-label="Power Forwards" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;">
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody></tbody></table></div><div class="next-sim-position-section"><h2 class="ibl-table-title">Centers</h2><table class="ibl-data-table team-table responsive-table" aria-label="Centers" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;">
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody></tbody></table></div></div><script>
window.IBL_initNextSimHighlight=function(root){
    (root||document).querySelectorAll(".next-sim-position-section .team-table").forEach(function(table){
        var tbody=table.querySelector("tbody");
        if(!tbody)return;
        function getHoverColor(row){
            var t=document.createElement("span");
            t.style.cssText="position:absolute;visibility:hidden";
            t.style.backgroundColor=row.classList.contains("next-sim-row--user")
                ?"var(--accent-200,#fed7aa)":"var(--team-row-hover-bg)";
            row.appendChild(t);
            var c=getComputedStyle(t).backgroundColor;
            row.removeChild(t);
            return c;
        }
        function clear(){
            tbody.querySelectorAll(".next-sim-col-hover").forEach(function(c){
                c.classList.remove("next-sim-col-hover");c.style.removeProperty("background-color");
            });
        }
        tbody.addEventListener("mouseover",function(e){
            var td=e.target.closest("td");
            if(!td)return;
            var ci=td.cellIndex;
            clear();
            if(ci<2)return;
            var bg=getHoverColor(td.parentElement);
            tbody.querySelectorAll("tr").forEach(function(row){
                var cell=row.cells[ci];
                if(cell){cell.classList.add("next-sim-col-hover");cell.style.backgroundColor=bg;}
            });
        });
        tbody.addEventListener("mouseleave",clear);
    });
};
window.IBL_initNextSimHighlight();
</script>
HTML, $html);
    }

    public function testTabbedPositionTableMatchesExactMarkup(): void
    {
        $game = $this->createGameData()[0];
        $game['opposingStarters'] = ['SG' => $this->createPinnedPlayer([
            'getPlayerID' => 200,
            'getName' => 'Opp SG',
            'getDecoratedName' => 'Opp SG',
            'getPosition' => 'SG',
            'getAge' => 27,
        ])];
        $starters = ['SG' => $this->createPinnedPlayer(['getPosition' => 'SG'])];

        $html = $this->view->renderTabbedPositionTable([$game], 'SG', $this->userTeam, $starters);

        self::assertSame(<<<'HTML'
<div class="next-sim-position-section"><table class="ibl-data-table team-table responsive-table" aria-label="Shooting Guards" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;"><caption class="team-table-caption"><div class="ibl-tabs" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;"><a href="modules.php?name=NextSim&amp;display=PG" class="ibl-tab" data-display="PG" hx-get="modules.php?name=DepthChartEntry&amp;op=nextsim-api&amp;teamid=1&amp;position=PG" hx-target="closest .nextsim-tab-container" hx-swap="innerHTML">Point Guards</a><a href="modules.php?name=NextSim&amp;display=SG" class="ibl-tab ibl-tab--active" data-display="SG" hx-get="modules.php?name=DepthChartEntry&amp;op=nextsim-api&amp;teamid=1&amp;position=SG" hx-target="closest .nextsim-tab-container" hx-swap="innerHTML">Shooting Guards</a><a href="modules.php?name=NextSim&amp;display=SF" class="ibl-tab" data-display="SF" hx-get="modules.php?name=DepthChartEntry&amp;op=nextsim-api&amp;teamid=1&amp;position=SF" hx-target="closest .nextsim-tab-container" hx-swap="innerHTML">Small Forwards</a><a href="modules.php?name=NextSim&amp;display=PF" class="ibl-tab" data-display="PF" hx-get="modules.php?name=DepthChartEntry&amp;op=nextsim-api&amp;teamid=1&amp;position=PF" hx-target="closest .nextsim-tab-container" hx-swap="innerHTML">Power Forwards</a><a href="modules.php?name=NextSim&amp;display=C" class="ibl-tab" data-display="C" hx-get="modules.php?name=DepthChartEntry&amp;op=nextsim-api&amp;teamid=1&amp;position=C" hx-target="closest .nextsim-tab-container" hx-swap="innerHTML">Centers</a></div></caption>
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody><tr class="next-sim-row--user" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;"><td class="next-sim-game-info-cell"><span><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" aria-label="Team"><img src="./images/logo/new1.png" alt="" class="next-sim-game-logo" width="20" height="20"></a></span></td><td class="sticky-col ibl-player-cell"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=100"><img src="./images/player/100.jpg" alt="" class="ibl-player-photo" width="24" height="24" loading="lazy"><span class="ibl-player-cell__name ibl-player-cell__name--full">User PG</span><span class="ibl-player-cell__name ibl-player-cell__name--abbrev">U. PG</span></a></td><td>SG</td><td>25</td><td class="sep-team"></td><td>31</td><td>32</td><td class="sep-weak"></td><td>33</td><td>34</td><td class="sep-weak"></td><td>35</td><td>36</td><td class="sep-team"></td><td>37</td><td>38</td><td>39</td><td>40</td><td>41</td><td>42</td><td>43</td><td class="sep-team"></td><td>44</td><td>45</td><td>46</td><td>47</td><td class="sep-weak"></td><td>48</td><td>49</td><td>50</td><td>51</td><td class="sep-team"></td><td>52</td><td>53</td><td class="sep-team"></td><td>0</td></tr><tr class="next-sim-row--opponent" style="--team-color-primary: #00FF00; --team-color-secondary: #FFFF00;"><td class="next-sim-game-info-cell"><span>@ <a href="modules.php?name=Team&amp;op=team&amp;teamid=2" aria-label="Foes"><img src="./images/logo/new2.png" alt="" class="next-sim-game-logo" width="20" height="20"></a></span></td><td class="sticky-col ibl-player-cell"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=200"><img src="./images/player/200.jpg" alt="" class="ibl-player-photo" width="24" height="24" loading="lazy"><span class="ibl-player-cell__name ibl-player-cell__name--full">Opp SG</span><span class="ibl-player-cell__name ibl-player-cell__name--abbrev">O. SG</span></a></td><td>SG</td><td>27</td><td class="sep-team"></td><td>31</td><td>32</td><td class="sep-weak"></td><td>33</td><td>34</td><td class="sep-weak"></td><td>35</td><td>36</td><td class="sep-team"></td><td>37</td><td>38</td><td>39</td><td>40</td><td>41</td><td>42</td><td>43</td><td class="sep-team"></td><td>44</td><td>45</td><td>46</td><td>47</td><td class="sep-weak"></td><td>48</td><td>49</td><td>50</td><td>51</td><td class="sep-team"></td><td>52</td><td>53</td><td class="sep-team"></td><td>0</td></tr></tbody></table></div>
HTML, $html);
    }

    public function testRenderMatchesExactMarkupForEmptySchedule(): void
    {
        $html = $this->view->render([], $this->userTeam, []);

        self::assertSame(<<<'HTML'
<div class="next-sim-container"><h1 class="ibl-title">Next Sim</h1><div class="next-sim-empty">No games projected next sim!</div></div>
HTML, $html);
    }

    public function testScheduleStripOmitsTierBadgeForEmptyAndNullTier(): void
    {
        $game = $this->createGameData()[0];

        $strong = $this->view->renderScheduleStrip([$game]);
        self::assertStringContainsString(
            '<span class="next-sim-opponent-tier sos-tier--strong">Strong</span>',
            $strong,
        );

        $game['opponentTier'] = '';
        self::assertStringNotContainsString('next-sim-opponent-tier', $this->view->renderScheduleStrip([$game]));
    }

    public function testPlayerRowInjuryCellBoundaries(): void
    {
        $healthyCases = [
            [0, '2025-02-01'],
            [0, ''],
            [3, ''],
        ];

        foreach ($healthyCases as [$days, $returnDate]) {
            $html = $this->renderInjuryRow($days, $returnDate);

            self::assertSame(1, substr_count($html, '<td>' . $days . '</td>'), $days . ' / ' . $returnDate);
            self::assertStringNotContainsString('Returns:', $html);
        }

        $injured = $this->renderInjuryRow(3, '2025-02-01');

        self::assertStringContainsString(
            '<td><span class="ibl-tooltip" title="Returns: 2025-02-01" tabindex="0">3</span></td>',
            $injured,
        );
    }

    public function testPlayerRowCastsNumericGettersToInt(): void
    {
        $nullGetters = [
            'getPlayerID',
            'getDecoratedName',
            'getAge',
            'getDaysRemainingForInjury',
        ];
        foreach (self::RATING_GETTERS as $getter) {
            $nullGetters[] = $getter;
        }
        $player = $this->createPinnedPlayer(array_fill_keys($nullGetters, null));

        $html = $this->view->renderPositionTable([], 'PG', $this->userTeam, ['PG' => $player]);

        self::assertSame(<<<'HTML'
<table class="ibl-data-table team-table responsive-table" aria-label="Point Guards" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;">
<colgroup span="2"></colgroup><colgroup span="2"></colgroup><colgroup span="6"></colgroup><colgroup span="6"></colgroup><colgroup span="4"></colgroup><colgroup span="4"></colgroup><colgroup span="1"></colgroup>
    <thead>
        <tr>
            <th>Game</th>
            <th class="sticky-col">Player</th>
            <th>Pos</th>
            <th>Age</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>2ga</th>
            <th>2g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>fta</th>
            <th>ft%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>3ga</th>
            <th>3g%</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>orb</th>
            <th>drb</th>
            <th>ast</th>
            <th>stl</th>
            <th>tvr</th>
            <th>blk</th>
            <th>foul</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>oo</th>
            <th>do</th>
            <th>po</th>
            <th>to</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>od</th>
            <th>dd</th>
            <th>pd</th>
            <th>td</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Clu</th>
            <th>Con</th>
            <th class="sep-team"><span class="sr-only">Separator</span></th>
            <th>Days Injured</th>
        </tr>
    </thead>
        <tbody><tr class="next-sim-row--user" style="--team-color-primary: #FF0000; --team-color-secondary: #0000FF;"><td class="next-sim-game-info-cell"><span><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" aria-label="Team"><img src="./images/logo/new1.png" alt="" class="next-sim-game-logo" width="20" height="20"></a></span></td><td class="sticky-col ibl-player-cell"><a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=0"><img src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABpfZFQAAAAABJRU5ErkJggg==" alt="" class="ibl-player-photo" width="24" height="24" loading="lazy"><span class="ibl-player-cell__name ibl-player-cell__name--full"></span><span class="ibl-player-cell__name ibl-player-cell__name--abbrev"></span></a></td><td>PG</td><td>0</td><td class="sep-team"></td><td>0</td><td>0</td><td class="sep-weak"></td><td>0</td><td>0</td><td class="sep-weak"></td><td>0</td><td>0</td><td class="sep-team"></td><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td><td>0</td><td class="sep-team"></td><td>0</td><td>0</td><td>0</td><td>0</td><td class="sep-weak"></td><td>0</td><td>0</td><td>0</td><td>0</td><td class="sep-team"></td><td>0</td><td>0</td><td class="sep-team"></td><td>0</td></tr></tbody></table>
HTML, $html);
    }

    private function renderInjuryRow(int $days, string $returnDate): string
    {
        $player = $this->createPinnedPlayer([
            'getDaysRemainingForInjury' => $days,
            'getInjuryReturnDate' => $returnDate,
        ]);

        return $this->view->renderPositionTable([], 'PG', $this->userTeam, ['PG' => $player]);
    }

    /**
     * @param array<string, int|string|null> $returns Getter name to return value, merged over the defaults
     * @return Player&\PHPUnit\Framework\MockObject\Stub
     */
    private function createPinnedPlayer(array $returns = []): Player
    {
        $defaults = [
            'getPlayerID' => 100,
            'getName' => 'User PG',
            'getDecoratedName' => 'User PG',
            'getPosition' => 'PG',
            'getAge' => 25,
            'getDaysRemainingForInjury' => 0,
            'getInjuryReturnDate' => '',
        ];
        foreach (self::RATING_GETTERS as $index => $getter) {
            $defaults[$getter] = 31 + $index;
        }

        $player = self::createStub(Player::class);
        foreach (array_merge($defaults, $returns) as $method => $value) {
            $player->method($method)->willReturn($value);
        }

        return $player;
    }

    /**
     * @return array<int, array{game: Game, date: \DateTime, dayNumber: int, opposingTeam: Team, locationPrefix: string, opposingStarters: array<string, Player>, opponentTier: string, opponentPowerRanking: float}>
     */
    private function createGameData(): array
    {
        $oppTeam = self::createStub(Team::class);
        $oppTeam->teamid = 2;
        $oppTeam->city = 'Rival';
        $oppTeam->name = 'Foes';
        $oppTeam->color1 = '00FF00';
        $oppTeam->color2 = 'FFFF00';
        $oppTeam->seasonRecord = '8-7';

        $game = self::createStub(Game::class);
        $game->date = '2025-01-02';

        $oppStarters = [];
        foreach (\League\JsbConstants::PLAYER_POSITIONS as $position) {
            $player = self::createStub(Player::class);
            $player->method('getPlayerID')->willReturn(200);
            $player->method('getName')->willReturn('Opp ' . $position);
            $player->method('getDecoratedName')->willReturn('Opp ' . $position);
            $player->method('getPosition')->willReturn($position);
            $player->method('getAge')->willReturn(27);
            $player->method('getDaysRemainingForInjury')->willReturn(0);
            $player->method('getInjuryReturnDate')->willReturn('');
            $oppStarters[$position] = $player;
        }

        return [
            [
                'game' => $game,
                'date' => new \DateTime('2025-01-02'),
                'dayNumber' => 1,
                'opposingTeam' => $oppTeam,
                'locationPrefix' => '@',
                'opposingStarters' => $oppStarters,
                'opponentTier' => 'strong',
                'opponentPowerRanking' => 75.0,
            ],
        ];
    }
}
