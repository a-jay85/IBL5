"""`hold_trigger:` frontmatter parsing. The conformance reminder names these tokens
(`_hold_trigger_reminder`), so a miss must never yield a token."""
from harness.planfile import frontmatter_hold_triggers


def test_hold_triggers_parses_comma_list():
    content = "---\nauto_merge: false\nhold_trigger: security-surface, golden-snapshot\n---\n# T\n"
    assert frontmatter_hold_triggers(content) == ("security-surface", "golden-snapshot")


def test_hold_triggers_absent_returns_empty():
    assert frontmatter_hold_triggers("---\nauto_merge: false\n---\n# T\n") == ()
    assert frontmatter_hold_triggers("# No frontmatter\n") == ()
    assert frontmatter_hold_triggers("") == ()


def test_hold_triggers_near_miss_kept_as_unknown_token():
    content = "---\nauto_merge: false\nhold_trigger: security-surface and ui\n---\n# T\n"
    assert frontmatter_hold_triggers(content) == ("security-surface and ui",)
    body_only = "---\nauto_merge: false\n---\n# T\n\nhold_trigger: ui\n"
    assert frontmatter_hold_triggers(body_only) == ()


def test_hold_triggers_drops_trailing_comment():
    content = "---\nhold_trigger: security-surface, ui # was, golden-new\n---\n"
    assert frontmatter_hold_triggers(content) == ("security-surface", "ui")
    assert frontmatter_hold_triggers("---\nhold_trigger: # none\n---\n") == ()
    assert frontmatter_hold_triggers("---\nhold_trigger: a#b\n---\n") == ("a#b",)
