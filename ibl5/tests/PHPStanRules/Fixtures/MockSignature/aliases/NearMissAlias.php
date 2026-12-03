<?php

declare(strict_types=1);

namespace MockSigFixture;

\MockSigFixture\class_alias(\Tests\MockSigFixture\WidgetMock::class, 'MockSigFixture\Widget');
\MockSigFixture\Helper::class_alias(\Tests\MockSigFixture\WidgetMock::class, 'MockSigFixture\Widget');
// class_alias(\Tests\MockSigFixture\WidgetMock::class, 'MockSigFixture\Widget');
