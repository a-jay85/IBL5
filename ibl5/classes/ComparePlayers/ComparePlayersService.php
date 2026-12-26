<?php

declare(strict_types=1);

namespace ComparePlayers;

use ComparePlayers\Contracts\ComparePlayersServiceInterface;
use ComparePlayers\Contracts\ComparePlayersRepositoryInterface;

/**
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-import-type ListedPlayerRow from ComparePlayersRepositoryInterface
 *
 * @see ComparePlayersServiceInterface
 */
class ComparePlayersService implements ComparePlayersServiceInterface
{
    private ComparePlayersRepositoryInterface $repository;

    public function __construct(ComparePlayersRepositoryInterface $repository)
    {
        $this->repository = $repository;
    }

    /**
     * @see ComparePlayersServiceInterface::comparePlayers()
     */
    public function comparePlayers(string $player1Name, string $player2Name): ?array
    {
        // Validate input
        $player1Name = trim($player1Name);
        $player2Name = trim($player2Name);

        if ($player1Name === '' || $player2Name === '') {
            return null;
        }

        // Retrieve both players
        $player1 = $this->findPlayer($player1Name);
        $player2 = $this->findPlayer($player2Name);

        // Both must exist
        if ($player1 === null || $player2 === null) {
            return null;
        }

        return [
            'player1' => $player1,
            'player2' => $player2,
        ];
    }

    /**
     * @see ComparePlayersServiceInterface::getPlayerLabels()
     */
    public function getPlayerLabels(): array
    {
        return array_map($this->labelFor(...), $this->repository->getListedPlayers());
    }

    /**
     * @param ListedPlayerRow $player
     */
    private function labelFor(array $player): string
    {
        if ($player['name_count'] === 1) {
            return $player['name'];
        }

        $status = $player['retired'] === 1 ? 'retired' : 'active';
        $age = $player['age'] === null ? '' : ', age ' . $player['age'];

        return $player['name'] . ' (' . $status . $age . ', #' . $player['pid'] . ')';
    }

    /**
     * Names are tried first, so every text that matched a player before still picks the same one.
     *
     * @return PlayerRow|null
     */
    private function findPlayer(string $nameOrLabel): ?array
    {
        $player = $this->repository->getPlayerByName($nameOrLabel);
        if ($player !== null) {
            return $player;
        }

        foreach ($this->repository->getListedPlayers() as $listed) {
            // The view strips slashes from each entry, so compare with the text the browser sends back.
            if (stripslashes($this->labelFor($listed)) === $nameOrLabel) {
                return $this->repository->getPlayerByPid($listed['pid']);
            }
        }

        return null;
    }
}
