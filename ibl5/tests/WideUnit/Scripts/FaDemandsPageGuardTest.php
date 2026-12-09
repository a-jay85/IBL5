<?php

declare(strict_types=1);

namespace Tests\WideUnit\Scripts;

use PHPUnit\Framework\TestCase;

final class FaDemandsPageGuardTest extends TestCase
{
    // Docs gate note: adding a dead ibl5/no-such-file.php path to the runbook subsection makes bin/check-docs fail.
    private string $src;

    protected function setUp(): void
    {
        parent::setUp();
        $source = file_get_contents(__DIR__ . '/../../../fa-demands.php');
        self::assertIsString($source, 'fa-demands.php must exist and be readable');
        $this->src = $source;
    }

    /**
     * @param array<int, array<string, mixed>> $previewRows
     */
    private function render(
        array $previewRows,
        bool $canWrite,
        string $phase = 'Free Agency',
        string $errorMessage = '',
        int $writtenCount = 0,
        string $csrfField = ''
    ): string {
        $boundary = strpos($this->src, "\n?>\n");
        self::assertIsInt($boundary, 'fa-demands.php must have a PHP-close boundary before the template');

        $template = substr($this->src, $boundary + strlen("\n?>\n"));

        $tmp = tempnam(sys_get_temp_dir(), 'fademands');
        self::assertIsString($tmp);
        file_put_contents($tmp, "<?php use Security\\HtmlSanitizer; ?>" . $template);

        $vars = [
            'phase'        => $phase,
            'canWrite'     => $canWrite,
            'previewRows'  => $previewRows,
            'errorMessage' => $errorMessage,
            'writtenCount' => $writtenCount,
            'csrfField'    => $csrfField,
        ];

        ob_start();
        try {
            (static function (string $__file, array $__vars): void {
                extract($__vars);
                include $__file;
            })($tmp, $vars);
            $html = ob_get_clean();
        } finally {
            unlink($tmp);
        }

        return (string) $html;
    }

    /** @return array<string, mixed> */
    private function row(string $name): array
    {
        return [
            'pid'           => 1,
            'name'          => $name,
            'teamname'      => 'Test Team',
            'exp'           => 5,
            'stamina'       => 60,
            'raw'           => 400,
            'staminaFactor' => 1.025,
            'demands'       => ['dem1' => 100, 'dem2' => 110, 'dem3' => 120, 'dem4' => 130, 'dem5' => 140, 'dem6' => 150],
            'current'       => null,
        ];
    }

    public function testTemplateEscapesPlayerName(): void
    {
        $xss  = '<script>alert(1)</script>';
        $html = $this->render([$this->row($xss)], true, 'Free Agency', '<b>x</b>');

        self::assertStringContainsString('&lt;script&gt;alert(1)&lt;/script&gt;', $html);
        self::assertStringContainsString('&lt;b&gt;x&lt;/b&gt;', $html);
        self::assertStringNotContainsString('<script>alert(1)', $html);
    }

    public function testConfirmFormHiddenOutsideWritePhase(): void
    {
        $html = $this->render([$this->row('Test Player')], false, 'Regular Season');

        self::assertStringNotContainsString('id="fa-demands-confirm"', $html);
        self::assertStringContainsString('Writing is only allowed during the Draft or Free Agency phase.', $html);
    }

    public function testConfirmFormPostsWithCsrfField(): void
    {
        $csrf = '<input type="hidden" name="_csrf_token" value="tok">';
        $html = $this->render([$this->row('Test Player')], true, 'Free Agency', '', 0, $csrf);

        self::assertMatchesRegularExpression(
            '/<form method="post" id="fa-demands-confirm">\s*' . preg_quote($csrf, '/') . '/',
            $html
        );
    }
}
