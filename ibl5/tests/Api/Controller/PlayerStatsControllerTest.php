<?php

declare(strict_types=1);

namespace Tests\Api\Controller;

use Api\Controller\PlayerStatsController;
use Api\Repository\ApiPlayerStatsRepository;
use Api\Response\JsonResponder;
use Tests\WideUnit\WideUnitTestCase;

class PlayerStatsControllerTest extends WideUnitTestCase
{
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
        $this->mockDb->setMockData([
            [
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
                'updated_at' => '2026-01-15 12:00:00',
            ],
        ]);

        $this->mockDb->onQuery('ibl_hist', [[
            'car_gm' => 400, 'car_min' => 14000, 'car_fgm' => 3500, 'car_fga' => 7000, 'car_ftm' => 1500,
            'car_fta' => 2000, 'car_3gm' => 500, 'car_3ga' => 1250, 'car_orb' => 600, 'car_drb' => 1800,
            'car_reb' => 2400, 'car_ast' => 2000, 'car_stl' => 640, 'car_tvr' => 900, 'car_blk' => 160,
            'car_pf' => 800, 'car_pts' => 9000,
        ]]);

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
}
