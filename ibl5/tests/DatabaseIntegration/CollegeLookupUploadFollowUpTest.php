<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration;

use CollegeLookup\CollegeLookupRepository;
use CollegeLookup\UploadFollowUp;
use PHPUnit\Framework\Attributes\Group;
use SimRecap\GitHubDispatchClient;

/**
 * Rows are seeded inside the base class transaction, which rolls back in tearDown.
 */
#[Group('database')]
final class CollegeLookupUploadFollowUpTest extends DatabaseTestCase
{
    private const YEAR = 2026;
    private const PROSPECT = 'Zz FollowUp Prospect';

    private string|false $originalErrorLog = false;

    protected function setUp(): void
    {
        parent::setUp();
        // Silence the error_log line the failure path writes on purpose.
        $this->originalErrorLog = ini_get('error_log');
        ini_set('error_log', '/dev/null');
    }

    protected function tearDown(): void
    {
        ini_set('error_log', $this->originalErrorLog === false ? '' : $this->originalErrorLog);
        parent::tearDown();
    }

    /**
     * @param list<array{url: string, headers: list<string>, body: string}> $calls
     */
    private function dispatcher(array &$calls): GitHubDispatchClient
    {
        return new GitHubDispatchClient(
            't0k',
            'a-jay85/IBL5',
            'sim-recap',
            static function (string $url, array $headers, string $body) use (&$calls): array {
                $calls[] = ['url' => $url, 'headers' => $headers, 'body' => $body];
                return ['status' => 204, 'body' => ''];
            },
        );
    }

    private function pendingCount(): int
    {
        $result = $this->db->query(
            "SELECT COUNT(*) AS n FROM `ibl_college_lookups`
             WHERE `target_kind` = 'draft_class' AND `player_name` = '" . self::PROSPECT . "'
               AND `draft_year` = " . self::YEAR . " AND `status` = 'pending'"
        );
        self::assertInstanceOf(\mysqli_result::class, $result);
        $row = $result->fetch_assoc();
        $result->free();
        self::assertIsArray($row);
        $n = $row['n'];
        self::assertIsInt($n);

        return $n;
    }

    /**
     * UploadFollowUp::run() enqueues the class's blank-college rows, then
     * dispatches the workflow with draft year 2026.
     */
    public function testRunEnqueuesThenDispatchesForDraftYear(): void
    {
        $this->insertDraftClassRow(self::PROSPECT, 'PG', ['college' => '']);
        $calls = [];
        $followUp = new UploadFollowUp(new CollegeLookupRepository($this->db), $this->dispatcher($calls));

        $followUp->run();

        self::assertSame(1, $this->pendingCount());
        self::assertCount(1, $calls);
        self::assertSame('https://api.github.com/repos/a-jay85/IBL5/dispatches', $calls[0]['url']);
        self::assertSame(
            '{"event_type":"college-lookup","client_payload":{"draft_year":"' . self::YEAR . '"}}',
            $calls[0]['body'],
        );
    }

    /** The season moved on, and an admin uploads the same class again. */
    public function testRunUsesTheDraftYearOfTheClassAfterTheSeasonMovesOn(): void
    {
        $this->db->query(
            "UPDATE `ibl_settings` SET `setting_value` = '" . (self::YEAR + 1) . "'
             WHERE `setting_key` = 'Current Season Ending Year' AND `league` = 'ibl'"
        );
        $this->insertDraftClassRow(self::PROSPECT, 'PG', ['college' => '']);
        $this->db->query("DELETE FROM `ibl_draft`");
        $this->insertDraftRow(self::YEAR, 1, 1, 1, self::PROSPECT);
        $calls = [];

        (new UploadFollowUp(new CollegeLookupRepository($this->db), $this->dispatcher($calls)))->run();

        self::assertSame(1, $this->pendingCount());
        self::assertCount(1, $calls);
        self::assertStringContainsString('"draft_year":"' . self::YEAR . '"', $calls[0]['body']);
    }

    public function testRunWithoutDispatcherStillEnqueues(): void
    {
        $this->insertDraftClassRow(self::PROSPECT, 'PG', ['college' => '']);
        $followUp = new UploadFollowUp(new CollegeLookupRepository($this->db), null);

        $followUp->run();

        self::assertSame(1, $this->pendingCount());
    }

    public function testRunSkipsDispatchWhenEnqueueThrows(): void
    {
        $failingDb = self::createStub(\mysqli::class);
        $failingDb->method('prepare')->willThrowException(new \mysqli_sql_exception('boom'));
        $calls = [];
        $followUp = new UploadFollowUp(new CollegeLookupRepository($failingDb), $this->dispatcher($calls));

        $logFile = tempnam(sys_get_temp_dir(), 'college-followup-log');
        self::assertIsString($logFile);
        ini_set('error_log', $logFile);
        try {
            $followUp->run();
            $logged = file_get_contents($logFile);
        } finally {
            ini_set('error_log', '/dev/null');
            unlink($logFile);
        }

        self::assertSame([], $calls);
        self::assertIsString($logged);
        self::assertStringEndsWith("] college lookup enqueue failed: boom\n", $logged);
    }
}
