<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

final class UnusedCodeReferenceForms
{
    public function viaNullsafe(): void
    {
    }

    public function viaCallable(): void
    {
    }

    public function viaFirstClass(): void
    {
    }

    public function viaUppercase(): void
    {
    }

    public function viaOtherFile(): void
    {
    }

    private function dispatchAll(?self $other): void
    {
        $other?->viaNullsafe();
        $callable = [$this, 'viaCallable'];
        $first = $this->viaFirstClass(...);
        $this->VIAUPPERCASE();
    }
}
