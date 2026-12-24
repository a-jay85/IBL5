<?php

declare(strict_types=1);

namespace Tests\Player;

use PHPUnit\Framework\TestCase;
use Player\PlayerPageService;
use Player\Player;

class PlayerPageServiceTest extends TestCase
{
    private PlayerPageService $service;

    protected function setUp(): void
    {
        $this->service = new PlayerPageService();
    }

    public function testCanShowRenegotiationButtonReturnsTrueWhenAllConditionsMet(): void
    {
        $player = $this->createMockPlayer(false, true);
        $userTeam = $this->createMockTeam('Test Team', 0);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertTrue($result, 'Should show renegotiation button when all conditions are met');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenRookieOptioned(): void
    {
        $player = $this->createMockPlayer(true, true);
        $userTeam = $this->createMockTeam('Test Team', 0);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button when player was rookie optioned');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenTeamIsFreeAgents(): void
    {
        $player = $this->createMockPlayer(false, true);
        $userTeam = $this->createMockTeam('Free Agents', 0);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button when user team is Free Agents');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenExtensionUsed(): void
    {
        $player = $this->createMockPlayer(false, true);
        $userTeam = $this->createMockTeam('Test Team', 1);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button when extension already used this season');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenCannotRenegotiate(): void
    {
        $player = $this->createMockPlayer(false, false);
        $userTeam = $this->createMockTeam('Test Team', 0);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button when player cannot renegotiate');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenNotOwnerOfPlayer(): void
    {
        $player = $this->createMockPlayer(false, true, 99);
        $userTeam = $this->createMockTeam('Test Team', 0, 1);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button when user does not own the player');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenDraftPhase(): void
    {
        $player = $this->createMockPlayer(false, true);
        $userTeam = $this->createMockTeam('Test Team', 0);
        $season = $this->createMockSeason('Draft');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button during Draft phase');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenFreeAgencyPhase(): void
    {
        $player = $this->createMockPlayer(false, true);
        $userTeam = $this->createMockTeam('Test Team', 0);
        $season = $this->createMockSeason('Free Agency');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button during Free Agency phase');
    }

    public function testCanShowRenegotiationButtonReturnsFalseWhenPlayerIsOnWaivers(): void
    {
        $player = $this->createMockPlayer(false, true, 1, false, true);
        $userTeam = $this->createMockTeam('Test Team', 0);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRenegotiationButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show renegotiation button when player is on waivers');
    }

    public function testShouldShowRookieOptionUsedMessageReturnsTrueWhenRookieOptioned(): void
    {
        $player = $this->createMockPlayer(true, false);

        $result = $this->service->shouldShowRookieOptionUsedMessage($player);

        $this->assertTrue($result, 'Should show message when player was rookie optioned');
    }

    public function testShouldShowRookieOptionUsedMessageReturnsFalseWhenNotRookieOptioned(): void
    {
        $player = $this->createMockPlayer(false, false);

        $result = $this->service->shouldShowRookieOptionUsedMessage($player);

        $this->assertFalse($result, 'Should not show message when player was not rookie optioned');
    }

    public function testCanShowRookieOptionButtonReturnsTrueWhenAllConditionsMet(): void
    {
        $player = $this->createMockPlayer(false, true, 1, true);

        $userTeam = $this->createMockTeam('Test Team', 0, 1);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRookieOptionButton($player, $userTeam, $season);

        $this->assertTrue($result, 'Should show rookie option button when all conditions are met');
    }

    public function testCanShowRookieOptionButtonReturnsFalseWhenTeamIsFreeAgents(): void
    {
        $player = $this->createMockPlayer(false, true, 1, true);

        $userTeam = $this->createMockTeam('Free Agents', 0, 0);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRookieOptionButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show rookie option button when user team is Free Agents');
    }

    public function testCanShowRookieOptionButtonReturnsFalseWhenCannotRookieOption(): void
    {
        $player = $this->createMockPlayer(false, true, 1, false);

        $userTeam = $this->createMockTeam('Test Team', 0, 1);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRookieOptionButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show rookie option button when player cannot use rookie option');
    }

    public function testCanShowRookieOptionButtonReturnsFalseWhenNotOwnerOfPlayer(): void
    {
        $player = $this->createMockPlayer(false, true, 99, true);

        $userTeam = $this->createMockTeam('Test Team', 0, 1);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRookieOptionButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show rookie option button when user does not own the player');
    }

    public function testCanShowRookieOptionButtonReturnsFalseWhenPlayerIsOnWaivers(): void
    {
        $player = $this->createMockPlayer(false, true, 1, true, true);

        $userTeam = $this->createMockTeam('Test Team', 0, 1);
        $season = $this->createMockSeason('Regular Season');

        $result = $this->service->canShowRookieOptionButton($player, $userTeam, $season);

        $this->assertFalse($result, 'Should not show rookie option button when player is on waivers');
    }

    // Helper methods to create mock objects

    private function createMockPlayer(
        bool $wasRookieOptioned,
        bool $canRenegotiate,
        int $teamid = 1,
        bool $canRookieOpt = false,
        bool $isOnWaivers = false
    ): Player {
        // Use createStub since we're only configuring return values, not verifying expectations
        $stub = self::createStub(Player::class);

        $stub->method('wasRookieOptioned')->willReturn($wasRookieOptioned);
        $stub->method('canRenegotiateContract')->willReturn($canRenegotiate);
        $stub->method('canRookieOption')->willReturn($canRookieOpt);
        $stub->method('getTeamid')->willReturn($teamid);
        $stub->method('isOnWaivers')->willReturn($isOnWaivers);

        return $stub;
    }

    private function createMockTeam(string $name, int $hasUsedExtension, int $teamid = 1): \Team\Team
    {
        $team = self::createStub(\Team\Team::class);
        $team->name = $name;
        $team->teamid = $teamid;
        $team->hasUsedExtensionThisSeason = $hasUsedExtension;
        return $team;
    }

    private function createMockSeason(string $phase): \Season\Season
    {
        $season = self::createStub(\Season\Season::class);
        $season->phase = $phase;
        return $season;
    }
}
