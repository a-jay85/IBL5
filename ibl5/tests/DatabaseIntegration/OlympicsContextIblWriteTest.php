<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use Draft\DraftRepository;
use Extension\ExtensionRepository;
use FreeAgency\Admin\FreeAgencyAdminRepository;
use League\LeagueContext;
use PHPUnit\Framework\Attributes\Group;
use Repositories\TeamIdentityRepository;
use RookieOption\RookieOptionRepository;
use Voting\VotingRepository;

/**
 * backlog#2688: the draft, rookie option, extension, free agency and voting
 * repositories are IBL-only. In Olympics context they must still write (and
 * read) the IBL tables and leave the Olympics tables alone.
 */
#[Group('database')]
class OlympicsContextIblWriteTest extends DatabaseTestCase
{
    private const TEAM = 'Metros';

    protected function tearDown(): void
    {
        \Database\BaseMysqliRepository::clearSharedLeagueContext();
        parent::tearDown();
    }

    public function testDraftPickCreatesIblPlayerInOlympicsContext(): void
    {
        $name = 'B10 Draft Prospect';
        $this->insertDraftClassRow($name, 'PG', [
            'oo' => 70, 'od' => 65, 'po' => 50, 'r_trans_off' => 55,
            'r_drive_off' => 60, 'dd' => 68, 'pd' => 45, 'td' => 52,
            'age' => 22, 'talent' => 80, 'skill' => 75, 'intangibles' => 70,
        ]);
        $this->useOlympicsContext();
        $repo = new DraftRepository($this->db, new TeamIdentityRepository($this->db));

        self::assertTrue($repo->createPlayerFromDraftClass($name, self::TEAM, 2008, 1, 5));

        self::assertSame(1, $this->countByName('SELECT COUNT(*) AS n FROM ibl_plr WHERE name = ?', $name));
        self::assertSame(0, $this->countByName('SELECT COUNT(*) AS n FROM ibl_olympics_plr WHERE name = ?', $name));
    }

    public function testRookieOptionUpdatesIblPlayerInOlympicsContext(): void
    {
        $pid = 200150001;
        $this->insertTestPlayer($pid, 'Rookie Round1', ['salary_yr4' => 0]);
        $twin = $this->seedOlympicsTwin($pid);
        $this->useOlympicsContext();
        $repo = new RookieOptionRepository($this->db);

        self::assertTrue($repo->updatePlayerRookieOption($pid, 1, 2500));

        self::assertSame(2500, $this->fetchIblPlayer($pid)['salary_yr4']);
        self::assertSame($twin, $this->fetchOlympicsTwin($pid));
    }

    public function testExtensionContractUpdatesIblPlayerInOlympicsContext(): void
    {
        $pid = 200150003;
        $this->insertTestPlayer($pid, 'DB Test Extension');
        $twin = $this->seedOlympicsTwin($pid);
        $this->useOlympicsContext();
        $repo = new ExtensionRepository($this->db);
        $offer = ['year1' => 500, 'year2' => 550, 'year3' => 600, 'year4' => 0, 'year5' => 0];

        self::assertTrue($repo->updatePlayerContract($pid, $offer, 400));

        $row = $this->fetchIblPlayer($pid);
        self::assertSame(400, $row['salary_yr1']);
        self::assertSame(500, $row['salary_yr2']);
        self::assertSame($twin, $this->fetchOlympicsTwin($pid));
    }

    public function testExtensionUsedFlagsUpdateIblTeamInOlympicsContext(): void
    {
        $this->resetIblTeam('used_extension_this_chunk = 0, used_extension_this_season = 0');
        $before = $this->fetchOlympicsTeam();
        $this->useOlympicsContext();
        $repo = new ExtensionRepository($this->db);

        self::assertTrue($repo->markExtensionUsedThisSim(self::TEAM));
        self::assertTrue($repo->markExtensionUsedThisSeason(self::TEAM));

        $row = $this->fetchIblTeam();
        self::assertSame(1, $row['used_extension_this_chunk']);
        self::assertSame(1, $row['used_extension_this_season']);
        self::assertSame($before, $this->fetchOlympicsTeam());
    }

    public function testFreeAgencySigningUpdatesIblPlayerInOlympicsContext(): void
    {
        $pid = 200150004;
        $this->insertTestPlayer($pid, 'DB Test FA Sign', ['teamid' => 2]);
        $twin = $this->seedOlympicsTwin($pid);
        $repo = $this->freeAgencyAdminRepository($this->useOlympicsContext());

        self::assertSame(1, $repo->updatePlayerContract($pid, 1, 3, 500, 550, 600, 0, 0, 0));

        $row = $this->fetchIblPlayer($pid);
        self::assertSame(1, $row['teamid']);
        self::assertSame(500, $row['salary_yr1']);
        self::assertSame($twin, $this->fetchOlympicsTwin($pid));
    }

