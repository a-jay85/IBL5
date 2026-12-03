---
description: PDO singleton for the delight-im/auth library, the shared mysqli repository base class, and SQL placeholder and statement-timeout helpers.
last_verified: 2026-12-02
---

# Database

Contains the `PdoConnection` class, which supplies a PDO singleton to the `delight-im/auth` library. It reads database credentials from config.php globals and exposes a `reset()` method for testability. `BaseMysqliRepository.php` in this directory is the shared mysqli repository base class (`Database\BaseMysqliRepository`) and is unrelated to the PDO connection. `SqlPlaceholders` holds fixed-width bound placeholder lists so an `IN (...)` clause stays a literal. `StatementTimeout` caps how long one SQL statement may run on a web-request connection, and CLI runs keep no cap.
