<?php

declare(strict_types=1);

namespace Tests\SimRecap;

use PHPUnit\Framework\TestCase;
use Psr\Log\AbstractLogger;
use SimRecap\GitHubDispatchClient;

/**
 * @covers \SimRecap\GitHubDispatchClient
 */
class GitHubDispatchClientTest extends TestCase
{
    /** @var list<string> */
    private array $tempDirs = [];

    protected function tearDown(): void
    {
        foreach ($this->tempDirs as $dir) {
            $files = glob($dir . '/*');
            foreach ($files === false ? [] : $files as $file) {
                unlink($file);
            }
            rmdir($dir);
        }
        $this->tempDirs = [];
    }

    /**
     * @param list<array{status: int, body: string}|\Throwable> $responses queued per call; a Throwable is thrown
     * @param list<array{url: string, headers: list<string>, body: string}> $calls
     */
    private function clientWith(array $responses, array &$calls, ?AbstractLogger $logger = null): GitHubDispatchClient
    {
        return new GitHubDispatchClient(
            't0k',
            'a-jay85/IBL5',
            'sim-recap',
            static function (string $url, array $headers, string $body) use (&$calls, &$responses): array {
                $calls[] = ['url' => $url, 'headers' => $headers, 'body' => $body];
                $next = array_shift($responses);
                if ($next instanceof \Throwable) {
                    throw $next;
                }
                return $next ?? ['status' => 0, 'body' => ''];
            },
            $logger,
        );
    }

    /**
     * @return AbstractLogger&object{records: list<array{level: string, message: string, context: array<mixed>}>}
     */
    private function recordingLogger(): AbstractLogger
    {
        return new class extends AbstractLogger {
            /** @var list<array{level: string, message: string, context: array<mixed>}> */
            public array $records = [];

            public function log(mixed $level, string|\Stringable $message, array $context = []): void
            {
                $this->records[] = ['level' => (string) $level, 'message' => (string) $message, 'context' => $context];
            }
        };
    }

    public function testWorkflowDispatchReturnsRunIdOn200(): void
    {
        $calls = [];
        $client = $this->clientWith([['status' => 200, 'body' => '{"workflow_run_id":46956379176,"run_url":"x"}']], $calls);

        $result = $client->dispatch(731);

        self::assertTrue($result->ok);
        self::assertSame(46956379176, $result->runId);
        self::assertCount(1, $calls);
        self::assertContains('Authorization: Bearer t0k', $calls[0]['headers']);
        self::assertContains('Accept: application/vnd.github+json', $calls[0]['headers']);
    }

    public function testWorkflowDispatchBodyHasRefMasterAndNoInputs(): void
    {
        $calls = [];
        $client = $this->clientWith([['status' => 204, 'body' => '']], $calls);

        $client->dispatch(731);

        self::assertSame(
            'https://api.github.com/repos/a-jay85/IBL5/actions/workflows/sim-recap.yml/dispatches',
            $calls[0]['url'],
        );
        $body = json_decode($calls[0]['body'], true);
        self::assertIsArray($body);
        self::assertSame('master', $body['ref']);
        self::assertTrue($body['return_run_details']);
        self::assertArrayNotHasKey('inputs', $body);
    }

    public function testStatus300FallsBackToRepositoryDispatch(): void
    {
        $calls = [];
        $client = $this->clientWith([['status' => 300, 'body' => '{"workflow_run_id":5}'], ['status' => 204, 'body' => '']], $calls);

        $result = $client->dispatch(731);

        self::assertTrue($result->ok);
        self::assertNull($result->runId);
        self::assertCount(2, $calls);
    }

    public function testRunIdParsingUsesJsonDepthLimit512(): void
    {
        $nested = static fn (int $n): string => '{"workflow_run_id":5,"x":' . str_repeat('[', $n) . str_repeat(']', $n) . '}';

        $calls = [];
        $atLimit = $this->clientWith([['status' => 200, 'body' => $nested(510)]], $calls)->dispatch(731);
        $overLimit = $this->clientWith([['status' => 200, 'body' => $nested(511)]], $calls)->dispatch(731);

        self::assertSame(5, $atLimit->runId);
        self::assertTrue($overLimit->ok);
        self::assertNull($overLimit->runId);
    }

    public function testWorkflowDispatchFailureLogsSimAndStatus(): void
    {
        $calls = [];
        $logger = $this->recordingLogger();
        $client = $this->clientWith([['status' => 403, 'body' => ''], ['status' => 204, 'body' => '']], $calls, $logger);

        $client->dispatch(731);

        self::assertSame(
            [['level' => 'warning', 'message' => 'sim recap workflow_dispatch failed', 'context' => ['sim' => 731, 'status' => 403]]],
            $logger->records,
        );
    }

