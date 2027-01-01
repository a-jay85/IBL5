<?php

declare(strict_types=1);

namespace Player;

use League\League;
use Player\Contracts\PlayerPageServiceInterface;
use Team\Team;
use Season\Season;

/**
 * @see PlayerPageServiceInterface
 */
class PlayerPageService implements PlayerPageServiceInterface
{
    /**
     * @see PlayerPageServiceInterface::canShowRenegotiationButton()
     */
    public function canShowRenegotiationButton(Player $player, Team $userTeam, Season $season): bool
    {
        if ($player->wasRookieOptioned()) {
            return false;
        }

        /** @var Team $userTeam */
        /** @var Season $season */
        return $userTeam->name !== League::FREE_AGENTS_TEAM_NAME
            && $userTeam->hasUsedExtensionThisSeason === 0
            && $player->canRenegotiateContract()
            && $player->getTeamid() === $userTeam->teamid
            && $season->phase !== 'Draft'
            && $season->phase !== 'Free Agency'
            && !$player->isOnWaivers();
    }

    /**
     * @see PlayerPageServiceInterface::shouldShowRookieOptionUsedMessage()
     */
    public function shouldShowRookieOptionUsedMessage(Player $player): bool
    {
        return $player->wasRookieOptioned();
    }

    /**
     * @see PlayerPageServiceInterface::canShowRookieOptionButton()
     */
    public function canShowRookieOptionButton(Player $player, Team $userTeam, Season $season): bool
    {
        /** @var Team $userTeam */
        /** @var Season $season */
        return $userTeam->name !== League::FREE_AGENTS_TEAM_NAME
            && $player->canRookieOption($season->phase)
            && $player->getTeamid() === $userTeam->teamid
            && !$player->isOnWaivers();
    }
}
