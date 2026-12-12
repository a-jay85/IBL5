<?php

declare(strict_types=1);

namespace Tests\Standings;

use PHPUnit\Framework\TestCase;
use Standings\StandingsTiebreakerResolver;

final class StandingsTiebreakerResolverTest extends TestCase
{
    public function testBuildSeriesMatrixKeysBySelfThenOpponent(): void
    {
        $resolver = new StandingsTiebreakerResolver();

        $matrix = $resolver->buildSeriesMatrix([
            ['self' => 3, 'opponent' => 7, 'wins' => 2, 'losses' => 1],
            ['self' => 7, 'opponent' => 3, 'wins' => 1, 'losses' => 2],
        ]);

        self::assertSame(
            [
                3 => [7 => ['wins' => 2, 'losses' => 1]],
                7 => [3 => ['wins' => 1, 'losses' => 2]],
            ],
            $matrix
        );
    }

    public function testBuildSeriesMatrixReturnsEmptyArrayForNoRecords(): void
    {
        $resolver = new StandingsTiebreakerResolver();

        self::assertSame([], $resolver->buildSeriesMatrix([]));
    }
}
