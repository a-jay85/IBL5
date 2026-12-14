<?php

declare(strict_types=1);

/**
 * Test stub for LiteSpeed's litespeed_finish_request(). The CLI SAPI has no
 * such function, so without this stub EventLogger::flush() never takes its
 * default-finisher path under PHPUnit. The stub only counts calls, so it is
 * harmless to any other test that later calls flush() with no finisher.
 */
if (!function_exists('litespeed_finish_request')) {
    function litespeed_finish_request(): bool
    {
        \Tests\EventLog\LitespeedFinishSpy::$calls++;
        return true;
    }
}
