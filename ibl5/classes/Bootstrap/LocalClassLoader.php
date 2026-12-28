<?php

declare(strict_types=1);

namespace Bootstrap;

/**
 * Makes a CLI script load classes from its own checkout. In a git worktree
 * vendor/ is a symlink to the main checkout, so Composer resolves classes there.
 * Require this file by path right after vendor/autoload.php, then call register().
 */
final class LocalClassLoader
{
    /**
     * The caller passes its own classes/ path. Do not derive it here from __DIR__
     * or realpath(): Docker Desktop resolves both to a host path that does not
     * exist inside the container (see ibl5/bin/validate-schema).
     */
    public static function register(string $classesDir): void
    {
        if (!is_dir($classesDir)) {
            throw new \InvalidArgumentException("Local classes directory not found: {$classesDir}");
        }

        spl_autoload_register(static function (string $class) use ($classesDir): void {
            $path = $classesDir . '/' . str_replace('\\', '/', $class) . '.php';
            if (is_file($path)) {
                /** @phpstan-ignore ibl.requireOnce (PSR-4 autoloader for this checkout's classes) */
                require_once $path;
            }
        }, true, true);
    }
}
