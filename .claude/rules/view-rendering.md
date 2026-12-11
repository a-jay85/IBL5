---
description: HTML View class standards: output buffering, HtmlSanitizer::e(), and structural conventions.
paths: "**/*View.php"
last_verified: 2026-12-09
---

# View Rendering Rules

## Canonical View Examples
Reference these before building new Views:
- `FreeAgency/FreeAgencyView.php` — complex tables with sticky columns, team colors, footer rows
- `Player/Views/PlayerOverviewView.php` — cards, stats grids, repository-injected data
- `Voting/VotingSubmissionView.php` — confirmation/error pages with CSS classes

## Mechanical enforcement (PHPStan)

These rules fire in CI and PostToolUse — violating them blocks the PR before review:

| Rule | Identifier | Catches |
|---|---|---|
| `RequireEscapedOutputRule` | `ibl.unescapedOutput` | `echo`/`<?=` in `*View.php` without `HtmlSanitizer::e()` wrap or safe-value exception (cast, literal, whitelisted helper) |
| `BanInlineCssRule` | `ibl.inlineCss` | `<style>` blocks or `style="..."` attributes in PHP string literals (exception: `style="--..."` CSS custom properties) |
| `BanDeprecatedHtmlTagsRule` | `ibl.deprecatedHtmlTag` | `<b>`, `<i>`, `<center>`, `<font>`, `<u>` in PHP string literals |

Use semantic replacements: `<strong>`, `<em>`, `text-align: center` via CSS class, CSS font properties. When you need a new visual pattern, use the `d-` part from `.claude/rules/css-architecture.md` § One kit. Create a CSS class under `ibl5/design/components/` only when no part fits, and mark that markup line `design-ok: <reason>`. Do NOT work around the rule with a whitelist exception unless the helper is genuinely HTML-safe (see `RequireEscapedOutputRule::SAFE_STATIC_CALLS`).

**Moving the escape boundary INTO a helper requires a caller sweep.** When a helper starts calling `HtmlSanitizer::e()` itself, every caller that was pre-escaping its argument now double-encodes (`O'Brien` renders as `O&#039;Brien`); `RequireEscapedOutputRule` trusts the helper from the outside and cannot see it. Grep `HtmlSanitizer::e\|htmlspecialchars` across `ibl5/classes/` and check each call site before committing — PR #1106 internalized escaping in `renderPlayerCell`, updated one caller, and missed `SplitStats` and `PeriodAverages`.

For dynamic per-element values (team colors, widths), use CSS custom properties on a container: `style="--team-color-primary: #$color1;"` — the `style="--` prefix is whitelisted.

## View Class Structure

All View classes use output buffering with `ob_start()` / `ob_get_clean()`:

```php
public function renderSection(array $data): string
{
    ob_start();
    ?>
    <div class="existing-component-class">
        <h2><?= HtmlSanitizer::e($data['title']) ?></h2>
    </div>
    <?php
    return (string) ob_get_clean();
}
```

Delegate to UI helpers instead of building markup inline:
- `UI\TableStyles` — team-colored styling (row backgrounds, hover effects, CSS custom properties)
- `UI\TeamCellHelper` — team name cells with consistent formatting

CSRF hidden inputs are `name="_csrf_token"`, with the underscore. `CsrfGuard::getSubmittedToken()` reads `$_POST['_csrf_token']`, so a View that renders `generateRawToken()` under `name="csrf_token"` makes every write silently CSRF-reject with nothing logged (PR #1074). Copy `TradingView.php` or `FreeAgencyOfferView.php`; E2E specs that read the token must use the same name.

## CSS reuse

**Before writing new CSS**, check if a style already exists in `ibl5/design/`. Key files:
- `components/tables.css`, `components/cards.css`, `tokens/tokens.css`
- Use `d-` parts for buttons, form controls, cards, alerts, badges and tabs (`.claude/rules/css-architecture.md` § One kit). Keep `.ibl-data-table` for stat tables. `.ibl-stat-highlight` and `.ibl-title` have no `d-` twin and stay reusable.
- Module-specific table overrides go in their own partial, `design/components/tables/<module>.css` (for example `tables/contact-list.css`, `tables/record-holders.css`). `tables.css` holds only the shared base. Recipe: `ibl5/design/CSS_TABLE_MAP.md` § When to add a new module file

## Statistics Display
Use `BasketballStats\StatsFormatter` — see `php-classes.md` for method list.
