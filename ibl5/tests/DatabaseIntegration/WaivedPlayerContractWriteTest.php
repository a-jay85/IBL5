<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use Extension\ExtensionRepository;
use League\JsbConstants;
use PHPUnit\Framework\Attributes\Group;
use RookieOption\RookieOptionRepository;

/**
 * Neither contract write may change a player who was waived after the check, on the real database.
 */
#[Group('database')]
class WaivedPlayerContractWriteTest extends DatabaseTestCase
{
    private const PID = 200002638;
    private const TEAM = 'Metros';
    private const OFFER = ['year1' => 800, 'year2' => 850, 'year3' => 900, 'year4' => 0, 'year5' => 0];

    public function testRookieOptionWriteSkipsWaivedPlayer(): void
    {
        $this->insertPlayerWithOrdinal(JsbConstants::WAIVERS_ORDINAL + 1);
        $before = $this->readContract();

        $repository = new RookieOptionRepository($this->db);

        self::assertFalse($repository->updatePlayerRookieOption(self::PID, 1, 900));
        self::assertFalse($repository->updatePlayerRookieOption(self::PID, 2, 900));
        self::assertSame($before, $this->readContract());
    }

    public function testRookieOptionWriteAcceptsPlayerAtOrdinalLimit(): void
    {
        $this->insertPlayerWithOrdinal(JsbConstants::WAIVERS_ORDINAL);

        self::assertTrue((new RookieOptionRepository($this->db))->updatePlayerRookieOption(self::PID, 1, 900));
        self::assertSame(900, $this->readContract()['salary_yr4']);
    }

    public function testExtensionWriteSkipsWaivedPlayer(): void
    {
        $this->insertPlayerWithOrdinal(JsbConstants::WAIVERS_ORDINAL + 1);
        $before = $this->readContract();

        self::assertFalse((new ExtensionRepository($this->db))->updatePlayerContract(self::PID, self::OFFER, 700));
        self::assertSame($before, $this->readContract());
    }

    public function testExtensionWriteAcceptsPlayerAtOrdinalLimit(): void
    {
        $this->insertPlayerWithOrdinal(JsbConstants::WAIVERS_ORDINAL);

        self::assertTrue((new ExtensionRepository($this->db))->updatePlayerContract(self::PID, self::OFFER, 700));
        self::assertSame(
            [
                'cy' => 1,
                'cyt' => 4,
                'salary_yr1' => 700,
                'salary_yr2' => 800,
                'salary_yr3' => 850,
                'salary_yr4' => 900,
                'salary_yr5' => 0,
                'salary_yr6' => 0,
            ],
            $this->readContract()
        );
    }

    public function testSaveAcceptedExtensionRollsBackForWaivedPlayer(): void
    {
        $this->insertPlayerWithOrdinal(JsbConstants::WAIVERS_ORDINAL + 1);
        self::assertNotFalse($this->db->query(
            "UPDATE `ibl_team_info` SET used_extension_this_season = 0 WHERE team_name = '" . self::TEAM . "'"
        ));
        $before = $this->readContract();

        $message = null;
        try {
            (new ExtensionRepository($this->db))->saveAcceptedExtension(
                self::PID,
                'Waived Extension',
                self::TEAM,
                self::OFFER,
                700,
                2.55,
                3,
                '800 850 900'
            );
        } catch (\RuntimeException $e) {
            $message = $e->getMessage();
        }

        self::assertSame('Failed to update player contract', $message);
        self::assertSame($before, $this->readContract());
        self::assertSame(0, $this->seasonFlag());
    }

    private function insertPlayerWithOrdinal(int $ordinal): void
    {
        $this->insertTestPlayer(self::PID, 'Waived Extension', [
            'teamid' => 1,
            'cy' => 2,
            'cyt' => 3,
            'salary_yr1' => 500,
            'salary_yr2' => 600,
            'salary_yr3' => 700,
            'salary_yr4' => 0,
            'salary_yr5' => 0,
            'salary_yr6' => 0,
            'ordinal' => $ordinal,
        ]);
    }

    /**
     * @return array<string, int>
     */
    private function readContract(): array
    {
        $result = $this->db->query(
            'SELECT cy, cyt, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6 FROM `ibl_plr` WHERE pid = ' . self::PID
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);

        return array_map(static fn (mixed $value): int => (int) $value, $row);
    }

    private function seasonFlag(): int
    {
        $result = $this->db->query(
            "SELECT used_extension_this_season AS flag FROM `ibl_team_info` WHERE team_name = '" . self::TEAM . "'"
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);

        return (int) $row['flag'];
    }
}
