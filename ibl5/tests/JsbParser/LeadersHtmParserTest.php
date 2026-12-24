<?php

declare(strict_types=1);

namespace Tests\JsbParser;

use JsbParser\LeadersHtmParser;
use PHPUnit\Framework\TestCase;

/**
 * @covers \JsbParser\LeadersHtmParser
 */
class LeadersHtmParserTest extends TestCase
{
    private string $tempDir;

    protected function setUp(): void
    {
        $this->tempDir = sys_get_temp_dir() . '/leaders_htm_test_' . uniqid();
        mkdir($this->tempDir);
    }

    protected function tearDown(): void
    {
        $files = glob($this->tempDir . '/*');
        if ($files !== false) {
            foreach ($files as $file) {
                unlink($file);
            }
        }
        rmdir($this->tempDir);
    }

    public function testSitePathAppendsLiveFolderToGivenRoot(): void
    {
        $this->assertSame('/x/ibl/IBL/Leaders.htm', LeadersHtmParser::sitePath('/x'));
    }

    public function testSitePathDefaultsToIbl5RootHoldingClasses(): void
    {
        $path = LeadersHtmParser::sitePath();

        $this->assertStringEndsWith('/ibl5/ibl/IBL/Leaders.htm', $path);
        $root = substr($path, 0, -strlen('/ibl/IBL/Leaders.htm'));
        $this->assertDirectoryExists($root . '/classes');
    }

