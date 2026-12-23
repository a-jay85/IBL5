<?php

declare(strict_types=1);

namespace Tests\Security;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Utilities\ServerEnvironment;

final class ServerEnvironmentTest extends TestCase
{
    private const LIVE_PATH = '/home/u/public_html/ibl5/classes/Utilities';

    private string|false $originalE2eFlag = false;

    protected function setUp(): void
    {
        $this->originalE2eFlag = getenv('E2E_TESTING');
    }

    protected function tearDown(): void
    {
        putenv($this->originalE2eFlag === false ? 'E2E_TESTING' : 'E2E_TESTING=' . $this->originalE2eFlag);
    }

    /** @return iterable<string, array{bool, bool, string}> */
    public static function developmentFacts(): iterable
    {
        yield 'container' => [true, false, 'litespeed'];
        yield 'e2e flag' => [false, true, 'litespeed'];
        yield 'built-in server' => [false, false, 'cli-server'];
    }

    #[DataProvider('developmentFacts')]
    public function testEachDevelopmentFactAloneMeansDevelopment(bool $inContainer, bool $e2eTesting, string $sapi): void
    {
        $environment = new ServerEnvironment($inContainer, $e2eTesting, $sapi, self::LIVE_PATH);

        self::assertTrue($environment->isDevelopment());
        self::assertFalse($environment->isLiveSite());
    }

    public function testUnmarkedWebServerIsTheLiveSite(): void
    {
        $environment = new ServerEnvironment(false, false, 'litespeed', self::LIVE_PATH);

        self::assertTrue($environment->isLiveSite());
        self::assertFalse($environment->isDevelopment());
    }

    public function testStagingInstallIsNeitherLiveNorDevelopment(): void
    {
        $environment = new ServerEnvironment(false, false, 'litespeed', '/home/u/www-pre/ibl5/classes/Utilities');

        self::assertFalse($environment->isLiveSite());
        self::assertFalse($environment->isDevelopment());
    }

    public function testStagingLookalikePathsStayLive(): void
    {
        foreach (['/home/u/www-pre-old/ibl5', '/home/u/www-previous/ibl5'] as $path) {
            $environment = new ServerEnvironment(false, false, 'litespeed', $path);

            self::assertTrue($environment->isLiveSite(), $path);
        }
    }

    public function testCliIsNeverTheLiveSite(): void
    {
        $environment = new ServerEnvironment(false, false, 'cli', self::LIVE_PATH);

        self::assertFalse($environment->isLiveSite());
        self::assertFalse($environment->isDevelopment());
    }

    public function testE2eFlagNeedsTheExactValueOne(): void
    {
        $missingMarker = __DIR__ . '/no-such-marker';
        $cases = [
            'unset' => ['E2E_TESTING', false],
            'empty' => ['E2E_TESTING=', false],
            'zero' => ['E2E_TESTING=0', false],
            'one' => ['E2E_TESTING=1', true],
        ];

        foreach ($cases as $label => [$assignment, $expected]) {
            putenv($assignment);

            self::assertSame($expected, ServerEnvironment::detect($missingMarker)->isDevelopment(), $label);
        }
    }

    public function testDetectReadsTheContainerMarker(): void
    {
        putenv('E2E_TESTING');

        self::assertTrue(ServerEnvironment::detect(__FILE__)->isDevelopment());
        self::assertFalse(ServerEnvironment::detect(__DIR__ . '/no-such-marker')->isDevelopment());
    }
}
