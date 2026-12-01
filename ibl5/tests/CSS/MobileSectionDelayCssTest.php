<?php

declare(strict_types=1);

namespace Tests\CSS;

use PHPUnit\Framework\TestCase;

/**
 * Pins the mobile menu stagger in design/components/navigation.css: one sibling-index()
 * delay for current browsers and nine :nth-child() delays for browsers without it.
 */
class MobileSectionDelayCssTest extends TestCase
{
    private const SUPPORTS_PRELUDE = '@supports not (animation-delay: calc(sibling-index() * 0.1s))';

    /**
     * Mutation: delete the sibling-index() rule or move it inside the @supports block.
     */
    public function testSiblingIndexDelaySitsOutsideTheSupportsBlock(): void
    {
        [, $outside] = self::splitAtSupportsBlock();

        $this->assertMatchesRegularExpression(
            '/\.mobile-menu-open\s+\.mobile-section\s*\{[^}]*(?<![\w-])transition-delay:\s*calc\(\s*sibling-index\(\)\s*\*\s*0\.05s\s*\)\s*;/',
            $outside
        );
    }

    /**
     * Mutation: change, drop or add one fallback delay.
     */
    public function testNineFallbackDelaysSitInsideTheSupportsBlock(): void
    {
        [$inside] = self::splitAtSupportsBlock();

        preg_match_all(
            '/\.mobile-menu-open\s+\.mobile-section:nth-child\((\d+)\)\s*\{\s*transition-delay:\s*([\d.]+s)\s*;\s*\}/',
            $inside,
            $matches,
            PREG_SET_ORDER
        );
        $delays = array_map(static fn (array $m): string => $m[1] . ' => ' . $m[2], $matches);

        $this->assertSame(
            [
                '1 => 0.05s',
                '2 => 0.1s',
                '3 => 0.15s',
                '4 => 0.2s',
                '5 => 0.25s',
                '6 => 0.3s',
                '7 => 0.35s',
                '8 => 0.4s',
                '9 => 0.45s',
            ],
            $delays
        );
    }

    /**
     * Mutation: copy one :nth-child() delay back outside the @supports block.
     */
    public function testNoNthChildDelayEscapesTheSupportsBlock(): void
    {
        [, $outside] = self::splitAtSupportsBlock();

        $this->assertStringNotContainsString('.mobile-section:nth-child', $outside);
    }

    /**
     * Cut the stylesheet into the body of the fallback @supports block and everything else.
     *
     * @return array{string, string}
     */
    private static function splitAtSupportsBlock(): array
    {
        $css = self::css();
        $start = strpos($css, self::SUPPORTS_PRELUDE);
        self::assertIsInt($start, 'Missing ' . self::SUPPORTS_PRELUDE . ' block');

        $open = strpos($css, '{', $start + strlen(self::SUPPORTS_PRELUDE));
        self::assertIsInt($open, 'The @supports block has no opening brace');

        $depth = 0;
        $length = strlen($css);
        for ($i = $open; $i < $length; $i++) {
            if ($css[$i] === '{') {
                $depth++;
            } elseif ($css[$i] === '}') {
                $depth--;
                if ($depth === 0) {
                    return [
                        substr($css, $open + 1, $i - $open - 1),
                        substr($css, 0, $start) . substr($css, $i + 1),
                    ];
                }
            }
        }
        self::fail('The @supports block is never closed');
    }

    /** Strip CSS comments so commented-out text never satisfies an assertion. */
    private static function css(): string
    {
        // phpunit-hygiene-allow: CSS has no executable seam; this guards the shape of the rules
        $content = file_get_contents(dirname(__DIR__, 2) . '/design/components/navigation.css');
        self::assertIsString($content);

        $stripped = preg_replace('#/\*.*?\*/#s', '', $content);
        self::assertIsString($stripped);

        return $stripped;
    }
}
