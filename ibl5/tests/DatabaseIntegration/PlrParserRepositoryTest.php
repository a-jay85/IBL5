<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use PlrParser\PlrParserRepository;

/**
 * Tests PlrParserRepository against real MariaDB — massive upserts
 * into ibl_plr (121 params) and ibl_plr_snapshots.
 */
#[Group('database')]
class PlrParserRepositoryTest extends DatabaseTestCase
{
    /**
     * `ibl_plr` column => upsertPlayer() data key, kept apart from the repository on
     * purpose so a swapped or dropped column fails a test. `retired` is left out:
     * upsertPlayer() inserts it as 0 and never updates it.
     */
    private const PLAYER_COLUMNS = [
        'ordinal' => 'ordinal', 'name' => 'name', 'age' => 'age', 'pid' => 'pid',
        'teamid' => 'teamid', 'peak' => 'peak', 'pos' => 'pos',
        'oo' => 'ratingOO', 'od' => 'ratingOD', 'r_drive_off' => 'ratingDO', 'dd' => 'ratingDD',
        'po' => 'ratingPO', 'pd' => 'ratingPD', 'r_trans_off' => 'ratingTO', 'td' => 'ratingTD',
        'clutch' => 'clutch', 'consistency' => 'consistency',
        'pg_depth' => 'PGDepth', 'sg_depth' => 'SGDepth', 'sf_depth' => 'SFDepth',
        'pf_depth' => 'PFDepth', 'c_depth' => 'CDepth', 'dc_can_play_in_game' => 'canPlayInGame',
        'stats_gs' => 'seasonGamesStarted', 'stats_gm' => 'seasonGamesPlayed',
        'stats_min' => 'seasonMIN', 'stats_fgm' => 'seasonFGM', 'stats_fga' => 'seasonFGA',
        'stats_ftm' => 'seasonFTM', 'stats_fta' => 'seasonFTA',
        'stats_3gm' => 'season3GM', 'stats_3ga' => 'season3GA',
        'stats_orb' => 'seasonORB', 'stats_drb' => 'seasonDRB', 'stats_ast' => 'seasonAST',
        'stats_stl' => 'seasonSTL', 'stats_tvr' => 'seasonTVR', 'stats_blk' => 'seasonBLK',
        'stats_pf' => 'seasonPF',
        'talent' => 'talent', 'skill' => 'skill', 'intangibles' => 'intangibles', 'coach' => 'coach',
        'loyalty' => 'loyalty', 'playing_time' => 'playingTime', 'winner' => 'playForWinner',
        'tradition' => 'tradition', 'security' => 'security',
        'exp' => 'exp', 'bird' => 'bird', 'cy' => 'currentContractYear', 'cyt' => 'totalContractYears',
        'salary_yr1' => 'contractYear1', 'salary_yr2' => 'contractYear2', 'salary_yr3' => 'contractYear3',
        'salary_yr4' => 'contractYear4', 'salary_yr5' => 'contractYear5', 'salary_yr6' => 'contractYear6',
        'fa_signing_flag' => 'freeAgentSigningFlag',
        'sh_pts' => 'seasonHighPTS', 'sh_reb' => 'seasonHighREB', 'sh_ast' => 'seasonHighAST',
        'sh_stl' => 'seasonHighSTL', 'sh_blk' => 'seasonHighBLK',
        's_dd' => 'seasonHighDoubleDoubles', 's_td' => 'seasonHighTripleDoubles',
        'sp_pts' => 'seasonPlayoffHighPTS', 'sp_reb' => 'seasonPlayoffHighREB',
        'sp_ast' => 'seasonPlayoffHighAST', 'sp_stl' => 'seasonPlayoffHighSTL',
        'sp_blk' => 'seasonPlayoffHighBLK',
        'ch_pts' => 'careerSeasonHighPTS', 'ch_reb' => 'careerSeasonHighREB',
        'ch_ast' => 'careerSeasonHighAST', 'ch_stl' => 'careerSeasonHighSTL',
        'ch_blk' => 'careerSeasonHighBLK',
        'c_dd' => 'careerSeasonHighDoubleDoubles', 'c_td' => 'careerSeasonHighTripleDoubles',
        'cp_pts' => 'careerPlayoffHighPTS', 'cp_reb' => 'careerPlayoffHighREB',
        'cp_ast' => 'careerPlayoffHighAST', 'cp_stl' => 'careerPlayoffHighSTL',
        'cp_blk' => 'careerPlayoffHighBLK',
        'car_gm' => 'careerGP', 'car_min' => 'careerMIN', 'car_fgm' => 'careerFGM', 'car_fga' => 'careerFGA',
        'car_ftm' => 'careerFTM', 'car_fta' => 'careerFTA', 'car_3gm' => 'career3GM', 'car_3ga' => 'career3GA',
        'car_orb' => 'careerORB', 'car_drb' => 'careerDRB', 'car_reb' => 'careerREB',
        'car_ast' => 'careerAST', 'car_stl' => 'careerSTL', 'car_tvr' => 'careerTVR',
        'car_blk' => 'careerBLK', 'car_pf' => 'careerPF', 'car_pts' => 'careerPTS',
        'r_fga' => 'rating2GA', 'r_fgp' => 'rating2GP', 'r_fta' => 'ratingFTA', 'r_ftp' => 'ratingFTP',
        'r_3ga' => 'rating3GA', 'r_3gp' => 'rating3GP',
        'r_orb' => 'ratingORB', 'r_drb' => 'ratingDRB', 'r_ast' => 'ratingAST',
        'r_stl' => 'ratingSTL', 'r_tvr' => 'ratingTVR', 'r_blk' => 'ratingBLK',
        'draftround' => 'draftRound', 'draftpickno' => 'draftPickNumber', 'injured' => 'injuryDaysLeft',
        'htft' => 'heightFT', 'htin' => 'heightIN', 'wt' => 'weight', 'draftyear' => 'draftYear',
        'r_foul' => 'ratingFOUL',
    ];

