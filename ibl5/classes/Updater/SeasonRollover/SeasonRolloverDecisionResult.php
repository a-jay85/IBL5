<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

/**
 * Immutable result of a rollover decision.
 *
 * $targetYear and $targetPhase are non-null ONLY when $outcome is Advance.
 * $stopsRun is true only for a Refused result whose save sits in the current
 * season's backups folder, where the rest of the pipeline would import it.
 * $archivePath is the save the decision was made from, set by SeasonRolloverDetector; null when no archive was read.
 * $reason is always a human-readable, caller-renderable sentence.
 */
final class SeasonRolloverDecisionResult
{
    public function __construct(
        public readonly RolloverOutcome $outcome,
        public readonly string $reason,
        public readonly ?int $targetYear = null,
        public readonly ?string $targetPhase = null,
        public readonly bool $stopsRun = false,
        public readonly ?string $archivePath = null,
    ) {
    }

    public static function noOp(string $reason): self
    {
        return new self(RolloverOutcome::NoOp, $reason);
    }

    public static function halt(string $reason): self
    {
        return new self(RolloverOutcome::Halt, $reason);
    }

    public static function refuse(string $reason, bool $stopsRun = false): self
    {
        return new self(RolloverOutcome::Refused, $reason, null, null, $stopsRun);
    }

    public static function advance(int $targetYear, string $targetPhase, string $reason): self
    {
        return new self(RolloverOutcome::Advance, $reason, $targetYear, $targetPhase);
    }

    public function shouldWrite(): bool
    {
        return $this->outcome === RolloverOutcome::Advance;
    }

    public function withArchive(string $archivePath): self
    {
        return new self($this->outcome, $this->reason, $this->targetYear, $this->targetPhase, $this->stopsRun, $archivePath);
    }
}
