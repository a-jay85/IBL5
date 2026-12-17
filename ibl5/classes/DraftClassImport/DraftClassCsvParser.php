<?php

declare(strict_types=1);

namespace DraftClassImport;

use CollegeLookup\SuggestionValidator;
use PlrParser\PlrRookieDefaults;

final class DraftClassCsvParser
{
    /**
     * 1-based field index → column name mapping.
     *
     * @var array<int, string>
     */
    private const COLUMNS = [
        1  => 'name',
        2  => 'pos',
        3  => 'age',
        4  => 'team',
        5  => 'fga',
        6  => 'fgp',
        7  => 'fta',
        8  => 'ftp',
        9  => 'r_3ga',
        10 => 'r_3gp',
        11 => 'orb',
        12 => 'drb',
        13 => 'ast',
        14 => 'stl',
        15 => 'tvr',
        16 => 'blk',
        17 => 'oo',
        18 => 'r_drive_off',
        19 => 'po',
        20 => 'r_trans_off',
        21 => 'od',
        22 => 'dd',
        23 => 'pd',
        24 => 'td',
        25 => 'talent',
        26 => 'skill',
        27 => 'intangibles',
        28 => 'height_in',
        29 => 'weight_lb',
        30 => 'peak_age',
        31 => 'clutch',
        32 => 'consistency',
        33 => 'games',
        34 => 'avg_min',
        35 => 'pf',
        36 => 'college',
    ];

    /** Fields 28-35 are the optional offseason columns; a blank cell parses as null. */
    private const FIRST_OPTIONAL_FIELD = 28;

    /** Last optional field; a file that carries the optional columns has 35 columns. */
    private const LAST_OPTIONAL_FIELD = 35;

    /** Field 36 is the optional college (a string, not one of the numeric offseason columns). */
    private const COLLEGE_FIELD = 36;

    /**
     * Allowed range per optional column.
     *
     * avg_min is not listed: its range comes from PlrRookieDefaults.
     *
     * @var array<string, array{0: int, 1: int}>
     */
    private const OPTIONAL_RANGES = [
        'height_in' => [60, 96],
        'weight_lb' => [120, 350],
        'peak_age' => [18, 45],
        'clutch' => [0, 9],
        'consistency' => [0, 9],
        'games' => [1, 99],
        'pf' => [0, 500],
    ];

    /**
     * DB column → the label the league reads.
     *
     * The DB names are SQL-safe spellings (r_3ga, r_drive_off, r_trans_off) that no
     * commissioner recognises; these are the headers the ratings table shows
     * (classes/UI/Tables/Ratings.php), so an error message names a rating the reader
     * can find in their export. Talent/skill/intangibles are absent from that table,
     * so their labels come from the contracts table (classes/UI/Tables/Contracts.php).
     *
     * Public: uploadDraftClass.php renders its preview header from this same map, so
     * the header and the error text can never drift apart.
     *
     * @var array<string, string>
     */
    public const COLUMN_LABELS = [
        'name' => 'Player',
        'pos' => 'Pos',
        'age' => 'Age',
        'team' => 'Team',
        'fga' => '2ga',
        'fgp' => '2g%',
        'fta' => 'fta',
        'ftp' => 'ft%',
        'r_3ga' => '3ga',
        'r_3gp' => '3g%',
        'orb' => 'orb',
        'drb' => 'drb',
        'ast' => 'ast',
        'stl' => 'stl',
        'tvr' => 'tvr',
        'blk' => 'blk',
        'oo' => 'oo',
        'r_drive_off' => 'do',
        'po' => 'po',
        'r_trans_off' => 'to',
        'od' => 'od',
        'dd' => 'dd',
        'pd' => 'pd',
        'td' => 'td',
        'talent' => 'Tal',
        'skill' => 'Skl',
        'intangibles' => 'Int',
        'height_in' => 'Height',
        'weight_lb' => 'Weight',
        'peak_age' => 'Peak Age',
        'clutch' => 'Clutch',
        'consistency' => 'Consistency',
        'games' => 'Games',
        'avg_min' => 'Avg Min',
        'pf' => 'PF',
        'college' => 'College',
    ];