    private PlrParserRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new PlrParserRepository($this->db);
    }

    // ── upsertPlayer ────────────────────────────────────────────

    public function testUpsertPlayerInsertsNewRow(): void
    {
        $data = $this->buildPlrData(200130001, 'PLR Parse Plyr');

        $affected = $this->repo->upsertPlayer($data);

        self::assertGreaterThanOrEqual(1, $affected);

        $stmt = $this->db->prepare('SELECT name, age, pos, teamid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200130001;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame('PLR Parse Plyr', $row['name']);
        self::assertSame(25, $row['age']);
        self::assertSame('PG', $row['pos']);
        self::assertSame(1, $row['teamid']);
    }

    public function testUpsertPlayerUpdatesOnDuplicateKey(): void
    {
        $data = $this->buildPlrData(200130002, 'PLR Original');
        $this->repo->upsertPlayer($data);

        // Update same pid with different name and age
        $data2 = $this->buildPlrData(200130002, 'PLR Updated', ['age' => 30]);
        $this->repo->upsertPlayer($data2);

        $stmt = $this->db->prepare('SELECT name, age FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200130002;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame('PLR Updated', $row['name']);
        self::assertSame(30, $row['age']);
    }

    public function testUpsertPlayerDoesNotClobberRetiredFlag(): void
    {
        $this->repo->upsertPlayer($this->buildPlrData(200000101, 'Pin Retiree'));

        $stmt = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $pid = 200000101;
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertSame(0, $row['retired'], 'Fresh insert should have retired = 0');

        $this->db->query("UPDATE ibl_plr SET retired = 1 WHERE pid = 200000101");

        $this->repo->upsertPlayer($this->buildPlrData(200000101, 'Pin Retiree'));

        $stmt2 = $this->db->prepare('SELECT retired FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt2);
        $stmt2->bind_param('i', $pid);
        $stmt2->execute();
        $row2 = $stmt2->get_result()->fetch_assoc();
        $stmt2->close();
        self::assertSame(1, $row2['retired'], 'Re-upsert must not clobber retired = 1');
    }

    public function testUpsertPlayerClearsDcTeamidOnTeamChange(): void
    {
        $this->repo->upsertPlayer($this->buildPlrData(200130030, 'PLR Team Change', ['teamid' => 4, 'ordinal' => 5]));
        $this->stampDcTeamid(200130030, 4);

        $this->repo->upsertPlayer($this->buildPlrData(200130030, 'PLR Team Change', ['teamid' => 9, 'ordinal' => 5]));

        self::assertNull($this->fetchDcTeamid(200130030));
        self::assertSame(9, $this->fetchPlayerColumns(200130030)['teamid']);
    }

    public function testUpsertPlayerClearsDcTeamidWhenStoredRowWasWaived(): void
    {
        $this->repo->upsertPlayer($this->buildPlrData(200130031, 'PLR Stored Waived', ['teamid' => 4, 'ordinal' => 1000]));
        $this->stampDcTeamid(200130031, 4);

        $this->repo->upsertPlayer($this->buildPlrData(200130031, 'PLR Stored Waived', ['teamid' => 4, 'ordinal' => 5]));

        self::assertNull($this->fetchDcTeamid(200130031));
    }

    public function testUpsertPlayerClearsDcTeamidWhenIncomingRowIsWaived(): void
    {
        $this->repo->upsertPlayer($this->buildPlrData(200130032, 'PLR Incoming Waived', ['teamid' => 4, 'ordinal' => 5]));
        $this->stampDcTeamid(200130032, 4);

        $this->repo->upsertPlayer($this->buildPlrData(200130032, 'PLR Incoming Waived', ['teamid' => 4, 'ordinal' => 1000]));

        self::assertNull($this->fetchDcTeamid(200130032));
    }

    public function testUpsertPlayerKeepsDcTeamidForUnchangedRosterRow(): void
    {
        $this->repo->upsertPlayer($this->buildPlrData(200130033, 'PLR Unchanged', ['teamid' => 4, 'ordinal' => 5]));
        $this->stampDcTeamid(200130033, 4);

        $this->repo->upsertPlayer($this->buildPlrData(200130033, 'PLR Unchanged', ['teamid' => 4, 'ordinal' => 960]));

        self::assertSame(4, $this->fetchDcTeamid(200130033));
    }

    public function testUpsertPlayerLeavesDcTeamidNullOnInsert(): void
    {
        $this->repo->upsertPlayer($this->buildPlrData(200130034, 'PLR First Import'));

        self::assertNull($this->fetchDcTeamid(200130034));
    }

    public function testUpsertPlayerWritesEveryFieldToItsColumn(): void
    {
        $data = $this->buildDistinctPlrData(200130003, 1);

        $this->repo->upsertPlayer($data);

        $row = $this->fetchPlayerColumns(200130003);
        foreach (self::PLAYER_COLUMNS as $column => $key) {
            self::assertSame($data[$key], $row[$column], "Column `$column` should hold data key '$key'");
        }
        self::assertSame(0, $row['retired'], 'Fresh insert should have retired = 0');
    }

    public function testUpsertPlayerUpdatesEveryColumnExceptRetired(): void
    {
        $this->repo->upsertPlayer($this->buildDistinctPlrData(200130004, 1));
        $this->db->query('UPDATE ibl_plr SET retired = 1 WHERE pid = 200130004');

        $data = $this->buildDistinctPlrData(200130004, 2);
        $this->repo->upsertPlayer($data);

        $row = $this->fetchPlayerColumns(200130004);
        foreach (self::PLAYER_COLUMNS as $column => $key) {
            self::assertSame($data[$key], $row[$column], "Column `$column` should update from data key '$key'");
        }
        self::assertSame(1, $row['retired'], 'Re-upsert must not clobber retired = 1');
    }

    // ── getSnapshotsByPhase ─────────────────────────────────────

    public function testGetSnapshotsByPhaseReturnsRowsKeyedByPid(): void
    {
        $this->insertSnapshotRow(900001, 'Snap Player One', 2099, 'preseason');
        $this->insertSnapshotRow(900002, 'Snap Player Two', 2099, 'preseason');
        $this->insertSnapshotRow(900003, 'Snap Player Three', 2099, 'mid-season');
        $this->insertSnapshotRow(900004, 'Snap Player Four', 2098, 'preseason');

        $result = $this->repo->getSnapshotsByPhase(2099, 'preseason');

        $keys = array_keys($result);
        sort($keys);
        self::assertSame([900001, 900002], $keys);
        self::assertSame('preseason', $result[900001]['snapshot_phase']);
        self::assertTrue(array_key_exists('oo', $result[900001]));
        self::assertTrue(array_key_exists('rl_gp', $result[900001]));
    }

    public function testGetSnapshotsByPhaseReturnsEmptyArrayWhenNoRows(): void
    {
        $result = $this->repo->getSnapshotsByPhase(2099, 'preseason');

        self::assertSame([], $result);
    }

    // ── Data builders ───────────────────────────────────────────

    /**
     * Build a complete 121-field data array for upsertPlayer().
     *
     * @param array<string, int|string> $overrides
     * @return array<string, int|string>
     */
    private function buildPlrData(int $pid, string $name, array $overrides = []): array
    {
        $defaults = [
            'ordinal' => 1, 'name' => $name, 'age' => 25, 'pid' => $pid,
            'teamid' => 1, 'peak' => 27, 'pos' => 'PG',
            'ratingOO' => 50, 'ratingOD' => 50, 'ratingDO' => 50, 'ratingDD' => 50,
            'ratingPO' => 50, 'ratingPD' => 50, 'ratingTO' => 50, 'ratingTD' => 50,
            'clutch' => 50, 'consistency' => 50,
            'PGDepth' => 1, 'SGDepth' => 0, 'SFDepth' => 0, 'PFDepth' => 0, 'CDepth' => 0,
            'canPlayInGame' => 1,
            'seasonGamesStarted' => 40, 'seasonGamesPlayed' => 50,
            'seasonMIN' => 1600, 'seasonFGM' => 300, 'seasonFGA' => 600,
            'seasonFTM' => 100, 'seasonFTA' => 120, 'season3GM' => 50, 'season3GA' => 130,
            'seasonORB' => 40, 'seasonDRB' => 160, 'seasonAST' => 150,
            'seasonSTL' => 50, 'seasonTVR' => 80, 'seasonBLK' => 20, 'seasonPF' => 100,
            'talent' => 50, 'skill' => 50, 'intangibles' => 50, 'coach' => 50,
            'loyalty' => 50, 'playingTime' => 50, 'playForWinner' => 50,
            'tradition' => 50, 'security' => 50,
            'exp' => 5, 'bird' => 3, 'currentContractYear' => 1, 'totalContractYears' => 3,
            'contractYear1' => 1500, 'contractYear2' => 1600, 'contractYear3' => 1700,
            'contractYear4' => 0, 'contractYear5' => 0, 'contractYear6' => 0,
            'freeAgentSigningFlag' => 0,
            'seasonHighPTS' => 35, 'seasonHighREB' => 12, 'seasonHighAST' => 15,
            'seasonHighSTL' => 5, 'seasonHighBLK' => 3,
            'seasonHighDoubleDoubles' => 10, 'seasonHighTripleDoubles' => 2,
            'seasonPlayoffHighPTS' => 0, 'seasonPlayoffHighREB' => 0,
            'seasonPlayoffHighAST' => 0, 'seasonPlayoffHighSTL' => 0, 'seasonPlayoffHighBLK' => 0,
            'careerSeasonHighPTS' => 35, 'careerSeasonHighREB' => 12,
            'careerSeasonHighAST' => 15, 'careerSeasonHighSTL' => 5, 'careerSeasonHighBLK' => 3,
            'careerSeasonHighDoubleDoubles' => 10, 'careerSeasonHighTripleDoubles' => 2,
            'careerPlayoffHighPTS' => 0, 'careerPlayoffHighREB' => 0,
            'careerPlayoffHighAST' => 0, 'careerPlayoffHighSTL' => 0, 'careerPlayoffHighBLK' => 0,
            'careerGP' => 200, 'careerMIN' => 6000,
            'careerFGM' => 1200, 'careerFGA' => 2500,
            'careerFTM' => 400, 'careerFTA' => 500,
            'career3GM' => 200, 'career3GA' => 550,
            'careerORB' => 150, 'careerDRB' => 600, 'careerREB' => 750,
            'careerAST' => 600, 'careerSTL' => 200,
            'careerTVR' => 300, 'careerBLK' => 80, 'careerPF' => 400, 'careerPTS' => 3000,
            'rating2GA' => 50, 'rating2GP' => 50, 'ratingFTA' => 50, 'ratingFTP' => 50,
            'rating3GA' => 50, 'rating3GP' => 50,
            'ratingORB' => 50, 'ratingDRB' => 50, 'ratingAST' => 50,
            'ratingSTL' => 50, 'ratingTVR' => 50, 'ratingBLK' => 50,
            'draftRound' => 1, 'draftPickNumber' => 5, 'injuryDaysLeft' => 0,
            'heightFT' => 6, 'heightIN' => 3, 'weight' => 195, 'draftYear' => 2020,
            'ratingFOUL' => 50,
        ];

        return array_merge($defaults, $overrides);
    }

    /**
     * Build upsertPlayer() data where most int fields hold their own value ($base + position).
     * Exceptions: `teamid` and `cy` are overridden to $base (teamid has no distinct constraint;
     * cy is clamped to 0-6 by chk_plr_cy), so a swap among ordinal/teamid/cy would not be caught.
     *
     * @return array<string, int|string>
     */
    private function buildDistinctPlrData(int $pid, int $base): array
    {
        $data = [];
        $i = 0;
        foreach (self::PLAYER_COLUMNS as $key) {
            $data[$key] = $base + $i;
            $i++;
        }
        $data['pid'] = $pid;
        $data['teamid'] = $base;
        $data['name'] = 'PLR Distinct ' . $pid . '-' . $base;
        $data['pos'] = $base === 1 ? 'SF' : 'C';
        // chk_plr_cy / chk_plr_cyt allow 0-6 only.
        $data['currentContractYear'] = $base;
        $data['totalContractYears'] = $base + 3;

        return $data;
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchPlayerColumns(int $pid): array
    {
        $columns = implode(', ', array_map(
            static fn (string $c): string => '`' . $c . '`',
            [...array_keys(self::PLAYER_COLUMNS), 'retired'],
        ));
        $stmt = $this->db->prepare('SELECT ' . $columns . ' FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);

        return $row;
    }

    private function stampDcTeamid(int $pid, int $teamid): void
    {
        $stmt = $this->db->prepare('UPDATE ibl_plr SET dc_teamid = ? WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('ii', $teamid, $pid);
        $stmt->execute();
        $stmt->close();
    }

    private function fetchDcTeamid(int $pid): ?int
    {
        $stmt = $this->db->prepare('SELECT dc_teamid FROM ibl_plr WHERE pid = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $pid);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        $dcTeamid = $row['dc_teamid'];
        self::assertTrue($dcTeamid === null || is_int($dcTeamid));

        return $dcTeamid;
    }

    private function insertSnapshotRow(
        int $pid,
        string $name,
        int $seasonYear,
        string $snapshotPhase,
        int $ordinal = 1,
    ): void {
        $this->insertRow('ibl_plr_snapshots', [
            'pid'            => $pid,
            'name'           => $name,
            'season_year'    => $seasonYear,
            'snapshot_phase' => $snapshotPhase,
            'source_archive' => 'test-archive.zip',
            'ordinal'        => $ordinal,
        ]);
    }

}
