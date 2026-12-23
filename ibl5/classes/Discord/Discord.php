<?php

declare(strict_types=1);

namespace Discord;

use Repositories\Contracts\TeamIdentityRepositoryInterface;

class Discord
{
    /** @var string Production IBL Discord server (guild) snowflake ID */
    public const IBL_GUILD_ID = '666986450889474053';

    /** @var string Testing/development Discord server snowflake ID */
    public const IBL_GUILD_ID_TESTING = '399119059771195392';

    private TeamIdentityRepositoryInterface $commonRepo;

    /**
     * Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('discord').
     */
    private static ?\Psr\Log\LoggerInterface $logger = null;

    /** @var array<string, string> Discord webhook URLs loaded from config */
    private static array $webhooks = [];

    /** @var string IBLbot Express server URL for DM endpoint */
    private static string $iblbotUrl = '';

    /** @var string Bug-pipeline approver Discord snowflake (as string), or '' if unconfigured */
    private static string $bugPipelineApproverDiscordId = '';

    /** @var bool Whether config has been loaded */
    private static bool $configLoaded = false;

    /** @var bool Whether this process posts to the real IBL server; set at bootstrap, off by default */
    private static bool $isProduction = false;

    /**
     * Inject the production answer at bootstrap so Discord never reads superglobals.
     * The caller passes the answer and must never derive it from the Host header.
     *
     * Call once from the web/API bootstrap factory before any Discord method runs.
     * Modules and scripts that go through mainfile.php get this for free.
     */
    public static function init(bool $isProduction): void
    {
        self::$isProduction = $isProduction;
    }

    /**
     * Check if running under PHPUnit.
     */
    private static function isPhpUnit(): bool
    {
        /** @infection-ignore-all Untestable: the PHPUnit process always defines both constants and cannot undefine them, so the mutants differ only in a process Infection cannot mutate. */
        return defined('PHPUNIT_RUNNING')
            || defined('PHPUNIT_COMPOSER_INSTALL');
    }

    /**
     * Check if the current request is on the production site.
     *
     * Only the live site is production. Everything else — Docker stacks,
     * staging, CI, CLI scripts — is treated as non-production.
     */
    public static function isProduction(): bool
    {
        return self::$isProduction;
    }

    /**
     * CLI only: whether a configured canonical host names the live site.
     * Never pass a value that came from the request.
     */
    public static function isProductionHost(string $canonicalHost): bool
    {
        return $canonicalHost === 'iblhoops.net' || $canonicalHost === 'www.iblhoops.net';
    }

    /**
     * Get the guild ID for the current environment
     *
     * Uses the testing server on localhost, production server otherwise.
     */
    public static function getGuildID(): string
    {
        return self::isProduction() ? self::IBL_GUILD_ID : self::IBL_GUILD_ID_TESTING;
    }

    public function __construct(TeamIdentityRepositoryInterface $commonRepo, ?\Psr\Log\LoggerInterface $logger = null)
    {
        $this->commonRepo = $commonRepo;
        self::$logger = $logger ?? \Logging\LoggerFactory::getChannel('discord');
        self::loadConfig();
    }

    /**
     * Load Discord webhook configuration from config file
     *
     * Loads webhooks from config/discord.config.php (gitignored, contains secrets)
     * Falls back to config/discord.config.example.php if config file doesn't exist
     *
     * @throws \RuntimeException if neither config file exists
     */
    private static function loadConfig(): void
    {
        if (self::$configLoaded) {
            return;
        }

        $configPath = __DIR__ . '/../../config/discord.config.php';
        $examplePath = __DIR__ . '/../../config/discord.config.example.php';

        if (file_exists($configPath)) {
            /** @var array{webhooks?: array<string, string>, iblbot_url?: string, bug_pipeline_approver_discord_id?: string} $config */
            $config = require $configPath; /** @phpstan-ignore ibl.requireOnce (config file returns array; not a class) */
        } elseif (file_exists($examplePath)) {
            /** @var array{webhooks?: array<string, string>, iblbot_url?: string, bug_pipeline_approver_discord_id?: string} $config */
            $config = require $examplePath; /** @phpstan-ignore ibl.requireOnce (config file returns array; not a class) */
        } else {
            throw new \RuntimeException(
                'Discord configuration file not found. ' .
                'Copy config/discord.config.example.php to config/discord.config.php and configure webhooks.'
            );
        }

        if (!isset($config['webhooks']) || !is_array($config['webhooks'])) {
            throw new \RuntimeException('Invalid Discord configuration: missing webhooks array');
        }

        self::$webhooks = $config['webhooks'];
        self::$iblbotUrl = $config['iblbot_url'] ?? '';
        self::$bugPipelineApproverDiscordId = $config['bug_pipeline_approver_discord_id'] ?? '';
        self::$configLoaded = true;
    }

