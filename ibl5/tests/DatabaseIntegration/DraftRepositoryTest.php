<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use PHPUnit\Framework\Attributes\Group;

use Draft\DraftRepository;
use Repositories\TeamIdentityRepository;

/**
 * Tests DraftRepository against real MariaDB — draft picks, draft class, player creation.
 */
#[Group('database')]
class DraftRepositoryTest extends DatabaseTestCase
{
    private DraftRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new DraftRepository($this->db, new TeamIdentityRepository($this->db));
    }

    public function testGetCurrentDraftSelectionReturnsPlayerName(): void
    {
        $this->insertDraftRow(2099, 1, 1, 1, 'DraftTest Player');

        $result = $this->repo->getCurrentDraftSelection(2099, 1, 1);

        self::assertSame('DraftTest Player', $result);
    }

    public function testGetCurrentDraftSelectionReturnsEmptyStringWhenEmpty(): void
    {
        $this->insertDraftRow(2099, 1, 2, 1, '');

        $result = $this->repo->getCurrentDraftSelection(2099, 1, 2);

        // Method returns the player column value; empty string for undrafted slot
        self::assertSame('', $result);
    }

    public function testGetCurrentDraftSelectionReturnsNullWhenNoRow(): void
    {
        $result = $this->repo->getCurrentDraftSelection(2099, 99, 99);

        self::assertNull($result);
    }

    public function testUpdateDraftTableSetsPlayerAndDate(): void
    {
        $this->insertDraftRow(2099, 2, 1, 1, '');

        $result = $this->repo->updateDraftTable('New Draftee', '2099-06-15 12:00:00', 2099, 2, 1);

        self::assertTrue($result);

        $check = $this->repo->getCurrentDraftSelection(2099, 2, 1);
        self::assertSame('New Draftee', $check);
    }

    public function testUpdateDraftTableReturnsFalseWhenNoRow(): void
    {
        $result = $this->repo->updateDraftTable('Nobody', '2099-06-15 12:00:00', 2099, 99, 99);

        self::assertFalse($result);
    }

    public function testUpdateRookieTableMarksDrafted(): void
    {
        $classId = $this->insertDraftClassRow('DC UpdateTest', 'SF');

        $result = $this->repo->updateRookieTable($classId, 'Metros');

        self::assertTrue($result);

        // Verify drafted flag set
        self::assertSame(
            ['id' => $classId, 'name' => 'DC UpdateTest', 'drafted' => true],
            $this->repo->getDraftClassPlayerById($classId)
        );
    }

    public function testUpdateRookieTableReturnsFalseWhenMissing(): void
    {
        $result = $this->repo->updateRookieTable(0, 'Metros');

        self::assertFalse($result);
    }

    public function testGetDraftClassPlayerByIdReportsUndrafted(): void
    {
        $classId = $this->insertDraftClassRow('DC UndraftedTest', 'PG', ['drafted' => 0]);

        self::assertSame(
            ['id' => $classId, 'name' => 'DC UndraftedTest', 'drafted' => false],
            $this->repo->getDraftClassPlayerById($classId)
        );
    }

    public function testGetDraftClassPlayerByIdReportsDrafted(): void
    {
        $classId = $this->insertDraftClassRow('DC DraftedTest', 'C', ['drafted' => 1]);

        self::assertSame(
            ['id' => $classId, 'name' => 'DC DraftedTest', 'drafted' => true],
            $this->repo->getDraftClassPlayerById($classId)
        );
    }

    public function testGetDraftClassPlayerByIdReturnsNullForStaleId(): void
    {
        // A re-imported class keeps the names and hands out new ids.
        $oldId = $this->insertDraftClassRow('DC Stale Prospect', 'PG');
        $this->db->query('DELETE FROM `ibl_draft_class` WHERE `id` = ' . $oldId);
        $newId = $this->insertDraftClassRow('DC Stale Prospect', 'PG');

        self::assertNull($this->repo->getDraftClassPlayerById($oldId));
        self::assertSame('DC Stale Prospect', $this->repo->getDraftClassPlayerById($newId)['name'] ?? null);
    }

    public function testGetAllDraftClassPlayersIncludesTeamJoin(): void
    {
        $this->insertDraftClassRow('DC AllListTest', 'PF', ['team' => 'Metros']);

        $players = $this->repo->getAllDraftClassPlayers();

        self::assertNotSame([], $players);

        $found = false;
        foreach ($players as $player) {
            if ($player['name'] === 'DC AllListTest') {
                $found = true;
                self::assertArrayHasKey('color1', $player);
                self::assertArrayHasKey('color2', $player);
                break;
            }
        }
        self::assertTrue($found, 'Inserted draft class player not found in getAllDraftClassPlayers');
    }

    // ── createPlayerFromDraftClass ─────────────────────────────

    public function testCreatePlayerFromDraftClassInsertsNewPlayer(): void
    {
        $classId = $this->insertDraftClassRow('B10 Draft Prospect', 'PG', [
            'oo' => 70, 'od' => 65, 'po' => 50, 'r_trans_off' => 55,
            'r_drive_off' => 60, 'dd' => 68, 'pd' => 45, 'td' => 52,
            'age' => 22, 'talent' => 80, 'skill' => 75, 'intangibles' => 70,
        ]);

        $result = $this->repo->createPlayerFromDraftClass($classId, 'Metros', 2008, 1, 5);

        self::assertTrue($result);

        $stmt = $this->db->prepare("SELECT pid, name, teamid, pos FROM ibl_plr WHERE name = ? AND pid >= 90000");
        self::assertNotFalse($stmt);
        $name = 'B10 Draft Prospect';
        $stmt->bind_param('s', $name);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row, 'Drafted player should exist in ibl_plr');
        self::assertGreaterThanOrEqual(90000, $row['pid']);
        self::assertSame(1, $row['teamid']);
        self::assertSame('PG', $row['pos']);
    }

    public function testCreatePlayerFromDraftClassCarriesCollege(): void
    {
        $classId = $this->insertDraftClassRow('B10 College Prospect', 'SF', ['college' => 'Duke']);

        self::assertTrue($this->repo->createPlayerFromDraftClass($classId, 'Metros', 2008, 1, 6));

        $stmt = $this->db->prepare("SELECT college FROM ibl_plr WHERE name = ? AND pid >= 90000");
        self::assertNotFalse($stmt);
        $name = 'B10 College Prospect';
        $stmt->bind_param('s', $name);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame('Duke', $row['college']);
    }

    public function testCreatePlayerFromDraftClassStampsDraftedByAndDraftSlot(): void
    {
        $classId = $this->insertDraftClassRow('B10 Slot Prospect', 'SF');

        $result = $this->repo->createPlayerFromDraftClass($classId, 'Metros', 2008, 1, 5);

        self::assertTrue($result);

        $stmt = $this->db->prepare(
            "SELECT draftedby, draftedbycurrentname, draftyear, draftround, draftpickno FROM ibl_plr WHERE name = ? AND pid >= 90000"
        );
        self::assertNotFalse($stmt);
        $name = 'B10 Slot Prospect';
        $stmt->bind_param('s', $name);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row, 'Drafted player should exist in ibl_plr');
        self::assertSame('Metros', $row['draftedby']);
        self::assertSame('Metros', $row['draftedbycurrentname']);
        self::assertSame(2008, $row['draftyear']);
        self::assertSame(1, $row['draftround']);
        self::assertSame(5, $row['draftpickno']);
    }

    public function testCreatePlayerFromDraftClassUnknownIdInsertsNothing(): void
    {
        $before = $this->countPlrRows();

        $result = $this->repo->createPlayerFromDraftClass(0, 'Metros', 2008, 1, 5);

        self::assertFalse($result);
        self::assertSame($before, $this->countPlrRows());
    }

    public function testCreatePlayerFromDraftClassKeepsAThirtyTwoCharacterMultibyteNameWhole(): void
    {
        $name = str_repeat('a', 31) . 'é';
        $classId = $this->insertDraftClassRow($name, 'PG');

        self::assertTrue($this->repo->createPlayerFromDraftClass($classId, 'Metros', 2008, 1, 9));

        $result = $this->db->query('SELECT `name` FROM `ibl_plr` WHERE `draftyear` = 2008 AND `draftround` = 1 AND `draftpickno` = 9 AND `pid` >= 90000');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $rows = $result->fetch_all(MYSQLI_ASSOC);
        $result->free();
        self::assertSame([['name' => $name]], $rows);
    }

    // ── same-name prospects ────────────────────────────────────

    /**
     * @return array<string, mixed>
     */
    private function classRow(int $id): array
    {
        $result = $this->db->query('SELECT `team`, `drafted` FROM `ibl_draft_class` WHERE `id` = ' . $id);
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $result->free();
        self::assertIsArray($row);

        return $row;
    }

    public function testDraftPickMarksOnlyChosenNamesake(): void
    {
        $this->insertDraftClassRow('DC Namesake', 'PG');
        $firstId = $this->db->insert_id;
        $this->insertDraftClassRow('DC Namesake', 'C');
        $secondId = $this->db->insert_id;
        self::assertIsInt($firstId);
        self::assertIsInt($secondId);
        $before = $this->classRow($firstId);

        self::assertTrue($this->repo->updateRookieTable($secondId, 'Metros'));

        self::assertSame($before, $this->classRow($firstId));
        self::assertSame(['team' => 'Metros', 'drafted' => 1], $this->classRow($secondId));
    }

    public function testCreatePlayerCopiesChosenNamesake(): void
    {
        $this->insertDraftClassRow('DC Copy Namesake', 'PG');
        $this->insertDraftClassRow('DC Copy Namesake', 'C');
        $secondId = $this->db->insert_id;
        self::assertIsInt($secondId);

        self::assertTrue($this->repo->createPlayerFromDraftClass($secondId, 'Metros', 2008, 1, 7));

        $result = $this->db->query("SELECT `pos` FROM `ibl_plr` WHERE `name` = 'DC Copy Namesake'");
        self::assertInstanceOf(\mysqli_result::class, $result);
        $rows = $result->fetch_all(MYSQLI_ASSOC);
        $result->free();
        self::assertSame([['pos' => 'C']], $rows);
    }

    private function countPlrRows(): int
    {
        $result = $this->db->query('SELECT COUNT(*) AS c FROM ibl_plr');
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $result->free();
        self::assertIsArray($row);
        self::assertIsInt($row['c']);

        return $row['c'];
    }

    public function testGetCurrentDraftPickReturnsFirstEmptySlot(): void
    {
        // Clear any existing empty draft slots from production data
        $this->db->query("UPDATE ibl_draft SET player = 'placeholder' WHERE player = ''");

        // Insert a taken slot and an empty slot
        $this->insertDraftRow(2099, 1, 1, 1, 'Already Picked');
        $this->insertDraftRow(2099, 1, 2, 2, '', ['team' => 'Enforcers', 'teamid' => 2]);

        $pick = $this->repo->getCurrentDraftPick(2099);

        self::assertNotNull($pick);
        self::assertSame(2, $pick['teamid']);
        self::assertSame(1, $pick['round']);
        self::assertSame(2, $pick['pick']);
    }

    // ── getCurrentOwnerOfDraftPick ──────────────────────────────

    public function testGetCurrentOwnerOfDraftPickReturnsOwner(): void
    {
        $this->insertDraftPickRow(1, 2, 2099, 1, ['ownerofpick' => 'Metros', 'teampick' => 'Stars']);

        $result = $this->repo->getCurrentOwnerOfDraftPick(2099, 1, 2);

        self::assertSame('Metros', $result);
    }

    public function testGetCurrentOwnerOfDraftPickReturnsNullWhenNotFound(): void
    {
        $result = $this->repo->getCurrentOwnerOfDraftPick(9999, 9, 99);

        self::assertNull($result);
    }

    // ── getOriginTeamIdForPick ──────────────────────────────────

    public function testGetOriginTeamIdForPickReturnsTeamIdOfExactSlot(): void
    {
        // Two slots in the same round with different origin teams: the pick filter
        // must select the second one, so a query that dropped `pick` (LIMIT 1 would
        // then return the first row) fails this assertion.
        $this->insertDraftRow(2099, 3, 4, 7, '', ['team' => 'Origin Seven', 'teamid' => 7]);
        $this->insertDraftRow(2099, 3, 5, 8, '', ['team' => 'Origin Eight', 'teamid' => 8]);

        self::assertSame(8, $this->repo->getOriginTeamIdForPick(2099, 3, 5));
        self::assertSame(7, $this->repo->getOriginTeamIdForPick(2099, 3, 4));
    }

    public function testGetOriginTeamIdForPickReturnsNullForUnknownSlot(): void
    {
        self::assertNull($this->repo->getOriginTeamIdForPick(2099, 99, 99));
    }

    // ── year-isolation tests (Phase 2) ─────────────────────────

    public function testGetCurrentDraftSelectionReturnsNullWhenOnlyPriorYearRowExists(): void
    {
        $this->insertDraftRow(2098, 7, 1, 1, 'Prior Year Player');

        self::assertNull($this->repo->getCurrentDraftSelection(2099, 7, 1));
        self::assertSame('Prior Year Player', $this->repo->getCurrentDraftSelection(2098, 7, 1));
    }

    public function testUpdateDraftTableLeavesPriorYearRowUntouched(): void
    {
        $this->insertDraftRow(2098, 7, 2, 1, 'Prior Year Player');
        $this->insertDraftRow(2099, 7, 2, 1, '');

        $result = $this->repo->updateDraftTable('Current Draftee', '2099-06-15 15:30:00', 2099, 7, 2);

        self::assertTrue($result);
        self::assertSame('Current Draftee', $this->repo->getCurrentDraftSelection(2099, 7, 2));
        self::assertSame('Prior Year Player', $this->repo->getCurrentDraftSelection(2098, 7, 2));
    }

    public function testUpdateDraftTableReturnsFalseWhenOnlyPriorYearRowExists(): void
    {
        $this->insertDraftRow(2098, 7, 3, 1, '');

        self::assertFalse($this->repo->updateDraftTable('Nobody', '2099-06-15 15:30:00', 2099, 7, 3));
        self::assertSame('', $this->repo->getCurrentDraftSelection(2098, 7, 3));
    }

    public function testGetCurrentDraftPickIgnoresPriorYearEmptySlot(): void
    {
        $this->db->query("UPDATE ibl_draft SET player = 'placeholder' WHERE player = ''");
        $this->insertDraftRow(2098, 1, 1, 5, '', ['team' => 'Enforcers', 'teamid' => 5]);
        $this->insertDraftRow(2099, 1, 1, 1, 'Already Picked');
        $this->insertDraftRow(2099, 1, 2, 2, '', ['team' => 'Enforcers', 'teamid' => 2]);

        $pick = $this->repo->getCurrentDraftPick(2099);

        self::assertNotNull($pick);
        self::assertSame(1, $pick['round']);
        self::assertSame(2, $pick['pick']);
        self::assertSame(2, $pick['teamid']);
    }

    public function testGetCurrentDraftPickReturnsNullWhenOnlyPriorYearSlotsAreEmpty(): void
    {
        $this->db->query("UPDATE ibl_draft SET player = 'placeholder' WHERE player = ''");
        $this->insertDraftRow(2098, 1, 1, 1, '');
        $this->insertDraftRow(2099, 1, 1, 1, 'Already Picked');

        self::assertNull($this->repo->getCurrentDraftPick(2099));
    }

    public function testGetOriginTeamIdForPickUsesRequestedYear(): void
    {
        $this->insertDraftRow(2098, 7, 4, 5, '', ['team' => 'Enforcers', 'teamid' => 5]);
        $this->insertDraftRow(2099, 7, 4, 8, '', ['team' => 'Enforcers', 'teamid' => 8]);

        self::assertSame(8, $this->repo->getOriginTeamIdForPick(2099, 7, 4));
        self::assertSame(5, $this->repo->getOriginTeamIdForPick(2098, 7, 4));
    }

    public function testGetOriginTeamIdForPickReturnsNullWhenOnlyPriorYearRowExists(): void
    {
        $this->insertDraftRow(2098, 7, 5, 5, '', ['team' => 'Enforcers', 'teamid' => 5]);

        self::assertNull($this->repo->getOriginTeamIdForPick(2099, 7, 5));
    }
}
