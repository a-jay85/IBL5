<?php

declare(strict_types=1);

namespace Draft;

use Draft\Contracts\DraftRepositoryInterface;
use Repositories\Contracts\TeamIdentityRepositoryInterface;

/**
 * @see DraftRepositoryInterface
 *
 * @phpstan-import-type DraftClassPlayerRow from DraftRepositoryInterface
 * @phpstan-import-type DraftPickRow from DraftRepositoryInterface
 */
class DraftRepository extends \Database\BaseMysqliRepository implements DraftRepositoryInterface
{
    protected function rewriteTableNames(string $query): string
    {
        // backlog#2688: The draft is IBL-only.
        // Never rewrite these queries to Olympics tables.
        return $query;
    }

    private TeamIdentityRepositoryInterface $commonRepository;

    // Constants for player name matching
    const IBL_PLR_NAME_MAX_LENGTH = 32;  // Matches varchar(32) in ibl_plr.name
    public const DRAFT_PID_START = 90000;  // First pid the site assigns to a new player
    const PARTIAL_NAME_MATCH_LENGTH = 30;  // For LIKE queries with diacritical differences

    public function __construct(\mysqli $db, TeamIdentityRepositoryInterface $commonRepository)
    {
        parent::__construct($db);
        $this->commonRepository = $commonRepository;
    }

    /**
     * @see DraftRepositoryInterface::getCurrentDraftSelection()
     */
    public function getCurrentDraftSelection(int $draftYear, int $draftRound, int $draftPick): ?string
    {
        /** @var array{player: string}|null $row */
        $row = $this->fetchOne(
            "SELECT `player` FROM `ibl_draft` WHERE `year` = ? AND `round` = ? AND `pick` = ?",
            "iii",
            $draftYear,
            $draftRound,
            $draftPick
        );

        return $row !== null ? $row['player'] : null;
    }

    /**
     * @see DraftRepositoryInterface::updateDraftTable()
     */
    public function updateDraftTable(string $playerName, string $date, int $draftYear, int $draftRound, int $draftPick): bool
    {
        $affected = $this->execute(
            "UPDATE `ibl_draft` SET `player` = ?, `date` = ? WHERE `year` = ? AND `round` = ? AND `pick` = ? AND `player` = ''",
            "ssiii",
            $playerName,
            $date,
            $draftYear,
            $draftRound,
            $draftPick
        );
        
        return $affected > 0;
    }

    /**
     * @see DraftRepositoryInterface::updateRookieTable()
     */
    public function updateRookieTable(string $playerName, string $teamName): bool
    {
        $affected = $this->execute(
            "UPDATE `ibl_draft_class` SET `team` = ?, `drafted` = '1' WHERE `name` = ?",
            "ss",
            $teamName,
            $playerName
        );
        
        return $affected > 0;
    }

    private function getNextAvailablePid(): int
    {
        $draftPidStart = self::DRAFT_PID_START;

        /** @var array{max_pid: int|null}|null $row */
        $row = $this->fetchOne(
            "SELECT MAX(pid) as max_pid FROM `ibl_plr` WHERE pid >= ?",
            "i",
            $draftPidStart
        );

        if ($row !== null && array_key_exists('max_pid', $row)) {
            $maxPid = $row['max_pid'];
            if ($maxPid !== null && $maxPid >= $draftPidStart) {
                return $maxPid + 1;
            }
        }

        return $draftPidStart; // Start at 90000 if no draft PIDs exist yet
    }

