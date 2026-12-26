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
        $classId = $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        (new DraftRepository($this->db, new TeamIdentityRepository($this->db)))->createPlayerFromDraftClass($classId, 'Metros', self::YEAR, 1, 7);
        self::assertSame(['Duke'], $this->collegesForName());

        (new LeagueControlPanelRepository($this->db))->deleteDraftPlaceholders();
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        self::assertSame([''], $this->collegesForName());

        $this->runStep();

        self::assertSame(['Duke'], $this->collegesForName());
    }

    public function testApprovalWrittenToPlaceholderSurvivesImport(): void
    {
        $classId = $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1]);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        (new DraftRepository($this->db, new TeamIdentityRepository($this->db)))->createPlayerFromDraftClass($classId, 'Metros', self::YEAR, 1, 7);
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

    public function testFillsNeitherOfTwoDraftedNamesakesWhenOneClassCollegeIsBlank(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftClassRow(self::NAME, 'C', ['drafted' => 1, 'college' => '']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 2, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 8);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testDoesNotUndoApproveRefusingTwoPlayersWithOneName(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 2, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, 'Kansas');
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 8);
        $id = $this->insertLookup(self::NAME, self::YEAR, 'suggested', null);
        self::assertSame('shared', (new CollegeLookupRepository($this->db))->approve($id, 'Kansas'));
        self::assertSame('', $this->readCollege(self::PID + 1));

        $this->runStep();

        self::assertSame('Kansas', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testSkipsNameHeldByTwoPlayersWhenOnlyOneDraftSlotHasIt(): void
    {
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 8, 'Kansas');

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testSkipsNameOnTwoDraftedClassRowsWhenOnlyOneDraftSlotHasIt(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftClassRow(self::NAME, 'C', ['drafted' => 1, 'college' => '']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testNamesThatMatchOnlyAfterThe32CharacterCutCountAsOneName(): void
    {
        $cut = 'College Prospect With A Long Nam';
        self::assertSame(32, strlen($cut));
        $this->insertDraftRow(self::YEAR, 1, 7, 1, $cut);
        $this->insertDraftRow(self::YEAR, 1, 8, 2, $cut . 'esake');
        $this->insertLookup($cut, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, $cut, 1, 7);
        // The .plr spells this one differently, so only ibl_draft shows the shared name.
        $this->insertPlrAtSlot(self::PID + 1, 'College Prospect B', 1, 8);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
    }

    public function testFillsUniqueNameNextToASharedOneAndIgnoresOtherYears(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftClassRow('College Prospect B', 'PG', ['drafted' => 1, 'college' => 'Kansas']);
        $this->insertDraftClassRow('College Prospect B', 'C', ['drafted' => 1, 'college' => '']);
        $this->insertDraftRow(self::YEAR - 1, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 2, 'College Prospect B');
        $this->insertDraftRow(self::YEAR, 1, 9, 3, 'College Prospect B');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);
        $this->insertPlrAtSlot(self::PID + 1, self::NAME, 1, 7, '', self::YEAR - 1);
        $this->insertPlrAtSlot(self::PID + 2, 'College Prospect B', 1, 8);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
        self::assertSame('', $this->readCollege(self::PID + 1));
        self::assertSame('', $this->readCollege(self::PID + 2));
    }

    public function testSkipsNameOnOneDraftedAndOneUndraftedClassRow(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 1, 'college' => '']);
        $this->insertDraftClassRow(self::NAME, 'C', ['drafted' => 0, 'college' => '']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('', $this->readCollege(self::PID));
    }

    public function testClassTwinsOfTheNewestDraftDoNotBlockAnOlderDraftee(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 0]);
        $this->insertDraftClassRow(self::NAME, 'C', ['drafted' => 0]);
        $this->insertDraftRow(self::YEAR - 1, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 1, 'Newest Draft Pick');
        $this->insertLookup(self::NAME, self::YEAR - 1, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7, '', self::YEAR - 1);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
    }

    /** The next class is loaded and its draft has not begun, so its twins belong to the next year. */
    public function testTwinsInTheNextClassDoNotBlockADrafteeOfTheNewestDraft(): void
    {
        $this->insertDraftClassRow(self::NAME, 'PG', ['drafted' => 0]);
        $this->insertDraftClassRow(self::NAME, 'C', ['drafted' => 0]);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, self::NAME);
        $this->insertDraftRow(self::YEAR, 1, 8, 2, 'Newest Draft Pick');
        $this->insertLookup(self::NAME, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, self::NAME, 1, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
    }

    public function testFillsAThirtyTwoCharacterNameThatEndsInAMultibyteLetter(): void
    {
        $name = str_repeat('a', 31) . 'é';
        $this->insertDraftClassRow($name, 'PG', ['drafted' => 1, 'college' => 'Duke']);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, $name);
        $this->insertPlrAtSlot(self::PID, $name, 1, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
    }

    public function testMatchesALongAccentedDraftNameAfterTheCharacterCut(): void
    {
        $long = 'Zoë Ángel Núñez-Ibáñez de la Peña Güemes';
        self::assertGreaterThan(32, mb_strlen($long));
        $cut = mb_substr($long, 0, 32);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, $long);
        $this->insertLookup($cut, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, $cut, 1, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
    }

    public function testMatchesALongLookupNameAfterTheCharacterCut(): void
    {
        $long = 'College Prospect With A Very Long Lookup Name';
        $cut = mb_substr($long, 0, 32);
        $this->insertDraftRow(self::YEAR, 1, 7, 1, $cut);
        $this->insertLookup($long, self::YEAR, 'approved', 'Duke');
        $this->insertPlrAtSlot(self::PID, $cut, 1, 7);

        $this->runStep();

        self::assertSame('Duke', $this->readCollege(self::PID));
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

    private function insertPlrAtSlot(
        int $pid,
        string $name,
        int $round,
        int $pick,
        string $college = '',
        int $year = self::YEAR,
    ): void {
        $this->insertTestPlayer($pid, $name, [
            'draftyear' => $year,
            'draftround' => $round,
            'draftpickno' => $pick,
            'college' => $college,
        ]);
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
