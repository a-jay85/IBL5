---
description: Static utility classes for consistent basketball stat formatting (percentages, per-game averages, totals) and safe type conversion.
last_verified: 2026-12-10
---

# BasketballStats Module - Basketball Statistics Formatting and Utilities

## Overview

This module provides unified formatting and sanitization for basketball statistics throughout the IBL5 application. These classes consolidate recurring patterns, reduce code duplication, and ensure consistent display formatting.

## Classes

### StatsFormatter

A static utility class for consistent number formatting with automatic zero-division handling.

**Location:** `/ibl5/classes/BasketballStats/StatsFormatter.php`  
**Namespace:** `BasketballStats`

#### Key Methods

##### Percentage Formatting
```php
// Format shooting percentages (FG%, FT%, 3P%) - 3 decimal places
StatsFormatter::formatPercentage($made, $attempted);
// Example: formatPercentage(5, 10) returns "0.500"
// Example: formatPercentage(5, 0) returns "0.000" (safe)
```

##### Per-Game Averages
```php
// Format per-game statistics - 1 decimal place
StatsFormatter::formatPerGameAverage($total, $games);
// Example: formatPerGameAverage(100, 10) returns "10.0"
// Example: formatPerGameAverage(100, 0) returns "0.0" (safe)
```

##### Per-36-Minute Statistics
```php
// Format per-36-minute stats - 1 decimal place
StatsFormatter::formatPer36Stat($total, $minutes);
// Example: formatPer36Stat(10, 20) returns "18.0"
// Example: formatPer36Stat(10, 0) returns "0.0" (safe)
```

##### Total Statistics
```php
// Format counting stats with comma separators
StatsFormatter::formatTotal($value);
// Example: formatTotal(1234) returns "1,234"
```

##### Average Statistics
```php
// Format averages with 2 decimal places
StatsFormatter::formatAverage($value);
// Example: formatAverage(15.234) returns "15.23"
```

##### Point Calculation
```php
// Calculate total points from FG, FT, 3P
StatsFormatter::calculatePoints($fgm, $ftm, $tgm);
// Example: calculatePoints(10, 5, 2) returns 27
// Formula: (FGM * 2) + FTM + TGM
```

##### Safe Division
```php
// Division with zero-division protection
StatsFormatter::safeDivide($numerator, $denominator);
// Example: safeDivide(10, 2) returns 5.0
// Example: safeDivide(10, 0) returns 0 (safe)
```

### SalaryConverter

A static utility class for converting salary values between formats.

**Location:** `/ibl5/classes/BasketballStats/SalaryConverter.php`  
**Namespace:** `BasketballStats`

### StrengthOfScheduleCalculator

Calculates strength-of-schedule metrics from opponent win percentages.

**Location:** `/ibl5/classes/BasketballStats/StrengthOfScheduleCalculator.php`  
**Namespace:** `BasketballStats`

### TeamStatsCalculator

Aggregates and calculates team-level statistics from player data.

**Location:** `/ibl5/classes/BasketballStats/TeamStatsCalculator.php`  
**Namespace:** `BasketballStats`

### Tables

Stat table classes in `Tables/` for different stat-view formats:

- `Per36Minutes.php`: per-36-minute normalizations
- `PeriodAverages.php`: per-period average breakdowns
- `SeasonAverages.php`: full-season per-game averages
- `SeasonTotals.php`: full-season counting totals
- `SplitStats.php`: situational / split-based stat views
- `TeamStatsRowHelper.php`: shared row helper for team stat tables
- `TeamStatsTableContext.php`: shared context object for team stat tables

### StatsSanitizer

A static utility class for safe type conversion and input validation.

**Location:** `/ibl5/classes/BasketballStats/StatsSanitizer.php`  
**Namespace:** `BasketballStats`

#### Key Methods

##### Integer Sanitization
```php
// Safely convert to integer
StatsSanitizer::sanitizeInt($value);
// Example: sanitizeInt("10") returns 10
// Example: sanitizeInt(null) returns 0
```

**Strict integer conversion** (no `intval`; partial numerics, bools, arrays become 0):
```php
StatsSanitizer::toInt($value);
// Example: toInt("10") returns 10
// Example: toInt("12abc") returns 0   (sanitizeInt would return 12)
// Example: toInt(true) returns 0      (sanitizeInt would return 1)
// Example: toInt([]) returns 0
```

**Int from an array key, ignoring floats** (missing key, null, float, bool, array, non-numeric strings become 0):
```php
StatsSanitizer::intFromArray($postData, 'pid1');
// Example: intFromArray(['k' => '12'], 'k') returns 12
// Example: intFromArray(['k' => 1.9], 'k') returns 0   (toInt would return 1)
// Example: intFromArray([], 'k') returns 0
```

##### Float Sanitization
```php
// Safely convert to float
StatsSanitizer::sanitizeFloat($value);
// Example: sanitizeFloat("10.5") returns 10.5
// Example: sanitizeFloat(null) returns 0.0
```

##### String Sanitization
```php
// Safely convert to string
StatsSanitizer::sanitizeString($value);
// Example: sanitizeString("test") returns "test"
// Example: sanitizeString(null) returns ""
```

**Scalar to string** (strings pass, ints and floats are cast, null, bool and arrays become ""):
```php
StatsSanitizer::scalarToString($value);
// Example: scalarToString(23) returns "23"
// Example: scalarToString(true) returns ""   (sanitizeString would return "1")
```

## Usage Examples

### Before Refactoring
```php
// Old way - repeated everywhere
$ppg = ($games > 0) ? number_format($points / $games, 1) : "0.0";
$fgp = ($fga > 0) ? number_format($fgm / $fga, 3) : "0.000";
$points = (2 * $fgm) + $ftm + $tgm;
```

### After Refactoring
```php
use BasketballStats\StatsFormatter;

// New way - clean and consistent
$ppg = StatsFormatter::formatPerGameAverage($points, $games);
$fgp = StatsFormatter::formatPercentage($fgm, $fga);
$points = StatsFormatter::calculatePoints($fgm, $ftm, $tgm);
```

## Benefits

1. **Zero-Division Safety**: All methods handle division by zero automatically
2. **Null Safety**: All methods handle null values gracefully
3. **Consistency**: Same formatting rules applied everywhere
4. **Maintainability**: Update formatting in one place
5. **Readability**: Clear, self-documenting method names
6. **Type Safety**: Proper return types and parameters

## Testing

Comprehensive tests are provided in `/ibl5/tests/BasketballStats/`:
- `StatsFormatterTest.php`: formatting scenarios
- `StatsSanitizerTest.php`: sanitization scenarios

## Related Documentation

- For player statistics display, see `Player\` module
- For team statistics, see `TeamStatsCalculator`
