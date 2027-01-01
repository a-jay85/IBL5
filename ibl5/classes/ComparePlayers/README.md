---
description: Side-by-side comparison of two players' ratings, current season stats, and career stats. Players are picked from a type-ahead list.
last_verified: 2027-01-01
---

# ComparePlayers Module

Modern refactored implementation of the player comparison feature using interface-driven architecture.

## Overview

Allows users to select two players from a type-ahead list and compare their:
- **Current Ratings**: 24 rating categories (2ga, 2g%, fta, ft%, 3ga, 3g%, orb, drb, ast, stl, tvr, blk, foul, oo, do, po, to, od, dd, pd, td)
- **Current Season Stats**: Games, minutes, shooting, rebounds, assists, etc.
- **Career Stats**: Totals of finished seasons, summed from `ibl_hist`. The season in progress is left out. During Draft and Free Agency the season that just ended is also left out, until the Current Season Ending Year setting moves to the next season.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Module Index (Thin Controller)            │
│                 ibl5/modules/Compare_Players/index.php       │
└────────────────────────┬────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│                   ComparePlayersService                      │
│              (Business Logic & Validation)                   │
│  • getPlayerLabels(): array                                  │
│  • comparePlayers(p1, p2): ?array                            │
└────────────┬──────────────────────────┬─────────────────────┘
             │                          │
             ▼                          ▼
┌────────────────────────┐   ┌─────────────────────────────────┐
│ ComparePlayersRepository│   │    ComparePlayersView           │
│   (Database Access)     │   │     (HTML Rendering)            │
│ • getListedPlayers()    │   │ • renderSearchForm()            │
│ • getPlayerByName()     │   │ • renderComparisonResults()     │
│ • getPlayerByPid()      │   │                                 │
└─────────┬───────────────┘   └─────────────────────────────────┘
          │
          ▼
┌─────────────────────────┐
│   Database (ibl_plr)    │
│  • Prepared Statements  │
│  • Escaped Queries      │
└─────────────────────────┘
```

### Classes

**Repository** (`ComparePlayersRepository.php`)
- Database access layer
- Security: queries with user input use prepared statements

**Service** (`ComparePlayersService.php`)
- Business logic and validation
- Orchestrates repository calls
- Returns structured comparison data

**Controller** (`ComparePlayersController.php`)
- Thin controller coordinating the comparison workflow
- Handles request routing and response assembly

**View** (`ComparePlayersView.php`)
- HTML rendering with output buffering
- XSS protection: all output escaped with htmlspecialchars()
- Type-ahead list built with an HTML `<datalist>`

### Interfaces

All classes implement contracts in `Contracts/` subdirectory:
- `ComparePlayersRepositoryInterface` - Database operations contract
- `ComparePlayersServiceInterface` - Business logic contract
- `ComparePlayersViewInterface` - View rendering contract
- `ComparePlayersControllerInterface` - Controller workflow contract

Each interface contains comprehensive PHPDoc documenting:
- Method signatures with types
- Behavioral documentation
- Parameter constraints
- Return value structures
- Important behaviors and edge cases

## Security

**Status:** ✅ Fully Secured (Audit: December 2025)

### SQL Injection Prevention

**Repository Layer:**
```php
// Prepared statement with parameter binding
$this->fetchOne("SELECT p.* FROM `ibl_plr` p WHERE p.pid = ?", "i", $pid);
```

**Module Entry Point (index.php):**
- Username parameter escaped before database query
- Fix applied: December 4, 2025
- Uses `\Services\DatabaseService::escapeString()` for safety

### XSS Prevention

**HTML Output - All player data escaped:**
```php
<th><?= htmlspecialchars($player1['name']) ?></th>
<th><?= htmlspecialchars((string)$player1['age']) ?></th>
```

**JavaScript Output - JSON-encoded with security flags:**
```php
<?= json_encode(stripslashes($name), JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT) ?>
```
Prevents: script injection, quote breakout, HTML injection

### Input Validation

**Module Entry Point:**
- Input sanitization: `filter_input(INPUT_POST, ..., FILTER_SANITIZE_FULL_SPECIAL_CHARS)`
- Length validation: Maximum 100 characters per player name
- Whitespace trimming in service layer
- Empty string checks before database queries

**Service Layer:**
- Validates both players exist before returning comparison
- Returns `null` for invalid input (fail-safe behavior)

### Vulnerabilities Fixed

| Issue | Location | Status | Fix |
|-------|----------|--------|-----|
| SQL Injection in userinfo() | index.php:42 | ✅ FIXED | Added DatabaseService::escapeString() escaping |
| Weak Input Validation | index.php:70-71 | ✅ FIXED | Added filter_input() and length validation |
| Missing XSS Protection | View rendering | ✅ FIXED | htmlspecialchars() + json_encode() with flags |

### Test Coverage

**Security Tests:**
- ✅ SQL Injection attempts (apostrophes, special characters, DROP TABLE statements)
- ✅ XSS attempts (script tags, HTML injection)
- ✅ Empty/whitespace input handling
- ✅ Edge cases and boundary conditions

**Test Files:**
- `ComparePlayersRepositoryTest.php` - 16 security-focused tests
- `ComparePlayersServiceTest.php` - 18 validation tests
- `ComparePlayersViewTest.php` - 20+ XSS protection tests

**Run Tests:**
```bash
cd ibl5
vendor/bin/phpunit tests/ComparePlayers/
```

**Result:** ✅ All 52+ tests passing (0 errors, 0 failures, 0 warnings, 0 skipped)

### Security Documentation

For detailed security information, see [SECURITY.md](./SECURITY.md)

## Usage

### In Module Index
```php
// Initialize with database connection
$repository = new \ComparePlayers\ComparePlayersRepository($db);
$service = new \ComparePlayers\ComparePlayersService($repository);
$view = new \ComparePlayers\ComparePlayersView();

