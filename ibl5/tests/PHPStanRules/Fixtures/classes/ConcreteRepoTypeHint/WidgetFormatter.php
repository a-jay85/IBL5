<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint;

final class WidgetFormatter implements WidgetFormatterInterface
{
    public function format(): string
    {
        return '';
    }
}
