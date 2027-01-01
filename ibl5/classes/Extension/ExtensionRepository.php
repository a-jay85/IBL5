<?php

declare(strict_types=1);

namespace Extension;

use Extension\Contracts\ExtensionRepositoryInterface;

/**
 * ExtensionRepository - Database operations for contract extensions
 *
 * Handles all database operations related to updating player contracts,
 * managing extension usage flags, reading team data, and creating news stories.
 *
 * @phpstan-import-type ExtensionOffer from Contracts\ExtensionRepositoryInterface
 * @phpstan-import-type TraditionData from Contracts\ExtensionRepositoryInterface
 *
 * @phpstan-type TeamTraditionDbRow array{contract_wins: int, contract_losses: int, contract_avg_w: int, contract_avg_l: int}
 *
 * @see ExtensionRepositoryInterface
 */
class ExtensionRepository extends \Database\BaseMysqliRepository implements ExtensionRepositoryInterface
{
    protected function rewriteTableNames(string $query): string
    {
        // backlog#2688: Contract extensions are IBL-only.
        // Never rewrite these queries to Olympics tables.
        return $query;
    }

    private \Topics\News\Contracts\NewsRepositoryInterface $newsService;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('app'). */
    private \Psr\Log\LoggerInterface $appLogger;
    /** Optional PSR-3 logger. When null, falls back to LoggerFactory::getChannel('db'). */
    private \Psr\Log\LoggerInterface $dbLogger;

    /**
     * @param \mysqli $db Active mysqli connection
     * @param \Topics\News\Contracts\NewsRepositoryInterface|null $newsService Optional NewsRepository injection
     */
    public function __construct(
        \mysqli $db,
        ?\Topics\News\Contracts\NewsRepositoryInterface $newsService = null,
        ?\Psr\Log\LoggerInterface $appLogger = null,
        ?\Psr\Log\LoggerInterface $dbLogger = null
    ) {
        parent::__construct($db);
        $this->newsService = $newsService ?? new \Topics\News\NewsRepository($db);
        $this->appLogger = $appLogger ?? \Logging\LoggerFactory::getChannel('app');
        $this->dbLogger = $dbLogger ?? \Logging\LoggerFactory::getChannel('db');
    }

    /**
     * @see ExtensionRepositoryInterface::updatePlayerContract()
     */
    public function updatePlayerContract(int $playerID, array $offer, int $currentSalary): bool
    {
        $offerYears = $this->calculateOfferYears($offer);
        $totalYears = 1 + $offerYears;

        try {
            $updatedRows = $this->execute(
                "UPDATE `ibl_plr` SET cy = 1, cyt = ?, salary_yr1 = ?, salary_yr2 = ?, salary_yr3 = ?, salary_yr4 = ?, salary_yr5 = ?, salary_yr6 = ? WHERE pid = ? AND COALESCE(ordinal, 0) <= ?",
                'iiiiiiiii',
                $totalYears,
                $currentSalary,
                $offer['year1'],
                $offer['year2'],
                $offer['year3'],
                $offer['year4'],
                $offer['year5'],
                $playerID,
                \League\JsbConstants::WAIVERS_ORDINAL
            );
            return $updatedRows > 0;
        } catch (\RuntimeException $e) {
            $this->dbLogger->error('updatePlayerContract failed', [
                'exception' => $e,
                'context' => ['playerID' => $playerID],
            ]);
            return false;
        }
    }

    /**
     * @see ExtensionRepositoryInterface::markExtensionUsedThisSim()
     */
    public function markExtensionUsedThisSim(string $teamName): bool
    {
        try {
            $claimedSim = $this->execute(
                "UPDATE `ibl_team_info` SET used_extension_this_chunk = 1 WHERE team_name = ? AND used_extension_this_chunk = 0 AND COALESCE(used_extension_this_season, 0) = 0",
                's',
                $teamName
            );
            return $claimedSim > 0;
        } catch (\RuntimeException $e) {
            $this->dbLogger->error('markExtensionUsedThisSim failed', [
                'exception' => $e,
                'context' => ['teamName' => $teamName],
            ]);
            return false;
        }
    }

    /**
     * @see ExtensionRepositoryInterface::markExtensionUsedThisSeason()
     */
    public function markExtensionUsedThisSeason(string $teamName): bool
    {
        try {
            $claimedSeason = $this->execute(
                "UPDATE `ibl_team_info` SET used_extension_this_season = 1 WHERE team_name = ? AND COALESCE(used_extension_this_season, 0) = 0",
                's',
                $teamName
            );
            return $claimedSeason > 0;
        } catch (\RuntimeException $e) {
            $this->dbLogger->error('markExtensionUsedThisSeason failed', [
                'exception' => $e,
                'context' => ['teamName' => $teamName],
            ]);
            return false;
        }
    }

