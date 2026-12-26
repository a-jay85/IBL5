---
description: Annual IBL draft process — repository, validator, processor, view, service, and controller with interface-driven architecture.
last_verified: 2026-12-26
---

# Draft Module Architecture

**Last Updated:** June 28, 2026  
**Test Coverage:** `ibl5/tests/Draft/`  
**Architecture Pattern:** Interface-Driven Architecture with Repository/Service/View/Controller classes

## Overview

The Draft module manages the annual IBL draft process with complete separation of concerns. All classes implement interfaces that define their contracts, enabling clear documentation and easy testing.

## Architecture Overview

```
Draft Module (Interface-Driven Architecture)
├── Contracts/ (Interface Definitions)
│   ├── DraftRepositoryInterface
│   ├── DraftValidatorInterface
│   ├── DraftProcessorInterface
│   ├── DraftViewInterface
│   ├── DraftServiceInterface
│   └── DraftControllerInterface
├── Dto/
│   └── DraftBoardData
├── DraftPick (row-mapping value object, no interface; used by Team page data preparation)
├── ProspectName (the one rule for a shared prospect name, the draft year the class belongs to, and the 32-character name cut)
└── Implementation Classes
    ├── DraftRepository (implements DraftRepositoryInterface)
    ├── DraftValidator (implements DraftValidatorInterface)
    ├── DraftProcessor (implements DraftProcessorInterface)
    ├── DraftView (implements DraftViewInterface)
    ├── DraftService (implements DraftServiceInterface) — read-path orchestration
    └── DraftController (implements DraftControllerInterface) — auth gate + write path
```

## Interface-Driven Architecture Benefits

1. **Single Source of Truth** - Interface defines contract, implementation is detail
2. **LLM Readability** - Interfaces are scannable and self-documenting
3. **Clear Responsibilities** - Each interface shows exactly what a class does
4. **Type Safety** - Enforces method signatures at runtime
5. **Testability** - Mock interfaces easily, test contracts
6. **Maintainability** - Changes visible at interface level first

## Classes and Interfaces

### DraftRepositoryInterface / DraftRepository
**Responsibility:** All database operations for draft functionality

**Location:** `/ibl5/classes/Draft/Contracts/DraftRepositoryInterface.php` | `/ibl5/classes/Draft/DraftRepository.php`

**Public Methods:**
```php
getCurrentDraftSelection(int $draftYear, int $draftRound, int $draftPick): ?string
updateDraftTable(string $playerName, string $date, int $draftYear, int $draftRound, int $draftPick): bool  // writes only when the slot's player is ''
updateRookieTable(int $draftClassId, string $teamName): bool
createPlayerFromDraftClass(int $draftClassId, string $teamName, int $draftYear, int $draftRound, int $draftPick): bool
getDraftClassPlayerById(int $draftClassId): ?array
getAllDraftClassPlayers(): array
getCurrentDraftPick(int $draftYear): ?array
getCurrentOwnerOfDraftPick(int $draftYear, int $draftRound, int $teamIdOfDraftPickOrigin): ?string
getOriginTeamIdForPick(int $draftYear, int $draftRound, int $draftPick): ?int
```

**Key Implementation Details:**
- Uses prepared statements through `BaseMysqliRepository`
- Private method `getNextAvailablePid()` manages temporary PIDs (90000+)
- Maps ibl_draft_class columns to ibl_plr for player creation

---

### DraftValidatorInterface / DraftValidator
**Responsibility:** Input validation and error handling

**Location:** `/ibl5/classes/Draft/Contracts/DraftValidatorInterface.php` | `/ibl5/classes/Draft/DraftValidator.php`

**Public Methods:**
```php
validateDraftSelection(?string $playerName, ?string $currentDraftSelection, bool $isPlayerAlreadyDrafted = false): ValidationResult
```

**Key Implementation Details:**
- Three-step validation: player selected → pick available → player not drafted
- Returns immutable `ValidationResult` — `isValid()` for success, `getErrors()` for failure messages
- No mutable state; each call is independent

---

### DraftProcessorInterface / DraftProcessor
**Responsibility:** Business logic for announcements and messages

**Location:** `/ibl5/classes/Draft/Contracts/DraftProcessorInterface.php` | `/ibl5/classes/Draft/DraftProcessor.php`

