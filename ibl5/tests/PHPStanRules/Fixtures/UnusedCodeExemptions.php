<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

use PhpParser\NodeVisitorAbstract;

final class UnusedCodeExemptions implements \JsonSerializable, \Countable
{
    public function __construct()
    {
    }

    public function jsonSerialize(): mixed
    {
        return [];
    }

    public function count(): int
    {
        return 0;
    }

    public function __toString(): string
    {
        return '';
    }

    private function unreferencedPrivateHelper(): void
    {
    }

    /**
     * @api Called from the legacy index.php entry point.
     */
    public function exemptedByApiTag(): void
    {
    }
}

final class UnusedCodeExemptionsVisitor extends NodeVisitorAbstract
{
    public function enterNode(\PhpParser\Node $node)
    {
        return null;
    }
}
