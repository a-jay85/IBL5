<?php

declare(strict_types=1);

namespace JsbParser;

/**
 * JSB writes an apostrophe in a player name as a double quote in the award
 * text it emits (backlog#1828). No IBL player name contains a double quote,
 * so every ibl_awards writer maps it back to an apostrophe before storing.
 * Leaders.htm can drop the apostrophe instead, so names are compared without one.
 * The column collation already ignores case, accents and trailing spaces.
 * HTML entities are left as they are; LeadersHtmParser keeps its no-decode contract.
 */
final class PlayerNameNormalizer
{
    /**
     * SQL for the match key of a name column, one constant per column so PHPStan can see that no
     * runtime value enters the query. The awards pid backfill migration repeats the expression.
     */
    public const NAME_KEY_SQL = "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(name, '\'', ''), '\"', ''), '’', ''), '‘', ''), '`', '')";
    public const PLAYER_NAME_KEY_SQL = "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(p.name, '\'', ''), '\"', ''), '’', ''), '‘', ''), '`', '')";
    public const SNAPSHOT_NAME_KEY_SQL = "REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(s.name, '\'', ''), '\"', ''), '’', ''), '‘', ''), '`', '')";

    /** ibl_plr.name and ibl_awards.name hold 32 characters; .plr cuts names there too. */
    private const MAX_LENGTH = 32;

    public static function normalize(string $name): string
    {
        return rtrim(mb_substr(trim(str_replace(['"', '’', '‘', '`'], "'", $name)), 0, self::MAX_LENGTH));
    }

    /** The name without apostrophes. Compare it with the *_KEY_SQL constants. */
    public static function matchKey(string $name): string
    {
        return str_replace("'", '', self::normalize($name));
    }
}