    /**
     * The approver's Discord snowflake (as a string) from config, or '' if unconfigured.
     * Compared string-wise against a reaction's reactor_id in the bug-pipeline reaction endpoint.
     * Empty string is fail-closed: it never equals a real snowflake, so no reaction advances.
     */
    public static function getBugPipelineApproverDiscordId(): string
    {
        self::loadConfig();
        return self::$bugPipelineApproverDiscordId;
    }

    /**
     * The IBLbot Express base URL from config, or '' if unconfigured.
     * The sim-recap publisher poke uses it to reach IBLbot's local /simRecapPublish route.
     */
    public static function getIblbotUrl(): string
    {
        self::loadConfig();
        return self::$iblbotUrl;
    }

    public function getDiscordIDFromTeamname(string $teamname): string
    {
        return (string) ($this->commonRepo->getTeamDiscordID($teamname) ?? '');
    }

    /**
     * Send a POST request to a Discord webhook URL
     *
     * @param string $url Webhook URL
     * @param string $arrayContent Message content
     * @return string|null Response body or null if skipped
     */
    public static function sendCurlPOST(string $url, string $arrayContent): ?string
    {
        if (self::isPhpUnit()) {
            return null;
        }

        $payload = json_encode(["content" => $arrayContent]);
        if ($payload === false) {
            throw new \Exception('Failed to encode JSON payload');
        }

        if ($url === '') {
            throw new \Exception('Discord webhook URL cannot be empty');
        }

        $curl = curl_init();

        curl_setopt_array($curl, [
            CURLOPT_URL => $url,
            CURLOPT_POSTFIELDS => $payload,
            CURLOPT_HEADER => false,
            CURLOPT_HTTPHEADER => ['Content-Type: application/json'],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 5,
            CURLOPT_TIMEOUT => 10,
        ]);

        $response = curl_exec($curl);
        $httpCode = curl_getinfo($curl, CURLINFO_HTTP_CODE);

        $error = curl_error($curl);
        if ($error !== '') {
            throw new \Exception('cURL error: ' . $error);
        }

        // Discord webhook should return 204 No Content on success
        if ($httpCode < 200 || $httpCode >= 300) {
            throw new \Exception('Discord webhook failed with HTTP ' . $httpCode . ': ' . (is_string($response) ? $response : ''));
        }

        // Note: curl_close() is deprecated in PHP 8.0+ - handle is automatically closed
        return is_string($response) ? $response : null;
    }

    /**
     * Send a Discord DM via the IBLbot Express server
     *
     * Posts to the IBLbot /discordDM endpoint which sends a direct message
     * to the specified Discord user.
     *
     * @param string $recipientDiscordId Discord user ID of the recipient
     * @param string $message Message content to send
     * @return string|null Response body or null if skipped
     */
    public static function sendDM(string $recipientDiscordId, string $message): ?string
    {
        // DMs go to real users — only send on production
        if (!self::isProduction()) {
            return null;
        }

        // Skip if recipient has no Discord ID
        if ($recipientDiscordId === '') {
            (self::$logger ?? \Logging\LoggerFactory::getChannel('discord'))->warning('sendDM skipped: recipient has no Discord ID');
            return null;
        }

        self::loadConfig();

        if (self::$iblbotUrl === '') {
            (self::$logger ?? \Logging\LoggerFactory::getChannel('discord'))->warning('sendDM skipped: iblbot_url is empty in config');
            return null;
        }

        $payload = json_encode([
            'content' => [
                'receivingUserDiscordID' => $recipientDiscordId,
                'message' => $message,
            ],
        ]);
        if ($payload === false) {
            throw new \Exception('Failed to encode JSON payload for Discord DM');
        }

        $url = self::$iblbotUrl . '/discordDM';

        $curl = curl_init();

        curl_setopt_array($curl, [
            CURLOPT_URL => $url,
            CURLOPT_POSTFIELDS => $payload,
            CURLOPT_HEADER => false,
            CURLOPT_HTTPHEADER => ['Content-Type: application/json'],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 5,
            CURLOPT_TIMEOUT => 10,
        ]);

        $response = curl_exec($curl);
        $httpCode = curl_getinfo($curl, CURLINFO_HTTP_CODE);

        $error = curl_error($curl);
        if ($error !== '') {
            throw new \Exception('cURL error sending Discord DM to ' . $recipientDiscordId . ': ' . $error);
        }

        // IBLbot Express endpoint returns HTTP 200 on success
        if ($httpCode < 200 || $httpCode >= 300) {
            throw new \Exception('Discord DM failed with HTTP ' . $httpCode . ': ' . (is_string($response) ? $response : ''));
        }

        return is_string($response) ? $response : null;
    }

