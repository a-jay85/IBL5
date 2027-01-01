<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Draft\DraftController;
use Draft\DraftProcessor;
use Draft\DraftRepository;
use Draft\DraftValidator;
use Draft\DraftView;
use Draft\Contracts\DraftServiceInterface;
use Repositories\TeamIdentityRepository;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Season\Season;
use Security\CsrfGuard;
use Tests\Clock\FixedClock;

/**
 * submitSelection() check (4) against real ibl_draft / ibl_draft_picks rows:
 * a GM can land a pick only for a slot their team currently owns.
 */
#[Group('database')]
#[Group('mutation-unsafe')]
class DraftControllerOwnershipTest extends DatabaseTestCase
{
    private const YEAR = 2098;

    protected function setUp(): void
    {
        parent::setUp();
        // processDraftSelection() opens its own transaction, which would implicitly
        // commit the outer one anyway; commit explicitly and clean up in tearDown().
        $this->db->commit();
        // Pre-clean any stale ibl_draft rows for the round/pick slots used by these tests.
        // Clear these slots so rows left behind by an interrupted run cannot
        // collide with the freshly-inserted YEAR / YEAR-1 test rows.
        $this->db->query('DELETE FROM `ibl_draft` WHERE `round` = 1 AND `pick` IN (1, 2, 3, 4, 5)');
        $_SESSION = [];
        $_POST = [];
    }

    protected function tearDown(): void
    {
        $this->db->query("DELETE FROM ibl_plr WHERE name LIKE 'OwnershipTest %'");
        $this->db->query("DELETE FROM ibl_draft_class WHERE name LIKE 'OwnershipTest %'");
        $this->db->query('DELETE FROM ibl_draft WHERE year IN (' . (self::YEAR - 1) . ', ' . self::YEAR . ')');
        $this->db->query('DELETE FROM ibl_draft_picks WHERE year IN (' . (self::YEAR - 1) . ', ' . self::YEAR . ')');
        $_SESSION = [];
        $_POST = [];
        CsrfGuard::setTestClock(null);
        parent::tearDown();
    }

    private function metrosController(?\Clock\ClockInterface $clock = null, ?DraftRepository $repository = null): DraftController
    {
        $session = self::createStub(TeamIdentityRepositoryInterface::class);
        $session->method('getTeamnameFromUsername')->willReturn('Metros');

        $season = self::createStub(Season::class);
        $season->beginningYear = self::YEAR - 1;
        $season->endingYear = self::YEAR;
        $season->phase = 'Draft';

        $nuke = self::createStub(\Utilities\NukeCompat::class);
        $nuke->method('isUser')->willReturn(true);
        $nuke->method('cookieDecode')->willReturn([0 => '', 1 => 'testgm']);

        CsrfGuard::clearTokens('draft_selection');
        $_POST['_csrf_token'] = CsrfGuard::generateRawToken('draft_selection');

        return new DraftController(
            $this->db,
            $session,
            $season,
            new DraftValidator(),
            $repository ?? new DraftRepository($this->db, new TeamIdentityRepository($this->db)),
            new DraftProcessor(),
            new DraftView(),
            self::createStub(DraftServiceInterface::class),
            null,
            null,
            $nuke,
            $clock
        );
    }

    private function submit(int $round, int $pick, string $player, ?\Clock\ClockInterface $clock = null, ?DraftRepository $repository = null): string
    {
        return $this->metrosController($clock, $repository)->submitSelection(
            ['teamname' => 'Metros', 'player' => $player, 'draft_round' => (string) $round, 'draft_pick' => (string) $pick],
            'user-cookie'
        );
    }

    private function playerRowCount(string $name): int
    {
        $stmt = $this->db->prepare('SELECT COUNT(*) AS c FROM ibl_plr WHERE name = ?');
        $stmt->bind_param('s', $name);
        $stmt->execute();
        /** @var array{c: int} $row */
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return $row['c'];
    }

    private function draftedPlayerInSlot(int $round, int $pick): string
    {
        $stmt = $this->db->prepare('SELECT player FROM ibl_draft WHERE year = ? AND round = ? AND pick = ?');
        $year = self::YEAR;
        $stmt->bind_param('iii', $year, $round, $pick);
        $stmt->execute();
        /** @var array{player: string} $row */
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        return $row['player'];
    }