    /** @var list<string> */
    private const VALID_POSITIONS = ['PG', 'SG', 'SF', 'PF', 'C', 'G', 'F', 'GF'];

    /**
     * 1-based field indices that carry a tinyint unsigned value (0–255).
     *
     * @var list<int>
     */
    private const TINYINT_FIELDS = [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24];

    /**
     * 1-based field indices for unrestricted integer columns.
     *
     * @var list<int>
     */
    private const UNBOUNDED_INT_FIELDS = [3, 25, 26, 27];

    /**
     * @return array{rows: list<array<string, int|string|null>>, errors: list<string>}
     */
    public function parse(string $raw): array
    {
        $input = $this->openCsvStream($raw);
        if (isset($input['errors'])) {
            return ['rows' => [], 'errors' => $input['errors']];
        }
        $handle    = $input['handle'];
        $delimiter = $input['delimiter'];

        $errors = [];
        /** @var list<array<string, int|string|null>> $rows */
        $rows = [];
        $lineNumber = 0;
        /** @var list<int> $rowLineNumbers */
        $rowLineNumbers = [];

        // Step 5: loop fgetcsv.
        while (true) {
            $record = fgetcsv($handle, 0, $delimiter, '"', '');
            if ($record === false) {
                break;
            }
            $lineNumber++;

            // Skip blank records.
            if ($record === [null]) {
                continue;
            }

            $decoded = $this->decodeRecord($record, $lineNumber);
            $errors  = array_merge($errors, $decoded['errors']);
            if ($decoded['row'] === null) {
                continue;
            }

            $rowLineNumbers[] = $lineNumber;
            $rows[]           = $decoded['row'];
        }

        fclose($handle);

        return ['rows' => $rows, 'errors' => $this->finishErrors($errors, $rows, $rowLineNumbers)];
    }

    /**
     * @param list<array<string, int|string|null>> $rows
     * @return list<string>
     */
    public function validateRows(array $rows): array
    {
        $errors = [];

        foreach ($rows as $position => $row) {
            $lineNumber  = $position + 1;
            $fieldErrors = $this->validateFields($row, $lineNumber);
            $errors      = array_merge($errors, $fieldErrors);
        }

        // Duplicate-name pass uses list-position+1 as line numbers.
        /** @var list<int> $rowLineNumbers */
        $rowLineNumbers = [];
        foreach ($rows as $position => $_row) {
            $rowLineNumbers[] = $position + 1;
        }

        $duplicateErrors = $this->checkDuplicateNames($rows, $rowLineNumbers);
        $errors          = array_merge($errors, $duplicateErrors);

        return $errors;
    }

    /**
     * File-level input preparation: UTF-8 check, BOM strip, delimiter auto-detect
     * (';' only when it outnumbers ',' on the first line), memory handle.
     *
     * @return array{handle: resource, delimiter: string}|array{errors: list<string>}
     */
    private function openCsvStream(string $raw): array
    {
        // Step 1: encoding check.
        if (mb_check_encoding($raw, 'UTF-8') === false) {
            return [
                'errors' => [
                    'This file is not saved as UTF-8. Re-export it as UTF-8 '
                    . '(in Excel: Save As → CSV UTF-8) and try again.',
                ],
            ];
        }

        // Step 2: strip BOM.
        if (str_starts_with($raw, "\xEF\xBB\xBF")) {
            $raw = substr($raw, 3);
        }

        // Step 3: delimiter auto-detect.
        $firstNewline = strpos($raw, "\n");
        $firstLine    = $firstNewline !== false ? substr($raw, 0, $firstNewline) : $raw;
        $delimiter    = substr_count($firstLine, ';') > substr_count($firstLine, ',') ? ';' : ',';

        // Step 4: write to memory handle.
        $handle = fopen('php://memory', 'r+');
        if ($handle === false) {
            return ['errors' => ['Failed to open memory buffer.']];
        }
        fwrite($handle, $raw);
        rewind($handle);

        return ['handle' => $handle, 'delimiter' => $delimiter];
    }

