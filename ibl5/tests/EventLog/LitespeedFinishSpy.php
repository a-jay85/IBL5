<?php

declare(strict_types=1);

namespace Tests\EventLog;

/**
 * Counts calls to the test stub of litespeed_finish_request()
 * (tests/EventLog/litespeed-finish-stub.php).
 */
final class LitespeedFinishSpy
{
    public static int $calls = 0;
}
