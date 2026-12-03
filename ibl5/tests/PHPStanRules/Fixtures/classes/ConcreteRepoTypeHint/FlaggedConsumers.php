<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint;

// PR #3351 shape (PostOnThisDayStep): promoted readonly ctor param, leading-backslash FQ name.
final class PostOnThisDayShape
{
    public function __construct(
        private readonly \Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint\WidgetRepository $widgets,
    ) {
    }
}

// PR #3471 shape (WaiversService): plain property plus plain ctor param.
final class WaiversServiceShape
{
    private WidgetRepository $widgets;

    public function __construct(WidgetRepository $widgets)
    {
        $this->widgets = $widgets;
    }
}

final class MethodParamShape
{
    public function wrap(WidgetRepository $widgets): void
    {
    }
}

final class NullableAndUnionShape
{
    public function __construct(
        ?WidgetRepository $first = null,
        WidgetRepository|null $second = null,
    ) {
    }
}
