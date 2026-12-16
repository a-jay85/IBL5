<?php

declare(strict_types=1);

namespace Tests\Boxscore;

use Boxscore\BoxscoreView;
use PHPUnit\Framework\TestCase;
use Security\CsrfGuard;

final class BoxscoreViewAllStarRenameCsrfTest extends TestCase
{
    protected function setUp(): void
    {
        CsrfGuard::clearTokens();
    }

    protected function tearDown(): void
    {
        CsrfGuard::clearTokens();
    }

    /** @return array{id: int, date: string, name: string, seasonYear: int, teamLabel: string, players: list<string>} */
    private static function entry(int $id): array
    {
        return ['id' => $id, 'date' => '2026-02-15', 'name' => 'Team Away', 'seasonYear' => 2026, 'teamLabel' => 'Away (Visitor)', 'players' => []];
    }

    private static function tokenFor(string $html, int $id): string
    {
        $matched = preg_match('/data-record-id="' . $id . '" data-csrf-token="([0-9a-f]{64})"/', $html, $m);
        self::assertSame(1, $matched, 'card ' . $id . ' carries no 64-hex data-csrf-token');
        return $m[1];
    }

    public function testRenameCardCarriesTokenValidForItsRecord(): void
    {
        $html = (new BoxscoreView())->renderAllStarRenameUI([self::entry(77)]);
        self::assertTrue(CsrfGuard::validateToken(self::tokenFor($html, 77), 'all_star_rename_77'));
    }

    public function testRenameCardTokenRejectedForAnotherRecord(): void
    {
        $html = (new BoxscoreView())->renderAllStarRenameUI([self::entry(77)]);
        self::assertFalse(CsrfGuard::validateToken(self::tokenFor($html, 77), 'all_star_rename_78'));
    }

    public function testRenameCardRecordIdIsCastToInt(): void
    {
        $entry = self::entry(77);
        $entry['id'] = '77" onmouseover="alert(1)';
        $html = (new BoxscoreView())->renderAllStarRenameUI([$entry]); // @phpstan-ignore argument.type (a non-int id is deliberately outside the contract: proves the (int) cast on data-record-id is live)
        self::assertStringContainsString('data-record-id="77" data-csrf-token="', $html);
        self::assertStringNotContainsString('onmouseover', $html);
    }

    public function testCsrfFormNameIsPerRecord(): void
    {
        self::assertSame('all_star_rename_5', BoxscoreView::allStarRenameCsrfForm(5));
        self::assertNotSame(BoxscoreView::allStarRenameCsrfForm(5), BoxscoreView::allStarRenameCsrfForm(6));
    }

    public function testRenameScriptSendsTokenAndAdoptsRefreshedToken(): void
    {
        $html = (new BoxscoreView())->renderAllStarRenameUI([self::entry(77)]);
        self::assertStringContainsString("fd.append('_csrf_token', card.getAttribute('data-csrf-token') || '');", $html);
        self::assertStringContainsString("card.setAttribute('data-csrf-token', data.csrfToken);", $html);
    }

    /** A closed session would drop every token the card mints mid-run. */
    public function testUpdaterKeepsSessionOpenWhileRendering(): void
    {
        $root = dirname(__DIR__, 2);
        $files = [$root . '/scripts/updateAllTheThings.php'];
        $tree = new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($root . '/classes/Updater', \FilesystemIterator::SKIP_DOTS));
        foreach ($tree as $file) {
            self::assertInstanceOf(\SplFileInfo::class, $file);
            $files[] = $file->getPathname();
        }
        foreach ($files as $path) {
            $source = file_get_contents($path);
            self::assertIsString($source);
            self::assertDoesNotMatchRegularExpression('/\bsession_(write_close|commit|destroy|abort)\b/', $source, $path);
        }
    }
}
