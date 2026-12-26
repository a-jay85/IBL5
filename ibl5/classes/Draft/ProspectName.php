<?php

declare(strict_types=1);

namespace Draft;

/**
 * A prospect's name used as a key between ibl_draft_class, ibl_draft, ibl_plr and
 * ibl_college_lookups, which share no id.
 *
 * A name is safe to use as a key only when one person holds it. This class owns that rule.
 * A name is shared in a draft year when any one of these tables holds it twice:
 * - two ibl_draft slots of that year
 * - two ibl_draft_class rows, drafted or not, when the class belongs to that year
 * - two ibl_plr rows with that draftyear
 *
 * CLASS_YEAR_SQL is the one place that says which draft year the class belongs to.
 *
 * The approve button, the class upload, the updater's college fill and the rookie export all
 * read the rule from here. Names are compared after a cut to MAX_LENGTH characters.
 */
final class ProspectName
{
    /** Characters ibl_plr.name holds (varchar(32)). */
    public const MAX_LENGTH = 32;

    /**
     * The draft year ibl_draft_class belongs to. The table has no year of its own.
     *
     * It is the newest draft with a pick when more than half of that draft's picks are names
     * in the class. That stays true after the season moves on, and after a class re-upload
     * clears the drafted marks. Before the first pick the newest draft is last year's, so its
     * picks are not in the class, and the class belongs to the season's ending year.
     *
     * NULL when neither is known, and NULL matches no draft year.
     */
    public const CLASS_YEAR_SQL = <<<'SQL'
        COALESCE(
          (SELECT picks.`year`
           FROM `ibl_draft` picks
           LEFT JOIN (SELECT DISTINCT LEFT(`name`, 32) AS nm FROM `ibl_draft_class`) prospects
             ON prospects.nm = LEFT(picks.`player`, 32)
           WHERE picks.`player` <> ''
             AND picks.`year` = (SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> '')
           GROUP BY picks.`year`
           HAVING COUNT(prospects.nm) * 2 > COUNT(*)),
          (SELECT CAST(`setting_value` AS SIGNED)
           FROM `ibl_settings`
           WHERE `setting_key` = 'Current Season Ending Year' AND `league` = 'ibl')
        )
        SQL;

    /**
     * SELECT of each shared name, one row per (y, nm). It has no bound value.
     * The GROUP BY makes MariaDB materialize it, so an UPDATE of a counted table may join it.
     */
    public const SHARED_NAMES_SQL = <<<'SQL'
        SELECT DISTINCT y, nm
        FROM (
          SELECT 'slot' AS src, `year` AS y, LEFT(`player`, 32) AS nm
          FROM `ibl_draft`
          WHERE `player` <> ''
          UNION ALL
          SELECT 'player', `draftyear`, LEFT(`name`, 32)
          FROM `ibl_plr`
          UNION ALL
          SELECT 'class',
        SQL . ' ' . self::CLASS_YEAR_SQL . <<<'SQL'
        , LEFT(`name`, 32)
          FROM `ibl_draft_class`
        ) holders
        GROUP BY src, y, nm
        HAVING COUNT(*) > 1
        SQL;

    /** Cut a name to MAX_LENGTH characters. A byte cut can split an accented letter. */
    public static function cut(string $name): string
    {
        return mb_substr($name, 0, self::MAX_LENGTH, 'UTF-8');
    }
}
