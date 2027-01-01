<?php

declare(strict_types=1);

namespace Tests\Player;

use PHPUnit\Framework\TestCase;
use Player\PlayerImageHelper;

/**
 * Tests for PlayerImageHelper utility class
 */
class PlayerImageHelperTest extends TestCase
{
    private ?string $tmpDir = null;

    protected function tearDown(): void
    {
        PlayerImageHelper::usePhotoDirectory(null);

        if ($this->tmpDir !== null) {
            $entries = scandir($this->tmpDir);
            if ($entries !== false) {
                foreach ($entries as $name) {
                    if ($name !== '.' && $name !== '..') {
                        unlink($this->tmpDir . $name);
                    }
                }
            }
            rmdir($this->tmpDir);
            $this->tmpDir = null;
        }

        parent::tearDown();
    }

    /**
     * Create a temp photo directory holding an empty <pid>.jpg for each pid.
     */
    private function makePhotoDir(int ...$pids): string
    {
        $dir = sys_get_temp_dir() . '/ibl-photo-helper-' . bin2hex(random_bytes(4)) . '/';
        mkdir($dir);
        $this->tmpDir = $dir;
        foreach ($pids as $pid) {
            touch($dir . $pid . '.jpg');
        }

        return $dir;
    }

    /**
     * Test that valid playerID generates correct image URL
     */
    public function testValidPlayerIDGeneratesCorrectUrl(): void
    {
        $result = PlayerImageHelper::getImageUrl(123);
        
        $this->assertStringContainsString('./images/player/123.jpg', $result);
        $this->assertStringNotContainsString('data:image', $result);
    }
    
    /**
     * Test that numeric string playerID is handled correctly
     */
    public function testNumericStringPlayerIDGeneratesCorrectUrl(): void
    {
        $result = PlayerImageHelper::getImageUrl('456');
        
        $this->assertStringContainsString('./images/player/456.jpg', $result);
    }
    
    /**
     * Test that null playerID returns placeholder data URI
     */
    public function testNullPlayerIDReturnsPlaceholder(): void
    {
        $result = PlayerImageHelper::getImageUrl(null);
        
        $this->assertStringContainsString('data:image/png;base64', $result);
    }
    
    public function testIsPlaceholderUrlTrueForMissingPhoto(): void
    {
        PlayerImageHelper::usePhotoDirectory($this->makePhotoDir());

        $this->assertTrue(PlayerImageHelper::isPlaceholderUrl(PlayerImageHelper::getImageUrl(123)));
    }

    public function testIsPlaceholderUrlFalseForExistingPhoto(): void
    {
        PlayerImageHelper::usePhotoDirectory($this->makePhotoDir(123));

        $this->assertFalse(PlayerImageHelper::isPlaceholderUrl(PlayerImageHelper::getImageUrl(123)));
    }

    public function testPngOnlyPhotoGetsPngUrl(): void
    {
        $dir = $this->makePhotoDir();
        touch($dir . '6900.png');
        PlayerImageHelper::usePhotoDirectory($dir);

        $this->assertSame('./images/player/6900.png', PlayerImageHelper::getImageUrl(6900));
    }

    public function testJpgWinsWhenBothPhotoFilesExist(): void
    {
        $dir = $this->makePhotoDir(614);
        touch($dir . '614.png');
        PlayerImageHelper::usePhotoDirectory($dir);

        $this->assertSame('./images/player/614.jpg', PlayerImageHelper::getImageUrl(614));
    }

    public function testMissingPhotoIsCachedAsPlaceholder(): void
    {
        $dir = $this->makePhotoDir();
        PlayerImageHelper::usePhotoDirectory($dir);
        PlayerImageHelper::getImageUrl(6900);
        touch($dir . '6900.png');

        $this->assertTrue(PlayerImageHelper::isPlaceholderUrl(PlayerImageHelper::getImageUrl(6900)));
    }

