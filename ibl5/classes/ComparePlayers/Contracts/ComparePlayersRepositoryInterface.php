<?php

declare(strict_types=1);

namespace ComparePlayers\Contracts;

/**
 * ComparePlayersRepositoryInterface - Contract for player comparison data access
 *
 * Defines database operations for retrieving player data for comparison purposes.
 * All methods use prepared statements to prevent SQL injection.
 * Handles both modern (prepared statements) and legacy (sql_*) database interfaces.
 *
 * @phpstan-import-type PlayerRow from \Repositories\Contracts\PlayerLookupRepositoryInterface
 * @phpstan-type ListedPlayerRow array{pid: int, name: string, retired: int, age: int|null, name_count: int}
 */
interface ComparePlayersRepositoryInterface
{
    /**
     * Get all active player names for autocomplete
     * 
     * Retrieves a simple array of all player names where ordinal != 0 (active roster).
     * Used to populate the JavaScript autocomplete dropdown.
     * Results are ordered alphabetically by player name.
     * 
     * @return array<int, string> Array of player names
     *     - Index: numeric (0, 1, 2, ...)
     *     - Value: player name (e.g., "Michael Jordan")
     * 
     * IMPORTANT BEHAVIORS:
     *  - Only includes players with ordinal != 0 (excludes free agents)
     *  - Returns empty array if no players found
     *  - Names returned as-is from database (may contain special characters)
     *  - Sorted alphabetically (ASC)
     *  - NEVER throws exceptions
     * 
     * Examples:
     *  $names = $repo->getAllPlayerNames();
     *  // Returns ['Allen Iverson', 'Kobe Bryant', 'Tim Duncan', ...]
     *  
     *  // Used in JavaScript autocomplete:
     *  var availableTags = ["Allen Iverson", "Kobe Bryant", ...];
     */
    public function getAllPlayerNames(): array;

    /**
     * Get complete player data by exact name match
     * 
     * Retrieves all columns from `ibl_plr` for a single player, with the car_* values listed below replaced by totals from `ibl_hist`.
     * Matches the whole name, case-insensitive (`ibl_plr.name` uses utf8mb4_unicode_ci).
     * When several players share a name, returns the active one (retired = 0).
     * If that leaves a tie, the highest pid wins.
     * Returns a single row or null if player not found.
     * 
     * @param string $playerName Exact player name to search for
     * @return PlayerRow|null Complete player row or null if not found
     * 
     * RETURNED FIELDS (selection of key fields):
     *  Basic Info:
     *   - pid: Player ID (int)
     *   - name: Player name (string)
     *   - pos: Position (string: PG/SG/SF/PF/C)
     *   - age: Current age (int)
     *   - teamname: Current team name from ibl_team_info (string, null when no team row joins)
     * 
     *  Current Ratings (r_* prefix):
     *   - r_fga, r_fgp: 2-point attempt/percentage ratings (int)
     *   - r_fta, r_ftp: Free throw attempt/percentage ratings (int)
     *   - r_3ga, r_3gp: 3-point attempt/percentage ratings (int)
     *   - r_orb, r_drb: Rebound ratings (int)
     *   - r_ast, r_stl, r_to, r_blk, r_foul: Other stat ratings (int)
     * 
     *  Skill Ratings:
     *   - oo, do, po, to: Offense ratings (int)
     *   - od, dd, pd, td: Defense ratings (int)
     * 
     *  Current Season Stats (stats_* prefix):
     *   - stats_gm, stats_gs: Games played/started (int)
     *   - stats_min: Total minutes (int)
     *   - stats_fgm, stats_fga: Field goals made/attempted (int)
     *   - stats_ftm, stats_fta: Free throws made/attempted (int)
     *   - stats_3gm, stats_3ga: 3-pointers made/attempted (int)
     *   - stats_orb, stats_drb: Offensive/defensive rebounds (int)
     *   - stats_ast, stats_stl, stats_tvr, stats_blk, stats_pf: Other stats (int)
     * 
     *  Career Stats (car_* prefix, summed from seasons in `ibl_hist` before Current Season Ending Year, 0 when the player has none).
     *  Seasons with only HEAT or training-camp games do not count. In the Olympics these are the stored `car_*` values:
     *   - car_gm: Career games (int)
     *   - car_min: Career minutes (int)
     *   - car_fgm, car_fga: Career field goals (int)
     *   - car_ftm, car_fta: Career free throws (int)
     *   - car_3gm, car_3ga: Career 3-pointers (int)
     *   - car_orb, car_drb, car_reb: Career rebounds (int)
     *   - car_ast, car_stl, car_tvr, car_blk, car_pf: Career stats (int)
     *   - car_pts: Career points (int)
     * 
     * IMPORTANT BEHAVIORS:
     *  - Uses prepared statements (SQL injection safe)
     *  - Whole-name match, case-insensitive (no partial matches)
     *  - Shared names resolve by ORDER BY retired ASC, pid DESC
     *  - Returns ALL columns from `ibl_plr`; the 17 stored car_* values above are replaced.
     *    The stored `car_playoff_min` and `car_preseason_min` still come through unchanged
     *  - Returns null if player name doesn't exist
     *  - LIMIT 1 ensures single row returned
     *  - Throws \RuntimeException when the Current Season Ending Year setting is missing or is not a four-digit year
     * 
     * SECURITY:
     *  - Player name is parameterized (prevents SQL injection)
     *  - Uses prepared statements in modern DB
     *  - Uses DatabaseService::escapeString() in legacy DB
     * 
     * Examples:
     *  $player = $repo->getPlayerByName('Michael Jordan');
     *  // Returns ['pid' => 123, 'name' => 'Michael Jordan', 'pos' => 'SG', ...]
     *  
     *  $player = $repo->getPlayerByName('NonExistent Player');
     *  // Returns null
     *  
     *  $player = $repo->getPlayerByName("O'Neal"); // Handles apostrophes safely
     *  // Returns player data (no SQL injection)
     */
    public function getPlayerByName(string $playerName): ?array;

    /**
     * List every player offered in the Compare Players form.
     *
     * Leaves out rows with ordinal 0 and the "(no starter)" placeholder. Ordered by name, then pid.
     * `name_count` is how many `ibl_plr` rows hold this name, unlisted rows included. It compares
     * names the way getPlayerByName() does (utf8mb4_unicode_ci), so a count above 1 means the
     * plain name cannot say which player is meant.
     *
     * @return list<ListedPlayerRow>
     */
    public function getListedPlayers(): array;

    /**
     * Get complete player data by pid. Same columns and career totals as getPlayerByName().
     *
     * @return PlayerRow|null Null when no row has this pid
     */
    public function getPlayerByPid(int $pid): ?array;
}