    public function testWorkflowTransportThrowLogsStatusZero(): void
    {
        $calls = [];
        $logger = $this->recordingLogger();
        $client = $this->clientWith([new \RuntimeException('boom'), ['status' => 204, 'body' => '']], $calls, $logger);

        $client->dispatch(731);

        self::assertCount(1, $logger->records);
        self::assertSame(['sim' => 731, 'status' => 0], $logger->records[0]['context']);
    }

    public function testFallsBackToRepositoryDispatchOnNon2xx(): void
    {
        $calls = [];
        $client = $this->clientWith([['status' => 403, 'body' => ''], ['status' => 204, 'body' => '']], $calls);

        $result = $client->dispatch(731);

        self::assertTrue($result->ok);
        self::assertNull($result->runId);
        self::assertCount(2, $calls);
        self::assertSame('https://api.github.com/repos/a-jay85/IBL5/dispatches', $calls[1]['url']);
        self::assertSame(
            ['event_type' => 'sim-recap', 'client_payload' => ['sim' => '731']],
            json_decode($calls[1]['body'], true),
        );
    }

    public function testRepositoryDispatchRequestIsPinnedForSimRecap(): void
    {
        $calls = [];
        $client = $this->clientWith([['status' => 500, 'body' => ''], ['status' => 204, 'body' => '']], $calls);

        $client->dispatch(7);

        self::assertCount(2, $calls);
        self::assertSame('https://api.github.com/repos/a-jay85/IBL5/dispatches', $calls[1]['url']);
        self::assertSame('{"event_type":"sim-recap","client_payload":{"sim":"7"}}', $calls[1]['body']);
        self::assertSame(
            [
                'Accept: application/vnd.github+json',
                'Authorization: Bearer t0k',
                'X-GitHub-Api-Version: 2022-11-28',
                'User-Agent: IBL5-sim-recap-dispatch',
                'Content-Type: application/json',
            ],
            $calls[1]['headers'],
        );

        $failCalls = [];
        $logger = $this->recordingLogger();
        $failing = $this->clientWith([['status' => 500, 'body' => ''], ['status' => 500, 'body' => '']], $failCalls, $logger);
        $failing->dispatch(7);

        $failed = array_values(array_filter(
            $logger->records,
            static fn (array $r): bool => $r['message'] === 'sim recap dispatch failed',
        ));
        self::assertCount(1, $failed);
        self::assertSame(['sim' => 7, 'status' => 500], $failed[0]['context']);
    }

    public function testDispatchCollegeLookupPostsRepositoryDispatch(): void
    {
        $calls = [];
        $logger = $this->recordingLogger();
        $client = $this->clientWith([['status' => 204, 'body' => '']], $calls, $logger);

        $dispatched = $client->dispatchCollegeLookup(2026);

        self::assertTrue($dispatched);
        self::assertCount(1, $calls);
        self::assertSame('https://api.github.com/repos/a-jay85/IBL5/dispatches', $calls[0]['url']);
        self::assertSame('{"event_type":"college-lookup","client_payload":{"draft_year":"2026"}}', $calls[0]['body']);
        self::assertSame(
            [
                'Accept: application/vnd.github+json',
                'Authorization: Bearer t0k',
                'X-GitHub-Api-Version: 2022-11-28',
                'User-Agent: IBL5-sim-recap-dispatch',
                'Content-Type: application/json',
            ],
            $calls[0]['headers'],
        );
        self::assertSame([], $logger->records);
    }

    public function testDispatchCollegeLookupFailureLogsAndReturnsFalse(): void
    {
        $failures = [
            'http 500' => [['status' => 500, 'body' => ''], 500],
            'transport throws' => [new \RuntimeException('boom'), 0],
        ];
        foreach ($failures as $label => [$response, $expectedStatus]) {
            $calls = [];
            $logger = $this->recordingLogger();
            $client = $this->clientWith([$response], $calls, $logger);

            $dispatched = $client->dispatchCollegeLookup(2026);

            self::assertFalse($dispatched, $label);
            self::assertCount(1, $calls, $label);
            self::assertSame(
                [['level' => 'warning', 'message' => 'college lookup dispatch failed', 'context' => ['draft_year' => 2026, 'status' => $expectedStatus]]],
                $logger->records,
                $label,
            );
        }
    }

    public function testFallsBackToRepositoryDispatchWhenTransportThrows(): void
    {
        $calls = [];
        $client = $this->clientWith([new \RuntimeException('boom'), ['status' => 204, 'body' => '']], $calls);

        $result = $client->dispatch(731);

        self::assertTrue($result->ok);
        self::assertNull($result->runId);
        self::assertCount(2, $calls);
    }

