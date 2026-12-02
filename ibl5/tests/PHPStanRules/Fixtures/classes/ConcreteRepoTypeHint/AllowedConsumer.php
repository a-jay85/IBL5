<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\classes\ConcreteRepoTypeHint;

final class AllowedConsumer
{
    private WidgetRepository $owned;

    public function __construct(
        private readonly WidgetRepositoryInterface $widgets,
        private readonly CachedWidgetRepository $cache,
        private readonly LooseRepository $loose,
        private readonly WidgetFormatter $formatter,
        int $limit,
    ) {
        $this->owned = new WidgetRepository();
    }
}
