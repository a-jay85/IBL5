<?php

declare(strict_types=1);

namespace Tests\Draft;

use Draft\DraftRepository;
use PHPUnit\Framework\TestCase;
use Repositories\Contracts\TeamIdentityRepositoryInterface;
use Tests\WideUnit\Mocks\MockDatabase;

class DraftRepositoryMultibyteNameTest extends TestCase
{
    public function testCreatePlayerKeepsA32CharacterNameWithAMultibyteLastCharacter(): void
    {
        $name = str_repeat('a', 31) . 'é';
        $this->assertSavedName($name, $name);
    }

    public function testCreatePlayerCutsALongerNameAfterAWholeCharacter(): void
    {
        $kept = str_repeat('a', 31) . 'é';
        $this->assertSavedName($kept . 'é tail', $kept);
    }

    private function assertSavedName(string $name, string $expected): void
    {
        $mockDb = new MockDatabase();
        $mockDb->setMockData([[
            'id' => 7, 'name' => $name, 'pos' => 'SF', 'age' => 21, 'stamina' => 80,
            'oo' => 70, 'r_drive_off' => 70, 'po' => 70, 'r_trans_off' => 70,
            'od' => 70, 'dd' => 70, 'pd' => 70, 'td' => 70,
            'talent' => 70, 'skill' => 70, 'intangibles' => 70,
            'college' => 'Gonzaga',
        ]]);
        $mockDb->setReturnTrue(true);
        $teams = self::createStub(TeamIdentityRepositoryInterface::class);
        $teams->method('getTidFromTeamname')->willReturn(1);

        (new DraftRepository($mockDb, $teams))->createPlayerFromDraftClass(7, 'Chicago Bulls', 2008, 1, 5);

        $inserts = array_values(array_filter(
            $mockDb->getExecutedQueries(),
            static fn (string $query): bool => stripos($query, 'INSERT INTO ibl_plr') !== false
        ));
        $this->assertCount(1, $inserts);
        $this->assertStringContainsString("'" . $expected . "'", $inserts[0]);
    }
}
