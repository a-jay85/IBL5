<?php

declare(strict_types=1);

namespace Tests\Api\Controller;

use Api\Controller\PlayerStatsController;
use Api\Repository\ApiPlayerStatsRepository;
use Api\Response\JsonResponder;
use Tests\WideUnit\WideUnitTestCase;

class PlayerStatsControllerTest extends WideUnitTestCase
{
    private const UPDATED_AT = '2026-01-15 12:00:00';

    private const PLAYER_ROW = [
        'player_uuid' => 'player-uuid-123',
        'pid' => 201,
        'name' => 'Test Player',
        'career_games' => 500,
        'career_minutes' => 18000,
        'career_points' => 12000,
        'career_rebounds' => 3000,
        'career_assists' => 2500,
        'career_steals' => 800,
        'career_blocks' => 200,
        'ppg_career' => 24.0,
        'rpg_career' => 6.0,
        'apg_career' => 5.0,
        'fg_pct_career' => 0.480,
        'ft_pct_career' => 0.850,
        'three_pt_pct_career' => 0.370,
        'playoff_minutes' => 2000,
        'draft_year' => 2010,
        'draft_round' => 1,
        'draft_pick' => 5,
        'drafted_by_team' => 'Heat',
        'draft_team_id' => 14,
        'created_at' => '2025-01-01 00:00:00',
        'updated_at' => self::UPDATED_AT,
    ];

    private const HISTORY_TOTALS = [
        'car_gm' => 400, 'car_min' => 14000, 'car_fgm' => 3500, 'car_fga' => 7000, 'car_ftm' => 1500,
        'car_fta' => 2000, 'car_3gm' => 500, 'car_3ga' => 1250, 'car_orb' => 600, 'car_drb' => 1800,
        'car_reb' => 2400, 'car_ast' => 2000, 'car_stl' => 640, 'car_tvr' => 900, 'car_blk' => 160,
        'car_pf' => 800, 'car_pts' => 9000,
    ];

    protected function tearDown(): void
    {
        unset($_SERVER['HTTP_IF_NONE_MATCH']);
        parent::tearDown();
    }

    public function testHandleReturns404ForUnknownUuid(): void
    {
        $this->mockDb->setMockData([]);

        $controller = new PlayerStatsController(new ApiPlayerStatsRepository($this->mockDb));
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('error')
            ->with(404, 'not_found', self::anything());

        $controller->handle(['uuid' => 'nonexistent-uuid'], [], $responder);
    }

    public function testHandleReturnsCareerStatsForValidUuid(): void
    {
        $this->mockDb->setMockData([self::PLAYER_ROW]);

        $this->mockDb->onQuery('ibl_hist', [self::HISTORY_TOTALS]);

        $controller = new PlayerStatsController(new ApiPlayerStatsRepository($this->mockDb));
        $responder = $this->createMock(JsonResponder::class);

        $responder->expects($this->once())
            ->method('success')
            ->with(
                self::callback(function (array $data): bool {
                    return $data['uuid'] === 'player-uuid-123'
                        && $data['career_totals']['games'] === 400
                        && $data['career_averages']['points_per_game'] === '22.5'
                        && $data['draft']['year'] === 2010;
                }),
                self::isArray(),
                200,
                self::isArray()
            );

        $controller->handle(['uuid' => 'player-uuid-123'], [], $responder);
    }

    public function testUnchangedPlayerGets304(): void
    {
        $_SERVER['HTTP_IF_NONE_MATCH'] = $this->servedTag(self::HISTORY_TOTALS);

        $this->mockPlayer(self::HISTORY_TOTALS);
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->once())->method('notModified');
        $responder->expects($this->never())->method('success');

        $this->handle($responder);
    }

    /**
     * Mutation: build the tag from updated_at alone and this fails.
     */
    public function testChangedCareerTotalsWithSameUpdatedAtGetNewTagAnd200(): void
    {
        $oldTag = $this->servedTag(self::HISTORY_TOTALS);
        $_SERVER['HTTP_IF_NONE_MATCH'] = $oldTag;

        $newTag = $this->servedTag([...self::HISTORY_TOTALS, 'car_gm' => 482, 'car_pts' => 10800]);

        self::assertNotSame($oldTag, $newTag);
    }

    /**
     * A client that saved its copy before the tag covered career totals must get the new body.
     */
    public function testOldUpdatedAtOnlyTagGets200(): void
    {
        $oldStyleTag = '"' . md5(self::UPDATED_AT) . '"';
        $_SERVER['HTTP_IF_NONE_MATCH'] = $oldStyleTag;

        self::assertNotSame($oldStyleTag, $this->servedTag(self::HISTORY_TOTALS));
    }

    /**
     * Handles one request that must answer 200, and returns the ETag it sends.
     *
     * @param array<string, int> $totals
     */
    private function servedTag(array $totals): string
    {
        $this->mockPlayer($totals);
        $tag = null;
        $responder = $this->createMock(JsonResponder::class);
        $responder->expects($this->never())->method('notModified');
        $responder->expects($this->once())
            ->method('success')
            ->willReturnCallback(
                static function (mixed $data, array $meta, int $status, array $headers) use (&$tag): void {
                    self::assertSame(200, $status);
                    $tag = $headers['ETag'] ?? null;
                }
            );

        $this->handle($responder);

        self::assertIsString($tag);

        return $tag;
    }

    /**
     * @param array<string, int> $totals
     */
    private function mockPlayer(array $totals): void
    {
        $this->mockDb->setMockData([self::PLAYER_ROW]);
        $this->mockDb->onQuery('ibl_hist', [$totals]);
    }

    private function handle(JsonResponder $responder): void
    {
        $controller = new PlayerStatsController(new ApiPlayerStatsRepository($this->mockDb));
        $controller->handle(['uuid' => 'player-uuid-123'], [], $responder);
    }
}
