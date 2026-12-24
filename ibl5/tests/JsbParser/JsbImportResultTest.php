<?php

declare(strict_types=1);

namespace Tests\JsbParser;

use JsbParser\JsbImportResult;
use PHPUnit\Framework\TestCase;

/**
 * @covers \JsbParser\JsbImportResult
 */
class JsbImportResultTest extends TestCase
{
    public function testDefaultValuesAreZero(): void
    {
        $result = new JsbImportResult();

        $this->assertSame(0, $result->inserted);
        $this->assertSame(0, $result->updated);
        $this->assertSame(0, $result->skipped);
        $this->assertSame(0, $result->errors);
        $this->assertSame([], $result->messages);
    }

    public function testAddInsertedIncrements(): void
    {
        $result = new JsbImportResult();
        $result->addInserted();
        $result->addInserted(5);

        $this->assertSame(6, $result->inserted);
    }

    public function testAddUpdatedIncrements(): void
    {
        $result = new JsbImportResult();
        $result->addUpdated(3);

        $this->assertSame(3, $result->updated);
    }

    public function testAddSkippedIncrements(): void
    {
        $result = new JsbImportResult();
        $result->addSkipped();
        $result->addSkipped();

        $this->assertSame(2, $result->skipped);
    }

    public function testAddErrorIncrementsAndAddsMessage(): void
    {
        $result = new JsbImportResult();
        $result->addError('Something went wrong');

        $this->assertSame(1, $result->errors);
        $this->assertSame(['ERROR: Something went wrong'], $result->messages);
    }

    public function testAddMessageAppendsWithoutIncrementingErrors(): void
    {
        $result = new JsbImportResult();
        $result->addMessage('Info message');

        $this->assertSame(0, $result->errors);
        $this->assertSame(['Info message'], $result->messages);
    }

    public function testMergeCombinesResults(): void
    {
        $a = new JsbImportResult();
        $a->addInserted(10);
        $a->addUpdated(5);
        $a->addMessage('First');

        $b = new JsbImportResult();
        $b->addInserted(3);
        $b->addSkipped(2);
        $b->addError('Oops');
        $b->addMessage('Second');

        $a->merge($b);

        $this->assertSame(13, $a->inserted);
        $this->assertSame(5, $a->updated);
        $this->assertSame(2, $a->skipped);
        $this->assertSame(1, $a->errors);
        $this->assertCount(3, $a->messages); // 'First', 'ERROR: Oops', 'Second'
    }

    public function testSummaryWithInserts(): void
    {
        $result = new JsbImportResult();
        $result->addInserted(10);

        $this->assertSame('10 inserted', $result->summary());
    }

    public function testSummaryWithMultipleCounters(): void
    {
        $result = new JsbImportResult();
        $result->addInserted(10);
        $result->addUpdated(5);
        $result->addError('test');

        $this->assertSame('10 inserted, 5 updated, 1 errors', $result->summary());
    }

    public function testSummaryWithNoChanges(): void
    {
        $result = new JsbImportResult();

        $this->assertSame('No changes', $result->summary());
    }

    public function testRecordUpsertInserted(): void
    {
        $result = new JsbImportResult();
        $result->recordUpsert(JsbImportResult::AFFECTED_ROWS_INSERTED);

        $this->assertSame(1, $result->inserted);
        $this->assertSame(0, $result->updated);
    }

    public function testRecordUpsertUpdated(): void
    {
        $result = new JsbImportResult();
        $result->recordUpsert(2);

        $this->assertSame(0, $result->inserted);
        $this->assertSame(1, $result->updated);
    }

    public function testRecordUpsertUnchanged(): void
    {
        $result = new JsbImportResult();
        $result->recordUpsert(0);

        $this->assertSame(0, $result->inserted);
        $this->assertSame(0, $result->updated);
        $this->assertSame(1, $result->skipped);
    }

    public function testFromScoResultMapsFields(): void
    {
        $scoResult = [
            'success' => true,
            'gamesInserted' => 5,
            'gamesUpdated' => 3,
            'gamesSkipped' => 10,
            'linesProcessed' => 200,
            'messages' => [],
        ];

        $result = JsbImportResult::fromScoResult($scoResult);

        $this->assertSame(5, $result->inserted);
        $this->assertSame(3, $result->updated);
        $this->assertSame(10, $result->skipped);
        $this->assertSame(0, $result->errors);
    }

    public function testFromScoResultWithError(): void
    {
        $scoResult = [
            'success' => false,
            'gamesInserted' => 0,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 0,
            'messages' => ['Parsing started'],
            'error' => 'Failed to open .sco file',
        ];

        $result = JsbImportResult::fromScoResult($scoResult);

        $this->assertSame(1, $result->errors);
        $this->assertStringContainsString('Failed to open .sco file', $result->messages[0]);
    }

    public function testFromScoResultPreservesMessages(): void
    {
        $scoResult = [
            'success' => true,
            'gamesInserted' => 1,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 32,
            'messages' => ['Parsing .sco file...', 'Games inserted: 1'],
        ];

        $result = JsbImportResult::fromScoResult($scoResult);

        $this->assertCount(2, $result->messages);
        $this->assertSame('Parsing .sco file...', $result->messages[0]);
        $this->assertSame('Games inserted: 1', $result->messages[1]);
    }

    public function testFromScoResultCopiesRejectedCount(): void
    {
        $scoResult = [
            'success' => true,
            'gamesInserted' => 0,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 565,
            'messages' => [],
            'gamesRejected' => 565,
        ];

        $result = JsbImportResult::fromScoResult($scoResult);

        $this->assertSame(565, $result->rejected);
    }

    public function testFromScoResultWithoutRejectedKeyDefaultsToZero(): void
    {
        // Pre-Phase-4 shaped array: no gamesRejected key — must not throw.
        $scoResult = [
            'success' => true,
            'gamesInserted' => 3,
            'gamesUpdated' => 2,
            'gamesSkipped' => 1,
            'linesProcessed' => 100,
            'messages' => [],
        ];

        $result = JsbImportResult::fromScoResult($scoResult);

        $this->assertSame(0, $result->rejected);
    }

    public function testMergeAccumulatesRejectedCounts(): void
    {
        $a = new JsbImportResult();
        $a->addRejected(3);

        $b = new JsbImportResult();
        $b->addRejected(4);

        $a->merge($b);

        $this->assertSame(7, $a->rejected);
    }

    public function testSummaryIncludesRejectedOnlyWhenNonZero(): void
    {
        // Half 1: with rejects, summary() contains 'rejected'.
        $withRejects = new JsbImportResult();
        $withRejects->addRejected(5);

        $this->assertStringContainsString('rejected', $withRejects->summary());

        // Half 2: with zero rejects and no other activity, returns exactly 'No changes'.
        $noActivity = new JsbImportResult();

        $this->assertSame('No changes', $noActivity->summary());
    }

    public function testRejectsDoNotIncrementErrorCount(): void
    {
        // A result carrying rejects but no 'error' key must leave errors === 0.
        $scoResult = [
            'success' => true,
            'gamesInserted' => 0,
            'gamesUpdated' => 0,
            'gamesSkipped' => 0,
            'linesProcessed' => 10,
            'messages' => [],
            'gamesRejected' => 10,
        ];

        $result = JsbImportResult::fromScoResult($scoResult);

        $this->assertSame(0, $result->errors);
        $this->assertSame(10, $result->rejected);
    }
}
