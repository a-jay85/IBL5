---
description: Advanced multi-criteria player search with prepared-statement security, a constant flag-guarded WHERE clause, and PlayerData object results.
last_verified: 2026-12-02
---

# PlayerSearch Module

**Status:** ✅ Complete (November 2025)
**Code Reduction:** the November 2025 refactor moved the module controller's query and rendering logic into the classes below.
**Security:** SQL injection vulnerability **FIXED** using prepared statements

## Overview

The Player Search module provides advanced search functionality for finding players based on multiple criteria including position, age, skill ratings, and more. This module was refactored from a vulnerable legacy implementation to a secure, testable architecture.

## Security Improvements

### Before (Vulnerable)
```php
// VULNERABLE: Direct string concatenation
$query .= " AND name LIKE '%$search_name%'";
$query .= " AND oo >= '$oo'";
```

### After (Secure)
```php
// SECURE: Prepared statements with parameter binding
// SEARCH_WHERE is a constant; each optional predicate is flag-guarded:
// ... AND (? = 0 OR `ibl_plr`.`name` LIKE ?) AND ...
$types .= 'is';
$bind[] = $nameSearch !== null ? 1 : 0;
$bind[] = $nameSearch ?? '';
```

## Architecture

```
classes/PlayerSearch/
├── Contracts/
│   ├── PlayerSearchRepositoryInterface.php
│   ├── PlayerSearchServiceInterface.php
│   ├── PlayerSearchValidatorInterface.php
│   └── PlayerSearchViewInterface.php
├── PlayerSearchValidator.php   - Input validation & sanitization
├── PlayerSearchRepository.php  - Database queries (prepared statements)
├── PlayerSearchService.php     - Business logic & data processing
└── PlayerSearchView.php        - HTML rendering (output buffering)

modules/PlayerSearch/
└── index.php                   - Controller

tests/PlayerSearch/
├── PlayerSearchRepositoryTest.php
├── PlayerSearchServiceTest.php
├── PlayerSearchValidatorTest.php
├── PlayerSearchViewGoldenTest.php
├── PlayerSearchViewStructureTest.php
└── PlayerSearchViewTest.php
```

## Key Features

### Validator (`PlayerSearchValidator`)
- **Position whitelist validation** - Only accepts valid positions (PG, SG, SF, PF, C)
- **Integer parameter validation** - Rejects negative numbers and non-numeric input
- **String sanitization** - Trims whitespace, limits length to 64 characters
- **Boolean validation** - Accepts only 0 or 1 values for form submission and active filters

### Repository (`PlayerSearchRepository`)
- **100% prepared statements** - No direct SQL injection possible
- **Constant WHERE clause** - `SEARCH_WHERE` never changes; a bound flag switches each filter on or off
- **Column whitelist** - Maps legacy form-field names (`do`, `to`, `r_to`) to the post-rename DB columns (`r_drive_off`, `r_trans_off`, `r_tvr`). Legacy filter URLs continue to work without backticks.

### Service (`PlayerSearchService`)
- **Orchestrates search workflow** - Validates input, calls repository, transforms data
- **PlayerData integration** - Returns `PlayerData` objects instead of arrays for type safety
- **Automatic data transformation** - Converts raw database rows to `PlayerData` via `PlayerRepository`
- **No redundant processing** - Eliminates need for separate data processing methods

### View (`PlayerSearchView`)
- **Output buffering pattern** - Clean, readable HTML templates
- **XSS protection** - Output escaped with `HtmlSanitizer`
- **Maintains form state** - Repopulates form values after search

## Usage

```php
// Initialize classes
$factory = \Module\ModuleServices::current()->factory(\Module\Factories\PlayerSearchFactory::class);
$service = $factory->service();
$view = $factory->view();

// Execute search
$searchResult = $service->search($_POST);

// Render results - now using PlayerData objects
echo $view->renderSearchForm($searchResult['params']);
if ($_POST !== []) {
    $rowIndex = 0;
    echo $view->renderTableHeader();
    foreach ($searchResult['players'] as $player) {
        // $player is now a PlayerData object, not an array
        echo $view->renderPlayerRow($player, $rowIndex++);
    }
    echo $view->renderTableFooter();
}
```

## Search Filters

| Filter | Type | Operator | Description |
|--------|------|----------|-------------|
| `pos` | String | `=` | Position (PG, SG, SF, PF, C) |
| `age` | Integer | `<=` | Maximum age |
| `search_name` | String | `LIKE` | Player name (partial match) |
| `college` | String | `LIKE` | College name (partial match) |
| `exp`, `exp_max` | Integer | Range | Years of experience |
| `bird`, `bird_max` | Integer | Range | Bird years |
| `oo`, `do`, `po`, `to` | Integer | `>=` | Offensive ratings (filter keys; mapped to DB columns `oo`, `r_drive_off`, `po`, `r_trans_off`) |
| `od`, `dd`, `pd`, `td` | Integer | `>=` | Defensive ratings |
| `Clutch`, `Consistency`, `talent`, `skill`, `intangibles` | Integer | `>=` | Attribute ratings |
| `r_fga`, `r_fgp`, etc. | Integer | `>=` | Shooting ratings |
| `active` | Boolean | `=` | Include retired players (0=no, 1=yes) |

## Test Coverage

- Tests for all four classes live in `ibl5/tests/PlayerSearch/`. Run `vendor/bin/phpunit tests/PlayerSearch` from `ibl5/` for the current count.
- **SQL injection prevention tests** validate security
- **XSS prevention tests** verify HTML escaping

Run tests:
```bash
cd ibl5 && vendor/bin/phpunit tests/PlayerSearch/
```

## Related Documentation

- [DEVELOPMENT_GUIDE.md](../../docs/DEVELOPMENT_GUIDE.md) - Overall development standards
- [DepthChart SECURITY.md](../DepthChart/SECURITY.md) - Security patterns reference
- [SeasonLeaderboards](../SeasonLeaderboards/) - Similar refactoring pattern