    /**
     * Test that empty string playerID returns placeholder data URI
     */
    public function testEmptyStringPlayerIDReturnsPlaceholder(): void
    {
        $result = PlayerImageHelper::getImageUrl('');
        
        $this->assertStringContainsString('data:image/png;base64', $result);
    }
    
    /**
     * Test that zero playerID returns placeholder data URI
     */
    public function testZeroPlayerIDReturnsPlaceholder(): void
    {
        $result = PlayerImageHelper::getImageUrl(0);
        
        $this->assertStringContainsString('data:image/png;base64', $result);
    }
    
    /**
     * Test that negative playerID returns placeholder data URI
     */
    public function testNegativePlayerIDReturnsPlaceholder(): void
    {
        $result = PlayerImageHelper::getImageUrl(-1);
        
        $this->assertStringContainsString('data:image/png;base64', $result);
    }
    
    /**
     * Test that non-numeric string playerID returns placeholder data URI
     */
    public function testNonNumericStringPlayerIDReturnsPlaceholder(): void
    {
        $result = PlayerImageHelper::getImageUrl('abc');
        
        $this->assertStringContainsString('data:image/png;base64', $result);
    }
    
    /**
     * Test that custom base path is respected
     */
    public function testCustomBasePathIsRespected(): void
    {
        $result = PlayerImageHelper::getImageUrl(123, '../images/player/');

        $this->assertStringContainsString('../images/player/123.jpg', $result);
    }
    
    /**
     * Test that isValidPlayerID correctly validates positive integers
     */
    public function testIsValidPlayerIDWithValidInteger(): void
    {
        $this->assertTrue(PlayerImageHelper::isValidPlayerID(1));
        $this->assertTrue(PlayerImageHelper::isValidPlayerID(100));
        $this->assertTrue(PlayerImageHelper::isValidPlayerID(99999));
    }
    
    /**
     * Test that isValidPlayerID correctly validates numeric strings
     */
    public function testIsValidPlayerIDWithNumericString(): void
    {
        $this->assertTrue(PlayerImageHelper::isValidPlayerID('1'));
        $this->assertTrue(PlayerImageHelper::isValidPlayerID('100'));
        $this->assertTrue(PlayerImageHelper::isValidPlayerID('999'));
    }
    
    /**
     * Test that isValidPlayerID rejects null
     */
    public function testIsValidPlayerIDRejectsNull(): void
    {
        $this->assertFalse(PlayerImageHelper::isValidPlayerID(null));
    }
    
    /**
     * Test that isValidPlayerID rejects empty string
     */
    public function testIsValidPlayerIDRejectsEmptyString(): void
    {
        $this->assertFalse(PlayerImageHelper::isValidPlayerID(''));
    }
    
    /**
     * Test that isValidPlayerID rejects zero
     */
    public function testIsValidPlayerIDRejectsZero(): void
    {
        $this->assertFalse(PlayerImageHelper::isValidPlayerID(0));
        $this->assertFalse(PlayerImageHelper::isValidPlayerID('0'));
    }
    
    /**
     * Test that isValidPlayerID rejects negative numbers
     */
    public function testIsValidPlayerIDRejectsNegativeNumbers(): void
    {
        $this->assertFalse(PlayerImageHelper::isValidPlayerID(-1));
        $this->assertFalse(PlayerImageHelper::isValidPlayerID('-100'));
    }
    
    /**
     * Test that isValidPlayerID rejects non-numeric strings
     */
    public function testIsValidPlayerIDRejectsNonNumericStrings(): void
    {
        $this->assertFalse(PlayerImageHelper::isValidPlayerID('abc'));
        $this->assertFalse(PlayerImageHelper::isValidPlayerID('12a34'));
        $this->assertFalse(PlayerImageHelper::isValidPlayerID('player_123'));
    }
    
