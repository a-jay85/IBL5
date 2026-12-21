<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use Extension\ExtensionRepository;
use PHPUnit\Framework\Attributes\Group;

/**
 * The extension flag claims must change a row only once, on the real database.
 */
#[Group('database')]
class ExtensionUsedFlagClaimTest extends DatabaseTestCase
{
    private const TEAM = 'Metros';

    private ExtensionRepository $repository;

    protected function setUp(): void
    {
        parent::setUp();

        $this->repository = new ExtensionRepository($this->db);
    }

    public function testSimClaimRefusesWhenFlagAlreadySet(): void
    {
        $this->setFlags(1, 0);

        self::assertFalse($this->repository->markExtensionUsedThisSim(self::TEAM));
        self::assertSame(1, $this->flag('used_extension_this_chunk'));
    }

    public function testSimClaimRefusesWhenSeasonFlagAlreadySet(): void
    {
        $this->setFlags(0, 1);

        self::assertFalse($this->repository->markExtensionUsedThisSim(self::TEAM));
        self::assertSame(0, $this->flag('used_extension_this_chunk'));
    }

    public function testSeasonClaimTreatsNullAsUnusedAndClaimsOnce(): void
    {
        $this->setFlags(0, null);

        self::assertTrue($this->repository->markExtensionUsedThisSeason(self::TEAM));
        self::assertFalse($this->repository->markExtensionUsedThisSeason(self::TEAM));
        self::assertSame(1, $this->flag('used_extension_this_season'));
    }

    private function setFlags(int $chunk, ?int $season): void
    {
        // bind_param has no NULL type, so the NULL case is spelled out in the SQL.
        $seasonSql = $season === null ? 'NULL' : (string) $season;
        $result = $this->db->query(
            "UPDATE `ibl_team_info` SET used_extension_this_chunk = {$chunk}, used_extension_this_season = {$seasonSql} WHERE team_name = '" . self::TEAM . "'"
        );
        self::assertNotFalse($result);
    }

    private function flag(string $column): ?int
    {
        $result = $this->db->query(
            "SELECT {$column} AS flag FROM `ibl_team_info` WHERE team_name = '" . self::TEAM . "'"
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        self::assertIsArray($row);
        $value = $row['flag'];

        return $value === null ? null : (int) $value;
    }
}