    public function testAcceptedWithoutRunIdDoesNotFallBack(): void
    {
        $noId = [
            '204 empty body' => ['status' => 204, 'body' => ''],
            '200 body without id' => ['status' => 200, 'body' => '{"run_url":"x"}'],
            '200 string id' => ['status' => 200, 'body' => '{"workflow_run_id":"123"}'],
            '200 zero id' => ['status' => 200, 'body' => '{"workflow_run_id":0}'],
            '200 not json' => ['status' => 200, 'body' => 'nope'],
        ];
        foreach ($noId as $label => $response) {
            $calls = [];
            $client = $this->clientWith([$response], $calls);

            $result = $client->dispatch(731);

            self::assertTrue($result->ok, $label);
            self::assertNull($result->runId, $label);
            self::assertCount(1, $calls, $label);
        }
    }

    public function testBothDispatchesFailingReturnsFailureWithoutThrowing(): void
    {
        $calls = [];
        $client = $this->clientWith(
            [['status' => 401, 'body' => ''], ['status' => 422, 'body' => '']],
            $calls,
            $this->recordingLogger(),
        );

        $result = $client->dispatch(731);

        self::assertFalse($result->ok);
        self::assertNull($result->runId);
        self::assertCount(2, $calls);
    }

    public function testDispatchFailsWhenBothTransportCallsThrow(): void
    {
        $calls = [];
        $client = $this->clientWith([new \RuntimeException('a'), new \RuntimeException('b')], $calls);

        self::assertFalse($client->dispatch(731)->ok);
    }

    public function testDispatchFailsOnTransportErrorStatusZero(): void
    {
        $calls = [];
        $client = $this->clientWith([['status' => 0, 'body' => ''], ['status' => 0, 'body' => '']], $calls);

        self::assertFalse($client->dispatch(731)->ok);
    }

    public function testTokenNeverAppearsInLogs(): void
    {
        $calls = [];
        $logger = $this->recordingLogger();
        $client = $this->clientWith(
            [['status' => 401, 'body' => 'Bearer t0k'], ['status' => 401, 'body' => 'Bearer t0k']],
            $calls,
            $logger,
        );

        $client->dispatch(731);

        self::assertNotSame([], $logger->records);
        foreach ($logger->records as $record) {
            self::assertSame('warning', $record['level']);
            self::assertStringNotContainsString('t0k', $record['message'] . json_encode($record['context']));
            self::assertStringNotContainsString('Authorization', $record['message'] . json_encode($record['context']));
        }
    }

    public function testWorkflowFileAcceptsWorkflowDispatchWithOptionalSim(): void
    {
        $calls = [];
        $this->clientWith([['status' => 204, 'body' => '']], $calls)->dispatch(1);
        self::assertSame(1, preg_match('#/actions/workflows/([^/]+)/dispatches$#', $calls[0]['url'], $m));

        // Renaming the client's workflow constant to sim-recap.yaml points at a file that does not exist, so the read below fails.
        // phpunit-hygiene-allow: the workflow file's trigger shape is the property under test; the client talks to it only over HTTP
        $workflow = file_get_contents(__DIR__ . '/../../../.github/workflows/' . $m[1]);

        self::assertIsString($workflow);
        self::assertStringContainsString('workflow_dispatch:', $workflow);
        self::assertSame(1, preg_match('/^\s+sim:\s*\{[^}]*required:\s*false/m', $workflow));
    }

    public function testFromConfigReturnsNullWhenTokenEmpty(): void
    {
        $calls = 0;
        $dir = $this->makeConfigDir('');

        $client = GitHubDispatchClient::fromConfig(
            $dir,
            static function (string $url, array $headers, string $body) use (&$calls): array {
                $calls++;
                return ['status' => 204, 'body' => ''];
            },
        );

        self::assertNull($client);
        self::assertSame(0, $calls);
    }

    public function testFromConfigReturnsNullWhenFileAbsent(): void
    {
        self::assertNull(GitHubDispatchClient::fromConfig($this->makeTempDir()));
    }

    public function testFromConfigBuildsClientFromFile(): void
    {
        $calls = [];
        $dir = $this->makeConfigDir('abc');

        $client = GitHubDispatchClient::fromConfig(
            $dir,
            static function (string $url, array $headers, string $body) use (&$calls): array {
                $calls[] = $headers;
                return ['status' => 204, 'body' => ''];
            },
        );

        self::assertInstanceOf(GitHubDispatchClient::class, $client);
        self::assertTrue($client->dispatch(5)->ok);
        self::assertCount(1, $calls);
        self::assertContains('Authorization: Bearer abc', $calls[0]);
    }

