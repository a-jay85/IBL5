<?php

declare(strict_types=1);

namespace Api\Controller;

use Api\Cache\ETagHandler;
use Api\Contracts\ControllerInterface;
use Api\Repository\ApiPlayerStatsRepository;
use Api\Response\JsonResponder;
use Api\Transformer\PlayerStatsTransformer;

class PlayerStatsController implements ControllerInterface
{
    private ApiPlayerStatsRepository $repo;

    public function __construct(ApiPlayerStatsRepository $repo)
    {
        $this->repo = $repo;
    }

    /**
     * @see ControllerInterface::handle()
     */
    public function handle(array $params, array $query, JsonResponder $responder, ?array $body = null): void
    {
        $uuid = $params['uuid'] ?? '';
        $repo = $this->repo;
        $transformer = new PlayerStatsTransformer();
        $etag = new ETagHandler();

        $row = $repo->getCareerStats($uuid);
        if ($row === null) {
            $responder->error(404, 'not_found', 'Player not found.');
            return;
        }

        // The career numbers come from ibl_hist and the season setting, so they can change while the
        // player row's updated_at stays the same. The tag hashes the data that is served instead.
        $data = $transformer->transformCareer($row);
        $tag = $etag->generate(serialize($data));
        if ($etag->matches($tag)) {
            $responder->notModified();
            return;
        }

        $responder->success($data, [], 200, $etag->getHeaders($tag));
    }
}