    /**
     * Decode one fgetcsv record into its typed row and that record's errors.
     *
     * A record with fewer than 27 fields returns row => null so the caller does
     * not collect it. A record that carries field errors is still returned as a
     * row; the caller stores it and the errors travel back separately, in the
     * order the original loop produced them (extra-column first, then fields).
     *
     * @param array<int, string|null> $record
     * @return array{row: array<string, int|string|null>|null, errors: list<string>}
     */
    private function decodeRecord(array $record, int $lineNumber): array
    {
        $errors = [];
        $count  = count($record);

        // Field-count rule.
        if ($count < 27) {
            $errors[] = "Line {$lineNumber}: this row has {$count} columns but the "
                . 'importer needs at least 27. Send the file to A-Jay before retrying.';
            return ['row' => null, 'errors' => $errors];
        }

        // Optional columns (fields 28-35): a row either carries all 8 (35 columns, plus
        // any trailing blank ones) or leaves them blank. A filled optional cell in a row
        // narrower than 35 columns is a damaged row, not a legacy one.
        if ($count < self::LAST_OPTIONAL_FIELD) {
            for ($i = self::FIRST_OPTIONAL_FIELD; $i <= $count; $i++) {
                if (trim($record[$i - 1] ?? '') !== '') {
                    $errors[] = "Line {$lineNumber}: this row has {$count} columns. "
                        . 'The optional offseason columns need all of them (' . self::LAST_OPTIONAL_FIELD
                        . ' columns in total) or none (27 columns); the college goes in column '
                        . self::COLLEGE_FIELD . ', after them. Send the file to A-Jay before retrying.';
                    return ['row' => null, 'errors' => $errors];
                }
            }
        }

        // Extra-column check: field 36 is the optional college; any field past it must be blank.
        for ($i = self::COLLEGE_FIELD + 1; $i <= $count; $i++) {
            $value = trim($record[$i - 1] ?? '');
            if ($value !== '') {
                $errors[] = "Line {$lineNumber}, field {$i} contains '{$value}'. "
                    . 'This importer reads only the first ' . self::COLLEGE_FIELD
                    . ' columns — your export format may have changed. '
                    . 'Send the file to A-Jay before retrying.';
                // Report only the first non-blank extra column.
                break;
            }
        }

        // Build a raw string map for the known columns (cast null to ''); a row
        // narrower than 36 fields has no college, so its college is ''.
        /** @var array<string, string> $rawRow */
        $rawRow = [];
        foreach (self::COLUMNS as $index => $column) {
            $rawRow[$column] = $record[$index - 1] ?? '';
        }

        // Per-field validation (raw strings, helper casts internally).
        $errors = array_merge($errors, $this->validateFields($rawRow, $lineNumber));

        // Build the typed row from the raw string map.
        /** @var array<string, int|string|null> $row */
        $row = [
            'name' => trim($rawRow['name']),
            'pos'  => trim($rawRow['pos']),
            'team' => trim($rawRow['team']),
            'age'  => (int) trim($rawRow['age']),
        ];
        foreach (self::TINYINT_FIELDS as $fieldIndex) {
            $column       = self::COLUMNS[$fieldIndex];
            $row[$column] = (int) trim($rawRow[$column]);
        }
        foreach (self::UNBOUNDED_INT_FIELDS as $fieldIndex) {
            if ($fieldIndex === 3) {
                // age is already set above.
                continue;
            }
            $column       = self::COLUMNS[$fieldIndex];
            $row[$column] = (int) trim($rawRow[$column]);
        }
        for ($fieldIndex = self::FIRST_OPTIONAL_FIELD; $fieldIndex <= self::LAST_OPTIONAL_FIELD; $fieldIndex++) {
            $column       = self::COLUMNS[$fieldIndex];
            $cell         = trim($rawRow[$column]);
            $row[$column] = $cell === '' ? null : (int) $cell;
        }
        $row['college'] = trim($rawRow['college']);

        return ['row' => $row, 'errors' => $errors];
    }