    public function testDebugInfoOmitsToken(): void
    {
        $client = GitHubDispatchClient::fromConfig($this->makeConfigDir('abc'));

        self::assertNotNull($client);
        self::assertStringNotContainsString('abc', print_r($client, true));
    }

    public function testClientHoldsNoDbHandleOrActorIdentity(): void
    {
        self::assertSame([], self::findDbOrIdentityViolations(new \ReflectionClass(GitHubDispatchClient::class)));
    }

    public function testReflectionGuardRejectsDbHandleProperty(): void
    {
        $withDb = new class (self::createStub(\mysqli::class)) {
            public function __construct(private \mysqli $db)
            {
            }

            public function db(): \mysqli
            {
                return $this->db;
            }
        };

        $violations = self::findDbOrIdentityViolations(new \ReflectionClass($withDb));

        self::assertNotSame([], $violations);
        self::assertTrue(
            in_array(true, array_map(static fn (string $v): bool => str_contains($v, 'mysqli'), $violations), true),
            'expected a mysqli violation, got: ' . implode('; ', $violations),
        );
    }

    /**
     * Reflection predicate: reports every way a class holds a DB handle or actor identity.
     *
     * @param \ReflectionClass<*> $class
     * @return list<string>
     */
    private static function findDbOrIdentityViolations(\ReflectionClass $class): array
    {
        $violations = [];

        if (!$class->isAnonymous() && !$class->isFinal()) {
            $violations[] = 'class is not final';
        }

        $isForbiddenType = static function (?\ReflectionType $type): bool {
            if ($type === null) {
                return false;
            }
            $names = $type instanceof \ReflectionNamedType
                ? [$type->getName()]
                : array_map(
                    static fn (\ReflectionType $t): string => $t instanceof \ReflectionNamedType ? $t->getName() : '',
                    $type instanceof \ReflectionUnionType || $type instanceof \ReflectionIntersectionType
                        ? $type->getTypes()
                        : [],
                );
            foreach ($names as $name) {
                if (strcasecmp(ltrim($name, '\\'), 'mysqli') === 0) {
                    return true;
                }
            }
            return false;
        };
        $isForbiddenName = static fn (string $name): bool => preg_match('/teamid|session|user/i', $name) === 1;

        foreach ($class->getProperties() as $property) {
            if ($isForbiddenType($property->getType())) {
                $violations[] = 'property $' . $property->getName() . ' is typed mysqli';
            }
            if ($isForbiddenName($property->getName())) {
                $violations[] = 'property $' . $property->getName() . ' names a TeamID/session identity';
            }
        }

        $constructor = $class->getConstructor();
        if ($constructor !== null) {
            foreach ($constructor->getParameters() as $parameter) {
                if ($isForbiddenType($parameter->getType())) {
                    $violations[] = 'constructor parameter $' . $parameter->getName() . ' is typed mysqli';
                }
                if ($isForbiddenName($parameter->getName())) {
                    $violations[] = 'constructor parameter $' . $parameter->getName() . ' names a TeamID/session identity';
                }
            }
        }

        foreach ($class->getMethods() as $method) {
            if ($isForbiddenType($method->getReturnType())) {
                $violations[] = 'method ' . $method->getName() . '() return type is mysqli';
            }
            foreach ($method->getParameters() as $parameter) {
                if ($isForbiddenType($parameter->getType())) {
                    $violations[] = 'method ' . $method->getName() . '() parameter $' . $parameter->getName() . ' is typed mysqli';
                }
            }
        }

        $file = $class->getFileName();
        if (!$class->isAnonymous() && $file !== false) {
            $source = (string) file_get_contents($file);
            if (preg_match('/^\s*use\s+\\\\?(Security|Auth)\\\\/m', $source) === 1) {
                $violations[] = 'source imports a Security or Auth namespace';
            }
            if (preg_match('/\\\\(Security|Auth)\\\\/', $source) === 1) {
                $violations[] = 'source references a Security or Auth namespace';
            }
        }

        return $violations;
    }

    private function makeTempDir(): string
    {
        $dir = sys_get_temp_dir() . '/ghdispatch_' . bin2hex(random_bytes(6));
        mkdir($dir);
        $this->tempDirs[] = $dir;
        return $dir;
    }

    private function makeConfigDir(string $token): string
    {
        $dir = $this->makeTempDir();
        file_put_contents(
            $dir . '/github-dispatch.config.php',
            '<?php return ' . var_export([
                'token' => $token,
                'repo' => 'a-jay85/IBL5',
                'event_type' => 'sim-recap',
            ], true) . ';',
        );
        return $dir;
    }
}
