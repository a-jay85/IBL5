<?php

declare(strict_types=1);

namespace Fixtures\UnusedImport;

use Utilities\HtmlSanitizer;

final class UnusedImportSanitizer
{
    public function render(string $value): string
    {
        return $value;
    }
}
