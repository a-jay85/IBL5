<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use OffseasonChecklist\OffseasonRepository;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;

#[Group('database')]
class OffseasonRepositoryTest extends DatabaseTestCase
{
    private const YEAR = 2090;

    private OffseasonRepository $repo;

    /** @var list<array{teamid: int, name: string}> */
    private array $teams;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new OffseasonRepository($this->db);
        $this->teams = array_slice($this->repo->realTeams(), 0, 2);
        self::assertCount(2, $this->teams, 'test DB needs at least 2 real teams');
    }

    public function testRolloverMovesYearRowsToHistoryKeepingPickid(): void
    {
        $pickIds = [];
        foreach ($this->teams as $team) {
            $pickIds[] = $this->insertDraftPickRow($team['teamid'], $team['teamid'], self::YEAR, 1, [
                'ownerofpick' => $team['name'],
                'teampick' => $team['name'],
            ]);
        }

        $result = $this->repo->rolloverDraftPicks(self::YEAR, []);

        self::assertSame(2, $result['moved']);
        self::assertSame(0, $result['inserted']);
        self::assertSame(0, $this->countRows('ibl_draft_picks', self::YEAR));
        self::assertSame(2, $this->countRows('ibl_draft_picks_history', self::YEAR));

        foreach ($pickIds as $pickId) {
            $stmt = $this->db->prepare('SELECT COUNT(*) FROM ibl_draft_picks_history WHERE pickid = ? AND year = ?');
            self::assertNotFalse($stmt);
            $year = self::YEAR;
            $stmt->bind_param('ii', $pickId, $year);
            $stmt->execute();
            $res = $stmt->get_result();
            self::assertInstanceOf(\mysqli_result::class, $res);
            $row = $res->fetch_row();
            $stmt->close();
            self::assertSame(1, $row[0] ?? null, "pickid {$pickId} must survive into history");
        }
    }

    public function testRolloverInsertsSixYearsOutForEveryTeamAndRound(): void
    {
        $result = $this->repo->rolloverDraftPicks(self::YEAR, $this->teams);

        self::assertSame(0, $result['moved']);
        self::assertSame(4, $result['inserted']);
        self::assertSame(4, $this->countRows('ibl_draft_picks', self::YEAR + 6));

        foreach ($this->teams as $team) {
            foreach ([1, 2] as $round) {
                $stmt = $this->db->prepare(
                    'SELECT ownerofpick, owner_teamid, teampick FROM ibl_draft_picks WHERE year = ? AND round = ? AND teampick_teamid = ?'
                );
                self::assertNotFalse($stmt);
                $year = self::YEAR + 6;
                $teamId = $team['teamid'];
                $stmt->bind_param('iii', $year, $round, $teamId);
                $stmt->execute();
                $res = $stmt->get_result();
                self::assertInstanceOf(\mysqli_result::class, $res);
                $row = $res->fetch_assoc();
                $stmt->close();
                self::assertNotNull($row, "missing pick for team {$teamId} round {$round}");
                self::assertSame($team['name'], $row['ownerofpick']);
                self::assertSame($teamId, $row['owner_teamid']);
                self::assertSame($team['name'], $row['teampick']);
            }
        }
    }

    public function testRolloverSecondRunChangesNothing(): void
    {
        $team = $this->teams[0];
        $this->insertDraftPickRow($team['teamid'], $team['teamid'], self::YEAR, 1, [
            'ownerofpick' => $team['name'],
            'teampick' => $team['name'],
        ]);

        $first = $this->repo->rolloverDraftPicks(self::YEAR, $this->teams);
        self::assertSame(1, $first['moved']);
        self::assertSame(4, $first['inserted']);

        $second = $this->repo->rolloverDraftPicks(self::YEAR, $this->teams);
        self::assertSame(0, $second['moved']);
        self::assertSame(0, $second['inserted']);
        self::assertSame(1, $this->countRows('ibl_draft_picks_history', self::YEAR));
        self::assertSame(4, $this->countRows('ibl_draft_picks', self::YEAR + 6));
    }

    public function testRolloverLeavesOtherYearsUntouched(): void
    {
        $team = $this->teams[0];
        $this->insertDraftPickRow($team['teamid'], $team['teamid'], self::YEAR, 1);
        $this->insertDraftPickRow($team['teamid'], $team['teamid'], self::YEAR + 1, 1);
        $this->insertDraftPickRow($team['teamid'], $team['teamid'], self::YEAR - 1, 1);

        $result = $this->repo->rolloverDraftPicks(self::YEAR, []);

        self::assertSame(1, $result['moved']);
        self::assertSame(1, $this->countRows('ibl_draft_picks', self::YEAR + 1));
        self::assertSame(1, $this->countRows('ibl_draft_picks', self::YEAR - 1));
        self::assertSame(0, $this->countRows('ibl_draft_picks_history', self::YEAR + 1));
        self::assertSame(0, $this->countRows('ibl_draft_picks_history', self::YEAR - 1));
    }

    public function testRolloverRollsBackWhenFutureInsertViolatesForeignKey(): void
    {
        $team = $this->teams[0];
        $this->insertDraftPickRow($team['teamid'], $team['teamid'], self::YEAR, 1, [
            'ownerofpick' => $team['name'],
            'teampick' => $team['name'],
        ]);

        // teamid 9999 does not exist in ibl_team_info, so the future-year INSERT breaks the FK.
        $badTeams = [['teamid' => 9999, 'name' => 'Ghosts']];

        $threw = false;
        try {
            $this->repo->rolloverDraftPicks(self::YEAR, $badTeams);
        } catch (\Throwable) {
            $threw = true;
        }

        self::assertTrue($threw, 'FK violation must propagate');
        // transactional() nests via SAVEPOINT here, so the move is undone.
        self::assertSame(1, $this->countRows('ibl_draft_picks', self::YEAR));
        self::assertSame(0, $this->countRows('ibl_draft_picks_history', self::YEAR));
    }

    public function testInsertsOneAwardRowPerTitleRosterPlayer(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Champ One', $champion);
        $this->insertSnapshotPlayer(200000002, 'Champ Two', $champion);
        $this->insertSnapshotPlayer(200000003, 'Champ Three', $champion);

        $inserted = $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion');

        self::assertSame(3, $inserted);
        self::assertSame(['Champ One', 'Champ Three', 'Champ Two'], $this->championAwardNames());
    }

    public function testChampionAwardCarriesSnapshotPid(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Champ One', $champion);

        self::assertSame(1, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));

        $result = $this->db->query("SELECT name, pid FROM ibl_awards WHERE award = 'IBL Champion' AND year = " . self::YEAR);
        self::assertInstanceOf(\mysqli_result::class, $result);
        self::assertSame([['name' => 'Champ One', 'pid' => 200000001]], $result->fetch_all(MYSQLI_ASSOC));
        $result->free();
    }

    public function testRosterPlayerWithZeroGamesGetsAward(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Played Games', $champion, ['stats_gm' => 40]);
        $this->insertSnapshotPlayer(200000002, 'Never Played', $champion, ['stats_gm' => 0]);

        self::assertSame(2, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(2, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame(['Never Played', 'Played Games'], $this->championAwardNames());
    }

    public function testCutPlayerInFreeAgentOrdinalAreaGetsNoAward(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'On Roster', $champion);
        // A cut player keeps his old teamid but moves to the free-agent area (ordinal above 960).
        $this->insertSnapshotPlayer(200000002, 'Cut Player', $champion, ['ordinal' => 1239]);

        self::assertSame(1, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(1, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame(['On Roster'], $this->championAwardNames());
    }

    public function testLastTeamOrdinalIsInAndNextOrdinalIsOut(): void
    {
        $champion = $this->teams[0]['teamid'];
        $last = \PlrParser\PlrOffseasonContractPolicy::LAST_TEAM_ORDINAL;
        $this->insertSnapshotPlayer(200000001, 'At Limit', $champion, ['ordinal' => $last]);
        $this->insertSnapshotPlayer(200000002, 'Past Limit', $champion, ['ordinal' => $last + 1]);

        self::assertSame(1, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(1, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame(['At Limit'], $this->championAwardNames());
    }

    public function testMidSeasonSnapshotDoesNotCountAsRoster(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Mid Season', $champion, ['snapshot_phase' => 'mid-season']);

        self::assertSame(0, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(0, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame([], $this->championAwardNames());
    }

    public function testPlayoffsSnapshotBeatsEndOfSeasonSnapshot(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Won The Title', $champion);
        $this->insertSnapshotPlayer(200000001, 'Won The Title', $this->teams[1]['teamid'], ['snapshot_phase' => 'end-of-season']);
        $this->insertSnapshotPlayer(200000002, 'Joined Later', $champion, ['snapshot_phase' => 'end-of-season']);

        self::assertSame(1, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(1, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame(['Won The Title'], $this->championAwardNames());
    }

    public function testSeasonWithoutPlayoffsSnapshotUsesEndOfSeason(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Old Champ', $champion, ['snapshot_phase' => 'end-of-season']);
        $this->insertSnapshotPlayer(200000002, 'Other Year', $champion, ['season_year' => self::YEAR + 1]);

        self::assertSame(1, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(1, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame(['Old Champ'], $this->championAwardNames());
    }

    public function testChampionSecondRunInsertsNothing(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Champ One', $champion);
        $this->insertSnapshotPlayer(200000002, 'Champ Two', $champion);

        $first = $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion');
        $second = $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion');

        self::assertSame(2, $first);
        self::assertSame(0, $second);
        self::assertCount(2, $this->championAwardNames());
    }

    public function testInsertsOneAwardRowPerEndOfSeasonRosterPlayer(): void
    {
        $champion = $this->teams[0]['teamid'];
        $phase = ['snapshot_phase' => 'end-of-season'];
        $this->insertSnapshotPlayer(200000001, 'End One', $champion, $phase);
        $this->insertSnapshotPlayer(200000002, 'End Two', $champion, $phase);
        $this->insertSnapshotPlayer(200000003, 'End Three', $champion, $phase);
        $this->insertSnapshotPlayer(200000004, 'Other Team', $this->teams[1]['teamid'], $phase);

        $inserted = $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion');

        self::assertSame(3, $inserted);
        self::assertSame(['End One', 'End Three', 'End Two'], $this->championAwardNames());
    }

    /**
     * For a season with no 'playoffs' rows of its own, only 'end-of-season' rows are the roster.
     * A same-season 'playoffs' row would win instead (testPlayoffsSnapshotBeatsEndOfSeasonSnapshot),
     * so the playoffs row here belongs to the previous season.
     */
    public function testMidSeasonAndPlayoffsSnapshotsDoNotCountAsRoster(): void
    {
        $champion = $this->teams[0]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Season End', $champion, ['snapshot_phase' => 'end-of-season']);
        $this->insertSnapshotPlayer(200000002, 'Mid Season', $champion, ['snapshot_phase' => 'mid-season']);
        $this->insertSnapshotPlayer(200000003, 'Old Playoffs', $champion, ['season_year' => self::YEAR - 1]);

        self::assertSame(1, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(1, $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion'));
        self::assertSame(['Season End'], $this->championAwardNames());
    }

    public function testIgnoresRunnerUpAndOtherYears(): void
    {
        $champion = $this->teams[0]['teamid'];
        $runnerUp = $this->teams[1]['teamid'];
        $this->insertSnapshotPlayer(200000001, 'Champ One', $champion);
        $this->insertSnapshotPlayer(200000002, 'Runner Up', $runnerUp);
        $this->insertSnapshotPlayer(200000003, 'Last Year', $champion, ['season_year' => self::YEAR - 1]);

        $inserted = $this->repo->insertChampionAwards(self::YEAR, $champion, 'IBL Champion');

        self::assertSame(1, $inserted);
        self::assertSame(['Champ One'], $this->championAwardNames());
        self::assertSame(1, $this->repo->countTitleRoster(self::YEAR, $champion));
        self::assertSame(0, $this->countRows('ibl_awards', self::YEAR - 1));
    }

    /**
     * @return array<string, array{string, int, int, bool}>
     */
    public static function finalsStateProvider(): array
    {
        return [
            'after Game 1' => ['4 of 7', 1, 0, false],
            'leader one win short' => ['4 of 7', 3, 2, false],
            'clinched 4-0' => ['4 of 7', 4, 0, true],
            'clinched 4-3' => ['4 of 7', 4, 3, true],
            'best of 5 clinched' => ['3 of 5', 3, 1, true],
            'unreadable format' => ['INVALID', 4, 0, false],
        ];
    }

    #[DataProvider('finalsStateProvider')]
    public function testFinalsCountOnlyOnceTheSeriesIsClinched(string $format, int $winnerGames, int $loserGames, bool $clinched): void
    {
        $this->insertFinalsFormat($format);
        $this->insertFinalsRow($winnerGames, $loserGames);

        self::assertSame($clinched ? $this->teams[0]['teamid'] : null, $this->repo->findFinalsWinner(self::YEAR));
        self::assertSame($clinched, $this->repo->hasFinalsResult(self::YEAR));
    }

    public function testFinalsWinnerIsNullWithoutLeagueConfig(): void
    {
        $this->insertFinalsRow(4, 0);

        self::assertNull($this->repo->findFinalsWinner(self::YEAR));
    }

    public function testFindFinalsWinnerIgnoresEarlierRounds(): void
    {
        $this->insertFinalsFormat('4 of 7');
        $first = $this->teams[0];
        $second = $this->teams[1];
        $this->insertPlayoffSeriesResultRow(self::YEAR, 3, $second['teamid'], $first['teamid'], $second['name'], $first['name'], 4, 2);

        self::assertNull($this->repo->findFinalsWinner(self::YEAR));

        $this->insertPlayoffSeriesResultRow(self::YEAR, 4, $first['teamid'], $second['teamid'], $first['name'], $second['name'], 4, 1);

        self::assertSame($first['teamid'], $this->repo->findFinalsWinner(self::YEAR));
        self::assertNull($this->repo->findFinalsWinner(self::YEAR + 1));
    }

    public function testHasFinalsResultFollowsRoundFourRow(): void
    {
        $this->insertFinalsFormat('4 of 7');
        $first = $this->teams[0];
        $second = $this->teams[1];
        $this->insertPlayoffSeriesResultRow(self::YEAR, 3, $second['teamid'], $first['teamid'], $second['name'], $first['name'], 4, 2);

        self::assertFalse($this->repo->hasFinalsResult(self::YEAR));

        $this->insertPlayoffSeriesResultRow(self::YEAR, 4, $first['teamid'], $second['teamid'], $first['name'], $second['name'], 4, 1);

        self::assertTrue($this->repo->hasFinalsResult(self::YEAR));
    }

    #[DataProvider('finalSavePhaseProvider')]
    public function testIblHistRefreshNeedsFinalsWinHistRowsAndFinalSnapshot(string $phase): void
    {
        $this->insertFinalsFormat('4 of 7');
        $this->insertFinalsRow(4, 1);
        $this->insertSnapshotPhase($phase);
        self::assertFalse($this->repo->hasCompletedIblHistRefresh(self::YEAR), 'no ibl_hist rows yet');

        $this->insertHistRow(200000001, 'Hist One', self::YEAR, ['teamid' => $this->teams[0]['teamid']]);

        self::assertTrue($this->repo->hasCompletedIblHistRefresh(self::YEAR));
        self::assertFalse($this->repo->hasCompletedIblHistRefresh(self::YEAR + 1));
    }

    /**
     * @return array<string, array{string}>
     */
    public static function finalSavePhaseProvider(): array
    {
        return [
            'save from before End Season' => ['playoffs'],
            'older season' => ['end-of-season'],
        ];
    }

    public function testIblHistRefreshIsNotDoneWhileFinalsAreUnfinished(): void
    {
        $this->insertFinalsFormat('4 of 7');
        $this->insertFinalsRow(3, 2);
        $this->insertHistRow(200000001, 'Hist One', self::YEAR, ['teamid' => $this->teams[0]['teamid']]);
        $this->insertSnapshotPhase('playoffs');

        self::assertFalse($this->repo->hasCompletedIblHistRefresh(self::YEAR));
    }

    public function testIblHistRefreshIsNotDoneWithOnlyMidSeasonSnapshot(): void
    {
        $this->insertFinalsFormat('4 of 7');
        $this->insertFinalsRow(4, 1);
        $this->insertHistRow(200000001, 'Hist One', self::YEAR, ['teamid' => $this->teams[0]['teamid']]);
        $this->insertSnapshotPhase('mid-season');

        self::assertFalse($this->repo->hasCompletedIblHistRefresh(self::YEAR));
    }

    public function testHasChampionAwardsIgnoresPluralTeamAward(): void
    {
        $this->insertAwardRow('Some Team', 'IBL Champions', self::YEAR);

        self::assertFalse($this->repo->hasChampionAwards(self::YEAR));

        $this->insertAwardRow('Champ One', 'IBL Champion', self::YEAR);

        self::assertTrue($this->repo->hasChampionAwards(self::YEAR));
        self::assertFalse($this->repo->hasChampionAwards(self::YEAR + 1));
    }

    public function testPickRolloverStatusDoneOnlyWhenYearMovedAndFutureYearFull(): void
    {
        $realTeams = $this->repo->realTeams();
        self::assertCount(28, $realTeams, 'test DB needs every real team');
        $first = $realTeams[0];

        self::assertFalse($this->repo->isPickRolloverDone(self::YEAR), 'nothing exists yet');

        $this->insertDraftPickRow($first['teamid'], $first['teamid'], self::YEAR, 1, [
            'ownerofpick' => $first['name'],
            'teampick' => $first['name'],
        ]);
        self::assertFalse($this->repo->isPickRolloverDone(self::YEAR), 'live rows remain for the year');

        $this->repo->rolloverDraftPicks(self::YEAR, array_slice($realTeams, 0, 27));
        self::assertFalse($this->repo->isPickRolloverDone(self::YEAR), 'future year is one team short');

        $this->repo->rolloverDraftPicks(self::YEAR, $realTeams);
        self::assertTrue($this->repo->isPickRolloverDone(self::YEAR));
    }

    public function testHasDemandsIgnoresRowsLeftFromLastOffseason(): void
    {
        $this->db->query('DELETE FROM `ibl_demands`');
        $this->insertTestPlayer(200000001, 'Demand Test');
        $this->insertDemandRow('Demand Test', 200000001, ['created_at' => '2026-08-28 05:43:35']);

        self::assertFalse($this->repo->hasDemands(self::YEAR), 'the year has no draft slots yet');

        $this->insertDraftRow(self::YEAR, 1, 1, 1, '', ['created_at' => '2026-12-20 00:00:00']);
        self::assertFalse($this->repo->hasDemands(self::YEAR), 'the only demands predate the draft');
    }

    public function testHasDemandsSeesRowsMadeSinceTheDraftSlots(): void
    {
        $this->db->query('DELETE FROM `ibl_demands`');
        $this->insertTestPlayer(200000001, 'Demand Test');
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '', ['created_at' => '2026-08-14 01:41:14']);
        $this->insertDraftRow(self::YEAR, 1, 2, 2, '', ['created_at' => '2026-08-29 00:00:00']);
        $this->insertDemandRow('Demand Test', 200000001, ['created_at' => '2026-08-14 01:41:14']);

        self::assertTrue($this->repo->hasDemands(self::YEAR));
        self::assertFalse($this->repo->hasDemands(self::YEAR + 1));
    }

    public function testHasDivisionChampionsNeedsAllFourAndIgnoresOtherAwards(): void
    {
        $this->insertTeamAwardRow('Test Team', 'IBL Draft Lottery Winners', self::YEAR);
        foreach (['Atlantic', 'Central', 'Midwest'] as $division) {
            $this->insertTeamAwardRow('Test Team ' . $division, $division . ' Division Champions', self::YEAR);
        }
        self::assertFalse($this->repo->hasDivisionChampions(self::YEAR), '3 of 4 divisions plus a lottery award');

        $this->insertTeamAwardRow('Test Team Pacific', 'Pacific Division Champions', self::YEAR);
        self::assertTrue($this->repo->hasDivisionChampions(self::YEAR));
        self::assertFalse($this->repo->hasDivisionChampions(self::YEAR + 1));
    }

    public function testHasSeasonAwardsNeedsFirstAndLastAwardRows(): void
    {
        $this->insertAwardRow('Player One', 'Most Valuable Player (1st)', self::YEAR);
        self::assertFalse($this->repo->hasSeasonAwards(self::YEAR), 'half-written run');

        $this->insertAwardRow('Player Two', 'All-Defensive Team (3rd)', self::YEAR + 1);
        self::assertFalse($this->repo->hasSeasonAwards(self::YEAR), 'the last award belongs to another year');

        $this->insertAwardRow('Player Three', 'All-Defensive Team (3rd)', self::YEAR);
        self::assertTrue($this->repo->hasSeasonAwards(self::YEAR));
    }

    public function testHasFinalsMvpMatchesTheAwardName(): void
    {
        $this->insertAwardRow('Player One', 'IBL MVP', self::YEAR);
        self::assertFalse($this->repo->hasFinalsMvp(self::YEAR));

        $this->insertAwardRow('Player Two', 'IBL Finals MVP', self::YEAR);
        self::assertTrue($this->repo->hasFinalsMvp(self::YEAR));
        self::assertFalse($this->repo->hasFinalsMvp(self::YEAR + 1));
    }

    public function testHasDraftClassIsFalseForAnEmptyTable(): void
    {
        $this->db->query('DELETE FROM `ibl_draft_class`');

        self::assertFalse($this->repo->hasDraftClass(self::YEAR));
    }

    public function testHasDraftClassIsTrueForAFreshlyUploadedClass(): void
    {
        $this->db->query('DELETE FROM `ibl_draft_class`');
        $this->insertDraftClassRow('Prospect One');

        self::assertTrue($this->repo->hasDraftClass(self::YEAR));
    }

    public function testHasDraftClassIsFalseForLastYearsLeftoverClass(): void
    {
        $this->db->query('DELETE FROM `ibl_draft_class`');
        $this->insertDraftClassRow('Prospect One', 'PG', ['drafted' => 1]);
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');

        self::assertFalse($this->repo->hasDraftClass(self::YEAR));
    }

    public function testHasDraftClassIsTrueOnceThisYearsDraftHasNamedAPlayer(): void
    {
        $this->db->query('DELETE FROM `ibl_draft_class`');
        $this->insertDraftClassRow('Prospect One', 'PG', ['drafted' => 1]);
        $this->insertDraftRow(self::YEAR, 1, 1, 1, 'Prospect One');

        self::assertTrue($this->repo->hasDraftClass(self::YEAR));
        self::assertFalse($this->repo->hasDraftClass(self::YEAR + 1));
    }

    public function testIsFreeAgencyPhaseReadsTheIblPhaseSetting(): void
    {
        $this->setPhase('ibl', 'Draft');
        self::assertFalse($this->repo->isFreeAgencyPhase(self::YEAR));

        $this->setPhase('olympics', 'Free Agency');
        self::assertFalse($this->repo->isFreeAgencyPhase(self::YEAR), 'another league does not count');

        $this->setPhase('ibl', 'Free Agency');
        self::assertTrue($this->repo->isFreeAgencyPhase(self::YEAR));
    }

    public function testLastStepRunsReturnsNewestRowPerStep(): void
    {
        $this->repo->recordStepRun('test_step_a', 2090, 'first_admin', 'older run');
        $this->repo->recordStepRun('test_step_a', 2091, 'second_admin', 'newer run');
        $this->repo->recordStepRun('test_step_b', 2090, null, 'only run');

        $runs = $this->repo->lastStepRuns();

        self::assertArrayHasKey('test_step_a', $runs);
        self::assertSame(2091, $runs['test_step_a']['season_year']);
        self::assertSame('second_admin', $runs['test_step_a']['actor']);
        self::assertSame('newer run', $runs['test_step_a']['summary']);
        self::assertMatchesRegularExpression('/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/', $runs['test_step_a']['ran_at']);
        self::assertArrayHasKey('test_step_b', $runs);
        self::assertNull($runs['test_step_b']['actor']);
        self::assertSame('only run', $runs['test_step_b']['summary']);
    }

    public function testRecordStepRunCutsSummaryTo255Characters(): void
    {
        $this->repo->recordStepRun('test_step_long', 2090, 'admin', str_repeat('é', 300));

        $runs = $this->repo->lastStepRuns();

        self::assertArrayHasKey('test_step_long', $runs);
        self::assertSame(255, mb_strlen($runs['test_step_long']['summary']));
    }

    /**
     * Store the season's Finals series length. Rounds 1 to 3 differ, so a wrong column shows.
     */
    private function setPhase(string $league, string $phase): void
    {
        $stmt = $this->db->prepare(
            "INSERT INTO `ibl_settings` (setting_key, setting_value, league) VALUES ('Current Season Phase', ?, ?)
             ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)"
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('ss', $phase, $league);
        $stmt->execute();
        $stmt->close();
    }

    private function insertFinalsFormat(string $format): void
    {
        $this->insertRow('ibl_league_config', [
            'season_ending_year' => self::YEAR,
            'team_slot' => 1,
            'team_name' => $this->teams[0]['name'],
            'conference' => 'Eastern',
            'division' => 'Atlantic',
            'playoff_qualifiers_per_conf' => 8,
            'playoff_round1_format' => '3 of 5',
            'playoff_round2_format' => '3 of 5',
            'playoff_round3_format' => '3 of 5',
            'playoff_round4_format' => $format,
            'team_count' => 28,
        ]);
    }

    private function insertFinalsRow(int $winnerGames, int $loserGames): void
    {
        [$first, $second] = $this->teams;
        $this->insertPlayoffSeriesResultRow(self::YEAR, 4, $first['teamid'], $second['teamid'], $first['name'], $second['name'], $winnerGames, $loserGames);
    }

    /**
     * @param array<string, int|string> $overrides
     */
    private function insertSnapshotPlayer(int $pid, string $name, int $teamid, array $overrides = []): void
    {
        $this->insertRow('ibl_plr_snapshots', array_merge([
            'pid' => $pid,
            'name' => $name,
            'season_year' => self::YEAR,
            'snapshot_phase' => 'playoffs',
            'source_archive' => 'test',
            'teamid' => $teamid,
            'ordinal' => 1,
            'stats_gm' => 30,
        ], $overrides));
    }

    private function insertSnapshotPhase(string $phase): void
    {
        $this->insertRow('ibl_plr_snapshots', [
            'pid' => 200000001,
            'name' => 'Hist One',
            'season_year' => self::YEAR,
            'snapshot_phase' => $phase,
            'source_archive' => 'test',
        ]);
    }

    /**
     * @return list<string>
     */
    private function championAwardNames(): array
    {
        $stmt = $this->db->prepare('SELECT name FROM ibl_awards WHERE year = ? AND award = ? ORDER BY name');
        self::assertNotFalse($stmt);
        $year = self::YEAR;
        $award = 'IBL Champion';
        $stmt->bind_param('is', $year, $award);
        $stmt->execute();
        $res = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $res);
        $names = [];
        while (($row = $res->fetch_row()) !== null) {
            $name = $row[0] ?? null;
            self::assertIsString($name);
            $names[] = $name;
        }
        $stmt->close();

        return $names;
    }

    private function countRows(string $table, int $year): int
    {
        $stmt = $this->db->prepare("SELECT COUNT(*) FROM `{$table}` WHERE year = ?");
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $year);
        $stmt->execute();
        $res = $stmt->get_result();
        self::assertInstanceOf(\mysqli_result::class, $res);
        $row = $res->fetch_row();
        $stmt->close();
        $count = $row[0] ?? null;
        self::assertIsInt($count);

        return $count;
    }
}
