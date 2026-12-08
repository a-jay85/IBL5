<?php

declare(strict_types=1);

namespace SimRecap;

/**
 * The "queued" line the updater posts to #admin-chat when it queues a sim, and the owner of the
 * GitHub Actions run URL shape.
 *
 * Pure and static. It has no link to ParkPolicy::NOTIFY_STATES or the notified_state column: the
 * queued line is a separate, earlier message than the "started" line ClaimAnnouncer posts.
 * Only the int sim and the validated run URL are interpolated; no template contains an @.
 */
final class QueuedAnnouncement
{
    /**
     * The public run URL, or null when the id is not positive or the repo is not an "owner/name" slug.
     */
    public static function runUrl(string $repo, int $runId): ?string
    {
        if ($runId <= 0 || preg_match('/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/D', $repo) !== 1) {
            return null;
        }

        return 'https://github.com/' . $repo . '/actions/runs/' . $runId;
    }

    public static function line(int $sim, DispatchResult $result, string $repo): string
    {
        if (!$result->ok) {
            return "Sim {$sim} recap is queued. GitHub didn't start a run, so the next scheduled check will pick it up.";
        }

        $url = $result->runId !== null ? self::runUrl($repo, $result->runId) : null;
        $line = "Sim {$sim} recap is queued on GitHub Actions. It usually starts within a few minutes.";

        return $url !== null ? $line . ' Watch it: ' . $url : $line;
    }
}