    /**
     * Send a trade proposal DM with interactive buttons via the IBLbot Express server
     *
     * Posts to the IBLbot /discordTradeDM endpoint which sends a rich embed
     * with Accept/Decline buttons to the specified Discord user.
     *
     * @param string $recipientDiscordId Discord user ID of the receiving GM
     * @param int $tradeOfferId Trade offer ID for button interaction tracking
     * @param string $offeringTeamName Name of the team proposing the trade
     * @param string $tradeText Human-readable trade description
     * @return string|null Response body or null if skipped
     */
    public static function sendTradeDM(string $recipientDiscordId, int $tradeOfferId, string $offeringTeamName, string $tradeText): ?string
    {
        // Trade DMs go to real users — only send on production
        if (!self::isProduction()) {
            return null;
        }

        // Skip if recipient has no Discord ID
        if ($recipientDiscordId === '') {
            (self::$logger ?? \Logging\LoggerFactory::getChannel('discord'))->warning('sendTradeDM skipped: recipient has no Discord ID', ['trade_id' => $tradeOfferId, 'team' => $offeringTeamName]);
            return null;
        }

        self::loadConfig();

        if (self::$iblbotUrl === '') {
            (self::$logger ?? \Logging\LoggerFactory::getChannel('discord'))->warning('sendTradeDM skipped: iblbot_url is empty in config', ['trade_id' => $tradeOfferId]);
            return null;
        }

        $payload = json_encode([
            'content' => [
                'receivingUserDiscordID' => $recipientDiscordId,
                'type' => 'trade_proposal',
                'tradeOfferId' => $tradeOfferId,
                'offeringTeamName' => $offeringTeamName,
                'tradeText' => $tradeText,
            ],
        ]);
        if ($payload === false) {
            throw new \Exception('Failed to encode JSON payload for Discord trade DM');
        }

        $url = self::$iblbotUrl . '/discordTradeDM';

        $curl = curl_init();

        curl_setopt_array($curl, [
            CURLOPT_URL => $url,
            CURLOPT_POSTFIELDS => $payload,
            CURLOPT_HEADER => false,
            CURLOPT_HTTPHEADER => ['Content-Type: application/json'],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 5,
            CURLOPT_TIMEOUT => 10,
        ]);

        $response = curl_exec($curl);
        $httpCode = curl_getinfo($curl, CURLINFO_HTTP_CODE);

        $error = curl_error($curl);
        if ($error !== '') {
            throw new \Exception("cURL error sending trade DM #{$tradeOfferId} to {$recipientDiscordId}: {$error}");
        }

        if ($httpCode < 200 || $httpCode >= 300) {
            throw new \Exception('Trade DM failed with HTTP ' . $httpCode . ': ' . (is_string($response) ? $response : ''));
        }

        return is_string($response) ? $response : null;
    }

    /**
     * Post a message to a Discord channel via webhook
     *
     * @param string $channelName Channel name (with or without # prefix)
     * @param string $messageContent Message content to post
     */
    public static function postToChannel(string $channelName, string $messageContent): void
    {
        if (self::isPhpUnit()) {
            return;
        }

        // Ensure config is loaded
        self::loadConfig();

        // Map channel names (with #) to config keys (without #)
        $channelKey = ltrim($channelName, '#');

        // Production: use channel-specific webhook. Everything else: testing webhook.
        if (self::isProduction()) {
            $url = self::$webhooks[$channelKey] ?? null;
        } else {
            $url = self::$webhooks['testing'] ?? null;
        }

        if ($url !== null) {
            $messageContent = str_replace('<br>', "\n", $messageContent);
            Discord::sendCurlPOST($url, $messageContent);
        }
    }
}
