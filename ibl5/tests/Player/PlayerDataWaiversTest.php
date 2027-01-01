<?php

declare(strict_types=1);

namespace Tests\Player;

use League\JsbConstants;
use PHPUnit\Framework\TestCase;
use Player\PlayerData;

class PlayerDataWaiversTest extends TestCase
{
    public function testNullOrdinalIsNotOnWaivers(): void
    {
        self::assertFalse($this->playerWithOrdinal(null)->isOnWaivers());
    }

    public function testOrdinalAtLimitIsNotOnWaivers(): void
    {
        self::assertFalse($this->playerWithOrdinal(JsbConstants::WAIVERS_ORDINAL)->isOnWaivers());
    }

    public function testOrdinalAboveLimitIsOnWaivers(): void
    {
        self::assertTrue($this->playerWithOrdinal(JsbConstants::WAIVERS_ORDINAL + 1)->isOnWaivers());
    }

    private function playerWithOrdinal(?int $ordinal): PlayerData
    {
        $playerData = new PlayerData();
        $playerData->ordinal = $ordinal;

        return $playerData;
    }
}