**Public Methods:**
```php
createDraftAnnouncement(int $draftPick, int $draftRound, int $seasonYear, string $teamName, string $playerName): string
createNextTeamMessage(string $baseMessage, ?int $discord_id, ?int $seasonYear): string
createTeamOnTheClockMessage(string $baseMessage, string $teamName): string
getSuccessMessage(string $message): string
getDatabaseErrorMessage(): string
```

**Key Implementation Details:**
- Formats announcements in Markdown for Discord
- Separates base message from next-team/completion logic
- Names the next team without a mention when its GM has no Discord ID
- Escapes nothing: `getSuccessMessage()` puts its argument, team and player names included, into HTML as-is

---

### DraftViewInterface / DraftView
**Responsibility:** HTML rendering and user interface

**Location:** `/ibl5/classes/Draft/Contracts/DraftViewInterface.php` | `/ibl5/classes/Draft/DraftView.php`

**Public Methods:**
```php
renderValidationError(string $errorMessage): string
renderDraftInterface(array $players, string $teamLogo, ?string $pickOwner, ?int $draftRound, ?int $draftPick, int $seasonYear, int $teamid): string
renderPlayerTable(array $players, string $teamLogo, string $pickOwner): string
getRetryInstructions(string $errorMessage): string
hasUndraftedPlayers(array $players): bool
```

**Key Implementation Details:**
- Uses `Security\HtmlSanitizer::safeHtmlOutput()` for XSS prevention
- Player table supports 27 columns (stats and ratings)
- Drafted players shown as strikethrough and disabled
- Only team owning pick can select undrafted players

---

### DraftControllerInterface / DraftController
**Responsibility:** Auth gate, read-path display via DraftService, and write-path draft selection

**Location:** `/ibl5/classes/Draft/Contracts/DraftControllerInterface.php` | `/ibl5/classes/Draft/DraftController.php`

**Public Methods:**
```php
main(mixed $user): void
displayDraftBoard(string $username): void
submitSelection(array $post, mixed $user): string
handleDraftSelection(string $teamName, ?int $draftClassId, int $draftRound, int $draftPick): string
```

**Workflow (write path):**
1. `submitSelection()` enforces five guards in order: logged in, CSRF token, POST team equals session team, session team owns the posted slot, posted slot is the first empty slot for the year (`getCurrentDraftPick()`). It narrows POST values, then delegates to `handleDraftSelection()`.
2. Get current draft selection (if any)
3. Look up the prospect by the posted `ibl_draft_class` id and check it is not already drafted
4. Validate selection (player, pick, status)
5. If valid: update all three database tables
6. The `ibl_draft` UPDATE carries `AND player = ''`. Zero affected rows means another submit filled the slot first, and the transaction rolls back.
7. Send Discord notifications to #general-chat and #draft-picks
8. Return HTML response (success or error)

---

## Database Tables

**ibl_draft** - Active draft structure
- `round` - Round number
- `pick` - Pick number within round
- `team` - Original team for this pick. The current owner of a traded pick is `ibl_draft_picks.ownerofpick`
- `player` - Selected player (empty = available)
- `date` - Selection timestamp

**ibl_draft_class** - Prospect roster
- `name`, `pos`, `team` - Player identity
- `drafted` - Status flag (0 = available, 1 = drafted)
- `oo`, `r_drive_off`, `po`, `r_trans_off` - Offensive ratings (outside, drive, post, transition)
- `od`, `dd`, `pd`, `td` - Defensive ratings (outside, drive, post, transition)
- `age`, `sta`, `talent`, `skill`, `intangibles` - Attributes
- Stats columns: `fga`, `fgp`, `fta`, `ftp`, `tga`, `tgp`, `orb`, `drb`, `ast`, `stl`, `tvr`, `blk`

**ibl_plr** - Main player table
- Drafted players get temporary PIDs (90000+)
- Ratings mapped from ibl_draft_class
- Contract fields (cy1-cy6) initialized to 0

---

## Type Hints and Declarations

All classes use:
- `declare(strict_types=1)` for strict type checking
- Complete parameter type hints (int, string, bool, array, ?type)
- Return type hints on all methods (: type, : ?type, : void)
- No mixed types or untyped parameters

