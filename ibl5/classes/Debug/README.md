---
description: Manages the debug overlay toggle and debug session state for admin use.
last_verified: 2026-12-22
---

# Debug

Manages the application debug overlay. `DebugController` handles toggle requests, requiring A-Jay admin authentication and CSRF validation before activating. `DebugSession` manages the "view all extensions" debug session state and only activates for A-Jay on a development server, as decided by `Utilities\ServerEnvironment`. The request's host name plays no part.