    /**
     * @see ExtensionRepositoryInterface::createAcceptedExtensionStory()
     */
    public function createAcceptedExtensionStory(string $playerName, string $teamName, float $offerInMillions, int $offerYears, string $offerDetails): bool
    {
        $topicID = $this->newsService->getTopicIDByTeamName($teamName);
        if ($topicID === null) {
            return false;
        }

        $categoryID = $this->newsService->getCategoryIDByTitle('Contract Extensions');
        if ($categoryID === null) {
            return false;
        }

        $this->newsService->incrementCategoryCounter('Contract Extensions');

        $title = "{$playerName} extends their contract with the {$teamName}";
        $hometext = "{$playerName} today accepted a contract extension offer from the {$teamName} worth {$offerInMillions} million dollars over {$offerYears} years";
        if ($offerDetails !== '') {
            $hometext .= ":<br>" . $offerDetails;
        }
        $hometext .= ".";

        return $this->newsService->createNewsStory($categoryID, $topicID, $title, $hometext) > 0;
    }

    /**
     * @see ExtensionRepositoryInterface::createRejectedExtensionStory()
     */
    public function createRejectedExtensionStory(string $playerName, string $teamName, float $offerInMillions, int $offerYears): bool
    {
        $topicID = $this->newsService->getTopicIDByTeamName($teamName);
        if ($topicID === null) {
            return false;
        }

        $categoryID = $this->newsService->getCategoryIDByTitle('Contract Extensions');
        if ($categoryID === null) {
            return false;
        }

        $this->newsService->incrementCategoryCounter('Contract Extensions');

        $title = "{$playerName} turns down an extension offer from the {$teamName}";
        $hometext = "{$playerName} today rejected a contract extension offer from the {$teamName} worth {$offerInMillions} million dollars over {$offerYears} years.";

        return $this->newsService->createNewsStory($categoryID, $topicID, $title, $hometext) > 0;
    }

    /**
     * @see ExtensionRepositoryInterface::getTeamTraditionData()
     */
    public function getTeamTraditionData(string $teamName): array
    {
        $defaults = [
            'currentSeasonWins' => 41,
            'currentSeasonLosses' => 41,
            'tradition_wins' => 41,
            'tradition_losses' => 41,
        ];

        try {
            /** @var TeamTraditionDbRow|null $row */
            $row = $this->fetchOne(
                "SELECT contract_wins, contract_losses, contract_avg_w, contract_avg_l FROM `ibl_team_info` WHERE team_name = ? LIMIT 1",
                's',
                $teamName
            );

            if ($row !== null) {
                return [
                    'currentSeasonWins' => $row['contract_wins'],
                    'currentSeasonLosses' => $row['contract_losses'],
                    'tradition_wins' => $row['contract_avg_w'],
                    'tradition_losses' => $row['contract_avg_l'],
                ];
            }
        } catch (\RuntimeException $e) {
            $this->appLogger->warning('ExtensionRepository::getTeamTraditionData failed', ['error' => $e->getMessage()]);
        }

        return $defaults;
    }

    /**
     * @see ExtensionRepositoryInterface::saveAcceptedExtension()
     */
    public function saveAcceptedExtension(
        int $playerID,
        string $playerName,
        string $teamName,
        array $offer,
        int $currentSalary,
        float $offerInMillions,
        int $offerYears,
        string $offerDetails
    ): void {
        $this->transactional(function () use ($playerID, $playerName, $teamName, $offer, $currentSalary, $offerInMillions, $offerYears, $offerDetails): void {
            if (!$this->updatePlayerContract($playerID, $offer, $currentSalary)) {
                throw new \RuntimeException('Failed to update player contract');
            }
            if (!$this->markExtensionUsedThisSeason($teamName)) {
                throw new \RuntimeException('Failed to mark extension used this season');
            }
            $this->createAcceptedExtensionStory($playerName, $teamName, $offerInMillions, $offerYears, $offerDetails);
        });
    }

    /**
     * @param ExtensionOffer $offer
     * @return int<3, 5>
     */
    private function calculateOfferYears(array $offer): int
    {
        $years = 5;
        if ($offer['year5'] === 0) {
            $years = 4;
        }
        if ($offer['year4'] === 0) {
            $years = 3;
        }
        return $years;
    }
}
