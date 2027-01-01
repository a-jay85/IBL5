<?php

declare(strict_types=1);

namespace Validation;

/**
 * Common Validator Service
 *
 * Centralized validation logic for common business rules that appear across
 * multiple validators. This eliminates duplication and ensures consistency.
 */
class CommonValidator
{
    /**
     * Validates that a player belongs to the specified team and is not on waivers
     *
     * @param object&\Player\Player $player Player object with teamName, position, and name properties
     * @param string $userTeamName The team name to validate against
     */
    public static function validatePlayerOwnership(\Player\Player $player, string $userTeamName): ValidationResult
    {
        if ($player->getTeamName() !== $userTeamName) {
            return ValidationResult::failure('Sorry, ' . self::describePlayer($player) . ' is not on your team.');
        }

        if ($player->isOnWaivers()) {
            return ValidationResult::failure('Sorry, ' . self::describePlayer($player) . ' is on waivers.');
        }

        return ValidationResult::success();
    }

    private static function describePlayer(\Player\Player $player): string
    {
        $position = $player->getPosition() ?? '';
        $name = $player->getName() ?? '';

        return ($position !== '' && $name !== '') ? "{$position} {$name}" : 'This player';
    }
}
