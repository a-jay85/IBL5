<?php

declare(strict_types=1);

namespace Trading;

/*
 * PHP CLI keeps no response headers. An unqualified header() call inside the
 * Trading namespace resolves here first, so a test can read what was sent.
 * Load this only in a separate test process.
 */
if (!function_exists('Trading\\header')) {
    function header(string $header): void
    {
        $GLOBALS['tradePreviewHeaders'][] = $header;
    }
}