    /**
     * Test that output is properly HTML-escaped to prevent injection
     */
    public function testOutputIsHtmlEscaped(): void
    {
        $result = PlayerImageHelper::getImageUrl(123);
        
        // Verify the result doesn't contain unescaped quotes or other HTML chars
        // (the htmlspecialchars in the helper should handle this)
        $this->assertIsString($result);
        // The URL itself shouldn't have any special chars to escape, but verify it's safe
        $this->assertStringNotContainsString('<script>', $result);
    }
    
    /**
     * Test that large valid playerID works correctly
     */
    public function testLargeValidPlayerID(): void
    {
        PlayerImageHelper::usePhotoDirectory($this->makePhotoDir(999999));
        $result = PlayerImageHelper::getImageUrl(999999);
        
        $this->assertStringContainsString('./images/player/999999.jpg', $result);
    }
    
    /**
     * Test that float playerID is converted to int correctly
     */
    public function testFloatPlayerIDIsConvertedCorrectly(): void
    {
        // Float input is intentional — this test verifies getImageUrl() itself
        // converts a float ID. Pre-casting would gut it; any arg-type mismatch is
        // a documented baseline defer.
        $result = PlayerImageHelper::getImageUrl(123.7);

        // Should truncate to 123
        $this->assertStringContainsString('./images/player/123.jpg', $result);
    }
    
    /**
     * Test that isValidPlayerID works with float greater than zero
     */
    public function testIsValidPlayerIDWithFloat(): void
    {
        // Floats greater than zero should be valid (they convert to positive int)
        $this->assertTrue(PlayerImageHelper::isValidPlayerID(1.5));
        $this->assertTrue(PlayerImageHelper::isValidPlayerID(100.9));
    }

    /**
     * Test that renderPlayerCell includes a photo thumbnail for normal players
     */
    public function testRenderPlayerCellIncludesThumbnailForNormalPlayer(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(123, 'John Smith');

        $this->assertStringContainsString('<img', $result);
        $this->assertStringContainsString('ibl-player-photo', $result);
        $this->assertStringContainsString('John Smith', $result);
    }

    /**
     * Test that renderPlayerCell skips the photo for pipe-prefixed names (cash transactions)
     */
    public function testRenderPlayerCellSkipsThumbnailForPipePrefixedName(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(0, '| Cash from Team');

        $this->assertStringNotContainsString('<img', $result);
        $this->assertStringNotContainsString('<a href', $result);
        $this->assertStringContainsString('Cash from Team', $result);
        $this->assertStringNotContainsString('|', $result);
    }

    /**
     * Test that renderPlayerCell skips the photo for waived pipe-prefixed names
     */
    public function testRenderPlayerCellSkipsThumbnailForWaivedPipePrefixedName(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(0, '(| Cash to Team)*');

        $this->assertStringNotContainsString('<img', $result);
        $this->assertStringNotContainsString('<a href', $result);
        $this->assertStringContainsString('( Cash to Team)*', $result);
        $this->assertStringNotContainsString('|', $result);
    }

    /**
     * Test that renderPlayerCell applies starter class when playerID matches
     */
    public function testRenderPlayerCellAppliesStarterClass(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(123, 'John Smith', [123, 456]);

        $this->assertStringContainsString('is-starter', $result);
    }

    /**
     * Test that renderPlayerCell does not apply starter class when playerID does not match
     */
    public function testRenderPlayerCellNoStarterClassWhenNotStarter(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(123, 'John Smith', [456, 789]);

        $this->assertStringNotContainsString('is-starter', $result);
    }

    public function testRenderPlayerCellEscapesScriptInName(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(123, '<script>alert(1)</script>');

        $this->assertStringNotContainsString('<script>', $result);
        $this->assertStringContainsString('&lt;script&gt;', $result);
    }

    public function testRenderPlayerCellEscapesNameInAbbrevSpanToo(): void
    {
        // Name with a space triggers abbreviation; both spans must be escaped.
        $result = PlayerImageHelper::renderPlayerCell(123, 'Evan <b>Smith');

        $this->assertStringNotContainsString('<b>', $result);
        $this->assertStringContainsString('&lt;b&gt;', $result);
        $this->assertStringContainsString('ibl-player-cell__name--abbrev', $result);
    }

