<?php

declare(strict_types=1);

namespace Tests\CollegeLookup;

use CollegeLookup\CollegeLookupRepository;
use CollegeLookup\QueueCli;
use PHPUnit\Framework\MockObject\MockObject;
use PHPUnit\Framework\TestCase;

/**
 * @covers \CollegeLookup\QueueCli
 */
final class QueueCliTest extends TestCase
{
    /** @var CollegeLookupRepository&MockObject */
    private CollegeLookupRepository $repository;
    private QueueCli $cli;

    protected function setUp(): void
    {
        $this->repository = $this->createMock(CollegeLookupRepository::class);
        $this->cli = new QueueCli($this->repository);
    }

    public function testRejectsUnknownVerb(): void
    {
        $this->repository->expects(self::never())->method('claimNextPending');

        [$code] = $this->cli->run(['frobnicate'], '');
        self::assertSame(1, $code);
    }

    public function testRejectsNonNumericId(): void
    {
        $this->repository->expects(self::never())->method('storeSuggestion');
        $this->repository->expects(self::never())->method('parkByCause');

        [$code] = $this->cli->run(['store', '--id=abc'], '{}');
        self::assertSame(1, $code);

        [$code] = $this->cli->run(['park', '--id=abc', '--run=1', '--cause=flaky'], '');
        self::assertSame(1, $code);
    }

    public function testRejectsUnknownFlag(): void
    {
        $this->repository->expects(self::never())->method('claimNextPending');

        [$code] = $this->cli->run(['claim-next', '--year=2026', '--run=1', '--extra'], '');
        self::assertSame(1, $code);
    }

    public function testStoreRejectsInvalidPayloadWithExitThree(): void
    {
        $this->repository->expects(self::never())->method('storeSuggestion');

        [$code, $output] = $this->cli->run(
            ['store', '--id=7'],
            '{"college":"Duke<script>","confidence":"high","source_url":null}'
        );
        self::assertSame(3, $code);
        self::assertSame('{"error":"invalid_payload"}', $output);
    }

    public function testStoreRejectsOversizePayload(): void
    {
        $this->repository->expects(self::never())->method('storeSuggestion');

        [$code] = $this->cli->run(['store', '--id=7'], str_repeat('a', QueueCli::MAX_STDIN_BYTES + 1));
        self::assertSame(3, $code);
    }

    public function testStoreValidPayloadCallsRepositoryOnce(): void
    {
        $this->repository->expects(self::once())
            ->method('storeSuggestion')
            ->with(7, ['college' => 'Duke', 'confidence' => 'high', 'source_url' => null])
            ->willReturn(true);

        [$code, $output] = $this->cli->run(
            ['store', '--id=7'],
            '{"college":"Duke","confidence":"high","source_url":null}'
        );
        self::assertSame(0, $code);
        self::assertSame('{"stored":7}', $output);
    }

    public function testClaimNextReturnsRowJson(): void
    {
        $row = ['id' => 5, 'kind' => 'plr', 'name' => 'Test Player', 'pos' => 'PG', 'age' => null, 'draft_year' => 2006];
        $this->repository->expects(self::once())
            ->method('claimNextPending')
            ->with(2006, 171234567800042)
            ->willReturn($row);

        [$code, $output] = $this->cli->run(['claim-next', '--year=2006', '--run=171234567800042'], '');
        self::assertSame(0, $code);
        self::assertSame(json_encode($row), $output);
    }


    public function testPeekNextPassesYearAndRunAndReturnsRowJson(): void
    {
        $row = ['id' => 9, 'kind' => 'draft_class', 'name' => 'Peek Player', 'pos' => 'C', 'age' => 21, 'draft_year' => 2008];
        $this->repository->expects(self::once())
            ->method('peekNextPending')
            ->with(2008, 55)
            ->willReturn($row);

        [$code, $output] = $this->cli->run(['peek-next', '--year=2008', '--run=55'], '');
        self::assertSame(0, $code);
        self::assertSame(json_encode($row), $output);
    }

    public function testParkPassesEveryCapturedArgument(): void
    {
        $this->repository->expects(self::once())
            ->method('parkByCause')
            ->with(12, 171234567800042, 'usage_limit')
            ->willReturn(['outcome' => 'pending']);

        [$code, $output] = $this->cli->run(
            ['park', '--id=12', '--run=171234567800042', '--cause=usage_limit'],
            ''
        );
        self::assertSame(0, $code);
        self::assertSame('{"outcome":"pending"}', $output);
    }

