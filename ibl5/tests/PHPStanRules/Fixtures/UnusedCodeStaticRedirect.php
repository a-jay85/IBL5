<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

final class UnusedCodeStaticRedirect
{
    public static function sendWithPassthrough(string $url): void
    {
    }

    public static function send(string $url): void
    {
    }

    private static function dispatch(): void
    {
        self::send('/ibl5/');
    }
}
