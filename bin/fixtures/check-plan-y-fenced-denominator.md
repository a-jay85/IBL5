---
impl_model: sonnet
auto_merge: true
---
# Fixture: gate XM tmp lint

## Verification Matrix

```text
| # | What to verify | Test type | Timing | Test file / location |
|---|----------------|-----------|--------|----------------------|
| 91 | fenced example row 91 asserts nothing | CLI-executable | post-impl | `true` |
| 92 | fenced example row 92 asserts nothing | CLI-executable | post-impl | `true` |
| 93 | fenced example row 93 asserts nothing | CLI-executable | post-impl | `true` |
| 94 | fenced example row 94 asserts nothing | CLI-executable | post-impl | `true` |
```

| # | What to verify | Test type | Timing | Test file / location |
|---|----------------|-----------|--------|----------------------|
| 1 | corpus scan printed 27 differing plans (one-time-check: corpus scan printed its counts) | CLI-executable | post-impl | `true` |
| 2 | baseline run printed 1716 plans (one-time-check: baseline run printed plan count) | CLI-executable | post-impl | `true` |
| 3 | the new gate exits 0 on the tree | CLI-executable | post-impl | `bin/check-fence-aware-matrix` |
