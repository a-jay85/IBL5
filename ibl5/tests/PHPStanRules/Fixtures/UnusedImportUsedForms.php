<?php

declare(strict_types=1);

namespace Fixtures\UnusedImport;

use A\DocOnly;
use A\Marker;
use A\B as C;
use G\{D, E as F};
use function H\helper;
use const I\LIMIT;
use K\L;
use Z\SomeTrait;

$topLevel = function () use ($argv) {
    return $argv;
};

#[Marker]
final class UnusedImportUsedForms
{
    use SomeTrait;

    /**
     * @param array<DocOnly> $items
     * @return array<DocOnly>
     */
    public function run(array $items): array
    {
        $closure = function () use ($items) {
            return $items;
        };
        $c = new C();
        $d = new D();
        $f = new F();
        helper();
        $limit = LIMIT;
        L\M::x();

        return $closure();
    }
}
