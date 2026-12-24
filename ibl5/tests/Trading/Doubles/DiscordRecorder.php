<?php

declare(strict_types=1);

namespace Tests\Trading\Doubles;

use Repositories\Contracts\TeamIdentityRepositoryInterface;

/**
 * Stand-in for Discord\Discord that records what would have been sent. It holds no
 * network code. A test makes it answer to Discord\Discord with class_alias(), which
 * only works in a process that has not loaded the real class.
 */
class DiscordRecorder
{
    /** @var list<array{string, string}> Channel and message of each channel post */
    public static array $channelPosts = [];

    /** @var list<array{string, string}> Recipient ID and message of each DM */
    public static array $dms = [];

    /** @var list<array{string, int, string, string}> Recipient ID, offer ID, offering team, trade text */
    public static array $tradeDms = [];

    /** When set, every send throws it in place of recording */
    public static ?\Exception $sendFailure = null;

    private static bool $isProduction = false;

    public function __construct(
        private TeamIdentityRepositoryInterface $commonRepo,
        public readonly ?\Psr\Log\LoggerInterface $logger = null
    ) {
    }

    public static function init(bool $isProduction): void
    {
        self::$isProduction = $isProduction;
    }

    public static function isProduction(): bool
    {
        return self::$isProduction;
    }

    public function getDiscordIDFromTeamname(string $teamname): string
    {
        return (string) ($this->commonRepo->getTeamDiscordID($teamname) ?? '');
    }

    public static function postToChannel(string $channelName, string $messageContent): void
    {
        self::failIfAsked();
        self::$channelPosts[] = [$channelName, $messageContent];
    }

    public static function sendDM(string $recipientDiscordId, string $message): ?string
    {
        self::failIfAsked();
        self::$dms[] = [$recipientDiscordId, $message];
        return null;
    }

    public static function sendTradeDM(string $recipientDiscordId, int $tradeOfferId, string $offeringTeamName, string $tradeText): ?string
    {
        self::failIfAsked();
        self::$tradeDms[] = [$recipientDiscordId, $tradeOfferId, $offeringTeamName, $tradeText];
        return null;
    }

    private static function failIfAsked(): void
    {
        if (self::$sendFailure !== null) {
            throw self::$sendFailure;
        }
    }
}
