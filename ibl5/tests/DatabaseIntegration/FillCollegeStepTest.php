<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use CollegeLookup\CollegeLookupRepository;
use Draft\DraftRepository;
use LeagueControlPanel\LeagueControlPanelRepository;
use PHPUnit\Framework\Attributes\Group;
use Psr\Log\LoggerInterface;
use Repositories\TeamIdentityRepository;
use Updater\Steps\FillCollegeStep;

/**
 * Tests FillCollegeStep against real MariaDB: the post-import fill of blank
 * ibl_plr.college for drafted players.
 *
 * Fixtures use synthetic draft year 2090 so they never touch real rows.
 */
#[Group('database')]
class FillCollegeStepTest extends DatabaseTestCase
{
    private const YEAR = 2090;
    private const PID = 89901;
    private const NAME = 'College Prospect A';

    public function testDraftedPlayerKeepsCollegeAcrossPlaceholderDelete(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        (new DraftRepository($this->db, new TeamIdentityRepository($this->db)))->createPlayerFromDraftClass(self::NAME, 'Metros', self::YEAR, 1, 7);
        self::assertSame(['Duke'], $this->collegesForName());

        (new LeagueControlPanelRepository($this->db))->deleteDraftPlaceholders();
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        self::assertSame([''], $this->collegesForName());

        $this->runStep();

        self::assertSame(['Duke'], $this->collegesForName());
    }

