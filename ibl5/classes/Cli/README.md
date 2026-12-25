---
description: Utility classes for command-line scripts, covering unknown-flag rejection and Lighthouse audit URLs, thresholds, reports and baseline commits.
last_verified: 2026-12-23
---

# Cli

Provides utility classes for command-line scripts. These classes have no module entry point.

Page code must not load a class from this folder. The `human-signoff` check skips these files, and `ibl5/tests/Cli/CliNamespacePageIsolationTest.php` fails when a page uses one. Move a class out of `Cli/` before a page needs it.

## Flag guard

`CliFlagGuard` rejects unknown CLI flags. Its `assertKnown()` method takes `$argv` and an allow-list. An allow-list entry ending in `=` accepts any value for that flag. Scanning stops at `--`. Positional arguments and a lone `-` are ignored. An unknown flag raises an `InvalidArgumentException` that lists the unknown and accepted options. Scripts in `ibl5/bin/` and `ibl5/scripts/` call the guard. The calling script catches the exception, writes the message to STDERR and exits 2.

## Lighthouse audit

These classes support the Lighthouse audit scripts that CI runs. `LighthouseUrls` builds the audit URL lists. `LighthouseThresholds` defines a minimum score and a warn or error level for performance, accessibility and best-practices. It also defines a warn limit for Largest Contentful Paint (LCP), Total Blocking Time (TBT) and page weight. `LighthouseManifestMetrics` copies those three numbers from each Lighthouse report into its manifest entry. `LighthouseAuditReportFormatter` turns an audit manifest into a report title and a Markdown body. `LighthouseBaselineCommitResolver` names the commit that a downloaded baseline was audited at. It reads a JSON list of GitHub artifacts and picks the newest non-expired `master` artifact. It returns that artifact's `head_sha`. It returns null when the input is invalid, no artifact qualifies or the value is not a 40-character lowercase hex SHA.
