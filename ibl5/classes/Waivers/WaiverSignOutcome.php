<?php

declare(strict_types=1);

namespace Waivers;

/**
 * Result of WaiversRepositoryInterface::signPlayerFromWaivers().
 *
 * Signed:        the guarded UPDATE changed the player row.
 * NotEligible:   the guarded UPDATE matched no row. Another team claimed the player first,
 *                or the player stopped being eligible between the precheck and the write.
 * DatabaseError: the UPDATE threw; the repository already logged it.
 */
enum WaiverSignOutcome
{
    case Signed;
    case NotEligible;
    case DatabaseError;
}