    /**
     * Error aggregation after the record loop: the zero-row error is appended to
     * whatever per-row errors accumulated, and the duplicate-name pass runs only
     * when at least one row was collected, its errors appended last.
     *
     * @param list<string>                    $errors         Per-row errors in file order.
     * @param list<array<string, int|string|null>> $rows
     * @param list<int>                       $rowLineNumbers 1-based line number for each row (parallel array).
     * @return list<string>
     */
    private function finishErrors(array $errors, array $rows, array $rowLineNumbers): array
    {
        // Step 6: zero data rows.
        if ($rows === []) {
            $errors[] = 'This file contains no data rows.';
            return $errors;
        }

        // Step 7: duplicate-name pass.
        return array_merge($errors, $this->checkDuplicateNames($rows, $rowLineNumbers));
    }

    /**
     * Validate all per-field rules for a single row.
     *
     * Accepts int|string values (casts to string internally) so it works on both
     * raw parse-time string maps and stored typed row arrays from validateRows().
     *
     * @param array<string, int|string|null> $row
     * @param int $lineNumber 1-based line number for error messages
     * @return list<string>
     */
    private function validateFields(array $row, int $lineNumber): array
    {
        $errors = [];

        // Field 1: name.
        $name = trim((string) ($row['name'] ?? ''));
        if ($name === '') {
            $errors[] = "Line {$lineNumber}: the player name is blank. Every row needs a name.";
        } elseif (mb_strlen($name) > 32) {
            $errors[] = "Line {$lineNumber}: the player name '{$name}' is longer than 32 "
                . 'characters. Shorten it and try again.';
        }

        // Field 2: pos.
        $pos = trim((string) ($row['pos'] ?? ''));
        if ($pos === '') {
            $errors[] = "Line {$lineNumber}: the position is blank. "
                . 'Use one of: PG, SG, SF, PF, C, G, F, GF.';
        } elseif (!in_array($pos, self::VALID_POSITIONS, true)) {
            $errors[] = "Line {$lineNumber}: '{$pos}' is not a valid position. "
                . 'Use one of: PG, SG, SF, PF, C, G, F, GF.';
        }

        // Field 3: age (integer, no range constraint).
        $errors = array_merge($errors, $this->validateInteger(
            (string) ($row['age'] ?? ''),
            self::COLUMN_LABELS['age'],
            $lineNumber,
            null,
            null
        ));

        // Field 4: team — blank is correct, no validation needed.

        // Fields 5–24: tinyint unsigned (0–255).
        foreach (self::TINYINT_FIELDS as $fieldIndex) {
            $column = self::COLUMNS[$fieldIndex];
            $errors = array_merge($errors, $this->validateInteger(
                (string) ($row[$column] ?? ''),
                self::COLUMN_LABELS[$column],
                $lineNumber,
                0,
                255
            ));
        }

        // Fields 25–27: integer, no range constraint.
        foreach ([25, 26, 27] as $fieldIndex) {
            $column = self::COLUMNS[$fieldIndex];
            $errors = array_merge($errors, $this->validateInteger(
                (string) ($row[$column] ?? ''),
                self::COLUMN_LABELS[$column],
                $lineNumber,
                null,
                null
            ));
        }

        // Fields 28-35: optional. A blank or null cell means "use the export-time default".
        for ($fieldIndex = self::FIRST_OPTIONAL_FIELD; $fieldIndex <= self::LAST_OPTIONAL_FIELD; $fieldIndex++) {
            $column = self::COLUMNS[$fieldIndex];
            $raw    = trim((string) ($row[$column] ?? ''));
            if ($raw === '') {
                continue;
            }

            if ($column === 'avg_min') {
                $errors = array_merge($errors, $this->validateAvgMin($raw, $lineNumber));
                continue;
            }

            [$min, $max] = self::OPTIONAL_RANGES[$column];
            $errors = array_merge($errors, $this->validateInteger(
                $raw,
                self::COLUMN_LABELS[$column],
                $lineNumber,
                $min,
                $max
            ));
        }

        // Field 36: college is optional; a non-empty value must pass the shared rule.
        // A bare number there means a stat column has shifted into the college's place.
        $college = trim((string) ($row['college'] ?? ''));
        if (is_numeric($college)) {
            $errors[] = "Line {$lineNumber}, field " . self::COLLEGE_FIELD . " contains '{$college}', "
                . 'but that column is the college. Your export format may have changed. '
                . 'Send the file to A-Jay before retrying.';
        } elseif ($college !== '' &&!SuggestionValidator::isValidCollege($college)) {
            $errors[] = "Row {$lineNumber}: college must be 40 characters or fewer "
                . "using letters, digits, spaces and . , ' & ( ) -";
        }

        return $errors;
    }