    public function testFreeAgencyExceptionFlagsUpdateIblTeamInOlympicsContext(): void
    {
        $this->resetIblTeam('has_mle = 1, has_lle = 1');
        $before = $this->fetchOlympicsTeam();
        $repo = $this->freeAgencyAdminRepository($this->useOlympicsContext());

        $repo->markMleUsed(self::TEAM);
        $repo->markLleUsed(self::TEAM);

        $row = $this->fetchIblTeam();
        self::assertSame(0, $row['has_mle']);
        self::assertSame(0, $row['has_lle']);
        self::assertSame($before, $this->fetchOlympicsTeam());
    }

    public function testVoteCastStampsUpdateIblTeamInOlympicsContext(): void
    {
        $this->resetIblTeam("eoy_vote = 'No Vote', asg_vote = 'No Vote'");
        $before = $this->fetchOlympicsTeam();
        $this->useOlympicsContext();
        $repo = new VotingRepository($this->db);

        $repo->markEoyVoteCast(self::TEAM);
        $repo->markAsgVoteCast(self::TEAM);

        $row = $this->fetchIblTeam();
        self::assertNotSame('No Vote', $row['eoy_vote']);
        self::assertNotSame('No Vote', $row['asg_vote']);
        self::assertSame($before, $this->fetchOlympicsTeam());
    }

    public function testVotingPlayerLookupReadsIblPlayersInOlympicsContext(): void
    {
        $this->db->query("DELETE FROM ibl_olympics_plr WHERE name IN ('Test Player One', 'Test Player Three')");
        $this->useOlympicsContext();
        $repo = new VotingRepository($this->db);

        $result = $repo->fetchPlayerIdsByNames(['Test Player One', 'Test Player Three']);

        self::assertSame(['Test Player One' => 1, 'Test Player Three' => 3], $result);
    }

    private function useOlympicsContext(): LeagueContext
    {
        $context = self::createStub(LeagueContext::class);
        $context->method('isOlympics')->willReturn(true);
        $context->method('getCurrentLeague')->willReturn(LeagueContext::LEAGUE_OLYMPICS);
        \Database\BaseMysqliRepository::setSharedLeagueContext($context);

        return $context;
    }

    private function freeAgencyAdminRepository(LeagueContext $context): FreeAgencyAdminRepository
    {
        // block.php passes an explicit context, so the test does too.
        return new FreeAgencyAdminRepository($this->db, $context);
    }

    private function countByName(string $query, string $name): int
    {
        $stmt = $this->db->prepare($query);
        self::assertNotFalse($stmt);
        $stmt->bind_param('s', $name);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $row = $result->fetch_assoc();
        $stmt->close();
        self::assertIsArray($row);

        return (int) $row['n'];
    }

    /**
     * Same pid as the IBL player, different name. A write that lands here
     * instead of in ibl_plr shows up as a changed snapshot.
     *
     * @return array<string, mixed>
     */
    private function seedOlympicsTwin(int $pid): array
    {
        $this->db->query("DELETE FROM ibl_olympics_plr WHERE pid = " . $pid);
        $stmt = $this->db->prepare("INSERT IGNORE INTO ibl_olympics_plr (pid, name) VALUES (?, ?)");
        self::assertNotFalse($stmt);
        $name = 'DB Test Oly Twin ' . $pid;
        $stmt->bind_param('is', $pid, $name);
        $stmt->execute();
        $stmt->close();

        return $this->fetchOlympicsTwin($pid);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchOlympicsTwin(int $pid): array
    {
        return $this->fetchSingle("SELECT * FROM ibl_olympics_plr WHERE pid = " . $pid);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchIblPlayer(int $pid): array
    {
        return $this->fetchSingle("SELECT teamid, salary_yr1, salary_yr2, salary_yr4 FROM ibl_plr WHERE pid = " . $pid);
    }

    private function resetIblTeam(string $assignments): void
    {
        $result = $this->db->query(
            "UPDATE `ibl_team_info` SET " . $assignments . " WHERE team_name = '" . self::TEAM . "'"
        );
        self::assertNotFalse($result);
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchIblTeam(): array
    {
        return $this->fetchSingle("SELECT * FROM `ibl_team_info` WHERE team_name = '" . self::TEAM . "'");
    }

    /**
     * The Olympics row, or an empty list when there is none.
     *
     * @return list<array<string, mixed>>
     */
    private function fetchOlympicsTeam(): array
    {
        $result = $this->db->query("SELECT * FROM `ibl_olympics_team_info` WHERE team_name = '" . self::TEAM . "'");
        self::assertInstanceOf(\mysqli_result::class, $result);

        return array_values($result->fetch_all(MYSQLI_ASSOC));
    }

    /**
     * @return array<string, mixed>
     */
    private function fetchSingle(string $query): array
    {
        $result = $this->db->query($query);
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);

        return $row;
    }
}