    /**
     * @see DraftRepositoryInterface::createPlayerFromDraftClass()
     */
    public function createPlayerFromDraftClass(string $playerName, string $teamName, int $draftYear, int $draftRound, int $draftPick): bool
    {
        $teamId = $this->commonRepository->getTidFromTeamname($teamName);
        if ($teamId === null) {
            return false;
        }

        /** @var DraftClassPlayerRow|null $draftClassPlayer */
        $draftClassPlayer = $this->fetchOne(
            "SELECT * FROM `ibl_draft_class` WHERE name = ? LIMIT 1",
            "s",
            $playerName
        );

        if ($draftClassPlayer === null) {
            return false;
        }

        $pid = $this->getNextAvailablePid();
        $name = mb_substr($playerName, 0, self::IBL_PLR_NAME_MAX_LENGTH);
        $pos = $draftClassPlayer['pos'];
        $oo = $draftClassPlayer['oo'];
        $od = $draftClassPlayer['od'];
        $po = $draftClassPlayer['po'];
        $to = $draftClassPlayer['r_trans_off'];
        $do = $draftClassPlayer['r_drive_off'];
        $dd = $draftClassPlayer['dd'];
        $pd = $draftClassPlayer['pd'];
        $td = $draftClassPlayer['td'];

        $age = $draftClassPlayer['age'];
        $sta = $draftClassPlayer['stamina'] ?? 0;
        $talent = $draftClassPlayer['talent'];
        $skill = $draftClassPlayer['skill'];
        $intangibles = $draftClassPlayer['intangibles'];
        $college = $draftClassPlayer['college'] ?? '';

        // Insert new player into `ibl_plr`
        $affected = $this->execute(
            "INSERT INTO `ibl_plr` (
                pid, name, age, teamid, pos,
                stamina, oo, od, po, r_trans_off, r_drive_off, dd, pd, td,
                talent, skill, intangibles, college,
                dc_can_play_in_game, bird, exp, cy, cyt, retired,
                draftedby, draftedbycurrentname, draftyear, draftround, draftpickno
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                1, 0, 0, 0, 0, 0,
                ?, ?, ?, ?, ?
            )",
            "isiisiiiiiiiiiiiisssiii",
            $pid, $name, $age, $teamId, $pos,
            $sta, $oo, $od, $po, $to, $do, $dd, $pd, $td,
            $talent, $skill, $intangibles, $college,
            $teamName, $teamName, $draftYear, $draftRound, $draftPick
        );

        return $affected > 0;
    }

    /**
     * @see DraftRepositoryInterface::isPlayerAlreadyDrafted()
     */
    public function isPlayerAlreadyDrafted(string $playerName): bool
    {
        $row = $this->fetchOne(
            "SELECT drafted FROM `ibl_draft_class` WHERE name = ? LIMIT 1",
            "s",
            $playerName
        );
        
        if ($row !== null) {
            return $row['drafted'] === 1;
        }

        return false;
    }

    /**
     * @see DraftRepositoryInterface::getAllDraftClassPlayers()
     */
    public function getAllDraftClassPlayers(): array
    {
        /** @var list<DraftClassPlayerRow> */
        return $this->fetchAll(
            "SELECT dc.*, t.teamid AS team_tid, t.color1, t.color2
            FROM `ibl_draft_class` dc
            LEFT JOIN `ibl_team_info` t ON dc.team = t.team_name
            ORDER BY dc.drafted, dc.name, dc.id ASC"
        );
    }

    /**
     * @see DraftRepositoryInterface::getCurrentDraftPick()
     */
    public function getCurrentDraftPick(int $draftYear): ?array
    {
        /** @var array{team: string, teamid: int, round: int, pick: int, player: string}|null $row */
        $row = $this->fetchOne(
            "SELECT * FROM `ibl_draft` WHERE `year` = ? AND player = '' ORDER BY round ASC, pick ASC LIMIT 1",
            "i",
            $draftYear
        );

        if ($row !== null) {
            return [
                'team' => $row['team'],
                'teamid' => $row['teamid'],
                'round' => $row['round'],
                'pick' => $row['pick'],
            ];
        }

        return null;
    }

    /**
     * @see DraftRepositoryInterface::getCurrentOwnerOfDraftPick()
     */
    public function getCurrentOwnerOfDraftPick(int $draftYear, int $draftRound, int $teamIdOfDraftPickOrigin): ?string
    {
        /** @var array{ownerofpick: string}|null $result */
        $result = $this->fetchOne(
            "SELECT ownerofpick FROM `ibl_draft_picks` WHERE year = ? AND round = ? AND teampick_teamid = ? LIMIT 1",
            "iii",
            $draftYear,
            $draftRound,
            $teamIdOfDraftPickOrigin
        );

        return $result !== null ? $result['ownerofpick'] : null;
    }

    /**
     * @see DraftRepositoryInterface::getOriginTeamIdForPick()
     */
    public function getOriginTeamIdForPick(int $draftYear, int $draftRound, int $draftPick): ?int
    {
        /** @var array{teamid: int}|null $result */
        $result = $this->fetchOne(
            "SELECT teamid FROM `ibl_draft` WHERE year = ? AND round = ? AND pick = ? LIMIT 1",
            "iii",
            $draftYear,
            $draftRound,
            $draftPick
        );

        return $result !== null ? $result['teamid'] : null;
    }
}
