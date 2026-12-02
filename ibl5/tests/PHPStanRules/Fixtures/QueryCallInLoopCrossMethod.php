<?php

declare(strict_types=1);

namespace Tests\PHPStanRules\Fixtures\QueryCallInLoopCrossMethod;

final class TradeFormRepository extends \Database\BaseMysqliRepository
{
    /** @return list<array<string, mixed>> */
    public function getTeamPlayersForTrading(int $tid): array
    {
        return $this->fetchAll('SELECT ?', 'i', $tid);
    }
}

final class SuggestionFilter
{
    public function __construct(private TradeFormRepository $formRepo)
    {
    }

    public function capRoom(string $name, int $teamId): int
    {
        return count($this->formRepo->getTeamPlayersForTrading($teamId));
    }
}

final class SuggestionsService
{
    public function __construct(private SuggestionFilter $filter)
    {
    }

    /**
     * @param list<int> $allTids
     * @return list<int>
     */
    public function suggest(string $name, array $allTids): array
    {
        $out = [];
        foreach ($allTids as $teamId) {
            $out[] = $this->filter->capRoom($name, $teamId);
        }
        return $out;
    }
}

final class GameLineRepository extends \Database\BaseMysqliRepository
{
    /** @param array<string, mixed> $line */
    public function process(array $line): void
    {
        $this->fetchOne('SELECT 1');
        $this->fetchOne('SELECT 2');
    }
}

final class GameLineCaller
{
    public function __construct(private GameLineRepository $processor)
    {
    }

    /** @param list<array<string, mixed>> $lines */
    public function run(array $lines): void
    {
        foreach ($lines as $line) {
            $this->processor->process($line);
        }
    }
}

final class SheetExport
{
    /** @return list<int> */
    public function buildRows(): array
    {
        return [];
    }

    public function refreshConnection(int $userId): int
    {
        return $userId + count($this->buildRows());
    }
}

final class SheetWorker
{
    public function __construct(private SheetExport $export)
    {
    }

    /** @param list<int> $userIds */
    public function run(array $userIds): void
    {
        foreach ($userIds as $userId) {
            $this->export->refreshConnection($userId);
        }
    }
}