---

## Testing

**Test Files:** every `*Test.php` file in `ibl5/tests/Draft/`.

**Run Tests:**
```bash
cd ibl5
vendor/bin/phpunit --testsuite "Draft Module Tests"
```

**Test Examples:**
- Draft selection validation with multiple conditions
- Database query execution
- Message formatting with proper Markdown
- HTML rendering with XSS prevention

---

## Security

### SQL Injection Prevention
- The repository binds all input through prepared statements

### XSS Prevention
- `DraftView` escapes error messages, team names, player names and positions with `Security\HtmlSanitizer`
- `DraftProcessor` does not escape. `getSuccessMessage()` returns the announcement, team and player names included, as raw HTML

### Authorization
- `submitSelection()` is the only entry point `ibl5/modules/Draft/index.php` calls for `op=select`, and it carries the five guards listed in the write workflow
- `handleDraftSelection()` has no guards of its own; call it only from `submitSelection()`
- The on-the-clock slot is read from `ibl_draft` on every submit; no POST field is trusted for it

---

## Usage Examples

### Check Draft Status
```php
$repository = new Draft\DraftRepository($db, $commonRepository);
$currentPick = $repository->getCurrentDraftPick($season->endingYear);
if ($currentPick === null) {
    echo "Draft is complete!";
} else {
    // $currentPick['team'] is the original team, which is wrong for a traded pick
    $teamOnTheClock = $repository->getCurrentOwnerOfDraftPick(
        $season->endingYear,
        $currentPick['round'],
        $currentPick['teamid']  // origin team ID
    );
    echo "Team on clock: " . ($teamOnTheClock ?? 'unknown');
}
```

### Display Draft Interface
```php
$repository = new Draft\DraftRepository($db, $commonRepository);
$view = new Draft\DraftView();

$players = $repository->getAllDraftClassPlayers();
$pick = $repository->getCurrentDraftPick($season->endingYear);
$pickOwner = $pick === null ? null : $repository->getCurrentOwnerOfDraftPick(
    $season->endingYear,
    $pick['round'],
    $pick['teamid']  // origin team ID
);

// The viewing user's team, not necessarily the team on the clock
$currentTeam = $commonRepository->getTeamnameFromUsername($username) ?? '';
$teamID = $commonRepository->getTidFromTeamname($currentTeam) ?? 0;

$html = $view->renderDraftInterface(
    $players,
    $currentTeam,
    $pickOwner,
    $pick['round'] ?? null,
    $pick['pick'] ?? null,
    $season->endingYear,
    $teamID
);
echo $html;
```

### Handle Draft Selection
```php
$factory = \Module\ModuleServices::current()->factory(\Module\Factories\DraftFactory::class);
$controller = $factory->controller();
$html = $controller->submitSelection($_POST, $user);  // auth + CSRF + ownership + on-the-clock guarded
echo $html;  // HTML response (success or error message)
```

---

## Code Quality Metrics

**Current State:**
- 6 implementation classes + 6 interfaces (DraftService + DraftController added; DraftController replaces DraftSelectionHandler)
- DraftRepository - database operations
- DraftView - UI rendering
- DraftController - auth gate + write-path orchestration
- DraftService - read-path orchestration (extracted from index.php)

**Interface Documentation:**
- All interfaces have complete PHPDoc
- All methods documented with behavior, parameters, returns
- Edge cases and important behaviors explained
- Usage examples provided for complex methods

---

## Future Enhancements

1. **Redis Caching** - Cache draft class and standings during draft
2. **Draft Undo** - Implement pick reversal for corrections
3. **Draft Analytics** - Track pick value and team strategies
4. **API Endpoints** - RESTful API for mobile applications
5. **Batch Drafting** - Support commissioner-driven rapid draft mode
6. **Trade Validation** - Validate pick trades during draft
7. **Email Notifications** - Automated email to team owners

---

## References

- Contracts: `ibl5/classes/Draft/Contracts/`
- Database Guide: `ibl5/docs/DATABASE_GUIDE.md`
- Test Suite: `tests/Draft/`
- Interface Pattern: See Player module (`ibl5/classes/Player/README.md`)
- Architecture Standards: `.claude/rules/` and `CLAUDE.md`
