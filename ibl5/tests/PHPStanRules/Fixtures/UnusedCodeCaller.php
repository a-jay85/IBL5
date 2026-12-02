<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures;

final class UnusedCodeCaller
{
    private function callOtherFile(UnusedCodeReferenceForms $forms): void
    {
        $forms->viaOtherFile();
    }
}
