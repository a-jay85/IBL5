<?php

declare(strict_types=1);

namespace OffseasonChecklist;

/**
 * One row of the offseason run-book.
 *
 * `kind` is 'automatic' (the sim updater does it), 'link' (an admin page does it) or
 * 'action' (a Run button on the checklist does it). `status` is null when the step is
 * "Not tracked".
 */
final readonly class OffseasonStep
{
    /**
     * @param ?\Closure(OffseasonRepository, int): bool $status
     */
    public function __construct(
        public string $key,
        public string $label,
        public string $kind,
        public ?string $target,
        public ?\Closure $status,
    ) {
    }
}
