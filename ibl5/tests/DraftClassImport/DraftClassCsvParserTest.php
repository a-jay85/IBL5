<?php

declare(strict_types=1);

namespace Tests\DraftClassImport;

use DraftClassImport\DraftClassCsvParser;
use PHPUnit\Framework\TestCase;

/**
 * @covers \DraftClassImport\DraftClassCsvParser
 */
class DraftClassCsvParserTest extends TestCase
{
    private DraftClassCsvParser $parser;

    protected function setUp(): void
    {
        $this->parser = new DraftClassCsvParser();
    }

    // -------------------------------------------------------------------------
    // Helper
    // -------------------------------------------------------------------------

    /**
     * Build a single semicolon-delimited CSV row (27 fields + 5 empty trailing).
     *
     * @param array<string, string> $overrides Column name → raw string value.
     */
    private function buildSemiRow(array $overrides = []): string
    {
        $defaults = [
            'name'         => 'Test Player',
            'pos'          => 'PG',
            'age'          => '25',
            'team'         => '',
            'fga'          => '50',
            'fgp'          => '50',
            'fta'          => '50',
            'ftp'          => '50',
            'r_3ga'        => '50',
            'r_3gp'        => '50',
            'orb'          => '20',
            'drb'          => '40',
            'ast'          => '30',
            'stl'          => '20',
            'tvr'          => '60',
            'blk'          => '10',
            'oo'           => '5',
            'r_drive_off'  => '5',
            'po'           => '5',
            'r_trans_off'  => '5',
            'od'           => '5',
            'dd'           => '5',
            'pd'           => '5',
            'td'           => '5',
            'talent'       => '5',
            'skill'        => '5',
            'intangibles'  => '5',
        ];

        $columns = [
            'name', 'pos', 'age', 'team',
            'fga', 'fgp', 'fta', 'ftp', 'r_3ga', 'r_3gp',
            'orb', 'drb', 'ast', 'stl', 'tvr', 'blk', 'oo',
            'r_drive_off', 'po', 'r_trans_off',
            'od', 'dd', 'pd', 'td',
            'talent', 'skill', 'intangibles',
        ];

        $merged = array_merge($defaults, $overrides);
        $fields = array_map(
            static fn(string $col): string => '"' . $merged[$col] . '"',
            $columns
        );

        // Append 5 empty trailing fields (fields 28–32, matching the fixture).
        $fields[] = '""';
        $fields[] = '""';
        $fields[] = '""';
        $fields[] = '""';
        $fields[] = '""';

        return implode(';', $fields);
    }

    /**
     * Build a single comma-delimited CSV row (27 fields).
     *
     * @param array<string, string> $overrides
     */
    private function buildCommaRow(array $overrides = []): string
    {
        $defaults = [
            'name'         => 'Test Player',
            'pos'          => 'PG',
            'age'          => '25',
            'team'         => '',
            'fga'          => '50',
            'fgp'          => '50',
            'fta'          => '50',
            'ftp'          => '50',
            'r_3ga'        => '50',
            'r_3gp'        => '50',
            'orb'          => '20',
            'drb'          => '40',
            'ast'          => '30',
            'stl'          => '20',
            'tvr'          => '60',
            'blk'          => '10',
            'oo'           => '5',
            'r_drive_off'  => '5',
            'po'           => '5',
            'r_trans_off'  => '5',
            'od'           => '5',
            'dd'           => '5',
            'pd'           => '5',
            'td'           => '5',
            'talent'       => '5',
            'skill'        => '5',
            'intangibles'  => '5',
        ];

        $columns = [
            'name', 'pos', 'age', 'team',
            'fga', 'fgp', 'fta', 'ftp', 'r_3ga', 'r_3gp',
            'orb', 'drb', 'ast', 'stl', 'tvr', 'blk', 'oo',
            'r_drive_off', 'po', 'r_trans_off',
            'od', 'dd', 'pd', 'td',
            'talent', 'skill', 'intangibles',
        ];

        $merged = array_merge($defaults, $overrides);
        $fields = array_map(
            static fn(string $col): string => '"' . $merged[$col] . '"',
            $columns
        );

        return implode(',', $fields);
    }

    // -------------------------------------------------------------------------
    // Matrix row 1
    // -------------------------------------------------------------------------

    public function testParsesSampleFileWithSixtySevenRowsAndNoErrors(): void
    {
        $raw    = file_get_contents(__DIR__ . '/fixtures/98rookies.csv');
        $this->assertNotFalse($raw, 'Fixture file could not be read');

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors'], 'Expected zero parse errors');
        $this->assertCount(67, $result['rows']);

        // Accented names must round-trip byte-identical.
        $names = array_column($result['rows'], 'name');
        $this->assertContains('Juan Antonio Corbalán', $names);
        $this->assertContains('Greivis Vásquez', $names);
        $this->assertContains('Kevin Séraphin', $names);
    }

    // -------------------------------------------------------------------------
    // Matrix row 2: 26-field row rejected naming column count
    // -------------------------------------------------------------------------

