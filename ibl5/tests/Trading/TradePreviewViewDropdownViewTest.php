<?php

declare(strict_types=1);

namespace Tests\Trading;

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Trading\TradePreviewViewDropdownView;

final class TradePreviewViewDropdownViewTest extends TestCase
{
    public function testRendersALabelledDropdownWithEveryPhaseView(): void
    {
        $html = TradePreviewViewDropdownView::render('preview-view', '552583', 'FDB927');

        self::assertStringContainsString('<label class="d-label" for="preview-view">View</label>', $html);
        self::assertStringContainsString('<select class="d-select" id="preview-view">', $html);
        preg_match_all('~<option value="([^"]*)">~', $html, $options);
        self::assertSame(['ratings', 'total_s', 'avg_s', 'per36mins', 'chunk', 'contracts'], $options[1]);
    }

    public function testCarriesTheTeamColors(): void
    {
        self::assertStringContainsString(
            'style="--team-color-primary: #552583; --team-color-on-primary: #FDB927;"',
            TradePreviewViewDropdownView::render('preview-view', '552583', 'FDB927')
        );
    }

    public function testDropsMarkupInTheIdAndColors(): void
    {
        $html = TradePreviewViewDropdownView::render('"><script>', '"><script>', '"><script>');

        self::assertStringNotContainsString('<script>', $html);
    }

    #[DataProvider('textColorProvider')]
    public function testKeepsTheSecondColorOnlyWhenItIsReadable(string $color1, string $color2, string $expected): void
    {
        self::assertSame($expected, strtoupper(TradePreviewViewDropdownView::textColor($color1, $color2)));
    }

    /**
     * @return array<string, array{string, string, string}>
     */
    public static function textColorProvider(): array
    {
        return [
            'readable pair' => ['552583', 'FDB927', 'FDB927'],
            'yellow on white' => ['FFFFFF', 'FDB927', '000000'],
            'white on yellow' => ['FDB927', 'FFFFFF', '000000'],
            'white on pale blue' => ['CFE8FF', 'FFFFFF', '000000'],
            'black on navy' => ['0A1A3A', '000000', 'FFFFFF'],
            'same color twice' => ['CE1141', 'CE1141', 'FFFFFF'],
        ];
    }
}