    /**
     * A repository whose getDraftClassPlayerById() (the last read before the transaction
     * opens) commits a rival pick into the same slot, reproducing a concurrent GM's
     * submit landing between this request's validation and its UPDATE.
     */
    private function raceRepository(int $round, int $pick, string $rivalPlayer): DraftRepository
    {
        $year = self::YEAR;
        return new class($this->db, new TeamIdentityRepository($this->db), $year, $round, $pick, $rivalPlayer) extends DraftRepository {
            public function __construct(
                \mysqli $db,
                TeamIdentityRepository $teams,
                private int $raceYear,
                private int $raceRound,
                private int $racePick,
                private string $rivalPlayer,
            ) {
                parent::__construct($db, $teams);
            }

            public function getDraftClassPlayerById(int $draftClassId): ?array
            {
                $this->execute(
                    "UPDATE `ibl_draft` SET `player` = ? WHERE `year` = ? AND `round` = ? AND `pick` = ?",
                    'siii',
                    $this->rivalPlayer,
                    $this->raceYear,
                    $this->raceRound,
                    $this->racePick
                );

                return parent::getDraftClassPlayerById($draftClassId);
            }
        };
    }

    public function testOwnerSubmittingOwnSlotLandsThePick(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Own', 'PG');
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);   // ownerofpick defaults to Metros

        $result = $this->submit(1, 1, (string) $classId);

