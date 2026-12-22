<?php

declare(strict_types=1);

namespace Tests\FreeAgencyPreview;

use FreeAgencyPreview\FreeAgencyPreviewView;
use Player\PlayerImageHelper;
use PHPUnit\Framework\TestCase;

/**
 * @covers \FreeAgencyPreview\FreeAgencyPreviewView
 */
class FreeAgencyPreviewViewTest extends TestCase
{
    private FreeAgencyPreviewView $view;

    private const string PINNED_HEAD = '<h1 class="ibl-title">2025 Free Agent Preview</h1><div class="sticky-scroll-wrapper"><div class="sticky-scroll-container"><table class="sortable ibl-data-table team-table fa-table sticky-table" style="--team-color-primary: #666666; --team-color-secondary: #ffffff;">
            <thead>
                <tr>
                    <th class="sticky-col sticky-corner">Player</th>
                    <th>Team</th>
                    <th class="fa-preview-pos-col sep-r-team">Pos</th>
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
                    <th>Loy</th>
                    <th>PFW</th>
                    <th>PT</th>
                    <th>Sec</th>
                    <th>Trd</th>
                </tr>
            </thead>
            <tbody>';

    private const string PINNED_FOOT = '</tbody></table></div></div>';

    protected function setUp(): void
    {
        $this->view = new FreeAgencyPreviewView();
    }

    public function testRenderOutputsTable(): void
    {
        $html = $this->view->render(2025, [self::createFreeAgent()]);

        $this->assertStringContainsString('<table', $html);
        $this->assertStringContainsString('</table>', $html);
    }

    public function testRenderShowsSeasonYear(): void
    {
        $html = $this->view->render(2025, []);

        $this->assertStringContainsString('2025', $html);
        $this->assertStringContainsString('Free Agent Preview', $html);
    }

    public function testRenderShowsPlayerName(): void
    {
        $html = $this->view->render(2025, [self::createFreeAgent(['name' => 'Kevin Durant'])]);

        $this->assertStringContainsString('Kevin Durant', $html);
    }

    public function testRenderShowsRatings(): void
    {
        $html = $this->view->render(2025, [self::createFreeAgent(['r_fga' => 75, 'oo' => 80])]);

        $this->assertStringContainsString('>75<', $html);
        $this->assertStringContainsString('>80<', $html);
    }

    public function testRenderShowsTableHeaders(): void
    {
        $html = $this->view->render(2025, [self::createFreeAgent()]);

        $this->assertStringContainsString('Player', $html);
        $this->assertStringContainsString('Team', $html);
        $this->assertStringContainsString('Pos', $html);
        $this->assertStringContainsString('Age', $html);
        $this->assertStringContainsString('<th>tvr</th>', $html);
        $this->assertStringContainsString('<th>oo</th>', $html);
        $this->assertStringContainsString('<th class="sep-r-team">td</th>', $html);
        $this->assertStringContainsString('<th>T</th>', $html);
        $this->assertStringContainsString('<th>S</th>', $html);
        $this->assertStringContainsString('<th class="sep-r-team">I</th>', $html);
    }

    public function testRenderIncludesSortableClass(): void
    {
        $html = $this->view->render(2025, []);

        $this->assertStringContainsString('sortable', $html);
    }

    public function testRenderHandlesEmptyFreeAgents(): void
    {
        $html = $this->view->render(2025, []);

        $this->assertStringContainsString('<table', $html);
        $this->assertStringContainsString('</table>', $html);
    }

