---
description: Player data facade with specialized classes for contract calculation, validation, name decoration, injury dates, and stats repositories.
last_verified: 2026-12-22
---

# Player Module

## Overview

The Player module has been refactored following SOLID software design principles and DRY (Don't Repeat Yourself) best practices. The original monolithic `Player` class has been split into smaller, focused classes, each with a single responsibility.

## Recent Refactoring (Latest)

The module has been further refined to eliminate code duplication and improve maintainability:

### Key Improvements:
1. **Player.php**: Consolidated initialization logic with shared `initialize()` helper method
2. **PlayerRepository.php**: Data mapping split into focused helper methods for better organization
3. **PlayerContractCalculator.php**: Salary and buyout calculations consolidated using shared helpers
4. **PlayerContractValidator.php**: Validation logic simplified and duplication eliminated

### Benefits:
- Reduced code duplication by ~150+ lines across the module
- Improved maintainability through consistent patterns
- Enhanced readability with descriptive method names
- 100% backward compatible - all existing code continues to work
- All tests pass (326/326 tests, 886 assertions)

## Architecture

### Class Diagram

```
Player (Facade)
├── PlayerData (Value Object)
├── PlayerRepository (Data Access)
├── PlayerContractCalculator (Business Logic)
├── PlayerContractValidator (Business Logic)
├── PlayerNameDecorator (Presentation)
└── PlayerInjuryCalculator (Business Logic)
```

## Classes

### PlayerData
**Responsibility**: Value Object / Data Transfer Object

A simple data container that holds player information without any business logic. This class is:
- Easy to serialize and cache
- Simple to test
- Easy to pass between layers
- Immutable in intent (though PHP doesn't enforce this at the language level)

**Properties**: All player data fields (contract info, ratings, personal info, etc.)

**Location**: `/ibl5/classes/Player/PlayerData.php`

---

### PlayerRepository
**Responsibility**: Data Access Layer

Handles all database operations for player data following the Repository pattern. This class:
- Encapsulates data loading logic
- Provides methods to load players from different sources
- Delegates row→DTO mapping to `PlayerDataMapper`
- Isolates the rest of the code from database schema changes

**Key Methods**:
- `loadByID(int $playerID): PlayerData` - Load a player by ID
- `fillFromCurrentRow(array $plrRow): PlayerData` - Delegates to `PlayerDataMapper::fillFromCurrentRow()`
- `fillFromHistoricalRow(array $plrRow): PlayerData` - Delegates to `PlayerDataMapper::fillFromHistoricalRow()`
- `getFreeAgencyDemands(int $playerID): array` - Query free agency demands

**Location**: `/ibl5/classes/Player/PlayerRepository.php`

---

### PlayerDataMapper
**Responsibility**: Row→DTO Mapping

A dependency-free class that owns the declarative field map and all row→PlayerData transformation logic (extracted from `PlayerRepository`, backlog 7.15). Makes no database calls.

**Constants**:
- `FIELD_MAP` - Declarative property→column mapping for all PlayerData fields
- `EXCLUDED_FROM_FIELD_MAP` - Properties set outside the field map

**Public Methods**:
- `fillFromCurrentRow(array $plrRow): PlayerData` - Map a current-season `ibl_plr` row to PlayerData
- `fillFromHistoricalRow(array $plrRow): PlayerData` - Map a historical row to PlayerData

**Private Helper Methods**:
- `mapBasicFields()` - Map player identity and team information
- `mapRatingsFromCurrentRow()` / `mapRatingsFromHistoricalRow()` - Map rating fields
- `mapFreeAgencyFields()` - Map free agency preferences
- `mapContractFields()` - Map contract information
- `mapDraftFields()` - Map draft-related data
- `mapPhysicalFields()` - Map physical attributes
- `mapStatusFields()` - Map status flags
- `getOptionalStrippedValue()` - Helper for nullable string fields

**Location**: `/ibl5/classes/Player/PlayerDataMapper.php`

---

### PlayerContractCalculator
**Responsibility**: Contract and Salary Calculations

Handles all contract-related mathematical calculations. This class:
- Computes salary information
- Calculates buyout terms
- Determines remaining contract values
- Contains no data persistence logic
- Uses shared helpers to eliminate duplication

**Constructor**: `__construct(?Season $season = null)`. When `$season` is `null` the calculator is phase-blind and returns the raw `cy` salary (backward-compatible default). Pass a `Season` instance to enable phase-aware pricing: during Playoffs / Draft / Free Agency phases (`Season::advancesContractYears()` returns `true`) the effective contract year shifts +1, so current-season pricing reflects the upcoming year rather than the year whose DB column has not yet advanced.

**Phase basis on the cap-space page.** `TeamCapCalculator::getSalaryCapArray()` shifts on `Season::isOffseasonPhase()` (Draft and Free Agency). This calculator shifts on `Season::advancesContractYears()` (Playoffs, Draft and Free Agency). The two predicates disagree in Playoffs by design. The cap-space position totals come from `getNextSeasonSalary()`, so they line up with the `availableSalary` year3 column in Playoffs and the year2 column in every other phase. Extension pricing reads the same next-season basis for `money_committed_at_position`. Tests in `ibl5/tests/CapSpace/CapSpaceServiceTest.php`, `ibl5/tests/Team/TeamCapCalculatorTest.php` and `ibl5/tests/Extension/ExtensionServiceTest.php` pin these offsets.

**Key Methods**:
- `getCurrentSeasonSalary(PlayerData $playerData): int` - Calculate current season salary; phase-shifts by +1 when Season::advancesContractYears() is true
- `getNextSeasonSalary(PlayerData $playerData): int` - Calculate next season salary; always one year ahead of the resolved current-season basis
- `getTotalRemainingSalary(PlayerData $playerData): int` - Sum remaining contract value
- `getRemainingContractArray(PlayerData $playerData): array` - Get array of remaining years
- `getLongBuyoutArray(PlayerData $playerData): array` - Calculate 6-year buyout terms
- `getShortBuyoutArray(PlayerData $playerData): array` - Calculate 2-year buyout terms

**Private Helper Methods** (to reduce duplication):
- `resolveCurrentContractYear()` - Returns effective cy: raw cy when phase-blind, cy+1 during advancing phases
- `getSalaryForYear()` - Unified salary retrieval for any contract year
- `getBuyoutArray()` - Generalized buyout calculation for any number of years

**Season-awareness note**: `Player` and `WaiversProcessor` deliberately create a phase-blind calculator (`new PlayerContractCalculator()`) because their salary display paths apply phase adjustments externally (via `isOffseasonPhase()`). `TeamCapCalculator` injects the current `Season` so that `canAddContractWithoutGoingOverHardCap()` prices on the correct basis during Playoffs / Draft / Free Agency.

**Location**: `/ibl5/classes/Player/Contract/PlayerContractCalculator.php`

**Tests**: `/ibl5/tests/Player/PlayerContractCalculatorTest.php`

---

### PlayerContractValidator
**Responsibility**: Contract Eligibility Rules

Validates whether a player is eligible for various contract operations. This class:
- Encapsulates contract rule logic
- Makes rules easy to test independently
- Provides clear, single-purpose methods
- Uses helper methods to eliminate duplication in validation logic

**Key Methods**:
- `canRenegotiateContract(PlayerData $playerData, ?Season $season = null): bool` - Check if contract can be renegotiated
- `canRookieOption(PlayerData $playerData, string $seasonPhase): bool` - Check rookie option eligibility
- `wasRookieOptioned(PlayerData $playerData): bool` - Check if rookie option was exercised

**Private Helper Methods** (to reduce duplication):
- `checkRookieOptionEligibility()` - Consolidated eligibility checking for both draft rounds
- `isRookieOptionExercised()` - Generalized check for option exercise detection

**Location**: `/ibl5/classes/Player/Contract/PlayerContractValidator.php`

**Tests**: `/ibl5/tests/Player/PlayerContractValidatorTest.php` (30 test cases)

---

### PlayerNameDecorator
**Responsibility**: Name Formatting and Presentation

Handles player name presentation. This class:
- Returns the player's name as a string
- Picks a CSS class that marks the player's status
- Separates presentation logic from data

**Key Methods**:
- `decoratePlayerName(PlayerData $playerData): string` - Return the player's name with no added symbols
- `getNameStatusClass(PlayerData $playerData): string` - Return an empty string for team ID 0. Otherwise return `player-waived` when `ordinal` is above `\League\JsbConstants::WAIVERS_ORDINAL`, `player-expiring` when the current contract year equals the total years, or an empty string

**Location**: `/ibl5/classes/Player/PlayerNameDecorator.php`

**Tests**: `/ibl5/tests/Player/PlayerNameDecoratorTest.php` (7 test cases)

---

### PlayerInjuryCalculator
**Responsibility**: Injury Date Calculations

Calculates injury-related dates. This class:
- Computes injury return dates
- Handles date arithmetic
- Isolates date calculation logic

**Key Methods**:
- `getInjuryReturnDate(PlayerData $playerData, string $rawLastSimEndDate): string` - Calculate return date

**Location**: `/ibl5/classes/Player/PlayerInjuryCalculator.php`

**Tests**: `/ibl5/tests/Player/PlayerInjuryCalculatorTest.php` (30 test cases)

---

### Player
**Responsibility**: Facade

The refactored Player class now acts as a facade, maintaining backward compatibility while delegating to specialized classes. This class:
- Provides the same public API as before
- Delegates to specialized classes
- Maintains backward compatibility with existing code
- Coordinates between different components

**Key Improvements**:
- Factory methods (`withPlayerID`, `withPlrRow`, `withHistoricalPlrRow`) use shared `initialize()` helper to reduce duplication
- The protected `initialize()` method stores the database connection and creates the repository

**Pattern**: Facade Pattern

**Location**: `/ibl5/classes/Player/Player.php`

## SOLID Principles Applied

### Single Responsibility Principle (SRP)
Each class has one reason to change:
- `PlayerData`: Changes only when data structure changes
- `PlayerRepository`: Changes only when data access patterns change
- `PlayerContractCalculator`: Changes only when salary calculation rules change
- `PlayerContractValidator`: Changes only when eligibility rules change
- `PlayerNameDecorator`: Changes only when naming conventions change
- `PlayerInjuryCalculator`: Changes only when injury date logic changes

### Open/Closed Principle (OCP)
Classes are open for extension but closed for modification:
- New validators can be added without modifying existing ones
- New calculators can be added without changing existing calculation logic
- The facade pattern allows new functionality to be added through composition

### Liskov Substitution Principle (LSP)
The refactored `Player` class maintains the same interface as the original, so it can be substituted anywhere the original was used without breaking functionality.

### Interface Segregation Principle (ISP)
Each class has a focused interface with only the methods relevant to its responsibility. Clients depend only on the interfaces they need.

### Dependency Inversion Principle (DIP)
The `Player` facade types its collaborator properties to concrete classes. The constructor creates the contract calculator, contract validator, name decorator and injury calculator, and `initialize()` creates the repository.

## Benefits

1. **Testability**: Each class can be tested in isolation with focused unit tests
2. **Maintainability**: Changes to one aspect (e.g., salary calculations) don't affect others
3. **Readability**: Clear class names indicate purpose
4. **Reusability**: Specialized classes can be used independently
5. **Extensibility**: New functionality can be added without modifying existing code
6. **Backward Compatibility**: Existing code continues to work unchanged

## Testing

All classes have comprehensive unit tests:
- **Total Tests**: 647 test cases in the `Player Module Tests` suite (run 2026-11-28)
- **Coverage**: All public methods are tested
- **Test Location**: `/ibl5/tests/Player/`

Run tests:
```bash
cd ibl5
vendor/bin/phpunit --testsuite="Player Module Tests"
```

## Migration Guide

For developers working with the Player class:

### No Changes Required for Existing Code
The refactoring maintains complete backward compatibility. All existing code using the `Player` class continues to work without modification.

### Using New Classes Directly
If you need to use the specialized classes directly:

```php
// Example: Using PlayerContractCalculator directly (phase-blind — raw cy)
$calculator = new PlayerContractCalculator();
$salary = $calculator->getCurrentSeasonSalary($playerData);

// Example: Phase-aware usage (shifts +1 during Playoffs/Draft/Free Agency)
$calculator = new PlayerContractCalculator($season);
$salary = $calculator->getCurrentSeasonSalary($playerData);

// Example: Using PlayerContractValidator directly
$validator = new PlayerContractValidator();
if ($validator->canRenegotiateContract($playerData)) {
    // Renegotiate logic
}

// Example: Using PlayerRepository directly
$repository = new PlayerRepository($db);
$playerData = $repository->loadByID(12345);
```

## Future Enhancements

Potential improvements for future iterations:
1. Add interfaces for each component (e.g., `ContractCalculatorInterface`)
2. Implement dependency injection container
3. Add caching layer to PlayerRepository
4. Extract database connection logic to a separate service
5. Add value validation to PlayerData
6. Consider immutability patterns for PlayerData

## View Architecture (Latest Update)

The Player module has an interface-driven view architecture. `PlayerViewFactory` creates the 13 views listed below.

### View Classes Created by `PlayerViewFactory`

`PlayerOverviewView`, `PlayerAwardsAndNewsView` and `PlayerOneOnOneView` live in `Player/Views/`, with interfaces in `Player/Contracts/`. The other ten live in `Player/Stats/Views/`, with interfaces in `Player/Stats/Contracts/`.

| View Class | Interface | Description |
|------------|-----------|-------------|
| PlayerOverviewView | PlayerOverviewViewInterface | Main player page with ratings and game log |
| PlayerSimStatsView | PlayerSimStatsViewInterface | Sim-by-sim season statistics |
| PlayerRegularSeasonTotalsView | PlayerRegularSeasonTotalsViewInterface | Season totals table |
| PlayerRegularSeasonAveragesView | PlayerRegularSeasonAveragesViewInterface | Season averages table |
| PlayerPlayoffTotalsView | PlayerPlayoffTotalsViewInterface | Playoff totals by year |
| PlayerPlayoffAveragesView | PlayerPlayoffAveragesViewInterface | Playoff per-game averages |
| PlayerHeatTotalsView | PlayerHeatTotalsViewInterface | H.E.A.T. competition totals |
| PlayerHeatAveragesView | PlayerHeatAveragesViewInterface | H.E.A.T. per-game averages |
| PlayerOlympicTotalsView | PlayerOlympicTotalsViewInterface | Olympics totals by year |
| PlayerOlympicAveragesView | PlayerOlympicAveragesViewInterface | Olympics per-game averages |
| PlayerRatingsAndSalaryView | PlayerRatingsAndSalaryViewInterface | Rating history and salary |
| PlayerAwardsAndNewsView | PlayerAwardsAndNewsViewInterface | Awards list and news articles |
| PlayerOneOnOneView | PlayerOneOnOneViewInterface | One-on-one game results |

### PlayerViewFactory

Central factory for creating view instances with proper dependency injection:

```php
// Create factory with repositories
$factory = new PlayerViewFactory($playerRepository, $statsRepository, $commonRepository);

// Create view by page type
$view = $factory->createView(PlayerPageType::PLAYOFF_TOTALS);

// Render the view
echo $view->renderTotals($playerName);
```

### PlayerStatsRepository

New repository for player statistics data access:

```php
$statsRepository = new PlayerStatsRepository($mysqli_db);

// Get historical stats by season
$history = $statsRepository->getHistoricalStats($playerID);

// Get playoff stats
$playoffs = $statsRepository->getPlayoffStats($playerName);

// Get career averages
$careerAvg = $statsRepository->getSeasonCareerAveragesById($playerID);
```

### Test Coverage

The view architecture includes comprehensive unit tests:
- `PlayerViewFactoryTest.php` - 15 tests for factory pattern
- `PlayerStatsRepositoryTest.php` - 11 tests for stats repository

**Total Player Module Tests**: 647 tests, 1840 assertions (run 2026-11-28)