        self::assertStringNotContainsString('You do not own this draft pick.', $result);
        self::assertSame('OwnershipTest Own', $this->draftedPlayerInSlot(1, 1));
        self::assertSame(1, $this->playerRowCount('OwnershipTest Own'));
    }

    public function testSecondWriteToFilledSlotAffectsNoRowsAndRollsBack(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Second', 'SG');
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);

        $result = $this->submit(1, 1, (string) $classId, null, $this->raceRepository(1, 1, 'OwnershipTest Rival'));

        self::assertStringContainsString((new DraftProcessor())->getDatabaseErrorMessage(), $result);
        self::assertSame('OwnershipTest Rival', $this->draftedPlayerInSlot(1, 1));
        self::assertSame(0, $this->playerRowCount('OwnershipTest Second'));
    }

    public function testUpdateDraftTableRefusesFilledSlot(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 1, 1, 'OwnershipTest Taken');
        $repository = new DraftRepository($this->db, new TeamIdentityRepository($this->db));

        $updated = $repository->updateDraftTable('OwnershipTest Late', '2098-06-15 10:30:00', self::YEAR, 1, 1);

        self::assertFalse($updated);
        self::assertSame('OwnershipTest Taken', $this->draftedPlayerInSlot(1, 1));
    }

    public function testSubmittedPickStoresWellFormedDateTime(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Stamp', 'C');
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);

        $this->submit(1, 1, (string) $classId);

        $result = $this->db->query(
            'SELECT `date` FROM `ibl_draft` WHERE `year` = ' . self::YEAR
            . ' AND `round` = 1 AND `pick` = 1'
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        self::assertMatchesRegularExpression(
            '/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/',
            (string) $row['date']
        );
    }

    public function testPriorYearDraftedSlotDoesNotBlockCurrentYearPick(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Current', 'SF');
        $this->insertDraftRow(self::YEAR - 1, 1, 1, 1, 'OwnershipTest Prior');
        $this->insertDraftRow(self::YEAR, 1, 1, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);

        $result = $this->submit(1, 1, (string) $classId);

        self::assertStringNotContainsString('You do not own this draft pick.', $result);
        self::assertSame('OwnershipTest Current', $this->draftedPlayerInSlot(1, 1));
        $priorRow = $this->db->query(
            'SELECT player FROM ibl_draft WHERE year = ' . (self::YEAR - 1) . ' AND round = 1 AND pick = 1'
        );
        self::assertInstanceOf(\mysqli_result::class, $priorRow);
        $priorData = $priorRow->fetch_assoc();
        self::assertIsArray($priorData);
        self::assertSame('OwnershipTest Prior', (string) $priorData['player']);
    }

    public function testSlotPresentOnlyInPriorYearIsRejected(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Ghost', 'PF');
        $this->insertDraftRow(self::YEAR - 1, 1, 2, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);

        $result = $this->submit(1, 2, (string) $classId);

        self::assertStringContainsString('That draft slot does not exist.', $result);
        self::assertSame(0, $this->playerRowCount('OwnershipTest Ghost'));
    }

    public function testSubmittedPickStoresTwentyFourHourTimestamp(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Clock', 'C');
        $this->insertDraftRow(self::YEAR, 1, 3, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);
        $clock = new FixedClock((int) mktime(15, 30, 45, 6, 15, self::YEAR));
        $this->submit(1, 3, (string) $classId, $clock);

        $result = $this->db->query(
            'SELECT `date` FROM `ibl_draft` WHERE `year` = ' . self::YEAR
            . ' AND `round` = 1 AND `pick` = 3'
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        self::assertSame(self::YEAR . '-06-15 15:30:45', (string) $row['date']);
    }

    public function testSubmittedPickStoresMidnightHourAsZeroZero(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Midnight', 'PF');
        $this->insertDraftRow(self::YEAR, 1, 4, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR, 1);
        $clock = new FixedClock((int) mktime(0, 5, 7, 6, 15, self::YEAR));
        $this->submit(1, 4, (string) $classId, $clock);

        $result = $this->db->query(
            'SELECT `date` FROM `ibl_draft` WHERE `year` = ' . self::YEAR
            . ' AND `round` = 1 AND `pick` = 4'
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        self::assertSame(self::YEAR . '-06-15 00:05:07', (string) $row['date']);
    }

    public function testGmSubmittingAnotherTeamsSlotIsRejectedWithNoPlayerInsert(): void
    {
        $classId = $this->insertDraftClassRow('OwnershipTest Other', 'SG');
        $this->insertDraftRow(self::YEAR, 1, 2, 2, '', ['team' => 'Enforcers']);
        $this->insertDraftPickRow(2, 2, self::YEAR, 1, ['ownerofpick' => 'Enforcers', 'teampick' => 'Enforcers']);

        $result = $this->submit(1, 2, (string) $classId);

        self::assertStringContainsString('You do not own this draft pick.', $result);
        self::assertSame('', $this->draftedPlayerInSlot(1, 2));
        self::assertSame(0, $this->playerRowCount('OwnershipTest Other'));
    }

    public function testTradedPickCurrentOwnerLandsThePick(): void
    {
        // Slot originated with team 2; ownership row says Metros holds it now.
        $classId = $this->insertDraftClassRow('OwnershipTest Traded', 'SF');
        $this->insertDraftRow(self::YEAR, 1, 3, 2, '', ['team' => 'Enforcers']);
        $this->insertDraftPickRow(1, 2, self::YEAR, 1, ['ownerofpick' => 'Metros', 'teampick' => 'Enforcers']);

        $result = $this->submit(1, 3, (string) $classId);

        self::assertStringNotContainsString('You do not own this draft pick.', $result);
        self::assertSame('OwnershipTest Traded', $this->draftedPlayerInSlot(1, 3));
        self::assertSame(1, $this->playerRowCount('OwnershipTest Traded'));
    }

    public function testTradedPickOriginalTeamIsRejectedWithNoPlayerInsert(): void
    {
        // Slot originated with Metros (teamid 1) but Metros traded it away.
        $classId = $this->insertDraftClassRow('OwnershipTest Gone', 'PF');
        $this->insertDraftRow(self::YEAR, 1, 4, 1, '');
        $this->insertDraftPickRow(2, 1, self::YEAR, 1, ['ownerofpick' => 'Enforcers', 'teampick' => 'Metros']);

        $result = $this->submit(1, 4, (string) $classId);

        self::assertStringContainsString('You do not own this draft pick.', $result);
        self::assertSame('', $this->draftedPlayerInSlot(1, 4));
        self::assertSame(0, $this->playerRowCount('OwnershipTest Gone'));
    }

    public function testOwnerRowForAnotherYearOnlyIsRejected(): void
    {
        // Ownership row exists for the previous draft year only: no owner for endingYear.
        $classId = $this->insertDraftClassRow('OwnershipTest Stale', 'C');
        $this->insertDraftRow(self::YEAR, 1, 5, 1, '');
        $this->insertDraftPickRow(1, 1, self::YEAR - 1, 1);

        $result = $this->submit(1, 5, (string) $classId);

        self::assertStringContainsString('You do not own this draft pick.', $result);
        self::assertSame(0, $this->playerRowCount('OwnershipTest Stale'));
    }
}