    public function testRenderPlayerCellPipeBranchNotDoubleEscaped(): void
    {
        // Pipe branch already escapes; the non-pipe reassignment must not affect it.
        $result = PlayerImageHelper::renderPlayerCell(0, '| Cash & Picks');

        $this->assertStringContainsString('&amp;', $result);
        $this->assertStringNotContainsString('&amp;amp;', $result);
    }

    public function testRenderPlayerCellLegitNameUnchanged(): void
    {
        $result = PlayerImageHelper::renderPlayerCell(123, 'John Smith');

        $this->assertStringContainsString('John Smith', $result);
    }

    public function testRenderPlayerLinkBasic(): void
    {
        $result = PlayerImageHelper::renderPlayerLink(123, 'John Smith');

        $this->assertStringContainsString('<a href="./modules.php?name=Player&amp;pa=showpage&amp;pid=123">', $result);
        $this->assertStringContainsString('John Smith</a>', $result);
        $this->assertStringContainsString('<img', $result);
        $this->assertStringNotContainsString('<td', $result);
        $this->assertStringNotContainsString('<span', $result);
    }

    public function testRenderPlayerLinkEscapesName(): void
    {
        $result = PlayerImageHelper::renderPlayerLink(123, '<script>alert(1)</script>');

        $this->assertStringNotContainsString('<script>', $result);
        $this->assertStringContainsString('&lt;script&gt;', $result);
    }

    public function testRenderPlayerLinkSkipsThumbnailForPipeName(): void
    {
        $result = PlayerImageHelper::renderPlayerLink(0, '|Cash');

        $this->assertStringNotContainsString('<img', $result);
        $this->assertStringContainsString('Cash</a>', $result);
    }

    public function testRenderFlexiblePlayerCellBasic(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(123, 'John Smith');

        $this->assertStringContainsString('class="ibl-player-cell"', $result);
        $this->assertStringContainsString('pid=123', $result);
        $this->assertStringContainsString('John Smith', $result);
        $this->assertStringContainsString('<img', $result);
        $this->assertStringNotContainsString('sticky-col', $result);
        $this->assertStringNotContainsString('white-space', $result);
    }

    public function testRenderFlexiblePlayerCellWithExtraClasses(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(123, 'John Smith', 'sticky-col');

        $this->assertStringContainsString('class="ibl-player-cell sticky-col"', $result);
    }

    public function testRenderFlexiblePlayerCellWithStickyCol2(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(123, 'John Smith', 'sticky-col-2');

        $this->assertStringContainsString('class="ibl-player-cell sticky-col-2"', $result);
    }

    public function testRenderFlexiblePlayerCellWithStarterHighlight(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(123, 'John Smith', '', [123, 456]);

        $this->assertStringContainsString('is-starter', $result);
    }

    public function testRenderFlexiblePlayerCellWithoutStarterHighlight(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(123, 'John Smith', '', [456, 789]);

        $this->assertStringNotContainsString('is-starter', $result);
    }

    public function testRenderFlexiblePlayerCellSkipsThumbnailForPipeName(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(0, '|Cash');

        $this->assertStringNotContainsString('<img', $result);
        $this->assertStringContainsString('Cash', $result);
    }

    public function testRenderFlexiblePlayerCellEscapesName(): void
    {
        $result = PlayerImageHelper::renderFlexiblePlayerCell(123, '<script>alert(1)</script>');

        $this->assertStringNotContainsString('<script>', $result);
        $this->assertStringContainsString('&lt;script&gt;', $result);
    }

    public function testRenderThumbnailReturnsPlaceholderForInvalidId(): void
    {
        $result = PlayerImageHelper::renderThumbnail(0);

        $this->assertStringContainsString('data:image/png;base64', $result);
        $this->assertStringContainsString('ibl-player-photo', $result);
    }