    public function testApprovalWrittenToPlaceholderSurvivesImport(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1]);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        (new DraftRepository($this->db, new TeamIdentityRepository($this->db)))->createPlayerFromDraftClass(self::NAME, 'Metros', self::YEAR, 1, 7);
        $id = $this->insertLookup(self::NAME, self::YEAR, 'suggested', null);
        self::assertSame('approved', (new CollegeLookupRepository($this->db))->approve($id, 'Duke'));
        self::assertSame(['Duke'], $this->collegesForName());

        (new LeagueControlPanelRepository($this->db))->deleteDraftPlaceholders();
        $this->db->query('DELETE FROM ibl_draft_class');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame(['Duke'], $this->collegesForName());
    }

    public function testFillsWhenImportedNameIsSpelledDifferently(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, 'College Prspect A', 1, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
    }

    public function testNeverOverwritesExistingCollege(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, 'Kansas');

        $this->runStep();

        self::assertSame('Kansas', $this->readCollege(self::PID));
    }

    public function testIgnoresLookupsThatAreNotApproved(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'rejected', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testIgnoresLookupFromAnotherDraftYear(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR - 1, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testClassRowNeverFillsAnOlderDraftee(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftRow(self::YEAR - 1, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 1, 'Newest Draft Pick');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, '', self::YEAR - 1);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testIgnoresUndraftedClassRow(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 0, 'college' => 'Duke']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testUnmadePickInALaterYearDoesNotHideTheClass(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR + 1, 1, 1, 1, '');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
    }

    public function testSkipsConflictingColleges(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Kansas']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testSkipsSlotSharedByTwoPlayers(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        $this->insertPlrAtSlot(self::PID + 1, 'College Prospect B', 1, 7, 'Kansas');

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
        self::assertSame('Kansas', $this->readCollege(self::PID + 1));
    }

    public function testSkipsSlotSharedByTwoDraftRows(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 7, 2, 'College Prospect B');
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testNamesakesWithOneBlankCollegeFillOnlyTheKnownOne(): void
    {
        $this->insertNamesakePair('Duke', '', self::YEAR, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testNamesakesWithDifferentCollegesEachGetTheirOwn(): void
    {
        $this->insertNamesakePair('Duke', 'Kansas', self::YEAR, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
        self::assertSame('Kansas', $this->readCollege(self::PID + 1));
    }

    public function testNamesakeWithNoProfileMatchStaysBlank(): void
    {
        $this->insertNamesakePair('Duke', '', self::YEAR, 1);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testNamesakesIgnoreAnApprovedLookupForTheSharedName(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 8);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testOneSlotWithTwoDraftedClassRowsUsesTheMatchingRow(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke'] + self::profile(3));
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => ''] + self::profile(7));
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, profile: ['pos' => 'PG'] + self::profile(7));

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testNamesakesWithTheSameProfileStayBlank(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke'] + self::profile(3));
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Kansas'] + self::profile(3));
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 1, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, profile: ['pos' => 'PG'] + self::profile(3));
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 8, profile: ['pos' => 'PG'] + self::profile(3));

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testNamesakeClassRowsNeverFillAnOlderDraftee(): void
    {
        $this->insertNamesakePair('Duke', '', self::YEAR - 1, 7);
        $this->insertDraftRow(self::YEAR, 1, 9, 1, 'Newest Draft Pick');

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testLogsFilledRowCountAndReturnsSuccess(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())
            ->method('info')
            ->with('FillCollegeStep filled rows', ['rows' => 1]);

        $result = (new FillCollegeStep($this->db, $logger))->execute();

        self::assertTrue($result->success);
        self::assertSame('College fill', $result->label);
    }

    public function testLoggedCountAddsNamesakeFillsToNameFills(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 9, 1, 'College Prospect B');
        $this->insertLookup('College Prospect B', self::YEAR, 'approved', 'Utah');
        $this->insertPlrAtSlot(self::PID + 2, 'College Prospect B', 1, 9);
        $this->insertNamesakePair('Duke', 'Kansas', self::YEAR, 7);

        $logger = $this->createMock(LoggerInterface::class);
        $logger->expects($this->once())
            ->method('info')
            ->with('FillCollegeStep filled rows', ['rows' => 3]);

        (new FillCollegeStep($this->db, $logger))->execute();

        self::assertSame('Utah', $this->readCollege(self::PID + 2));
    }

    /** @return array<string, int> the columns a drafted player copies from his class row, except pos */
    private static function profile(int $oo): array
    {
        return [
            'age' => 21, 'oo' => $oo, 'od' => 4, 'r_drive_off' => 5, 'dd' => 4, 'po' => 3, 'pd' => 2,
            'r_trans_off' => 6, 'td' => 5, 'talent' => 3, 'skill' => 4, 'intangibles' => 5,
        ];
    }

    /**
     * Two drafted prospects with one name at picks 7 and 8. Their class rows carry profiles
     * 3 and 7; the second player carries $secondPlayerOo.
     */
    private function insertNamesakePair(string $firstCollege, string $secondCollege, int $year, int $secondPlayerOo): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => $firstCollege] + self::profile(3));
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => $secondCollege] + self::profile(7));
        $this->insertDraftRow($year, 1, 7, 1, self::NAME);
        $this->insertDraftRow($year, 1, 8, 1, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, year: $year, profile: ['pos' => 'PG'] + self::profile(3));
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 8, year: $year, profile: ['pos' => 'PG'] + self::profile($secondPlayerOo));
    }

    private function runStep(): void
    {
        (new FillCollegeStep($this->db))->execute();
    }

    private function insertLookup(string $name, int $year, string $status, ?string $approved): int
    {
        $row = [
            'target_kind' => 'draft_class',
            'pid' => 0,
            'player_name' => $name,
            'draft_year' => $year,
            'status' => $status,
        ];
        if ($approved !== null) {
            $row['approved_college'] = $approved;
        }

        return $this->insertRow('ibl_college_lookups', $row);
    }

    /** @param array<string, int|string> $profile */
    private function insertPlrAtSlot(
        int $pid,
        string $name,
        int $round,
        int $pick,
        string $college = '',
        int $year = self::YEAR,
        array $profile = [],
    ): void {
        $this->insertTestPlayer($pid, $name, [
            'draftyear' => $year,
            'draftround' => $round,
            'draftpickno' => $pick,
            'college' => $college,
        ] + $profile);
    }

    private function readCollege(int $pid): string
    {
        return $this->colleges('pid = ?', 'i', $pid)[0] ?? self::fail("ibl_plr row $pid should exist");
    }

    /**
     * @return list<string>
     */
    private function collegesForName(): array
    {
        return $this->colleges('name = ?', 's', self::NAME);
    }

    /**
     * @return list<string>
     */
    private function colleges(string $where, string $type, int|string $value): array
    {
        $stmt = $this->db->prepare("SELECT COALESCE(college, '') AS college FROM ibl_plr WHERE $where");
        self::assertNotFalse($stmt);
        $stmt->bind_param($type, $value);
        $stmt->execute();
        $result = $stmt->get_result();
        self::assertNotFalse($result);
        $colleges = [];
        while (($row = $result->fetch_assoc()) !== null && $row !== false) {
            self::assertIsString($row['college']);
            $colleges[] = $row['college'];
        }
        $stmt->close();

        return $colleges;
    }
}