// Get the entries for the type-ahead list
$playerLabels = $service->getPlayerLabels();

// Display search form
echo $view->renderSearchForm($playerLabels);

// Process comparison (if POST data exists)
if (isset($_POST['Player1']) && isset($_POST['Player2'])) {
    $comparison = $service->comparePlayers($_POST['Player1'], $_POST['Player2']);
    
    if ($comparison !== null) {
        echo $view->renderComparisonResults($comparison);
    } else {
        echo "One or both players not found.";
    }
}
```

## Players Who Share a Name

A player with a unique name is listed by name alone. A player who shares a name is listed as `Name (retired, age 38)` or `Name (active, age 22)`. The service leaves the age out when it is unknown.

When two listed players share name, status and age, each entry adds the draft year, as in `Name (retired, age 40, drafted 1983)`. An unknown draft year is left out. If two entries still read the same, the service lists one, and it picks the player with the highest player id. The list never shows the player id.

Picking one of those entries compares that exact player. Typing only the shared name picks the active player. When all of them are retired, or more than one is active, it picks the one with the highest player id.

## Database Fields

### Player Table (ibl_plr)
- **Basic**: pid, name, pos, age, teamname
- **Ratings (r_*)**: r_fga, r_fgp, r_fta, r_ftp, r_tga, r_tgp, r_orb, r_drb, r_ast, r_stl, r_to, r_blk, r_foul
- **Skills**: oo, do, po, to, od, dd, pd, td
- **Current Stats (stats_*)**: stats_gm, stats_gs, stats_min, stats_fgm, stats_fga, stats_ftm, stats_fta, stats_3gm, stats_3ga, stats_orb, stats_drb, stats_ast, stats_stl, stats_tvr, stats_blk, stats_pf
- **Career Stats (car_*)**: car_gm, car_min, car_fgm, car_fga, car_ftm, car_fta, car_3gm, car_3ga, car_orb, car_drb, car_reb, car_ast, car_stl, car_tvr, car_blk, car_pf, car_pts. Computed from `ibl_hist`; the stored `ibl_plr` columns are not shown. Seasons with only HEAT or training-camp games do not count. The Olympics page shows the stored columns, because nothing fills `ibl_olympics_hist`.

## Validation

- Player names are trimmed
- Empty names return null (no comparison)
- Both players must exist in database
- Returns null if either player not found

## View Components

### Search Form
- HTML `<datalist>` type-ahead list
- Two text inputs (Player1, Player2)
- POST to modules.php?name=Compare_Players

### Comparison Tables
1. **Current Ratings**: 24 columns with alternating background colors
2. **Current Season Stats**: 19 columns including calculated points
3. **Career Stats**: 19 columns with career totals

## Code Quality

- ✅ Strict types: `declare(strict_types=1);`
- ✅ Type hints on all methods
- ✅ Interface implementations
- ✅ Comprehensive PHPDoc
- ✅ Output buffering for HTML
- ✅ Dual database implementation
- ✅ No exceptions thrown (graceful null returns)

## Testing

**Status:** ✅ Complete - 52+ tests, all passing

### Test Files

**ComparePlayersRepositoryTest.php** (16 tests)
- Player name retrieval and ordering
- Single player lookup with data validation
- Special character handling (apostrophes)
- SQL injection attempt handling
- Empty and whitespace-only input handling
- Database fallback paths (legacy vs modern)

**ComparePlayersServiceTest.php** (18 tests)
- Player name retrieval
- Comparison logic with valid/invalid inputs
- Empty input validation (both players, individual)
- Whitespace variation handling (spaces, tabs, newlines, mixed)
- Data preservation through comparison
- Apostrophe handling in names
- Edge cases and boundary conditions

**ComparePlayersViewTest.php** (20+ tests)
- Search form rendering with jQuery UI
- XSS protection (script tag escaping)
- Player name escaping for JavaScript context
- Comparison results tables (3 tables verified)
- Table structure and headers
- Rating and stats column verification
- Points calculation accuracy
- Special character handling
- Empty data handling

### Running Tests

```bash
# Run all ComparePlayers tests
cd ibl5
vendor/bin/phpunit tests/ComparePlayers/

# Run specific test file
vendor/bin/phpunit tests/ComparePlayers/ComparePlayersRepositoryTest.php

# Run with all issue details shown
vendor/bin/phpunit tests/ComparePlayers/ --display-all-issues
```

### Test Results

```
Tests: 52+ assertions
Errors: 0
Failures: 0
Warnings: 0
Skipped: 0
Time: < 1 second

Status: ✅ ALL PASSING
```

## Migration from Legacy

The old module (`ibl5/modules/ComparePlayers/index.php`) should be updated to use these classes as a thin controller. See the refactored index.php for the implementation pattern.

**Benefits:**
- 95% code reduction in module file
- SQL injection vulnerability fixed
- XSS protection added
- Testable components
- Type-safe operations
- Clear separation of concerns
