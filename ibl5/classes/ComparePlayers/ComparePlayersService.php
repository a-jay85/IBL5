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
        return array_column($this->listEntries(), 'label');
    }

    /**
     * Every list entry, keyed by the text the browser sends back (the view strips slashes).
     *
     * Entries that still read the same become one entry, which picks the highest pid like a plain shared name.
     *
     * @return array<array-key, array{label: string, pid: int}>
     */
    private function listEntries(): array
    {
        $players = $this->repository->getListedPlayers();
        $uses = array_count_values(array_map(
            fn (array $player): string => stripslashes($this->labelFor($player)),
            $players
        ));

        $entries = [];
        foreach ($players as $player) {
            $label = $this->labelFor($player);
            if ($uses[stripslashes($label)] > 1) {
                $label = $this->labelFor($player, $player['draftyear'] ?? 0);
            }

            $key = stripslashes($label);
            if (!isset($entries[$key]) || $player['pid'] > $entries[$key]['pid']) {
                $entries[$key] = ['label' => $label, 'pid' => $player['pid']];
            }
        }

        return $entries;
    }

    /**
     * @param ListedPlayerRow $player
     * @param int $draftYear Draft year to show, 0 to leave it out
     */
    private function labelFor(array $player, int $draftYear = 0): string
    {
        if ($player['name_count'] === 1) {
            return $player['name'];
        }

        $status = $player['retired'] === 1 ? 'retired' : 'active';
        $age = $player['age'] === null ? '' : ', age ' . $player['age'];
        $drafted = $draftYear === 0 ? '' : ', drafted ' . $draftYear;

        return $player['name'] . ' (' . $status . $age . $drafted . ')';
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

        $entry = $this->listEntries()[$nameOrLabel] ?? null;

        return $entry === null ? null : $this->repository->getPlayerByPid($entry['pid']);
    }
}
