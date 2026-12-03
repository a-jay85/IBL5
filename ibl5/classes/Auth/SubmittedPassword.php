<?php

declare(strict_types=1);

namespace Auth;

/**
 * The one transform applied to every password a user submits on the YourAccount
 * module (login, registration, reset), so all three store and compare the same bytes.
 *
 * normalize() is stripslashes(), kept for compatibility: hashes already stored for
 * passwords typed with a backslash were computed on the stripped form, so changing
 * this transform locks those accounts out.
 */
final class SubmittedPassword
{
    public static function normalize(string $raw): string
    {
        return stripslashes($raw);
    }

    /** bcrypt refuses a NUL byte; stripslashes() turns a typed \0 into one. */
    public static function containsNul(string $password): bool
    {
        return str_contains($password, "\0");
    }
}