    public function testParseFileConvertsWindows1252NamesToUtf8(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('most valuable player', [['PG', "Anete \x8ateinberga", 'Bulls']]),
        ]);
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html);

        $result = LeadersHtmParser::parseFile($path);

        $this->assertSame('Anete Šteinberga', $result['individual']['Most Valuable Player'][0]['name']);
    }

    public function testParseFileLeavesUtf8NamesUnchanged(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('most valuable player', [['PG', 'Anete Šteinberga', 'Bulls']]),
        ]);
        $path = $this->tempDir . '/Leaders.htm';
        file_put_contents($path, $html);

        $result = LeadersHtmParser::parseFile($path);

        $this->assertSame('Anete Šteinberga', $result['individual']['Most Valuable Player'][0]['name']);
    }

    public function testParseFileThrowsForMissingFile(): void
    {
        $this->expectException(\RuntimeException::class);
        $this->expectExceptionMessageIsOrContains('not found');
        LeadersHtmParser::parseFile('/nonexistent/Leaders.htm');
    }

    public function testParsesIndividualAwards(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('most valuable player', [
                ['PG', 'Stephen Curry', 'Clippers'],
                ['SF', 'LeBron James', 'Lakers'],
                ['PF', 'Kevin Durant', 'Nets'],
                ['SG', 'Kobe Bryant', 'Celtics'],
                ['C', 'Shaquille ONeal', 'Heat'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('Most Valuable Player', $result['individual']);
        $this->assertCount(5, $result['individual']['Most Valuable Player']);
        $this->assertSame('Stephen Curry', $result['individual']['Most Valuable Player'][0]['name']);
        $this->assertSame('Shaquille ONeal', $result['individual']['Most Valuable Player'][4]['name']);
    }

    public function testParsesDefensivePlayerOfTheYear(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('defensive player', [
                ['PF', 'Anthony Davis', 'Lakers'],
                ['C', 'Rudy Gobert', 'Jazz'],
                ['SF', 'Kawhi Leonard', 'Clippers'],
                ['PG', 'Jrue Holiday', 'Bucks'],
                ['SG', 'Marcus Smart', 'Celtics'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('Defensive Player of the Year', $result['individual']);
        $this->assertSame('Anthony Davis', $result['individual']['Defensive Player of the Year'][0]['name']);
    }

    public function testParsesRookieOfTheYear(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('rookie of the year', [
                ['PG', 'Victor Wembanyama', 'Spurs'],
                ['SG', 'Chet Holmgren', 'Thunder'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('Rookie of the Year', $result['individual']);
        $this->assertSame('Victor Wembanyama', $result['individual']['Rookie of the Year'][0]['name']);
    }

    public function testParsesSixthManAward(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('6th Man Award', [
                ['SG', 'Tyler Herro', 'Heat'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('6th Man Award', $result['individual']);
        $this->assertSame('Tyler Herro', $result['individual']['6th Man Award'][0]['name']);
    }

    public function testParsesStatLeaders(): void
    {
        $html = $this->buildHtml([
            $this->makeStatSection('scoring leader', [
                ['PG', 'Stephen Curry', 'Clippers', '35.77'],
                ['SF', 'LeBron James', 'Lakers', '33.21'],
                ['PF', 'Kevin Durant', 'Nets', '31.50'],
                ['SG', 'Kobe Bryant', 'Celtics', '30.12'],
                ['C', 'Joel Embiid', 'Bullets', '29.88'],
            ]),
            $this->makeStatSection('rebound leader', [
                ['C', 'Nikola Jokic', 'Nuggets', '13.44'],
                ['PF', 'Giannis Antetokounmpo', 'Bucks', '12.77'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('Scoring Leader', $result['stat_leaders']);
        $this->assertCount(5, $result['stat_leaders']['Scoring Leader']);
        $this->assertSame('Stephen Curry', $result['stat_leaders']['Scoring Leader'][0]['name']);
        $this->assertSame('35.77', $result['stat_leaders']['Scoring Leader'][0]['stat']);
        $this->assertSame('Clippers', $result['stat_leaders']['Scoring Leader'][0]['team']);

        $this->assertArrayHasKey('Rebounding Leader', $result['stat_leaders']);
        $this->assertCount(2, $result['stat_leaders']['Rebounding Leader']);
    }

    public function testParsesTeamSelections(): void
    {
        $html = $this->buildHtml([
            $this->makeTeamSection('All League', [
                ['PG', 'Curry', 'Clippers', 'PG', 'Haliburton', 'Pelicans', 'PG', 'Harden', 'Bulls'],
                ['SG', 'Bryant', 'Celtics', 'SG', 'Mitchell', 'Jazz', 'SG', 'Booker', 'Suns'],
                ['SF', 'James', 'Lakers', 'SF', 'Leonard', 'Clippers', 'SF', 'Tatum', 'Celtics'],
                ['PF', 'Durant', 'Nets', 'PF', 'Davis', 'Lakers', 'PF', 'Siakam', 'Raptors'],
                ['C', 'Jokic', 'Nuggets', 'C', 'Embiid', 'Bullets', 'C', 'Gobert', 'Jazz'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('All-League First Team', $result['teams']);
        $this->assertCount(5, $result['teams']['All-League First Team']);
        $this->assertSame('Curry', $result['teams']['All-League First Team'][0]['name']);
        $this->assertSame('Jokic', $result['teams']['All-League First Team'][4]['name']);

        $this->assertArrayHasKey('All-League Second Team', $result['teams']);
        $this->assertSame('Haliburton', $result['teams']['All-League Second Team'][0]['name']);

        $this->assertArrayHasKey('All-League Third Team', $result['teams']);
        $this->assertSame('Harden', $result['teams']['All-League Third Team'][0]['name']);
    }

    public function testTeamRowsReadEachPlayersOwnTeamColumn(): void
    {
        $html = $this->buildHtml([
            $this->makeTeamSection('All League', [
                ['PG', 'Curry', 'Clippers', 'PG', 'Haliburton', 'Pelicans', 'PG', 'Harden', 'Bulls'],
            ]),
        ]);

        $this->assertSame([
            'All-League First Team' => [$this->player('Curry', 'Clippers')],
            'All-League Second Team' => [$this->player('Haliburton', 'Pelicans')],
            'All-League Third Team' => [$this->player('Harden', 'Bulls')],
        ], $this->parseHtml($html)['teams']);
    }

    public function testParsesDefensiveTeams(): void
    {
        $html = $this->buildHtml([
            $this->makeTeamSection('All Defense', [
                ['PG', 'Holiday', 'Bucks', 'PG', 'Smart', 'Celtics', 'PG', 'Paul', 'Suns'],
                ['SG', 'Butler', 'Heat', 'SG', 'Green', 'Warriors', 'SG', 'Allen', 'Pelicans'],
                ['SF', 'Leonard', 'Clippers', 'SF', 'Bridges', 'Nets', 'SF', 'Anunoby', 'Raptors'],
                ['PF', 'Davis', 'Lakers', 'PF', 'Giannis', 'Bucks', 'PF', 'Williams', 'Thunder'],
                ['C', 'Gobert', 'Jazz', 'C', 'Bam', 'Heat', 'C', 'Turner', 'Pacers'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('All-Defensive Team (1st)', $result['teams']);
        $this->assertArrayHasKey('All-Defensive Team (2nd)', $result['teams']);
        $this->assertArrayHasKey('All-Defensive Team (3rd)', $result['teams']);
        $this->assertSame('Holiday', $result['teams']['All-Defensive Team (1st)'][0]['name']);
    }

    public function testParsesRookieTeams(): void
    {
        $html = $this->buildHtml([
            $this->makeTeamSection('All Rookie', [
                ['PG', 'Wemby', 'Spurs', 'PG', 'Miller', 'Pacers', 'PG', 'Henderson', 'Kings'],
                ['SG', 'Holmgren', 'Thunder', 'SG', 'Thompson', 'Rockets', 'SG', 'Whitmore', 'Rockets'],
                ['SF', 'Ausar', 'Pistons', 'SF', 'Wallace', 'Kings', 'SF', 'Lively', 'Mavericks'],
                ['PF', 'Jaime', 'Heat', 'PF', 'Hawkins', 'Pacers', 'PF', 'Amen', 'Rockets'],
                ['C', 'Sarr', 'Bullets', 'C', 'Edey', 'Grizzlies', 'C', 'Castle', 'Spurs'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertArrayHasKey('All-Rookie Team (1st)', $result['teams']);
        $this->assertArrayHasKey('All-Rookie Team (2nd)', $result['teams']);
        $this->assertArrayHasKey('All-Rookie Team (3rd)', $result['teams']);
    }

    public function testParsesComprehensiveFile(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('most valuable player', [
                ['PG', 'Player1', 'Team1'],
                ['SG', 'Player2', 'Team2'],
                ['SF', 'Player3', 'Team3'],
                ['PF', 'Player4', 'Team4'],
                ['C', 'Player5', 'Team5'],
            ]),
            $this->makeStatSection('scoring leader', [
                ['PG', 'Scorer1', 'Team1', '30.5'],
                ['SG', 'Scorer2', 'Team2', '29.1'],
                ['SF', 'Scorer3', 'Team3', '28.0'],
                ['PF', 'Scorer4', 'Team4', '27.5'],
                ['C', 'Scorer5', 'Team5', '26.3'],
            ]),
            $this->makeTeamSection('All League', [
                ['PG', 'AL1', 'T1', 'PG', 'AL6', 'T6', 'PG', 'AL11', 'T11'],
                ['SG', 'AL2', 'T2', 'SG', 'AL7', 'T7', 'SG', 'AL12', 'T12'],
                ['SF', 'AL3', 'T3', 'SF', 'AL8', 'T8', 'SF', 'AL13', 'T13'],
                ['PF', 'AL4', 'T4', 'PF', 'AL9', 'T9', 'PF', 'AL14', 'T14'],
                ['C', 'AL5', 'T5', 'C', 'AL10', 'T10', 'C', 'AL15', 'T15'],
            ]),
        ]);

        $result = $this->parseHtml($html);

        $this->assertCount(1, $result['individual']);
        $this->assertCount(1, $result['stat_leaders']);
        $this->assertCount(3, $result['teams']);
    }

    public function testEmptyOrTablelessFileYieldsEmptyResult(): void
    {
        $empty = ['individual' => [], 'stat_leaders' => [], 'teams' => []];

        $this->assertSame($empty, $this->parseHtml(''));
        $this->assertSame($empty, $this->parseHtml('<html><body><p>no table</p></body></html>'));
    }

    public function testDataRowsWithoutRecognisedHeaderAreDropped(): void
    {
        $html = $this->buildHtml([
            $this->makeDataRow(['PG', 'Stephen Curry', 'Clippers']),
            '<tr><th>po</th><th>player</th><th>team</th></tr>',
            $this->makeDataRow(['SG', 'Kobe Bryant', 'Lakers']),
        ]);

        $this->assertSame(
            ['individual' => [], 'stat_leaders' => [], 'teams' => []],
            $this->parseHtml($html),
        );
    }

    public function testUnknownHeaderIsIgnoredWithoutLeakingRows(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('most valuable player', [['PG', 'Stephen Curry', 'Clippers']]),
            $this->makeSection('Coach of the Year', [
                ['--', 'Red Auerbach', 'Celtics'],
                ['--', 'Pat Riley', 'Heat'],
            ]),
        ]);

        $this->assertSame([
            'individual' => ['Most Valuable Player' => [$this->player('Stephen Curry', 'Clippers')]],
            'stat_leaders' => [],
            'teams' => [],
        ], $this->parseHtml($html));
    }

    public function testShortOrBlankNameRowsAreSkippedAndEmptySectionsHandled(): void
    {
        $html = $this->buildHtml([
            '<tr><th>po</th><th>most valuable player</th><th>team</th></tr>',
            $this->makeDataRow(['PG']),
            $this->makeDataRow(['SG', '', 'Lakers']),
            $this->makeDataRow(['SF', 'LeBron James']),
            '<tr><th>po</th><th>scoring leader</th><th>team</th><th>ppg</th></tr>',
            $this->makeDataRow(['PG', 'Stephen Curry', 'Clippers']),
            $this->makeDataRow(['PG', '', 'Clippers', '30.1']),
            '<tr><th>po</th><th>rebound leader</th><th>team</th><th>rpg</th></tr>',
            $this->makeDataRow(['C', 'Nikola Jokic', 'Nuggets']),
            '<tr><th>po</th><th>assists leader</th><th>team</th><th>apg</th></tr>',
            '<tr><th>po</th><th>rookie of the year</th><th>team</th></tr>',
        ]);

        // All-short sections keep their key with []; zero-row sections (assists, rookie) are absent.
        $this->assertSame([
            'individual' => ['Most Valuable Player' => [$this->player('LeBron James', '')]],
            'stat_leaders' => ['Scoring Leader' => [], 'Rebounding Leader' => []],
            'teams' => [],
        ], $this->parseHtml($html));
    }

    public function testTeamRowsNeedNineCellsAndKeepEachNameIndependently(): void
    {
        $html = $this->buildHtml([
            $this->makeTeamSection('All League', [
                ['PG', 'Curry', 'Clippers', 'PG', '', 'Pelicans', 'PG', 'Harden', 'Bulls'],
                ['SG', '', 'Celtics', 'SG', 'Mitchell', 'Jazz', 'SG', '', 'Suns'],
            ]) . $this->makeDataRow(['C', 'Jokic', 'Nuggets', 'C', 'Embiid', 'Bullets', 'C', 'Gobert']),
        ]);

        $this->assertSame([
            'individual' => [],
            'stat_leaders' => [],
            'teams' => [
                'All-League First Team' => [$this->player('Curry', 'Clippers')],
                'All-League Second Team' => [$this->player('Mitchell', 'Jazz')],
                'All-League Third Team' => [$this->player('Harden', 'Bulls')],
            ],
        ], $this->parseHtml($html));
    }

    public function testCellTextIsTrimmedAndTagStrippedWithoutEntityDecoding(): void
    {
        $html = $this->buildHtml([
            '<tr><th>po</th><th> <font>MOST VALUABLE PLAYER</font> </th><th>team</th></tr>',
            $this->makeDataRow(['PG', '  <b>Stephen Curry</b>  ', 'Clippers']),
            $this->makeDataRow(['SG', 'Shaquille O&#039;Neal', 'Heat']),
            $this->makeDataRow(['SF', '&nbsp;', 'Nets']),
            $this->makeDataRow(['PF', '   ', 'Nets']),
            $this->makeDataRow(['C', 'Sacramento &amp; Co', 'Kings']),
            '<tr><td>C<td>Unclosed Cell</tr>',
        ]);

        $this->assertSame([
            'individual' => ['Most Valuable Player' => [
                $this->player('Stephen Curry', 'Clippers'),
                $this->player('Shaquille O&#039;Neal', 'Heat'),
                $this->player('&nbsp;', 'Nets'),
                $this->player('Sacramento &amp; Co', 'Kings'),
            ]],
            'stat_leaders' => [],
            'teams' => [],
        ], $this->parseHtml($html));
    }

    public function testDuplicateHeadersAndSubHeaderSplitsKeepLastSection(): void
    {
        $html = $this->buildHtml([
            $this->makeSection('most valuable player', [['PG', 'First Curry', 'Clippers']]),
            $this->makeSection('most valuable player', [['PG', 'Second Curry', 'Clippers']]),
            '<tr><th>po</th><th>scoring leader</th><th>team</th><th>ppg</th></tr>',
            $this->makeDataRow(['PG', 'Early Scorer', 'Bulls', '31.0']),
            '<tr><th>po</th><th>player</th><th>team</th></tr>',
            $this->makeDataRow(['SG', 'Late Scorer', 'Suns', '25.0']),
            '<tr><th>po</th><th>rebound leader</th><th>team</th><th>rpg</th></tr>',
            $this->makeDataRow(['C', 'Kept Rebounder', 'Nuggets', '13.4']),
            '<tr><th>po</th><th>player</th><th>team</th><th>rpg</th></tr>',
            $this->makeDataRow(['PF', 'Dropped Rebounder', 'Bucks', '12.8']),
        ]);

        // po/player/team-only sub-header splits the section and the later half wins;
        // a sub-header carrying 'rpg' becomes an unknown header, so its rows are dropped.
        $this->assertSame([
            'individual' => ['Most Valuable Player' => [$this->player('Second Curry', 'Clippers')]],
            'stat_leaders' => [
                'Scoring Leader' => [['name' => 'Late Scorer', 'team' => 'Suns', 'stat' => '25.0']],
                'Rebounding Leader' => [['name' => 'Kept Rebounder', 'team' => 'Nuggets', 'stat' => '13.4']],
            ],
            'teams' => [],
        ], $this->parseHtml($html));
    }

    public function testSingleRowStatLeaderTablesKeepEmptyAndExtraCellValues(): void
    {
        $html = $this->buildHtml([
            '<tr><th>po</th><th>scoring leader</th><th>team</th><th>ppg</th></tr>',
            $this->makeDataRow(['PG', 'Stephen Curry', 'Clippers', '']),
            '<tr><th>po</th><th>blocks leader</th><th>team</th><th>bpg</th></tr>',
            $this->makeDataRow(['C', 'Victor Wembanyama', 'Spurs', '3.9', 'extra']),
        ]);

        $this->assertSame([
            'individual' => [],
            'stat_leaders' => [
                'Scoring Leader' => [['name' => 'Stephen Curry', 'team' => 'Clippers', 'stat' => '']],
                'Blocks Leader' => [['name' => 'Victor Wembanyama', 'team' => 'Spurs', 'stat' => '3.9']],
            ],
            'teams' => [],
        ], $this->parseHtml($html));
    }

    public function testSectionOrderAndTeamHeaderEdgeCases(): void
    {
        $html = $this->buildHtml([
            // Team header with only 2 known labels: skipped, and no fall-through to '6th Man Award'.
            $this->makeTeamHeader('All League 1st', '6th Man Award', 'All League 3rd')
                . $this->makeDataRow(['PG', 'Ghost One', 'T1', 'PG', 'Ghost Two', 'T2', 'PG', 'Ghost Three', 'T3']),
            $this->makeSection('rookie of the year', [['PG', 'Rookie A', 'Spurs']]),
            // Stat-leader match is checked before individual: 'Defensive Player' is never claimed.
            '<tr><th>po</th><th>Steals Leader</th><th>Defensive Player</th><th>spg</th></tr>'
                . $this->makeDataRow(['SG', 'Thief', 'Heat', '2.5']),
            $this->makeSection('most valuable player', [['C', 'MVP B', 'Nuggets']]),
            // Labels from three different families are accepted.
            $this->makeTeamHeader('All League 1st', 'All Defense 2nd', 'All Rookie 3rd')
                . $this->makeDataRow(['C', 'Mix1', 'T', 'C', 'Mix2', 'T', 'C', 'Mix3', 'T']),
            // Valid team header whose only row is short: all three keys present with [].
            $this->makeTeamHeader('All League 2nd', 'All Defense 3rd', 'All Rookie 1st')
                . $this->makeDataRow(['PG', 'Short']),
        ]);

        // Keys follow file order (Rookie before MVP), never map order.
        $this->assertSame([
            'individual' => [
                'Rookie of the Year' => [$this->player('Rookie A', 'Spurs')],
                'Most Valuable Player' => [$this->player('MVP B', 'Nuggets')],
            ],
            'stat_leaders' => ['Steals Leader' => [['name' => 'Thief', 'team' => 'Heat', 'stat' => '2.5']]],
            'teams' => [
                'All-League First Team' => [$this->player('Mix1', 'T')],
                'All-Defensive Team (2nd)' => [$this->player('Mix2', 'T')],
                'All-Rookie Team (3rd)' => [$this->player('Mix3', 'T')],
                'All-League Second Team' => [],
                'All-Defensive Team (3rd)' => [],
                'All-Rookie Team (1st)' => [],
            ],
        ], $this->parseHtml($html));
    }

    /** @return array{name: string, team: string} */
    private function player(string $name, string $team): array
    {
        return ['name' => $name, 'team' => $team];
    }

    /**
     * Build a complete HTML file from section strings.
     *
     * @param list<string> $sections
     */
    private function buildHtml(array $sections): string
    {
        return '<html><body><pre><table>' . implode("\n", $sections) . '</table></pre></body></html>';
    }

    /**
     * Build an individual award section (3-column: position, name, team).
     *
     * @param list<list<string>> $rows Each row: [position, name, team]
     */
    private function makeSection(string $headerText, array $rows): string
    {
        $html = '<tr><th>po</th><th>' . $headerText . '</th><th>team</th></tr>';
        foreach ($rows as $row) {
            $html .= '<tr><td CLASS=tdp>' . $row[0] . '</td><td CLASS=tdp>' . $row[1] . '</td><td>' . $row[2] . '</td></tr>';
        }
        return $html;
    }

    /**
     * Build a stat leader section (4-column: position, name, team, stat).
     *
     * @param list<list<string>> $rows Each row: [position, name, team, stat]
     */
    private function makeStatSection(string $headerText, array $rows): string
    {
        $html = '<tr><th>po</th><th>' . $headerText . '</th><th>team</th><th>ppg</th></tr>';
        foreach ($rows as $row) {
            $html .= '<tr><td CLASS=tdp>' . $row[0] . '</td><td CLASS=tdp>' . $row[1] . '</td><td>' . $row[2] . '</td><td>' . $row[3] . '</td></tr>';
        }
        return $html;
    }

    /**
     * Build a team section (9-column: 3 teams side-by-side).
     *
     * @param list<list<string>> $rows Each row: 9 values [pos1, name1, team1, pos2, name2, team2, pos3, name3, team3]
     */
    private function makeTeamSection(string $prefix, array $rows): string
    {
        $html = '<tr><th></th><th>' . $prefix . ' 1st</th><th></th><th></th><th>' . $prefix . ' 2nd</th><th></th><th></th><th>' . $prefix . ' 3rd</th><th></th></tr>';
        $html .= '<tr><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th><th>po</th><th>player</th><th>team</th></tr>';
        foreach ($rows as $row) {
            $html .= '<tr>';
            for ($i = 0; $i < 9; $i++) {
                $class = ($i % 3 === 0 || $i % 3 === 1) ? ' CLASS=tdp' : '';
                $html .= '<td' . $class . '>' . $row[$i] . '</td>';
            }
            $html .= '</tr>';
        }
        return $html;
    }

    /**
     * Build one data row from raw cell values (any cell count, including short rows).
     *
     * @param list<string> $cells
     */
    private function makeDataRow(array $cells): string
    {
        return '<tr><td>' . implode('</td><td>', $cells) . '</td></tr>';
    }

    /**
     * Build a 9-column team header row with three arbitrary labels.
     */
    private function makeTeamHeader(string $first, string $second, string $third): string
    {
        return '<tr><th></th><th>' . $first . '</th><th></th><th></th><th>' . $second
            . '</th><th></th><th></th><th>' . $third . '</th><th></th></tr>';
    }

    /**
     * Write HTML to a temp file and parse it.
     *
     * @return array{individual: array<string, list<array{name: string, team: string}>>, stat_leaders: array<string, list<array{name: string, team: string, stat: string}>>, teams: array<string, list<array{name: string, team: string}>>}
     */
    private function parseHtml(string $html): array
    {
        $filePath = $this->tempDir . '/Leaders.htm';
        file_put_contents($filePath, $html);
        return LeadersHtmParser::parseFile($filePath);
    }
}
