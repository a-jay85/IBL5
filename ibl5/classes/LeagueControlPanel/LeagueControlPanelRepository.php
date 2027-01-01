<?php

declare(strict_types=1);

namespace LeagueControlPanel;

use JsbParser\PlayerNameNormalizer;
use JsbParser\Repositories\AwaRepository;
use League\League;
use League\LeagueContext;
use LeagueControlPanel\Contracts\LeagueControlPanelRepositoryInterface;
use Settings\SettingName;
use Trading\BuyoutLedgerRepository;

/**
 * @see LeagueControlPanelRepositoryInterface
 */
class LeagueControlPanelRepository extends \Database\BaseMysqliRepository implements LeagueControlPanelRepositoryInterface
{
    private string $league;
    private AwaRepository $awaRepository;

    public function __construct(
        \mysqli $db,
        ?LeagueContext $leagueContext = null,
        ?AwaRepository $awaRepository = null
    ) {
        parent::__construct($db, $leagueContext);
        $this->league = $leagueContext !== null ? $leagueContext->getCurrentLeague() : LeagueContext::LEAGUE_IBL;
        $this->awaRepository = $awaRepository ?? new AwaRepository($db, $leagueContext);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::getSetting()
     */
    public function getSetting(string $name): ?string
    {
        $row = $this->fetchOne(
            "SELECT setting_value FROM `ibl_settings` WHERE setting_key = ? AND league = ?",
            "ss",
            $name,
            $this->league
        );

        if ($row === null) {
            return null;
        }

        /** @var string */
        return $row['setting_value'];
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::getBulkSettings()
     */
    public function getBulkSettings(array $names): array
    {
        $rows = $this->fetchAllInList(
            "SELECT setting_key, setting_value FROM `ibl_settings` WHERE league = ? AND setting_key IN ({IN})",
            's',
            $names,
            's',
            $this->league
        );

        $settings = [];
        foreach ($rows as $row) {
            /** @var string $name */
            $name = $row['setting_key'];
            /** @var string $value */
            $value = $row['setting_value'];
            $settings[$name] = $value;
        }

        return $settings;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::getSimLengthInDays()
     */
    public function getSimLengthInDays(): int
    {
        $value = $this->getSetting('Sim Length in Days');

        return $value !== null ? (int) $value : 3;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::updateSetting()
     */
    public function updateSetting(string $name, string $value): bool
    {
        $this->execute(
            "UPDATE `ibl_settings` SET setting_value = ? WHERE setting_key = ? AND league = ?",
            "sss",
            $value,
            $name,
            $this->league
        );

        \Season\SharedSeason::reset();
        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setSeasonPhase()
     */
    public function setSeasonPhase(string $phase): bool
    {
        $this->transactional(function () use ($phase): void {
            $this->execute(
                "UPDATE `ibl_settings` SET setting_value = ? WHERE setting_key = 'Current Season Phase' AND league = ?",
                "ss",
                $phase,
                $this->league
            );

            if ($phase === 'Preseason' || $phase === 'HEAT') {
                $this->execute(
                    "UPDATE `ibl_settings` SET setting_value = 'Off' WHERE setting_key = 'Show Draft Link' AND league = ?",
                    "s",
                    $this->league
                );
            }

            if ($phase === 'Free Agency' && $this->league === LeagueContext::LEAGUE_IBL) {
                $this->writePreFreeAgencySnapshot();
            }
        });

        \Season\SharedSeason::reset();
        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::advanceSeason()
     */
    public function advanceSeason(int $endingYear, string $phase): void
    {
        $this->transactional(function () use ($endingYear, $phase): void {
            $this->updateSetting(SettingName::CurrentSeasonEndingYear->value, (string) $endingYear);
            $this->setSeasonPhase($phase);
        });
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::runInTransaction()
     */
    public function runInTransaction(callable $work): mixed
    {
        return $this->transactional($work);
    }

    /**
     * Copy every player's roster and contract into ibl_plr_snapshots as the pre-FA phase.
     * The offseason JSB export reads it for previousTeamIndex. The first copy of each player in a
     * season wins. The copy is one statement: a row that already exists for (pid, season_year,
     * snapshot_phase) stays as it is, so two admin submits at once cannot fail on the unique key.
     */
    private function writePreFreeAgencySnapshot(): void
    {
        $seasonYear = filter_var($this->getSetting('Current Season Ending Year'), FILTER_VALIDATE_INT);
        if ($seasonYear === false) {
            throw new \RuntimeException('Current Season Ending Year setting not found; pre-FA snapshot not written');
        }
        $phase = \PlrParser\PlrOffseasonContractPolicy::PRE_FA_SNAPSHOT_PHASE;

        $this->execute(
            "INSERT INTO `ibl_plr_snapshots` (pid, name, season_year, snapshot_phase, source_archive, ordinal, teamid,"
            . " exp, bird, cy, cyt, salary_yr1, salary_yr2, salary_yr3, salary_yr4, salary_yr5, salary_yr6,"
            . " draftround, draftpickno, fa_signing_flag)"
            . " SELECT pid, name, ?, ?, ?, COALESCE(ordinal, 0), COALESCE(teamid, 0), exp, bird, cy, cyt, salary_yr1, salary_yr2,"
            . " salary_yr3, salary_yr4, salary_yr5, salary_yr6, draftround, draftpickno, fa_signing_flag"
            . " FROM `ibl_plr` WHERE pid <> 0"
            . " ON DUPLICATE KEY UPDATE `ibl_plr_snapshots`.pid = `ibl_plr_snapshots`.pid",
            "iss",
            $seasonYear,
            $phase,
            $phase
        );
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setSimLengthInDays()
     */
    public function setSimLengthInDays(int $days): bool
    {
        $this->execute(
            "UPDATE `ibl_settings` SET setting_value = ? WHERE setting_key = 'Sim Length in Days' AND league = ?",
            "is",
            $days,
            $this->league
        );

        \Season\SharedSeason::reset();
        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setShowDraftLink()
     */
    public function setShowDraftLink(string $value): bool
    {
        $this->execute(
            "UPDATE `ibl_settings` SET setting_value = ? WHERE setting_key = 'Show Draft Link' AND league = ?",
            "ss",
            $value,
            $this->league
        );

        \Season\SharedSeason::reset();
        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::resetAllStarVoting()
     */
    public function resetAllStarVoting(): bool
    {
        $this->transactional(function (): void {
            $this->execute(
                "UPDATE `ibl_votes_ASG` SET east_f1 = NULL, east_f2 = NULL, east_f3 = NULL, east_f4 = NULL,
                    west_f1 = NULL, west_f2 = NULL, west_f3 = NULL, west_f4 = NULL,
                    east_b1 = NULL, east_b2 = NULL, east_b3 = NULL, east_b4 = NULL,
                    west_b1 = NULL, west_b2 = NULL, west_b3 = NULL, west_b4 = NULL"
            );

            $this->execute(
                "UPDATE `ibl_settings` SET setting_value = 'Yes' WHERE setting_key = 'ASG Voting' AND league = 'ibl'"
            );

            $this->execute(
                "UPDATE `ibl_team_info` SET asg_vote = 'No Vote'"
            );
        });

        \Season\SharedSeason::reset();
        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::resetEndOfYearVoting()
     */
    public function resetEndOfYearVoting(): bool
    {
        $this->transactional(function (): void {
            $this->execute(
                "UPDATE `ibl_votes_EOY` SET mvp_1 = NULL, mvp_2 = NULL, mvp_3 = NULL,
                    six_1 = NULL, six_2 = NULL, six_3 = NULL,
                    roy_1 = NULL, roy_2 = NULL, roy_3 = NULL,
                    gm_1 = NULL, gm_2 = NULL, gm_3 = NULL"
            );

            $this->execute(
                "UPDATE `ibl_settings` SET setting_value = 'Yes' WHERE setting_key = 'EOY Voting' AND league = 'ibl'"
            );

            $this->execute(
                "UPDATE `ibl_team_info` SET eoy_vote = 'No Vote'"
            );
        });

        \Season\SharedSeason::reset();
        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setWaiversToFreeAgents()
     */
    public function setWaiversToFreeAgents(): bool
    {
        $this->execute(
            "UPDATE `ibl_plr` SET teamid = " . League::FREE_AGENTS_TEAMID . ", bird = 0, dc_teamid = NULL"
            . " WHERE retired <> 1 AND ordinal > " . \League\JsbConstants::WAIVERS_ORDINAL
        );

        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setFreeAgencyFactorsForPfw()
     */
    public function setFreeAgencyFactorsForPfw(): bool
    {
        $this->execute(
            "UPDATE `ibl_team_info` info JOIN `ibl_standings` s ON s.teamid = info.teamid SET contract_wins = s.wins, contract_losses = s.losses"
        );

        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setAllowTrades()
     */
    public function setAllowTrades(string $value): bool
    {
        return $this->updateSetting('Allow Trades', $value);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setAllowWaivers()
     */
    public function setAllowWaivers(string $value): bool
    {
        return $this->updateSetting('Allow Waiver Moves', $value);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setFreeAgencyNotifications()
     */
    public function setFreeAgencyNotifications(string $value): bool
    {
        return $this->updateSetting('Free Agency Notifications', $value);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::setSimRecapPosting()
     */
    public function setSimRecapPosting(string $value): bool
    {
        return $this->updateSetting(\SimRecap\PostingSwitch::SETTING_KEY, $value);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::activateTriviaMode()
     */
    public function activateTriviaMode(): bool
    {
        return $this->updateSetting('Trivia Mode', 'On');
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::deactivateTriviaMode()
     */
    public function deactivateTriviaMode(): bool
    {
        return $this->updateSetting('Trivia Mode', 'Off');
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::resetAllContractExtensions()
     */
    public function resetAllContractExtensions(): bool
    {
        $this->transactional(function (): void {
            $this->execute("UPDATE `ibl_team_info` SET used_extension_this_season = 0");
        });

        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::resetAllMlesAndLles()
     */
    public function resetAllMlesAndLles(): bool
    {
        $this->transactional(function (): void {
            $this->execute("UPDATE `ibl_team_info` SET has_mle = 1, has_lle = 1");
        });

        return true;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::deleteDraftPlaceholders()
     */
    public function deleteDraftPlaceholders(): int
    {
        $draftPidStart = 90000;

        return $this->execute("DELETE FROM `ibl_plr` WHERE pid >= ?", "i", $draftPidStart);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::upsertAward()
     */
    public function upsertAward(int $year, string $award, string $name, ?int $pid = null): int
    {
        return $this->awaRepository->upsertAward($year, $award, $name, $pid);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::findAwardPids()
     */
    public function findAwardPids(int $year, string $name, string $team = ''): array
    {
        return $this->awaRepository->findAwardPids($year, $name, $team);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::awardHasNoPid()
     */
    public function awardHasNoPid(int $year, string $award, string $name): bool
    {
        return $this->awaRepository->awardHasNoPid($year, $award, $name);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::renameAward()
     */
    public function renameAward(int $year, string $award, string $oldName, string $newName, ?int $pid = null): int
    {
        // IGNORE: the new spelling may already be saved for this award, and the unique key would reject the rename.
        $sql = "UPDATE IGNORE `ibl_awards` SET name = ? WHERE year = ? AND award = ? AND name = ?";

        return $pid === null
            ? $this->execute($sql, 'siss', $newName, $year, $award, $oldName)
            : $this->execute($sql . " AND pid_key IN (0, ?)", 'sissi', $newName, $year, $award, $oldName, $pid);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::findHeldAwards()
     */
    public function findHeldAwards(int $year, array $awards, string $name, ?int $pid = null): array
    {
        // BINARY: the column ignores letter case, so a plain match could return the right spelling's row.
        $sql = "SELECT award FROM `ibl_awards` WHERE year = ? AND BINARY name = ?";
        /** @var list<array{award: string}> $rows */
        $rows = $pid === null
            ? $this->fetchAll($sql, 'is', $year, $name)
            : $this->fetchAll($sql . " AND pid_key IN (0, ?)", 'isi', $year, $name, $pid);
        return array_values(array_intersect($awards, array_column($rows, 'award')));
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::deleteAward()
     */
    public function deleteAward(int $year, string $award, string $name, ?int $pid = null): int
    {
        // BINARY: the column ignores letter case, so a plain match could delete the right spelling's row.
        $sql = "DELETE FROM `ibl_awards` WHERE year = ? AND award = ? AND BINARY name = ?";

        return $pid === null
            ? $this->execute($sql, 'iss', $year, $award, $name)
            : $this->execute($sql . " AND pid_key IN (0, ?)", 'issi', $year, $award, $name, $pid);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::leaderSpotIsFilled()
     */
    public function leaderSpotIsFilled(int $year, string $award): bool
    {
        return $this->awaRepository->leaderSpotIsFilled($year, $award);
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::findPlayerName()
     */
    public function findPlayerName(string $jsbName, ?int $pid = null): ?string
    {
        if ($pid !== null) {
            /** @var array{name: string}|null $player */
            $player = $this->fetchOne("SELECT name FROM `ibl_plr` WHERE pid = ?", 'i', $pid);
            if ($player !== null) {
                return $player['name'];
            }
        }
        $jsbName = PlayerNameNormalizer::normalize($jsbName);
        /** @var list<array{name: string}> $rows */
        $rows = $this->fetchAll(
            "SELECT DISTINCT name FROM `ibl_plr` WHERE " . PlayerNameNormalizer::NAME_KEY_SQL . " = ?",
            's',
            PlayerNameNormalizer::matchKey($jsbName),
        );
        $names = array_column($rows, 'name');
        if (in_array($jsbName, $names, true)) {
            return $jsbName;
        }
        return count($names) === 1 ? $names[0] : null;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::upsertGmAward()
     */
    public function upsertGmAward(int $year, string $name): int
    {
        return $this->execute(
            "INSERT INTO `ibl_gm_awards` (year, award, name)
            VALUES (?, 'GM of the Year', ?)
            ON DUPLICATE KEY UPDATE name = VALUES(name)",
            'is',
            $year,
            $name
        );
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::deleteOutdatedBuyoutsAndCash()
     */
    public function deleteOutdatedBuyoutsAndCash(): int
    {
        $cashRepo = new BuyoutLedgerRepository($this->db);
        return $cashRepo->deleteExpiredCashConsiderations();
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::hasFinalsMvp()
     */
    public function hasFinalsMvp(int $year): bool
    {
        $row = $this->fetchOne(
            "SELECT table_id FROM `ibl_awards` WHERE year = ? AND award = 'IBL Finals MVP' LIMIT 1",
            'i',
            $year
        );

        return $row !== null;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::hasGeneratedAwardsForYear()
     */
    public function hasGeneratedAwardsForYear(int $year): bool
    {
        $row = $this->fetchOne(
            "SELECT table_id FROM `ibl_awards` WHERE year = ? AND award = 'Most Valuable Player (1st)' LIMIT 1",
            'i',
            $year
        );
        return $row !== null;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::getEoyVotesCastCount()
     */
    public function getEoyVotesCastCount(): int
    {
        /** @var array{cnt: int}|null $row */
        $row = $this->fetchOne(
            "SELECT COUNT(*) AS cnt FROM `ibl_team_info` WHERE eoy_vote != 'No Vote' AND teamid BETWEEN 1 AND " . League::MAX_REAL_TEAMID,
            ""
        );
        return $row !== null ? $row['cnt'] : 0;
    }

    /**
     * @see LeagueControlPanelRepositoryInterface::getActivePlayerNames()
     */
    public function getActivePlayerNames(): array
    {
        /** @var list<array{name: string}> $rows */
        $rows = $this->fetchAll(
            "SELECT name FROM `ibl_plr` WHERE retired = 0 ORDER BY name ASC, pid ASC",
            ""
        );
        return array_map(static fn (array $row): string => $row['name'], $rows);
    }
}
