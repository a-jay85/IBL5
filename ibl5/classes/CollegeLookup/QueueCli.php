<?php

declare(strict_types=1);

namespace CollegeLookup;

/**
 * Argv parser and dispatcher for ibl5/scripts/collegeLookupQueue.php.
 *
 * The joined argv must fully match one anchored pattern, so every unlisted
 * flag is refused (getopt would silently ignore it). Holds no SQL: every
 * statement stays in CollegeLookupRepository.
 *
 * Exit codes: 0 ok, 1 usage error, 3 invalid store payload, 4 the store's row
 * is no longer generating. bin/college-lookup-tick branches on 3 and 4.
 */
final class QueueCli
{
    public const MAX_STDIN_BYTES = 4096;

    /** A valid payload is one flat object. Deeper input fails the validator anyway. */
    private const JSON_DEPTH = 4;

    private const USAGE = 'usage: collegeLookupQueue.php claim-next --host=H | peek-next --host=H'
        . ' | park --id=N --host=H --cause=C [--reset-epoch=EPOCH] | store --id=N'
        . ' | reclaim-stale | enqueue-backfill (H is mac|actions)';

    private const CLAIM = '/^claim-next --host=(mac|actions)$/';
    private const PEEK = '/^peek-next --host=(mac|actions)$/';
    private const PARK = '/^park --id=([0-9]{1,9}) --host=(mac|actions)'
        . ' --cause=(flaky|usage_limit|auth|transport|prompt)(?: --reset-epoch=([0-9]{1,12}))?$/';
    private const STORE = '/^store --id=([0-9]{1,9})$/';
    private const RECLAIM = '/^reclaim-stale$/';
    private const BACKFILL = '/^enqueue-backfill$/';

    public function __construct(private readonly CollegeLookupRepository $repository)
    {
    }

    /**
     * @param list<string> $args argv without the script name
     * @return array{0: int, 1: string} exit code and one output line
     */
    public function run(array $args, string $stdin): array
    {
        $line = implode(' ', $args);
        $m = [];

        if (preg_match(self::CLAIM, $line, $m) === 1) {
            return [0, self::claimJson($this->repository->claimNextPending($m[1]))];
        }
        if (preg_match(self::PEEK, $line, $m) === 1) {
            return [0, self::claimJson($this->repository->peekNextPending($m[1]))];
        }
        if (preg_match(self::PARK, $line, $m) === 1) {
            $resetEpoch = isset($m[4]) ? (int) $m[4] : null;
            $result = $this->repository->parkByCause((int) $m[1], $m[2], $m[3], $resetEpoch);

            return [0, self::json($result)];
        }
        if (preg_match(self::STORE, $line, $m) === 1) {
            return $this->store((int) $m[1], $stdin);
        }
        if (preg_match(self::RECLAIM, $line) === 1) {
            return [0, self::json(['id' => $this->repository->reclaimStaleClaim()])];
        }
        if (preg_match(self::BACKFILL, $line) === 1) {
            $queued = $this->repository->enqueuePlrBackfill(
                CollegeLookupRepository::BACKFILL_FROM_YEAR,
                CollegeLookupRepository::BACKFILL_TO_YEAR
            );

            return [0, self::json(['queued' => $queued])];
        }

        return [1, self::USAGE];
    }

    /**
     * @return array{0: int, 1: string}
     */
    private function store(int $id, string $stdin): array
    {
        $invalid = [3, self::json(['error' => 'invalid_payload'])];
        if (strlen($stdin) > self::MAX_STDIN_BYTES) {
            return $invalid;
        }

        try {
            $payload = json_decode($stdin, true, self::JSON_DEPTH, JSON_THROW_ON_ERROR);
            if (!is_array($payload)) {
                return $invalid;
            }
            $validated = SuggestionValidator::validate($payload);
        } catch (\JsonException | \InvalidArgumentException) {
            return $invalid;
        }

        if (!$this->repository->storeSuggestion($id, $validated)) {
            return [4, self::json(['error' => 'not_generating'])];
        }

        return [0, self::json(['stored' => $id])];
    }

    /**
     * @param array{id: int, kind: string, name: string, pos: string, age: ?int, draft_year: int}|null $row
     */
    private static function claimJson(?array $row): string
    {
        return self::json($row ?? ['id' => null]);
    }

    /**
     * @param array<string, mixed> $data
     */
    private static function json(array $data): string
    {
        return json_encode($data, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    }
}