    public function testParkRejectsResetEpochFlag(): void
    {
        $this->repository->expects(self::never())->method('parkByCause');

        [$code] = $this->cli->run(
            ['park', '--id=1', '--run=1', '--cause=flaky', '--reset-epoch=1700000000'],
            ''
        );
        self::assertSame(1, $code);
    }

    public function testClaimNextRejectsHostAndMalformedForms(): void
    {
        $this->repository->expects(self::never())->method('claimNextPending');
        $this->repository->expects(self::never())->method('peekNextPending');

        $bad = [
            ['claim-next', '--host=actions'],
            ['claim-next', '--year=26', '--run=1'],
            ['claim-next', '--year=2026'],
            ['claim-next', '--year=2026', '--run=1234567890123456789'],
            ['claim-next', '--year=2026', '--run=1', '--skip=1,2'],
            ['claim-next', '--run=1', '--year=2026'],
            ['peek-next', '--host=mac'],
            ['peek-next', '--year=2026'],
        ];
        foreach ($bad as $args) {
            [$code] = $this->cli->run($args, '');
            self::assertSame(1, $code, implode(' ', $args));
        }
    }

    public function testClaimNextWithNoRowPrintsNullId(): void
    {
        $this->repository->expects(self::once())->method('claimNextPending')->with(2026, 9)->willReturn(null);

        [$code, $output] = $this->cli->run(['claim-next', '--year=2026', '--run=9'], '');
        self::assertSame(0, $code);
        self::assertSame('{"id":null}', $output);
    }

    public function testOutputKeepsSlashesAndUnicodeUnescaped(): void
    {
        $row = ['id' => 5, 'kind' => 'plr', 'name' => 'Zoë A/B', 'pos' => 'PG', 'age' => null, 'draft_year' => 2006];
        $this->repository->expects(self::once())->method('claimNextPending')->willReturn($row);

        [, $output] = $this->cli->run(['claim-next', '--year=2006', '--run=1'], '');
        self::assertSame(
            '{"id":5,"kind":"plr","name":"Zoë A/B","pos":"PG","age":null,"draft_year":2006}',
            $output
        );
    }

    public function testStoreAcceptsPayloadOfExactlyMaxBytes(): void
    {
        $json = '{"college":"Duke","confidence":"high","source_url":null}';
        $payload = str_pad($json, QueueCli::MAX_STDIN_BYTES, ' ');
        self::assertSame(QueueCli::MAX_STDIN_BYTES, strlen($payload));

        $this->repository->expects(self::once())->method('storeSuggestion')->willReturn(true);

        [$code] = $this->cli->run(['store', '--id=7'], $payload);
        self::assertSame(0, $code);
    }

    public function testStoreRejectsValidJsonOneByteOverTheCap(): void
    {
        $json = '{"college":"Duke","confidence":"high","source_url":null}';
        $payload = str_pad($json, QueueCli::MAX_STDIN_BYTES + 1, ' ');

        $this->repository->expects(self::never())->method('storeSuggestion');

        [$code, $output] = $this->cli->run(['store', '--id=7'], $payload);
        self::assertSame(3, $code);
        self::assertSame('{"error":"invalid_payload"}', $output);
    }

    public function testStoreRejectsMalformedJsonWithExitThree(): void
    {
        $this->repository->expects(self::never())->method('storeSuggestion');

        [$code, $output] = $this->cli->run(['store', '--id=7'], '{"college":');
        self::assertSame(3, $code);
        self::assertSame('{"error":"invalid_payload"}', $output);
    }

    public function testStoreOnARowNoLongerGeneratingExitsFour(): void
    {
        $this->repository->expects(self::once())->method('storeSuggestion')->willReturn(false);

        [$code, $output] = $this->cli->run(
            ['store', '--id=7'],
            '{"college":"Duke","confidence":"high","source_url":null}'
        );
        // 4, not 1: bin/college-lookup-tick reads 4 as "skip this row" and 1 as fatal.
        self::assertSame(4, $code);
        self::assertSame('{"error":"not_generating"}', $output);
    }
}
