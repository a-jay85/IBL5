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
 * The approve button, the class upload, the updater's college fill and the rookie export all
 * read the rule from here. Names are compared after a cut to MAX_LENGTH characters.
 */
final class ProspectName
{
    /** Characters ibl_plr.name holds (varchar(32)). */
    public const MAX_LENGTH = 32;

    /** ibl_draft_class has no year. Its rows belong to the newest draft that has a pick. */
    public const NEWEST_DRAFT_YEAR_SQL = "(SELECT MAX(`year`) FROM `ibl_draft` WHERE `player` <> '')";

    /**
     * SELECT of each shared name, one row per (y, nm). The class year is the bound `?` (int).
     * The GROUP BY makes MariaDB materialize it, so an UPDATE of a counted table may join it.
     */
    public const SHARED_NAMES_FOR_CLASS_YEAR_SQL = self::SHARED_HEAD . '?' . self::SHARED_TAIL;

    /** The same SELECT with no bound value. The class year is NEWEST_DRAFT_YEAR_SQL. */
    public const SHARED_NAMES_SQL = self::SHARED_HEAD . self::NEWEST_DRAFT_YEAR_SQL . self::SHARED_TAIL;

    private const SHARED_HEAD = <<<'SQL'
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
        SQL . ' ';

    private const SHARED_TAIL = <<<'SQL'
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
