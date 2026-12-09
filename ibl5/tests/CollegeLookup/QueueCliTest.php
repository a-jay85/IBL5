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

        [$code] = $this->cli->run(['park', '--id=abc', '--host=mac', '--cause=flaky'], '');
        self::assertSame(1, $code);
    }

    public function testRejectsUnknownFlag(): void
    {
        $this->repository->expects(self::never())->method('claimNextPending');

        [$code] = $this->cli->run(['claim-next', '--host=mac', '--extra'], '');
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
            ->with('mac')
            ->willReturn($row);

        [$code, $output] = $this->cli->run(['claim-next', '--host=mac'], '');
        self::assertSame(0, $code);
        self::assertSame(json_encode($row), $output);
    }
}
