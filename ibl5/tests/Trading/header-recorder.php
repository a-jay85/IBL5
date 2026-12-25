<?php

declare(strict_types=1);

/**
 * Shadows header() for code in the Trading namespace, so a test can see what was sent.
 *
 * The CLI keeps no response headers, so headers_list() is always empty in a test.
 * Every call still goes on to the real header().
 */

namespace Trading;

use Tests\Trading\TradingControllerPagesTest;

if (!function_exists('Trading\header')) {
    function header(string $header): void
    {
        TradingControllerPagesTest::$sentHeaders[] = $header;
        \header($header);
    }
}
