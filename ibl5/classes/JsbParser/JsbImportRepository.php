<?php

declare(strict_types=1);

namespace JsbParser;

use JsbParser\Contracts\JsbImportRepositoryInterface;
use League\LeagueContext;

/**
 * Facade that delegates to per-entity collaborator repositories.
 *
 * Preserves the JsbImportRepositoryInterface public contract while routing
 * each method to the appropriate single-responsibility repository.
 */
class JsbImportRepository extends \Database\BaseMysqliRepository implements JsbImportRepositoryInterface
{
    private Repositories\TrnRepository $trn;
    private Repositories\HisRepository $his;
    private Repositories\AswRepository $asw;
    private Repositories\AwaRepository $awa;
    private Repositories\RcbRepository $rcb;
    private Repositories\PlbRepository $plb;
    private Repositories\DraRepository $dra;
    private Repositories\RetRepository $ret;
    private Repositories\HofRepository $hof;
    private Repositories\JsbLookupRepository $lookup;

    public function __construct(\mysqli $db, ?LeagueContext $leagueContext = null)
    {
        parent::__construct($db, $leagueContext);
        $this->trn    = new Repositories\TrnRepository($db, $leagueContext);
        $this->his    = new Repositories\HisRepository($db, $leagueContext);
        $this->asw    = new Repositories\AswRepository($db, $leagueContext);
        $this->awa    = new Repositories\AwaRepository($db, $leagueContext);
        $this->rcb    = new Repositories\RcbRepository($db, $leagueContext);
        $this->plb    = new Repositories\PlbRepository($db, $leagueContext);
        $this->dra    = new Repositories\DraRepository($db, $leagueContext);
        $this->ret    = new Repositories\RetRepository($db, $leagueContext);
        $this->hof    = new Repositories\HofRepository($db, $leagueContext);
        $this->lookup = new Repositories\JsbLookupRepository($db, $leagueContext);
    }

    public function upsertTransaction(array $record): int
    {
        return $this->trn->upsertTransaction($record);
    }

    public function upsertHistoryRecord(array $record): int
    {
        return $this->his->upsertHistoryRecord($record);
    }

    public function upsertAllStarRoster(array $record): int
    {
        return $this->asw->upsertAllStarRoster($record);
    }

    public function upsertAllStarScore(array $record): int
    {
        return $this->asw->upsertAllStarScore($record);
    }

    public function findOtherSeasonWithIdenticalRosters(int $seasonYear, array $rosters): ?int
    {
        return $this->asw->findOtherSeasonWithIdenticalRosters($seasonYear, $rosters);
    }

    public function findAllStarConference(int $pid, int $seasonYear): ?string
    {
        return $this->asw->findAllStarConference($pid, $seasonYear);
    }

    public function insertAwardUnlessFamilyExists(int $year, string $award, string $name, string $siblingAward, ?int $pid = null, bool $nameIsShared = false): int
    {
        return $this->asw->insertAwardUnlessFamilyExists($year, $award, $name, $siblingAward, $pid, $nameIsShared);
    }

    public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int
    {
        return $this->awa->upsertAward($year, $award, $name, $pid);
    }

    public function resolveTeamIdByName(string $teamName): ?int
    {
        return $this->lookup->resolveTeamIdByName($teamName);
    }

    public function replaceRcbAlltimeRecords(array $records): int
    {
        return $this->rcb->replaceRcbAlltimeRecords($records);
    }

    public function replaceRcbSeasonRecords(int $seasonYear, array $records): int
    {
        return $this->rcb->replaceRcbSeasonRecords($seasonYear, $records);
    }

    public function fetchMaxTradeGroupId(): int
    {
        return $this->trn->fetchMaxTradeGroupId();
    }

    public function getPlayerName(int $pid): ?string
    {
        return $this->lookup->getPlayerName($pid);
    }

    public function upsertPlbSnapshot(array $record): int
    {
        return $this->plb->upsertPlbSnapshot($record);
    }

    public function upsertDraftResult(array $record): int
    {
        return $this->dra->upsertDraftResult($record);
    }

    public function upsertRetiredPlayer(array $record): int
    {
        return $this->ret->upsertRetiredPlayer($record);
    }

    public function markPlayerRetired(int $pid): int
    {
        return $this->ret->markPlayerRetired($pid);
    }

    /**
     * @see JsbImportRepositoryInterface::getRetiredPlayersForYear()
     */
    public function getRetiredPlayersForYear(int $retirementYear): array
    {
        return $this->ret->getRetiredPlayersForYear($retirementYear);
    }

    /**
     * @see JsbImportRepositoryInterface::removeRetiredPlayer()
     */
    public function removeRetiredPlayer(int $jsbPid, int $retirementYear): int
    {
        return $this->ret->removeRetiredPlayer($jsbPid, $retirementYear);
    }

    public function upsertHofInductee(array $record): int
    {
        return $this->hof->upsertHofInductee($record);
    }

    public function hasChampionForSeason(int $seasonYear): bool
    {
        return $this->his->hasChampionForSeason($seasonYear);
    }

    /**
     * @see JsbImportRepositoryInterface::hasRetiredPlayersForYear()
     */
    public function hasRetiredPlayersForYear(int $retirementYear): bool
    {
        return $this->ret->hasRetiredPlayersForYear($retirementYear);
    }

    /**
     * @see JsbImportRepositoryInterface::hasDraftResultsForYear()
     */
    public function hasDraftResultsForYear(int $draftYear): bool
    {
        return $this->dra->hasDraftResultsForYear($draftYear);
    }

    /**
     * @see JsbImportRepositoryInterface::hasHofInducteesForYear()
     */
    public function hasHofInducteesForYear(int $inductionYear): bool
    {
        return $this->hof->hasHofInducteesForYear($inductionYear);
    }

    /**
     * @see JsbImportRepositoryInterface::hasStatLeaderAwardsForYear()
     */
    public function hasStatLeaderAwardsForYear(int $year): bool
    {
        return $this->awa->hasStatLeaderAwardsForYear($year);
    }

    /**
     * @see JsbImportRepositoryInterface::leaderSpotIsFilled()
     */
    public function leaderSpotIsFilled(int $year, string $award): bool
    {
        return $this->awa->leaderSpotIsFilled($year, $award);
    }

    /**
     * @see JsbImportRepositoryInterface::leaderSpotHasPlayer()
     */
    public function leaderSpotHasPlayer(int $year, string $award, string $fullName, string $carName, ?int $pid): bool
    {
        return $this->awa->leaderSpotHasPlayer($year, $award, $fullName, $carName, $pid);
    }

    /**
     * @see JsbImportRepositoryInterface::claimLeaderSpot()
     */
    public function claimLeaderSpot(int $year, string $award, string $fullName, string $carName, int $pid): bool
    {
        return $this->awa->claimLeaderSpot($year, $award, $fullName, $carName, $pid);
    }

    /**
     * @see JsbImportRepositoryInterface::hasStatLeaderAwardsWithoutPid()
     */
    public function hasStatLeaderAwardsWithoutPid(int $year): bool
    {
        return $this->awa->hasStatLeaderAwardsWithoutPid($year);
    }
}
