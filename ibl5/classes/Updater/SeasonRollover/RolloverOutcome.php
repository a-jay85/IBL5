<?php

declare(strict_types=1);

namespace Updater\SeasonRollover;

/**
 * Outcome of the season-rollover decision function.
 *
 * NoOp    = archive season matches the settings season; change nothing.
 * Advance = archive season is exactly settings + 1; write year + phase.
 * Refused = archive season is one ahead, but the season cannot advance; write
 *           nothing and tell the admin what to do. Either the site phase does not
 *           allow a rollover, or the save sits in the current season's folder while
 *           the next season's folder holds a newest save that cannot advance.
 * Halt    = anything else (backwards, gap of 2+, implausible year, unreadable
 *           archive metadata); write nothing and surface the reason.
 */
enum RolloverOutcome: string
{
    case NoOp = 'no-op';
    case Advance = 'advance';
    case Halt = 'halt';
    case Refused = 'refused';
}
