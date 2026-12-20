<?php

declare(strict_types=1);

namespace SimRecap;

use Psr\Log\LoggerInterface;

/**
 * Starts the sim-recap workflow right after a sim (workflow_dispatch first, its 200 carries
 * the Actions run id, repository_dispatch as the fallback), and the college lookup workflow
 * after a draft-class upload.
 *
 * Holds no DB handle and no actor identity: it only carries a token, a repo slug, and an
 * event type. Every failure is logged and swallowed; dispatch() never throws.
 */
final class GitHubDispatchClient
{
    private const WORKFLOW_FILE = 'sim-recap.yml';
    private const WORKFLOW_REF = 'master';
    private const COLLEGE_LOOKUP_EVENT = 'college-lookup';

    /** @var \Closure(string, list<string>, string): array{status: int, body: string} */
    private \Closure $transport;

    /**
     * @param null|callable(string, list<string>, string): array{status: int, body: string} $transport (url, headers, body) -> HTTP status (0 on transport error) and response body
     */
    public function __construct(
        private readonly string $token,
        private readonly string $repo,
        private readonly string $eventType,
        ?callable $transport = null,
        private readonly ?LoggerInterface $logger = null,
    ) {
        $this->transport = \Closure::fromCallable($transport ?? self::defaultTransport());
    }

    /**
     * Null when no config file or an empty token: the caller skips dispatch.
     *
     * @param null|callable(string, list<string>, string): array{status: int, body: string} $transport
     */
    public static function fromConfig(
        ?string $configDir = null,
        ?callable $transport = null,
        ?LoggerInterface $logger = null,
    ): ?self {
        $dir = $configDir ?? __DIR__ . '/../../config';
        $configPath = $dir . '/github-dispatch.config.php';
        $examplePath = $dir . '/github-dispatch.config.example.php';

        if (file_exists($configPath)) {
            $config = require $configPath; /** @phpstan-ignore ibl.requireOnce (config file returns array; not a class) */
        } elseif (file_exists($examplePath)) {
            $config = require $examplePath; /** @phpstan-ignore ibl.requireOnce (config file returns array; not a class) */
        } else {
            return null;
        }

        if (!is_array($config)) {
            return null;
        }

        $token = $config['token'] ?? null;
        $repo = $config['repo'] ?? null;
        $eventType = $config['event_type'] ?? null;

        if (!is_string($token) || !is_string($repo) || !is_string($eventType)) {
            return null;
        }
        if ($token === '' || $repo === '' || $eventType === '') {
            return null;
        }

        return new self($token, $repo, $eventType, $transport, $logger);
    }

    /** The configured "owner/name" repo slug. */
    public function repo(): string
    {
        return $this->repo;
    }

    /**
     * Tries workflow_dispatch on the sim-recap workflow first; its 2xx means GitHub already
     * created a run, so the client never falls back after one. Any other status (or a transport
     * failure) falls back to repository_dispatch, which carries no run id. Never throws: every
     * failure logs a warning and returns DispatchResult::failed().
     */
    public function dispatch(int $sim): DispatchResult
    {
        $workflow = $this->workflowDispatch($sim);
        if ($workflow !== null) {
            return $workflow;
        }

        return $this->repositoryDispatch($sim) ? DispatchResult::dispatched() : DispatchResult::failed();
    }

    /**
     * Null when the caller should fall back to repository_dispatch.
     */
    private function workflowDispatch(int $sim): ?DispatchResult
    {
        $body = json_encode(['ref' => self::WORKFLOW_REF, 'return_run_details' => true]);
        if ($body === false) {
            return null;
        }

        $url = 'https://api.github.com/repos/' . $this->repo . '/actions/workflows/' . self::WORKFLOW_FILE . '/dispatches';
        try {
            $response = ($this->transport)($url, $this->headers(), $body);
        } catch (\Throwable) {
            $response = ['status' => 0, 'body' => ''];
        }

        $status = $response['status'];
        if ($status >= 200 && $status < 300) {
            $runId = self::parseRunId($response['body']);
            return $runId !== null ? DispatchResult::withRun($runId) : DispatchResult::dispatched();
        }

        $this->logger?->warning('sim recap workflow_dispatch failed', ['sim' => $sim, 'status' => $status]);
        return null;
    }

    /**
     * Starts the college lookup workflow for one draft year (repository_dispatch only;
     * no run id needed). Never throws: a failure logs a warning and returns false.
     */
    public function dispatchCollegeLookup(int $draftYear): bool
    {
        return $this->postRepositoryDispatch(
            self::COLLEGE_LOOKUP_EVENT,
            ['draft_year' => (string) $draftYear],
            'college lookup dispatch failed',
            ['draft_year' => $draftYear],
        );
    }

    private function repositoryDispatch(int $sim): bool
    {
        return $this->postRepositoryDispatch($this->eventType, ['sim' => (string) $sim], 'sim recap dispatch failed', ['sim' => $sim]);
    }

    /**
     * @param array<string, string> $payload
     * @param array<string, int> $context
     */
    private function postRepositoryDispatch(string $eventType, array $payload, string $failMessage, array $context): bool
    {
        $body = json_encode([
            'event_type' => $eventType,
            'client_payload' => $payload,
        ]);
        if ($body === false) {
            $this->logger?->warning($failMessage, $context + ['status' => 0]);
            return false;
        }

        $url = 'https://api.github.com/repos/' . $this->repo . '/dispatches';

        try {
            $status = ($this->transport)($url, $this->headers(), $body)['status'];
        } catch (\Throwable) {
            $status = 0;
        }

        if ($status !== 204) {
            $this->logger?->warning($failMessage, $context + ['status' => $status]);
            return false;
        }

        return true;
    }

    /**
     * @return list<string>
     */
    private function headers(): array
    {
        return [
            'Accept: application/vnd.github+json',
            'Authorization: Bearer ' . $this->token,
            'X-GitHub-Api-Version: 2022-11-28',
            'User-Agent: IBL5-sim-recap-dispatch',
            'Content-Type: application/json',
        ];
    }

    private static function parseRunId(string $body): ?int
    {
        try {
            $decoded = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        } catch (\JsonException) {
            return null;
        }
        if (!is_array($decoded)) {
            return null;
        }
        $runId = $decoded['workflow_run_id'] ?? null;

        return is_int($runId) && $runId > 0 ? $runId : null;
    }

    /**
     * @return array{repo: string, event_type: string}
     */
    public function __debugInfo(): array
    {
        return ['repo' => $this->repo, 'event_type' => $this->eventType];
    }

    /**
     * @return callable(string, list<string>, string): array{status: int, body: string}
     */
    private static function defaultTransport(): callable
    {
        return self::curlPost(...);
    }

    /**
     * @param list<string> $headers
     * @return array{status: int, body: string}
     */
    private static function curlPost(string $url, array $headers, string $body): array
    {
        $ch = curl_init($url);
        if ($ch === false) {
            return ['status' => 0, 'body' => ''];
        }
        curl_setopt($ch, CURLOPT_POST, true);
        curl_setopt($ch, CURLOPT_POSTFIELDS, $body);
        curl_setopt($ch, CURLOPT_HTTPHEADER, $headers);
        curl_setopt($ch, CURLOPT_RETURNTRANSFER, true);
        curl_setopt($ch, CURLOPT_TIMEOUT, 5);
        curl_setopt($ch, CURLOPT_CONNECTTIMEOUT, 3);
        $result = curl_exec($ch);
        $status = $result === false ? 0 : (int) curl_getinfo($ch, CURLINFO_HTTP_CODE);
        return ['status' => $status, 'body' => is_string($result) ? $result : ''];
    }
}
