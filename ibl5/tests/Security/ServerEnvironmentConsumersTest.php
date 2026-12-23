<?php

declare(strict_types=1);

namespace Tests\Security;

use Bootstrap\ApiApplicationFactory;
use Bootstrap\Application;
use Bootstrap\WebApplicationFactory;
use Discord\Discord;
use Extension\ExtensionService;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Trading\TradeProcessor;

final class ServerEnvironmentConsumersTest extends TestCase
{
    private bool $hadServerName = false;

    private mixed $originalServerName = null;

    protected function setUp(): void
    {
        $this->hadServerName = array_key_exists('SERVER_NAME', $_SERVER);
        $this->originalServerName = $_SERVER['SERVER_NAME'] ?? null;
    }

    protected function tearDown(): void
    {
        if ($this->hadServerName) {
            $_SERVER['SERVER_NAME'] = $this->originalServerName;
        } else {
            unset($_SERVER['SERVER_NAME']);
        }
        Discord::init(false);
    }

    /** @return iterable<string, array{\Closure(string): Application}> */
    public static function bootstrapFactories(): iterable
    {
        yield 'web' => [static fn (string $basePath): Application => WebApplicationFactory::build($basePath)];
        yield 'api' => [static fn (string $basePath): Application => ApiApplicationFactory::build($basePath)];
    }

    /** @param \Closure(string): Application $build */
    #[DataProvider('bootstrapFactories')]
    public function testBootstrapFactoriesIgnoreTheHostHeader(\Closure $build): void
    {
        $_SERVER['SERVER_NAME'] = 'iblhoops.net';
        Discord::init(true);

        $build(dirname(__DIR__, 2));

        self::assertSame(Discord::IBL_GUILD_ID_TESTING, Discord::getGuildID());
    }

    public function testDiscordProductionFlagPicksTheGuild(): void
    {
        Discord::init(true);
        self::assertSame(Discord::IBL_GUILD_ID, Discord::getGuildID());

        Discord::init(false);
        self::assertSame(Discord::IBL_GUILD_ID_TESTING, Discord::getGuildID());
    }

    public function testOnlyTheTwoLiveHostnamesAreProductionHosts(): void
    {
        self::assertTrue(Discord::isProductionHost('iblhoops.net'));
        self::assertTrue(Discord::isProductionHost('www.iblhoops.net'));

        foreach (['', 'pre.iblhoops.net', 'localhost', 'iblhoops.net.evil.test'] as $host) {
            self::assertFalse(Discord::isProductionHost($host), $host);
        }
    }

    /** @return iterable<string, array{string}> */
    public static function cliCacheScripts(): iterable
    {
        $scripts = [
            'bin/warm-cache',
            'bin/rebuild-h2h-records-cache',
            'bin/rebuild-record-holders-cache',
            'bin/refresh-team-season-records',
        ];
        foreach ($scripts as $script) {
            yield $script => [$script];
        }
    }

    #[DataProvider('cliCacheScripts')]
    public function testCliCacheScriptsPassABoolToDiscordInit(string $script): void
    {
        // phpunit-hygiene-allow: the script runs at top level against the live DB, so there is no seam
        $source = (string) file_get_contents(dirname(__DIR__, 2) . '/' . $script);

        self::assertStringContainsString('Discord::init(\Discord\Discord::isProductionHost($serverName));', $source);
    }

    /** @return iterable<string, array{class-string}> */
    public static function announcingServices(): iterable
    {
        yield 'trade' => [TradeProcessor::class];
        yield 'extension' => [ExtensionService::class];
    }

    /** @param class-string $class */
    #[DataProvider('announcingServices')]
    public function testTradeAndExtensionServicesTakeNoServerName(string $class): void
    {
        $reflection = new \ReflectionClass($class);
        $constructor = $reflection->getConstructor();
        self::assertNotNull($constructor);

        $parameters = array_map(static fn (\ReflectionParameter $p): string => $p->getName(), $constructor->getParameters());

        self::assertNotContains('serverName', $parameters);
        self::assertFalse($reflection->hasProperty('serverName'));
    }

    /** @param class-string $class */
    #[DataProvider('announcingServices')]
    public function testGeneralChatPostIsGatedOnDiscordProduction(string $class): void
    {
        $file = (string) (new \ReflectionClass($class))->getFileName();
        // phpunit-hygiene-allow: postToChannel returns early under PHPUnit, so the call cannot be observed
        $source = (string) file_get_contents($file);
        $lines = array_values(array_filter(explode("\n", $source), static fn (string $line): bool => trim($line) !== ''));

        $posts = array_keys(array_filter($lines, static fn (string $line): bool => str_contains($line, "postToChannel('#general-chat'")));

        self::assertCount(1, $posts);
        self::assertSame('if (Discord::isProduction()) {', trim($lines[$posts[0] - 1]));
    }

    public function testHstsFollowsTheServerAndHttps(): void
    {
        $live = new \Utilities\ServerEnvironment(false, false, 'litespeed', '/home/u/public_html/ibl5');
        $development = new \Utilities\ServerEnvironment(true, false, 'apache2handler', '/var/www/html/ibl5');
        $_SERVER['SERVER_NAME'] = 'localhost';

        self::assertTrue(\Bootstrap\HeadersBootstrap::shouldSendHsts($live, 'on'));
        self::assertFalse(\Bootstrap\HeadersBootstrap::shouldSendHsts($live, 'off'));
        self::assertFalse(\Bootstrap\HeadersBootstrap::shouldSendHsts($live, null));
        self::assertFalse(\Bootstrap\HeadersBootstrap::shouldSendHsts($development, 'on'));
    }
}
