"""comment_diff: prove a nit fix touches only comment lines (Python tokenizer, bash parser)."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness import comment_diff
from harness.comment_diff import FileChange, changes_between, comment_only


def _fc(pre: str, post: str, path: str = "x.sh", status: str = "M") -> FileChange:
    a, b = pre.split("\n"), post.split("\n")
    rows = [i + 1 for i, (x, y) in enumerate(zip(a, b)) if x != y]
    removed = rows + list(range(len(b) + 1, len(a) + 1))
    added = rows + list(range(len(a) + 1, len(b) + 1))
    return FileChange(path=path, status=status, pre=pre, post=post, removed=removed, added=added)


def test_python_comment_edit_passes_docstring_fails():
    """A docstring is a tokenize.STRING token, so it counts as code; the test fails if the
    COMMENT check also admits tokenize.STRING."""
    pre ="def f():\n    # old wording\n    return 1\n"
    post = "def f():\n    # new wording\n    return 1\n"
    assert comment_only([_fc(pre, post, "m.py")]) == (True, "")
    pre = 'def f():\n    """Old doc."""\n    return 1\n'
    post = 'def f():\n    """New doc."""\n    return 1\n'
    ok, why = comment_only([_fc(pre, post, "m.py")])
    assert ok is False and "code line" in why


def test_python_comment_that_cuts_a_backslash_continuation_is_rejected():
    """Every changed row is a comment token, so only the AST compare can catch the code change."""
    for tail, reason in (("+ b", "code-changed"), ("    + b", "unparsed")):
        pre = f"x = a \\\n{tail}\n"
        post = f"x = a \\\n# note\n{tail}\n"
        ch = FileChange(path="m.py", status="M", pre=pre, post=post, removed=[], added=[2])
        assert comment_only([ch]) == (False, f"m.py: {reason}")


def test_shell_hash_line_in_heredoc_or_string_is_code():
    pre = "#!/bin/bash\ncat <<EOF\n# keep a\nEOF\n"
    post = "#!/bin/bash\ncat <<EOF\n# keep b\nEOF\n"
    assert comment_only([_fc(pre, post)]) == (False, "x.sh: code-changed")
    pre = '#!/bin/bash\necho "start\n# old\nend"\n'
    post = '#!/bin/bash\necho "start\n# new\nend"\n'
    assert comment_only([_fc(pre, post)]) == (False, "x.sh: code-changed")


def test_shell_comment_edit_beside_heredoc_passes():
    pre = ("#!/usr/bin/env bash\n# Ticks the watch: old comment\nnow=`date +%s`\n"
           "cat <<EOF\n# not a comment $now\nEOF\n")
    post = ("#!/usr/bin/env bash\n# Ticks the watch: new comment\nnow=`date +%s`\n"
            "cat <<EOF\n# not a comment $now\nEOF\n")
    assert comment_only([_fc(pre, post)]) == (True, "")


def test_shebang_edit_is_not_comment_only():
    """Any `#!` line is a shebang; the test fails if the check narrows to startswith("#!!")."""
    pre ="#!/bin/bash\necho hi\n"
    post = "#!/usr/bin/env bash\necho hi\n"
    ok, why = comment_only([_fc(pre, post)])
    assert ok is False and "shebang" in why


def test_directive_comment_is_not_comment_only():
    pre = "#!/bin/bash\n\nx=1\n"
    post = "#!/bin/bash\n# shellcheck disable=SC2034\nx=1\n"
    ok, why = comment_only([_fc(pre, post)])
    assert ok is False and "directive" in why
    post = "#!/bin/bash\n# fix typo\nx=1\n"
    assert comment_only([_fc(pre, post)]) == (True, "")


def test_unknown_language_is_not_comment_only():
    pre = "<?php\nclass A {\n    public function x() {}\n}\n"
    post = "<?php\nclass A {\n    #[Route('/x')]\n}\n"
    ok, why = comment_only([_fc(pre, post, "A.php")])
    assert ok is False and "unknown language" in why
    ok, why = comment_only([_fc("# Title\n\nbody\n", "# New title\n\nbody\n", "README.md")])
    assert ok is False and "unknown language" in why


def test_added_file_is_not_comment_only():
    ch = FileChange(path="new.sh", status="A", pre="", post="# only a comment\n", removed=[], added=[1])
    ok, why = comment_only([ch])
    assert ok is False and "status A" in why


def test_extensionless_file_uses_shebang():
    pre = "#!/usr/bin/env bash\n# old\necho hi\n"
    post = "#!/usr/bin/env bash\n# new\necho hi\n"
    assert comment_only([_fc(pre, post, "bin/tool")]) == (True, "")
    pre = "#!/usr/bin/env node\n# old\n"
    post = "#!/usr/bin/env node\n# new\n"
    ok, why = comment_only([_fc(pre, post, "bin/tool")])
    assert ok is False and "unknown language" in why


def test_changes_between_reads_real_commit(tmp_path):
    repo = str(tmp_path)

    def git(*args):
        subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", *args],
                       check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "a.sh").write_text("#!/bin/bash\n# one\necho a\n# two\n")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    (tmp_path / "a.sh").write_text("#!/bin/bash\n# one\necho a\n# TWO\n")
    (tmp_path / "b.py").write_text("# new file\n")
    git("add", "-A")
    git("commit", "-q", "-m", "head")
    changes = changes_between(repo, base, "HEAD")
    assert changes is not None
    by_path = {c.path: c for c in changes}
    assert by_path["b.py"].status == "A"
    assert by_path["b.py"].pre == ""
    assert by_path["a.sh"].status == "M"
    assert by_path["a.sh"].removed == [4]
    assert by_path["a.sh"].added == [4]
    assert by_path["a.sh"].post.endswith("# TWO\n")
    assert changes_between(repo, "no-such-rev", "HEAD") is None


def test_shell_parse_ignores_bash_env(tmp_path, monkeypatch):
    canary = tmp_path / "canary"
    env_file = tmp_path / "env.sh"
    env_file.write_text(f"touch {canary}\n")
    monkeypatch.setenv("BASH_ENV", str(env_file))
    pre = "#!/bin/bash\n# old\necho hi\n"
    post = "#!/bin/bash\n# new\necho hi\n"
    assert comment_only([_fc(pre, post)]) == (True, "")
    assert not canary.exists()
    # Under -n bash still reads BASH_ENV, and a broken one writes to stderr. With the
    # caller's env passed through, that stderr turns a clean comment edit into "unparsed".
    bad_env = tmp_path / "bad_env.sh"
    bad_env.write_text("if then\n")
    monkeypatch.setenv("BASH_ENV", str(bad_env))
    assert comment_only([_fc(pre, post)]) == (True, "")


def test_unparsable_shell_is_not_comment_only():
    pre = "# a\nif then\n"
    post = "# b\nif then\n"
    ok, why = comment_only([_fc(pre, post)])
    assert ok is False and "unparsed" in why
    assert comment_diff._shell_code(pre) is None