    public function testRowWithTwentySixFieldsIsRejectedNamingTheColumnCount(): void
    {
        // Build a row with only 26 semicolon-separated fields.
        $fields = array_fill(0, 26, '"x"');
        $raw    = implode(';', $fields);

        $result = $this->parser->parse($raw);

        // Expect at least the field-count error (a "no data rows" error also fires since
        // the short row is skipped, but the field-count message is the key assertion).
        $fieldCountErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, '26') && str_contains($e, '27')
        );
        $this->assertNotSame([], $fieldCountErrors, 'Expected field-count error naming 26 columns and 27 minimum');
    }

    // -------------------------------------------------------------------------
    // Matrix row 3: exactly 27 fields accepted
    // -------------------------------------------------------------------------

    public function testRowWithExactlyTwentySevenFieldsIsAccepted(): void
    {
        // Build a row with exactly 27 properly-valued fields (no trailing empties).
        $values = array_fill(0, 27, '5');
        $values[0] = 'Test Player'; // name
        $values[1] = 'PG';         // pos
        $values[2] = '25';         // age
        $values[3] = '';           // team

        $fields = array_map(
            static fn(string $v): string => '"' . $v . '"',
            $values
        );
        $raw = implode(';', $fields);

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors']);
        $this->assertCount(1, $result['rows']);
    }

    // -------------------------------------------------------------------------
    // Matrix row 4: 32 fields with blank trailing columns accepted
    // -------------------------------------------------------------------------

    public function testRowWithThirtyTwoFieldsAndBlankTrailingColumnsIsAccepted(): void
    {
        $raw = $this->buildSemiRow(); // includes 5 blank trailing fields (32 total)

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors']);
        $this->assertCount(1, $result['rows']);
    }

    // -------------------------------------------------------------------------
    // Matrix row 5: field 40 = '1' rejected, error names field 40 and value '1'
    // (fields 28-35 are the optional offseason columns, 36 the optional college)
    // -------------------------------------------------------------------------

    public function testNonBlankFieldFortyIsRejectedNamingFieldAndValue(): void
    {
        // Build 40 fields; field 40 (1-based) = '1', rest blank.
        $fields = array_fill(0, 40, '""');
        // First 27 must be valid.
        $validRow = $this->buildSemiRow();
        $validFields = explode(';', $validRow);
        for ($i = 0; $i < 27; $i++) {
            $fields[$i] = $validFields[$i];
        }
        $fields[39] = '"1"'; // field 40 (0-indexed: 39)
        $raw = implode(';', $fields);

        $result = $this->parser->parse($raw);

        $hasFieldError = false;
        foreach ($result['errors'] as $error) {
            if (str_contains($error, 'field 40') && str_contains($error, "'1'")) {
                $hasFieldError = true;
                break;
            }
        }
        $this->assertTrue($hasFieldError, 'Expected error naming field 40 and value 1');
    }

    // -------------------------------------------------------------------------
    // Matrix row 6: invalid pos rejected naming the 1-based line number
    // -------------------------------------------------------------------------

    public function testInvalidPositionIsRejectedNamingLineNumber(): void
    {
        $raw = $this->buildSemiRow(['pos' => 'QB']);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $this->assertStringContainsString('Line 1', $result['errors'][0]);
        $this->assertStringContainsString('QB', $result['errors'][0]);
    }

    // -------------------------------------------------------------------------
    // Matrix row 7: blank pos rejected
    // -------------------------------------------------------------------------

    public function testBlankPositionIsRejected(): void
    {
        $raw = $this->buildSemiRow(['pos' => '']);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $posErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'position is blank')
        );
        $this->assertNotSame([], $posErrors, 'Expected "position is blank" error');
    }

    // -------------------------------------------------------------------------
    // Matrix row 8: 33-character ASCII name rejected
    // -------------------------------------------------------------------------

    public function testNameLongerThanThirtyTwoCharactersIsRejected(): void
    {
        $name = str_repeat('A', 33); // 33 ASCII characters
        $raw  = $this->buildSemiRow(['name' => $name]);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $nameErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'longer than 32 characters')
        );
        $this->assertNotSame([], $nameErrors, 'Expected name-too-long error');
    }

    // -------------------------------------------------------------------------
    // Matrix row 9: 32-character accented name NOT rejected (mb_strlen regression guard)
    // -------------------------------------------------------------------------

    public function testAccentedThirtyTwoCharacterNameIsAccepted(): void
    {
        // 'é' is a 2-byte UTF-8 character. mb_strlen counts 1; strlen counts 2.
        // Build a name that is exactly 32 mb characters but > 32 bytes.
        // 30 ASCII + 'éé' = 32 mb_strlen, 34 strlen.
        $name = str_repeat('A', 30) . 'éé';
        $this->assertSame(32, mb_strlen($name));
        $this->assertGreaterThan(32, strlen($name));

        $raw = $this->buildSemiRow(['name' => $name]);

        $result = $this->parser->parse($raw);

        $nameErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'longer than 32 characters')
        );
        $this->assertSame([], $nameErrors, 'Accented 32-mb_strlen name should NOT trigger length error');
        $this->assertSame([], $result['errors']);
    }

    // -------------------------------------------------------------------------
    // Matrix row 10: non-numeric rating rejected naming line number
    // -------------------------------------------------------------------------

    public function testNonNumericRatingIsRejectedNamingLineNumber(): void
    {
        $raw = $this->buildSemiRow(['fga' => 'abc']);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $this->assertStringContainsString('Line 1', $result['errors'][0]);
        // The label the league reads ('2ga'), not the DB column name ('fga') — the
        // commissioner matches the message against their export, not the schema.
        $this->assertStringContainsString('2ga', $result['errors'][0]);
        $this->assertStringNotContainsString('fga', $result['errors'][0]);
        $this->assertStringContainsString("'abc'", $result['errors'][0]);
    }

    public function testSqlSafeColumnNamesNeverReachAnErrorMessage(): void
    {
        // r_3ga / r_drive_off / r_trans_off exist only to dodge reserved words; a
        // reader would not find them anywhere in their export.
        $raw = $this->buildSemiRow([
            'r_3ga' => 'x',
            'r_drive_off' => 'y',
            'r_trans_off' => 'z',
        ]);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $joined = implode("\n", $result['errors']);
        $this->assertStringNotContainsString('r_', $joined);
        $this->assertStringContainsString('3ga', $joined);
        $this->assertStringContainsString('column do', $joined);
        $this->assertStringContainsString('column to', $joined);
    }

    // -------------------------------------------------------------------------
    // Matrix row 11: rating of 256 rejected as out of range
    // -------------------------------------------------------------------------

    public function testRatingAboveTwoHundredFiftyFiveIsRejected(): void
    {
        $raw = $this->buildSemiRow(['fga' => '256']);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $rangeErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'outside the allowed range')
                && str_contains($e, '256')
        );
        $this->assertNotSame([], $rangeErrors, 'Expected out-of-range error for 256');
    }

    // -------------------------------------------------------------------------
    // Matrix row 12: negative rating rejected
    // -------------------------------------------------------------------------

    public function testNegativeRatingIsRejected(): void
    {
        $raw = $this->buildSemiRow(['fga' => '-1']);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $rangeErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'outside the allowed range')
                && str_contains($e, '-1')
        );
        $this->assertNotSame([], $rangeErrors, 'Expected out-of-range error for -1');
    }

    // -------------------------------------------------------------------------
    // Matrix row 13: blank name rejected
    // -------------------------------------------------------------------------

    public function testBlankNameIsRejected(): void
    {
        $raw = $this->buildSemiRow(['name' => '']);

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $nameErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'player name is blank')
        );
        $this->assertNotSame([], $nameErrors, 'Expected blank-name error');
    }

    // -------------------------------------------------------------------------
    // Matrix row 14: two rows sharing a name rejected with one error naming both line numbers
    // -------------------------------------------------------------------------

    public function testDuplicateNamesAreRejectedNamingBothLineNumbers(): void
    {
        $row1 = $this->buildSemiRow(['name' => 'Same Name']);
        $row2 = $this->buildSemiRow(['name' => 'Same Name']);
        $raw  = $row1 . "\n" . $row2;

        $result = $this->parser->parse($raw);

        $dupErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'Same Name')
                && str_contains($e, '1')
                && str_contains($e, '2')
        );
        $this->assertNotSame([], $dupErrors, 'Expected duplicate-name error naming lines 1 and 2');
    }

    // -------------------------------------------------------------------------
    // Matrix row 15: Latin-1 bytes rejected with re-export message
    // -------------------------------------------------------------------------

    public function testLatinOneEncodedInputIsRejectedWithReExportMessage(): void
    {
        // Build a Latin-1 string: chr(0xE9) is 'é' in ISO-8859-1, and is an invalid lone
        // continuation byte in UTF-8, so mb_check_encoding should reject it.
        $latin1 = 'Ren' . chr(0xE9) . ' Player;PG;25;;50;50;50;50;50;50;20;40;30;20;60;10;5;5;5;5;5;5;5;5;5;5;5';

        $result = $this->parser->parse($latin1);

        $this->assertCount(1, $result['errors']);
        $this->assertStringContainsString('UTF-8', $result['errors'][0]);
        $this->assertStringContainsString('Re-export', $result['errors'][0]);
    }

    // -------------------------------------------------------------------------
    // Matrix row 16: BOM-prefixed input parses clean (BOM does not corrupt first name)
    // -------------------------------------------------------------------------

    public function testByteOrderMarkPrefixedInputIsAccepted(): void
    {
        $raw = "\xEF\xBB\xBF" . $this->buildSemiRow(['name' => 'BOM Player']);

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors']);
        $this->assertCount(1, $result['rows']);
        $this->assertSame('BOM Player', $result['rows'][0]['name']);
    }

    // -------------------------------------------------------------------------
    // Matrix row 17: comma-delimited input parses clean (delimiter auto-detect)
    // -------------------------------------------------------------------------

    public function testCommaDelimitedInputIsAccepted(): void
    {
        $raw = $this->buildCommaRow(['name' => 'Comma Player']);

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors']);
        $this->assertCount(1, $result['rows']);
        $this->assertSame('Comma Player', $result['rows'][0]['name']);
    }

    // -------------------------------------------------------------------------
    // Matrix row 18: zero data rows rejected
    // -------------------------------------------------------------------------

    public function testInputWithZeroDataRowsIsRejected(): void
    {
        // A file that is entirely blank lines has zero data rows.
        $raw = "\n\n\n";

        $result = $this->parser->parse($raw);

        $this->assertNotSame([], $result['errors']);
        $zeroErrors = array_filter(
            $result['errors'],
            static fn(string $e): bool => str_contains($e, 'no data rows')
        );
        $this->assertNotSame([], $zeroErrors, 'Expected "no data rows" error');
    }

    // -------------------------------------------------------------------------
    // Matrix row 19: validateRows() rejects stored payload with blanked position
    // -------------------------------------------------------------------------

    public function testValidateRowsRejectsStoredPayloadWithBlankedPosition(): void
    {
        // Parse a valid single-row input to get a properly typed row.
        $raw    = $this->buildSemiRow(['name' => 'Stored Player', 'pos' => 'SG']);
        $parsed = $this->parser->parse($raw);
        $this->assertSame([], $parsed['errors'], 'Pre-condition: initial parse must be clean');
        $this->assertCount(1, $parsed['rows']);

        // Blank the pos (simulating post-storage mutation or direct API write).
        $rows         = $parsed['rows'];
        $rows[0]['pos'] = '';

        $errors = $this->parser->validateRows($rows);

        $posErrors = array_filter(
            $errors,
            static fn(string $e): bool => str_contains($e, 'position is blank')
        );
        $this->assertNotSame([], $posErrors, 'validateRows() must reject a stored row with blank pos');
    }

    // -------------------------------------------------------------------------
    // Characterization tests: parse branches the original suite leaves unasserted
    // -------------------------------------------------------------------------

    public function testBlankLineStillAdvancesTheLineNumberOfTheFollowingRow(): void
    {
        $result = $this->parser->parse("\n" . $this->buildCommaRow(['pos' => 'QB']));

        $this->assertCount(1, $result['errors']);
        $this->assertStringStartsWith('Line 2:', $result['errors'][0]);
        $this->assertCount(1, $result['rows']);
    }

    public function testEqualSemicolonAndCommaCountsOnFirstLineFallBackToComma(): void
    {
        // 27 quoted fields: 26 delimiter commas and 26 semicolons inside the name -> tie.
        $result = $this->parser->parse($this->buildCommaRow(['name' => str_repeat(';', 26)]));

        $this->assertSame([], $result['errors']);
        $this->assertCount(1, $result['rows']);
        $this->assertSame(str_repeat(';', 26), $result['rows'][0]['name']);
    }

    public function testDelimiterIsDetectedFromTheFirstLineOnly(): void
    {
        // Whole input: 60 ';' vs 52 ','. First line: 0 ';' vs 26 ','.
        $raw = $this->buildCommaRow(['name' => 'First']) . "\n"
            . $this->buildCommaRow(['name' => 'Second', 'team' => str_repeat(';', 60)]);

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors']);
        $this->assertCount(2, $result['rows']);
        $this->assertSame(str_repeat(';', 60), $result['rows'][1]['team']);
    }

    public function testExtraColumnErrorNamesOnlyTheFirstNonBlankFieldAndStillCollectsTheRow(): void
    {
        $fields     = array_pad(explode(';', $this->buildSemiRow(['pos' => 'QB'])), 40, '""');
        $fields[36] = '"x"'; // field 37
        $fields[38] = '"y"'; // field 39

        $result = $this->parser->parse(implode(';', $fields));

        $this->assertCount(2, $result['errors']);
        $this->assertStringStartsWith("Line 1, field 37 contains 'x'.", $result['errors'][0]);
        $this->assertSame(
            "Line 1: 'QB' is not a valid position. Use one of: PG, SG, SF, PF, C, G, F, GF.",
            $result['errors'][1]
        );
        $this->assertStringNotContainsString('field 39', implode("\n", $result['errors']));
        $this->assertCount(1, $result['rows']);
        $this->assertSame('QB', $result['rows'][0]['pos']);
    }

    public function testShortRowIsDroppedWhileLaterRowsKeepTheirFileLineNumbers(): void
    {
        $raw = implode(';', array_fill(0, 26, '"x"')) . "\n"
            . $this->buildSemiRow(['name' => 'Keeper']) . "\n"
            . $this->buildSemiRow(['name' => 'Third', 'pos' => 'QB']);

        $result = $this->parser->parse($raw);

        $this->assertSame(
            [
                'Line 1: this row has 26 columns but the importer needs at least 27. '
                . 'Send the file to A-Jay before retrying.',
                "Line 3: 'QB' is not a valid position. Use one of: PG, SG, SF, PF, C, G, F, GF.",
            ],
            $result['errors']
        );
        $this->assertCount(2, $result['rows']);
        $this->assertSame('Keeper', $result['rows'][0]['name']);
        $this->assertSame('Third', $result['rows'][1]['name']);
    }

    public function testDuplicateNameErrorUsesFileLineNumbersNotRowPositions(): void
    {
        // Fails if checkDuplicateNames receives array_keys($rows) mapped +1 instead of file line numbers.
        $raw = implode(';', array_fill(0, 26, '"x"')) . "\n"
            . $this->buildSemiRow(['name' => 'Dup']) . "\n"
            . $this->buildSemiRow(['name' => 'Dup']);

        $result = $this->parser->parse($raw);

        $this->assertCount(2, $result['errors']);
        $this->assertSame(
            "The name 'Dup' appears on lines 2 and 3. Each player must appear once.",
            $result['errors'][1]
        );
    }

    public function testRowWithFieldErrorsIsStillReturnedInRows(): void
    {
        $result = $this->parser->parse($this->buildSemiRow(['pos' => 'QB', 'fga' => 'abc']));

        $this->assertCount(2, $result['errors']);
        $this->assertCount(1, $result['rows']);
        $this->assertSame('QB', $result['rows'][0]['pos']);
        $this->assertSame(0, $result['rows'][0]['fga']);
    }

    public function testTypedRowHasExactKeyOrderTrimmedStringsAndIntegerCasts(): void
    {
        // Key order: name,pos,team,age,fga…td,talent,skill,intangibles
        $raw = $this->buildSemiRow([
            'name'   => ' Pad Player ',
            'pos'    => ' SF ',
            'age'    => ' 31 ',
            'team'   => ' NYK ',
            'fga'    => ' 7 ',
            'talent' => ' 9 ',
        ]);

        $result = $this->parser->parse($raw);

        $expected = [
            'name' => 'Pad Player', 'pos' => 'SF', 'team' => 'NYK', 'age' => 31,
            'fga' => 7, 'fgp' => 50, 'fta' => 50, 'ftp' => 50, 'r_3ga' => 50, 'r_3gp' => 50,
            'orb' => 20, 'drb' => 40, 'ast' => 30, 'stl' => 20, 'tvr' => 60, 'blk' => 10,
            'oo' => 5, 'r_drive_off' => 5, 'po' => 5, 'r_trans_off' => 5,
            'od' => 5, 'dd' => 5, 'pd' => 5, 'td' => 5,
            'talent' => 9, 'skill' => 5, 'intangibles' => 5,
            'height_in' => null, 'weight_lb' => null, 'peak_age' => null, 'clutch' => null,
            'consistency' => null, 'games' => null, 'avg_min' => null, 'pf' => null,
            'college' => '',
        ];

        $this->assertSame([], $result['errors']);
        $this->assertSame(array_keys($expected), array_keys($result['rows'][0]));
        $this->assertSame($expected, $result['rows'][0]);
    }

    public function testZeroRowErrorIsAppendedAfterEarlierRowErrors(): void
    {
        $short = implode(';', array_fill(0, 26, '"x"'));

        $result = $this->parser->parse($short . "\n" . $short);

        $this->assertSame(
            [
                'Line 1: this row has 26 columns but the importer needs at least 27. '
                . 'Send the file to A-Jay before retrying.',
                'Line 2: this row has 26 columns but the importer needs at least 27. '
                . 'Send the file to A-Jay before retrying.',
                'This file contains no data rows.',
            ],
            $result['errors']
        );
        $this->assertSame([], $result['rows']);
    }

    public function testErrorsAreOrderedRowByRowWithDuplicateErrorsLast(): void
    {
        $fields     = array_pad(explode(';', $this->buildSemiRow(['name' => 'Twin', 'pos' => 'QB'])), 38, '""');
        $fields[37] = '"z"'; // field 38
        $raw        = implode(';', $fields) . "\n"
            . $this->buildSemiRow(['name' => 'Twin', 'fga' => 'abc']);

        $result = $this->parser->parse($raw);

        $this->assertCount(4, $result['errors']);
        $this->assertStringStartsWith("Line 1, field 38 contains 'z'.", $result['errors'][0]);
        $this->assertSame(
            "Line 1: 'QB' is not a valid position. Use one of: PG, SG, SF, PF, C, G, F, GF.",
            $result['errors'][1]
        );
        $this->assertSame(
            "Line 2: column 2ga should be a whole number but contains 'abc'.",
            $result['errors'][2]
        );
        $this->assertSame(
            "The name 'Twin' appears on lines 1 and 2. Each player must appear once.",
            $result['errors'][3]
        );
    }

    public function testTinyintBoundaryValuesZeroAndTwoHundredFiftyFiveAreAccepted(): void
    {
        $result = $this->parser->parse($this->buildSemiRow(['fga' => '0', 'fgp' => '255']));

        $this->assertSame([], $result['errors']);
        $this->assertSame(0, $result['rows'][0]['fga']);
        $this->assertSame(255, $result['rows'][0]['fgp']);
    }

    public function testUnboundedIntegerColumnsAcceptNegativeAndLargeValues(): void
    {
        $raw = $this->buildSemiRow([
            'age'         => '-5',
            'talent'      => '999',
            'skill'       => '-300',
            'intangibles' => '70000',
        ]);

        $result = $this->parser->parse($raw);

        $this->assertSame([], $result['errors']);
        $this->assertSame(-5, $result['rows'][0]['age']);
        $this->assertSame(999, $result['rows'][0]['talent']);
        $this->assertSame(-300, $result['rows'][0]['skill']);
        $this->assertSame(70000, $result['rows'][0]['intangibles']);
    }

    public function testNonNumericUnboundedColumnIsRejectedNamingItsLabel(): void
    {
        $result = $this->parser->parse($this->buildSemiRow(['age' => 'abc', 'intangibles' => '1.5']));

        $this->assertSame(
            [
                "Line 1: column Age should be a whole number but contains 'abc'.",
                "Line 1: column Int should be a whole number but contains '1.5'.",
            ],
            $result['errors']
        );
    }

    public function testThreeWayDuplicateNameIsReportedAsOneErrorNamingAllThreeLines(): void
    {
        $row = $this->buildSemiRow(['name' => 'Trip']);

        $result = $this->parser->parse($row . "\n" . $row . "\n" . $row);

        $this->assertSame(
            ["The name 'Trip' appears on lines 1, 2 and 3. Each player must appear once."],
            $result['errors']
        );
    }

    public function testValidateRowsWithNoRowsReturnsNoErrors(): void
    {
        $this->assertSame([], $this->parser->validateRows([]));
    }

    public function testEmptyStringInputIsRejectedWithOnlyTheZeroRowError(): void
    {
        $this->assertSame(
            ['rows' => [], 'errors' => ['This file contains no data rows.']],
            $this->parser->parse('')
        );
    }

    public function testValidateRowsReportsDuplicatesUsingListPositions(): void
    {
        $dups = $this->parser->parse(
            $this->buildSemiRow(['name' => 'Dup']) . "\n" . $this->buildSemiRow(['name' => 'Dup'])
        );
        $solo = $this->parser->parse($this->buildSemiRow(['name' => 'Solo']));

        $rows = $dups['rows'];
        array_unshift($rows, $solo['rows'][0]);

        $this->assertSame(
            ["The name 'Dup' appears on lines 2 and 3. Each player must appear once."],
            $this->parser->validateRows($rows)
        );
    }

    // -------------------------------------------------------------------------
    // Optional offseason columns (fields 28-35)
    // -------------------------------------------------------------------------

    /**
     * One row of exactly $width fields: the 27 required ones from buildSemiRow, then
     * the given optional cells, padded with blanks.
     *
     * @param list<string> $optional values for fields 28.. in order
     */
    private function buildOptionalRow(array $optional, int $width = 35): string
    {
        $fields = array_slice(explode(';', $this->buildSemiRow()), 0, 27);
        foreach ($optional as $cell) {
            $fields[] = '"' . $cell . '"';
        }

        return implode(';', array_pad($fields, $width, '""'));
    }

    public function testParsesOptionalColumnsWhenPresent(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', '70', '30', '120']));

        $this->assertSame([], $result['errors']);
        $row = $result['rows'][0];
        $this->assertSame(75, $row['height_in']);
        $this->assertSame(210, $row['weight_lb']);
        $this->assertSame(29, $row['peak_age']);
        $this->assertSame(3, $row['clutch']);
        $this->assertSame(4, $row['consistency']);
        $this->assertSame(70, $row['games']);
        $this->assertSame(30, $row['avg_min']);
        $this->assertSame(120, $row['pf']);
    }

    public function testAcceptsGamesUpTo99(): void
    {
        foreach (['83', '98', '99'] as $games) {
            $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', $games, '30', '120']));

            $this->assertSame([], $result['errors'], "games {$games} must parse");
            $this->assertSame((int) $games, $result['rows'][0]['games']);
            $this->assertSame([], $this->parser->validateRows($result['rows']), "games {$games} must validate");
        }
    }

    public function testRejectsGamesOutsideOneTo99(): void
    {
        foreach (['100', '0'] as $games) {
            $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', $games, '30', '120']));

            $gamesErrors = array_filter(
                $result['errors'],
                static fn(string $e): bool => str_contains($e, 'column Games is ' . $games . ',')
            );
            $this->assertNotSame([], $gamesErrors, "games {$games} must be rejected naming Games");
        }
    }

    public function testBlankOptionalColumnsParseAsNull(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '', '', '', '', '', '', '']));

        $this->assertSame([], $result['errors']);
        $row = $result['rows'][0];
        $this->assertSame(75, $row['height_in']);
        $this->assertNull($row['weight_lb']);
        $this->assertNull($row['pf']);
    }

    public function testLegacyTwentySevenColumnFileStillParses(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow([], 27));

        $this->assertSame([], $result['errors']);
        $this->assertNull($result['rows'][0]['height_in']);
        $this->assertNull($result['rows'][0]['avg_min']);
    }

    public function testRejectsAvgMinBelow24(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['', '', '', '', '', '', '23', '']));

        $this->assertSame(
            ['Line 1: avg min is 23. JSB needs at least 24 minutes per game, '
                . 'or Calculate Ratings gives back lower ratings than the ones typed.'],
            $result['errors']
        );
    }

    public function testAcceptsAvgMinOf24(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['', '', '', '', '', '', '24', '']));

        $this->assertSame([], $result['errors']);
        $this->assertSame(24, $result['rows'][0]['avg_min']);
    }

    public function testParsesExactlyThirtyFiveColumnRowWithAllOptionalValues(): void
    {
        $row = $this->buildOptionalRow(['75', '210', '29', '3', '4', '70', '30', '120'], 35);
        $this->assertSame(35, substr_count($row, ';') + 1);

        $result = $this->parser->parse($row);

        $this->assertSame([], $result['errors']);
        $this->assertSame(120, $result['rows'][0]['pf']);
    }

    public function testAcceptsTrailingBlankColumnsAfterTheOptionalOnes(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', '70', '30', '120'], 38));

        $this->assertSame([], $result['errors']);
        $this->assertSame(75, $result['rows'][0]['height_in']);
    }

    public function testRejectsValueInFieldThirtySeven(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', '70', '30', '120', '', '9'], 37));

        $this->assertNotSame([], $result['errors']);
        $this->assertStringContainsString("field 37 contains '9'", $result['errors'][0]);
    }

    public function testRejectsRowWithThirtyColumnsThatFillsAnOptionalCell(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29'], 30));

        // The damaged row is dropped, so the zero-data-rows error follows it.
        $this->assertCount(2, $result['errors']);
        $this->assertStringContainsString('this row has 30 columns', $result['errors'][0]);
        $this->assertStringContainsString('35 columns in total', $result['errors'][0]);
        $this->assertStringContainsString('column 36', $result['errors'][0]);
        $this->assertSame([], $result['rows']);
    }

    public function testRejectsOptionalValueOutsideItsRange(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['59', '', '', '', '', '', '', '']));

        $this->assertSame(
            ['Line 1: column Height is 59, which is outside the allowed range 60-96.'],
            $result['errors']
        );
    }

    public function testValidateRowsAcceptsNullOptionalColumns(): void
    {
        $row = $this->parser->parse($this->buildSemiRow())['rows'][0];

        $this->assertSame([], $this->parser->validateRows([$row]));
    }

    public function testLegacyTwentyEightColumnFileStillParses(): void
    {
        $row = $this->buildOptionalRow([], 28);
        $this->assertSame(28, substr_count($row, ';') + 1);

        $result = $this->parser->parse($row);

        $this->assertSame([], $result['errors']);
        $this->assertCount(1, $result['rows']);
        $this->assertSame('Test Player', $result['rows'][0]['name']);
        $this->assertNull($result['rows'][0]['height_in']);
        $this->assertNull($result['rows'][0]['pf']);
    }

    public function testRejectsRowWithTwentyEightColumnsThatFillsFieldTwentyEight(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75'], 28));

        $this->assertSame(
            'Line 1: this row has 28 columns. The optional offseason columns need all of them '
                . '(35 columns in total) or none (27 columns); the college goes in column 36, '
                . 'after them. Send the file to A-Jay before retrying.',
            $result['errors'][0]
        );
        $this->assertSame([], $result['rows']);
    }

    public function testWhitespaceOnlyOptionalCellsInAShortRowCountAsBlank(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow([' ', ' ', ' '], 30));

        $this->assertSame([], $result['errors']);
        $this->assertNull($result['rows'][0]['height_in']);
    }

    public function testWhitespaceOnlyOptionalCellsParseAsNull(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow([' ', ' ', ' ', ' ', ' ', ' ', ' ', ' ']));

        $this->assertSame([], $result['errors']);
        $this->assertNull($result['rows'][0]['height_in']);
        $this->assertNull($result['rows'][0]['pf']);
    }

    public function testExtraColumnErrorMessageIsExact(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', '70', '30', '120', '', '9'], 37));

        $this->assertSame(
            "Line 1, field 37 contains '9'. This importer reads only the first 36 columns — "
                . 'your export format may have changed. Send the file to A-Jay before retrying.',
            $result['errors'][0]
        );
    }

    public function testRejectsPfOutsideItsRange(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['', '', '', '', '', '', '', '501']));

        $this->assertSame(
            ['Line 1: column PF is 501, which is outside the allowed range 0-500.'],
            $result['errors']
        );
    }

    public function testOptionalColumnErrorsAccumulateAroundAvgMin(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['59', '', '', '', '', '', '23', '501']));

        $this->assertSame(
            [
                'Line 1: column Height is 59, which is outside the allowed range 60-96.',
                'Line 1: avg min is 23. JSB needs at least 24 minutes per game, '
                    . 'or Calculate Ratings gives back lower ratings than the ones typed.',
                'Line 1: column PF is 501, which is outside the allowed range 0-500.',
            ],
            $result['errors']
        );
    }

    public function testOptionalColumnErrorFollowsARequiredColumnError(): void
    {
        $fields = explode(';', $this->buildOptionalRow(['59', '', '', '', '', '', '', '']));
        $fields[1] = '"QB"';

        $result = $this->parser->parse(implode(';', $fields));

        $this->assertCount(2, $result['errors']);
        $this->assertStringContainsString("'QB' is not a valid position", $result['errors'][0]);
        $this->assertSame('Line 1: column Height is 59, which is outside the allowed range 60-96.', $result['errors'][1]);
    }

    /**
     * @return array<string, array{string}>
     */
    public static function nonWholeAvgMin(): array
    {
        return [
            'letter prefix' => ['x23'],
            'letter suffix' => ['23x'],
        ];
    }

    #[\PHPUnit\Framework\Attributes\DataProvider('nonWholeAvgMin')]
    public function testRejectsNonWholeAvgMinAsNotAWholeNumber(string $avgMin): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['', '', '', '', '', '', $avgMin, '']));

        $this->assertSame(
            ["Line 1: column Avg Min should be a whole number but contains '{$avgMin}'."],
            $result['errors']
        );
    }

    public function testRejectsRowWithThirtyColumns(): void
    {
        $row = $this->buildOptionalRow(['', '', '29'], 30);
        $this->assertSame(30, substr_count($row, ';') + 1);

        $result = $this->parser->parse($row);

        $this->assertNotSame([], $result['errors']);
        $this->assertStringContainsString('this row has 30 columns', $result['errors'][0]);
        $this->assertSame([], $result['rows']);
    }

    // -------------------------------------------------------------------------
    // Optional field 36: college
    // -------------------------------------------------------------------------

    /**
     * @param list<string> $optional cells for fields 28-35
     */
    private function rowWithCollege(array $optional, string $college): string
    {
        return $this->buildOptionalRow(array_merge($optional, [$college]), 36);
    }

    public function testTwentySevenColumnRowHasBlankCollege(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow([], 27));

        $this->assertSame([], $result['errors']);
        $this->assertSame('', $result['rows'][0]['college']);
    }

    public function testThirtyFiveColumnRowHasBlankCollege(): void
    {
        $result = $this->parser->parse($this->buildOptionalRow(['75', '210', '29', '3', '4', '70', '30', '120']));

        $this->assertSame([], $result['errors']);
        $this->assertSame('', $result['rows'][0]['college']);
        $this->assertSame(120, $result['rows'][0]['pf']);
    }

    public function testThirtySixColumnRowCarriesOffseasonValuesAndCollege(): void
    {
        $result = $this->parser->parse($this->rowWithCollege(['75', '210', '29', '3', '4', '70', '30', '120'], 'Duke'));

        $this->assertSame([], $result['errors']);
        $row = $result['rows'][0];
        $this->assertSame(75, $row['height_in']);
        $this->assertSame(120, $row['pf']);
        $this->assertSame('Duke', $row['college']);
    }

    public function testBlankOffseasonColumnsWithCollegeIsValid(): void
    {
        $result = $this->parser->parse($this->rowWithCollege(['', '', '', '', '', '', '', ''], 'Duke'));

        $this->assertSame([], $result['errors']);
        $this->assertNull($result['rows'][0]['height_in']);
        $this->assertNull($result['rows'][0]['pf']);
        $this->assertSame('Duke', $result['rows'][0]['college']);
    }

    public function testOldTwentyEightColumnCollegeRowIsRejectedNotReadAsHeight(): void
    {
        $fields   = array_slice(explode(';', $this->buildSemiRow()), 0, 27);
        $fields[] = '"Duke"';

        $result = $this->parser->parse(implode(';', $fields));

        $this->assertSame([], $result['rows']);
        $this->assertStringContainsString('Line 1: this row has 28 columns', $result['errors'][0]);
        $this->assertStringContainsString('or none (27 columns)', $result['errors'][0]);
    }

    public function testRejectsNonBlankFieldThirtySevenAfterCollege(): void
    {
        $fields   = explode(';', $this->rowWithCollege(['', '', '', '', '', '', '', ''], 'Duke'));
        $fields[] = '"x"';

        $result = $this->parser->parse(implode(';', $fields));

        $this->assertSame(
            ["Line 1, field 37 contains 'x'. This importer reads only the first 36 columns — your export "
                . 'format may have changed. Send the file to A-Jay before retrying.'],
            $result['errors']
        );
    }

    public function testCollegeIsTrimmed(): void
    {
        $result = $this->parser->parse($this->rowWithCollege(['', '', '', '', '', '', '', ''], '  Duke  '));

        $this->assertSame([], $result['errors']);
        $this->assertSame('Duke', $result['rows'][0]['college']);
    }

    public function testValidateRowsTreatsWhitespaceCollegeAsBlank(): void
    {
        $rows               = $this->parser->parse($this->buildSemiRow())['rows'];
        $rows[0]['college'] = '   ';

        $this->assertSame([], $this->parser->validateRows($rows));
    }

    public function testRejectsOverlongCollege(): void
    {
        $result = $this->parser->parse($this->rowWithCollege(['', '', '', '', '', '', '', ''], str_repeat('a', 41)));

        $this->assertSame(
            ["Row 1: college must be 40 characters or fewer using letters, digits, spaces and . , ' & ( ) -"],
            $result['errors']
        );
    }

    public function testRejectsNumericCollegeAsFormatDrift(): void
    {
        $result = $this->parser->parse($this->rowWithCollege(['', '', '', '', '', '', '', ''], '12'));

        $expected = ["Line 1, field 36 contains '12', but that column is the college. "
            . 'Your export format may have changed. Send the file to A-Jay before retrying.'];
        $this->assertSame($expected, $result['errors']);
        $this->assertSame($expected, $this->parser->validateRows($result['rows']));
    }

    public function testAcceptsFortyCharCollege(): void
    {
        $result = $this->parser->parse($this->rowWithCollege(['', '', '', '', '', '', '', ''], str_repeat('a', 40)));

        $this->assertSame([], $result['errors']);
        $this->assertSame(str_repeat('a', 40), $result['rows'][0]['college']);
        $this->assertSame([], $this->parser->validateRows($result['rows']));
    }
}
