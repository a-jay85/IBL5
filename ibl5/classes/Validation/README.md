---
description: Cross-cutting validation primitives used by 3+ modules
last_verified: 2026-12-23
---

# Validation

Cross-cutting validation primitives: `CommonValidator`, `ValidationError`, `ValidationResult` and `ValidationResultWithContext`. Used by 3+ modules. Domain validators (FreeAgency, Negotiation, Waivers) live in their home modules and may depend on these.
