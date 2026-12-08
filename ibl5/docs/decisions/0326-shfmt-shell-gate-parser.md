---
description: Parse shell with a pinned shfmt through one Python walker in the claude-cli and pipefail gates, and fail closed when shfmt is missing.
last_verified: 2026-12-06
---

# ADR-0326: Parse shell with pinned shfmt in the claude-cli and pipefail gates

**Status:** Accepted
**Date:** 2026-12-06
**Deciders:** Owner

## Context

`bin/check-claude-cli-invocation` carried a 190-line awk lexer, and `bin/check-pipefail-grep-q` carried regex quote masking. Each gate read shell text its own way, and each quoting bypass needed its own fix. The spellings `$'\x2d--'`, a bare `\--` and an empty `''` prefix all name a flag that the lexer did not decode (PRs 4317, 4507 and 4462). Every fix grew the hand-rolled parser and left the next spelling open.

## Decision

Both gates read shell through `bin/lib/shell-words.py`, a stdlib Python walker over the JSON syntax tree of shfmt v3.15.0. The walker emits a `tokens` view for the claude-cli gate and a `pipes` view for the pipefail gate. `bin/lib/shfmt.pin` is the one place the version and per-platform checksums live. `bin/install-shfmt` installs the pinned binary into `~/.cache/ibl5`, and the walker checks that path itself, so launchd and pre-push runs need no PATH entry. Neither gate keeps a fallback parser. A missing or wrong-version shfmt (walker exit 3) or a file that does not parse (exit 4) makes the gate exit non-zero and name `bin/install-shfmt`.

## Alternatives Considered

- **A better hand parser.** Keep patching the awk lexer and the quote masking. Rejected because each new quoting spelling needs another fix, and that is how both gates got here.
- **jq or per-gate parsing of the shfmt JSON.** Each gate decodes words on its own. Rejected because two decoders of the same tree drift, and one walker gets its own tests.
- **setup-go and `go install` in CI.** Build shfmt per job. Rejected because it needs a Go toolchain per job, and the Mac would run a different binary than CI.
- **A fallback to the old lexer.** Use it when shfmt is missing. Rejected because it keeps the bypass-prone code alive and lets a missing tool weaken both gates unseen.

## Consequences

- Positive: a maintained bash grammar decodes `$'...'`, backslash and split-quote spellings, so those bypasses close for both gates.
- Positive: the version and checksums have one owner, so the Mac and CI run the same binary.
- Negative: a new external tool on the Mac and on every CI job that runs either gate, installed by `bin/install-shfmt`.
- Negative: both gates exit non-zero until shfmt is installed. This is deliberate.

## References

- `bin/lib/shell-words.py`, `bin/lib/shfmt.pin`, `bin/install-shfmt`
- `bin/check-claude-cli-invocation`, `bin/check-pipefail-grep-q`
- `bin/test-shell-words`