    public function testRenderThumbnailUsesPlayerUrlForValidId(): void
    {
        $result = PlayerImageHelper::renderThumbnail(123);

        $this->assertStringContainsString('./images/player/123.jpg', $result);
        $this->assertStringContainsString('ibl-player-photo', $result);
    }

    public function testRenderPhotoEscapesAltText(): void
    {
        $result = PlayerImageHelper::renderPhoto(123, '<script>alert(1)</script>');

        $this->assertStringNotContainsString('<script>', $result);
        $this->assertStringContainsString('&lt;script&gt;', $result);
        $this->assertStringContainsString('width="65"', $result);
        $this->assertStringContainsString('height="90"', $result);
    }

    public function testRenderPhotoUsesProvidedDimensions(): void
    {
        $result = PlayerImageHelper::renderPhoto(123, 'x', 40, 50);

        $this->assertStringContainsString('width="40"', $result);
        $this->assertStringContainsString('height="50"', $result);
    }

    public function testRenderLargePlayerCellLinksPhotoAndName(): void
    {
        $result = PlayerImageHelper::renderLargePlayerCell(123, 'John Smith');

        $this->assertStringContainsString('class="player-cell"', $result);
        $this->assertStringContainsString('pid=123', $result);
        $this->assertStringContainsString('<img', $result);
        $this->assertStringContainsString('John Smith', $result);
    }

    public function testRenderLargePlayerCellEscapesName(): void
    {
        $result = PlayerImageHelper::renderLargePlayerCell(123, '<script>alert(1)</script>');

        $this->assertStringNotContainsString('<script>', $result);
        $this->assertStringContainsString('&lt;script&gt;', $result);
    }

    public function testExistingPhotoFileReturnsFileUrl(): void
    {
        $this->assertSame('./images/player/1742.jpg', PlayerImageHelper::getImageUrl(1742));
    }

    public function testMissingPhotoFileReturnsPlaceholder(): void
    {
        $result = PlayerImageHelper::getImageUrl(4040404);

        $this->assertStringStartsWith('data:image/png;base64,', $result);
        $this->assertStringNotContainsString('4040404.jpg', $result);
    }

    public function testMissingPhotoFileReturnsPlaceholderWithCustomBasePath(): void
    {
        $result = PlayerImageHelper::getImageUrl(4040404, '../images/player/');

        $this->assertStringStartsWith('data:image/png;base64,', $result);
    }

    public function testExistenceCheckIgnoresBasePath(): void
    {
        $this->assertSame('/no/such/dir/123.jpg', PlayerImageHelper::getImageUrl(123, '/no/such/dir/'));
    }

    public function testPhotoExistenceIsCachedPerRequest(): void
    {
        $dir = $this->makePhotoDir(777);
        PlayerImageHelper::usePhotoDirectory($dir);

        $this->assertSame('./images/player/777.jpg', PlayerImageHelper::getImageUrl(777));

        unlink($dir . '777.jpg');

        $this->assertSame('./images/player/777.jpg', PlayerImageHelper::getImageUrl(777));
    }

    public function testMissingResultIsCachedUntilDirectoryReset(): void
    {
        $dir = $this->makePhotoDir();
        PlayerImageHelper::usePhotoDirectory($dir);

        $missing = PlayerImageHelper::getImageUrl(778);
        $this->assertStringStartsWith('data:image/png;base64,', $missing);

        touch($dir . '778.jpg');

        $this->assertSame($missing, PlayerImageHelper::getImageUrl(778));

        PlayerImageHelper::usePhotoDirectory($dir);

        $this->assertSame('./images/player/778.jpg', PlayerImageHelper::getImageUrl(778));
    }

    public function testExistingPhotoUrlStaysEscaped(): void
    {
        $this->assertSame('./a&amp;b/123.jpg', PlayerImageHelper::getImageUrl(123, './a&b/'));
    }
}
