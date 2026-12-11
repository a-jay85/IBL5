<?php

declare(strict_types=1);

namespace CollegeLookup;

use SimRecap\GitHubDispatchClient;

/**
 * What a draft-class upload does after the import commits: queue the prospects with
 * a blank college, then start the lookup workflow for that draft year.
 */
final class UploadFollowUp
{
    public function __construct(
        private readonly CollegeLookupRepository $repository,
        private readonly ?GitHubDispatchClient $dispatcher,
    ) {
    }

    /** Queue blank-college prospects, then start the lookup workflow. Never throws. */
    public function run(int $draftYear): void
    {
        try {
            $this->repository->enqueueDraftClassMissingCollege($draftYear);
        } catch (\Throwable $e) {
            error_log('college lookup enqueue failed: ' . $e->getMessage());
            return;
        }
        $this->dispatcher?->dispatchCollegeLookup($draftYear);
    }
}