    /**
     * JSB's Calculate Ratings scales ratings down below 24 minutes per game, so a lower
     * value gives back ratings under the ones typed.
     *
     * @return list<string>
     */
    private function validateAvgMin(string $raw, int $lineNumber): array
    {
        $label = self::COLUMN_LABELS['avg_min'];
        $min   = PlrRookieDefaults::MIN_AVG_MIN;
        $max   = PlrRookieDefaults::MAX_AVG_MIN;

        $notWhole = $this->validateInteger($raw, $label, $lineNumber, null, null);
        if ($notWhole !== []) {
            /** @infection-ignore-all Equivalent: validateInteger returns at most one message, so keeping only the first item returns the same list. */
            return $notWhole;
        }

        /** @infection-ignore-all Equivalent: validateInteger just accepted $raw as /^-?\d+$/, and PHP compares a numeric string with an int as a number, so dropping the cast gives the same test below. */
        $value = (int) $raw;
        if ($value < $min) {
            return [
                'Line ' . $lineNumber . ': avg min is ' . $raw . '. JSB needs at least ' . $min
                . ' minutes per game, or Calculate Ratings gives back lower ratings than the ones typed.',
            ];
        }

        return $this->validateInteger($raw, $label, $lineNumber, $min, $max);
    }

    /**
     * Validate that a field value is a whole number and (when given) within range.
     *
     * @param string   $raw        Raw string value; will be trimmed here.
     * @param string   $label      Reader-facing column label for error messages (COLUMN_LABELS).
     * @param int      $lineNumber 1-based line number.
     * @param int|null $min        Minimum allowed value, or null for no lower bound.
     * @param int|null $max        Maximum allowed value, or null for no upper bound.
     * @return list<string>
     */
    private function validateInteger(
        string $raw,
        string $label,
        int $lineNumber,
        ?int $min,
        ?int $max
    ): array {
        $value = trim($raw);
        if (preg_match('/^-?\d+$/', $value) !== 1) {
            return [
                "Line {$lineNumber}: column {$label} should be a whole number "
                . "but contains '{$value}'.",
            ];
        }

        if ($min !== null && $max !== null) {
            $intValue = (int) $value;
            if ($intValue < $min || $intValue > $max) {
                return [
                    "Line {$lineNumber}: column {$label} is {$value}, which is "
                    . "outside the allowed range {$min}-{$max}.",
                ];
            }
        }

        return [];
    }

    /**
     * Check for duplicate player names across collected rows.
     *
     * @param list<array<string, int|string|null>> $rows
     * @param list<int>                       $rowLineNumbers 1-based line number for each row (parallel array).
     * @return list<string>
     */
    private function checkDuplicateNames(array $rows, array $rowLineNumbers): array
    {
        /** @var array<string, list<int>> $nameToLines */
        $nameToLines = [];
        foreach ($rows as $position => $row) {
            $name = trim((string) ($row['name'] ?? ''));
            if ($name === '') {
                continue;
            }
            $lineNumber           = $rowLineNumbers[$position];
            $nameToLines[$name][] = $lineNumber;
        }

        $errors = [];
        foreach ($nameToLines as $name => $lines) {
            if (count($lines) < 2) {
                continue;
            }
            $last     = array_pop($lines);
            $joined   = implode(', ', $lines) . ' and ' . $last;
            $errors[] = "The name '{$name}' appears on lines {$joined}. "
                . 'Each player must appear once.';
        }

        return $errors;
    }
}