    public function testRenderPinsFullTableForRosteredAndFreeAgentRows(): void
    {
        $rowOne = self::createFreeAgent([
            'pid' => 101, 'teamid' => 1, 'name' => 'Test Player', 'teamname' => 'Hawks', 'pos' => 'PG', 'age' => 27,
            'r_fga' => 31,
            'r_fgp' => 32,
            'r_fta' => 33,
            'r_ftp' => 34,
            'r_3ga' => 35,
            'r_3gp' => 36,
            'r_orb' => 37,
            'r_drb' => 38,
            'r_ast' => 39,
            'r_stl' => 40,
            'r_tvr' => 41,
            'r_blk' => 42,
            'r_foul' => 43,
            'oo' => 44,
            'r_drive_off' => 45,
            'po' => 46,
            'r_trans_off' => 47,
            'od' => 48,
            'dd' => 49,
            'pd' => 50,
            'td' => 51,
            'talent' => 52,
            'skill' => 53,
            'intangibles' => 54,
            'loyalty' => 55,
            'winner' => 56,
            'playing_time' => 57,
            'security' => 58,
            'tradition' => 59,
        ]);
        $rowTwo = self::createFreeAgent([
            'pid' => 202, 'teamid' => 0, 'name' => "Shaquille O'Neal", 'teamname' => '', 'pos' => 'F&C', 'age' => 61,
            'r_fga' => 62,
            'r_fgp' => 63,
            'r_fta' => 64,
            'r_ftp' => 65,
            'r_3ga' => 66,
            'r_3gp' => 67,
            'r_orb' => 68,
            'r_drb' => 69,
            'r_ast' => 70,
            'r_stl' => 71,
            'r_tvr' => 72,
            'r_blk' => 73,
            'r_foul' => 74,
            'oo' => 75,
            'r_drive_off' => 76,
            'po' => 77,
            'r_trans_off' => 78,
            'od' => 79,
            'dd' => 80,
            'pd' => 81,
            'td' => 82,
            'talent' => 83,
            'skill' => 84,
            'intangibles' => 85,
            'loyalty' => 86,
            'winner' => 87,
            'playing_time' => 88,
            'security' => 89,
            'tradition' => 90,
        ]);

        $html = $this->view->render(2025, [$rowOne, $rowTwo]);
        $html = str_replace(
            [
                PlayerImageHelper::renderFlexiblePlayerCell(101, 'Test Player', 'sticky-col'),
                PlayerImageHelper::renderFlexiblePlayerCell(202, "Shaquille O'Neal", 'sticky-col'),
            ],
            ['<PLAYER-101>', '<PLAYER-202>'],
            $html
        );

        $this->assertSame(self::PINNED_HEAD . '<tr data-team-id="1"><PLAYER-101><td class="ibl-team-cell--colored" style="--team-cell-bg: #FF0000; --team-cell-color: #000000; --team-cell-shadow: #000000;"><a href="modules.php?name=Team&amp;op=team&amp;teamid=1" class="ibl-team-cell__name"><img src="images/logo/new1.png" alt="" class="ibl-team-cell__logo" width="24" height="24" loading="lazy"><span class="ibl-team-cell__text">Hawks</span></a></td><td class="fa-preview-pos-col sep-r-team">PG</td><td>27</td><td>31</td><td class="sep-r-weak">32</td><td>33</td><td class="sep-r-weak">34</td><td>35</td><td class="sep-r-team">36</td><td>37</td><td>38</td><td>39</td><td>40</td><td>41</td><td>42</td><td class="sep-r-team">43</td><td>44</td><td>45</td><td>46</td><td class="sep-r-weak">47</td><td>48</td><td>49</td><td>50</td><td class="sep-r-team">51</td><td>52</td><td>53</td><td class="sep-r-team">54</td><td>55</td><td>56</td><td>57</td><td>58</td><td>59</td></tr><tr data-team-id="0"><PLAYER-202><td>Free Agent</td><td class="fa-preview-pos-col sep-r-team">F&amp;C</td><td>61</td><td>62</td><td class="sep-r-weak">63</td><td>64</td><td class="sep-r-weak">65</td><td>66</td><td class="sep-r-team">67</td><td>68</td><td>69</td><td>70</td><td>71</td><td>72</td><td>73</td><td class="sep-r-team">74</td><td>75</td><td>76</td><td>77</td><td class="sep-r-weak">78</td><td>79</td><td>80</td><td>81</td><td class="sep-r-team">82</td><td>83</td><td>84</td><td class="sep-r-team">85</td><td>86</td><td>87</td><td>88</td><td>89</td><td>90</td></tr>' . self::PINNED_FOOT, $html);
    }

    public function testRenderPinsEmptyTableWhenNoFreeAgents(): void
    {
        $html = $this->view->render(2025, []);

        $this->assertSame(self::PINNED_HEAD . self::PINNED_FOOT, $html);
    }

    /**
     * @param array<string, mixed> $overrides
     * @return array{pid: int, teamid: int, name: string, teamname: string, team_city: string, color1: string, color2: string, pos: string, age: int, r_fga: int, r_fgp: int, r_fta: int, r_ftp: int, r_3ga: int, r_3gp: int, r_orb: int, r_drb: int, r_ast: int, r_stl: int, r_blk: int, r_tvr: int, r_foul: int, oo: int, r_drive_off: int, po: int, r_trans_off: int, od: int, dd: int, pd: int, td: int, talent: int, skill: int, intangibles: int, loyalty: int, winner: int, playing_time: int, security: int, tradition: int}
     */
    private static function createFreeAgent(array $overrides = []): array
    {
        /** @var array{pid: int, teamid: int, name: string, teamname: string, team_city: string, color1: string, color2: string, pos: string, age: int, r_fga: int, r_fgp: int, r_fta: int, r_ftp: int, r_3ga: int, r_3gp: int, r_orb: int, r_drb: int, r_ast: int, r_stl: int, r_blk: int, r_tvr: int, r_foul: int, oo: int, r_drive_off: int, po: int, r_trans_off: int, od: int, dd: int, pd: int, td: int, talent: int, skill: int, intangibles: int, loyalty: int, winner: int, playing_time: int, security: int, tradition: int} */
        return array_merge([
            'pid' => 1,
            'teamid' => 1,
            'name' => 'Test Player',
            'teamname' => 'Hawks',
            'team_city' => 'Atlanta',
            'color1' => 'FF0000',
            'color2' => '000000',
            'pos' => 'G',
            'age' => 25,
            'r_fga' => 50,
            'r_fgp' => 50,
            'r_fta' => 50,
            'r_ftp' => 50,
            'r_3ga' => 50,
            'r_3gp' => 50,
            'r_orb' => 50,
            'r_drb' => 50,
            'r_ast' => 50,
            'r_stl' => 50,
            'r_blk' => 50,
            'r_tvr' => 50,
            'r_foul' => 50,
            'oo' => 50,
            'r_drive_off' => 50,
            'po' => 50,
            'r_trans_off' => 50,
            'od' => 50,
            'dd' => 50,
            'pd' => 50,
            'td' => 50,
            'talent' => 50,
            'skill' => 50,
            'intangibles' => 50,
            'loyalty' => 50,
            'winner' => 50,
            'playing_time' => 50,
            'security' => 50,
            'tradition' => 50,
        ], $overrides);
    }
}
