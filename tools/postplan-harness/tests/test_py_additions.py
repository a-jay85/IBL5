"""Tests for what a skip-fixer diff may add to Python tests."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harness.py_additions import PROCESS_READS, new_file_additions, unsafe_additions

BASE = """\
import os

LIMIT = 3


def test_old(tmp_path):
    x = LIMIT
    assert x
"""

NAMES = """\
from pathlib import Path

Path = str(Path)


def test_old(tmp_path):
    try:
        pass
    except ValueError as err:
        pass
    match 1:
        case captured:
            pass
    dict(keyed=1)
    assert "quoted"
"""

CLASSY = """\
import os


class TestA:
    def test_x(self):
        assert os
"""


def _reasons(base: str, fix: str) -> list[str]:
    return unsafe_additions("t.py", base.encode(), fix.encode())


@pytest.mark.parametrize(
    "line",
    [
        "_check = lambda x: None",
        "assert (y := 0) == 0",
        "y: int = 0",
        "x += 1",
        "y, z = 1, 2",
        "for y in []:\n        pass",
        "with open(os.devnull) as y:\n        pass",
        "try:\n        pass\n    except ValueError as y:\n        pass",
        "import json as y",
        "match x:\n        case y:\n            pass",
        "del x",
        "global LIMIT",
        "def inner():\n        pass",
        "class Inner:\n        pass",
        "mod.check = f",
        'd["k"] = 1',
        'setattr(os, "sep", "x")',
        "assert x < 9",
    ],
)
def test_existing_test_body_is_frozen(line: str) -> None:
    fix = BASE.replace("    assert x\n", f"    {line}\n    assert x\n")

    assert len(_reasons(BASE, fix)) == 1


def test_existing_test_body_is_frozen_for_a_changed_annotation() -> None:
    fix = BASE.replace("def test_old(tmp_path):", "def test_old(tmp_path) -> None:")

    assert len(_reasons(BASE, fix)) == 1


@pytest.mark.parametrize(
    "header",
    [
        '@pytest.mark.parametrize("n", [(y := 1)])\ndef test_new(n):',
        '@pytest.mark.parametrize("n", [1], ids=[(y := "a")])\ndef test_new(n):',
        "def test_new(n: (y := int)):",
        "def test_new(n) -> (y := None):",
        "def test_new(n=1):",
        '@pytest.mark.parametrize("n", [lambda: 1])\ndef test_new(n):',
        '@pytest.mark.parametrize("n", [y for y in (1, 2)])\ndef test_new(n):',
        '@pytest.mark.parametrize("n", product([1], [2]))\ndef test_new(n):',
        '@pytest.mark.skipif(True, reason="x")\ndef test_new(n):',
        "@wrapper\ndef test_new(n):",
    ],
)
def test_new_test_header_refused(header: str) -> None:
    fix = f"{BASE}\n\n{header}\n    assert n\n"

    assert len(_reasons(BASE, fix)) == 1


@pytest.mark.parametrize(
    "added",
    [
        "tmp_path = 1",
        "err = 1",
        "captured = 1",
        "keyed = 1",
        "quoted = 1",
        "import json as tmp_path",
        "from pathlib import Path",
        "from tests.helpers import anything",
        "from __future__ import annotations",
    ],
)
def test_reused_name_refused(added: str) -> None:
    assert len(_reasons(NAMES, f"{NAMES}\n\n{added}\n")) == 1


def test_reused_name_refused_beside_a_star_import() -> None:
    base = f"from os.path import *\n{BASE}"

    assert len(_reasons(base, f"{base}\n\nFRESH = 1\n")) == 1


@pytest.mark.parametrize(
    "fix",
    [
        CLASSY.replace("class TestA:\n", "class TestA:\n    LIMIT = 1\n\n"),
        CLASSY.replace("class TestA:\n", "class TestA:\n    def setUp(self):\n        pass\n\n"),
        CLASSY.replace("class TestA:\n", "class TestA(Base):\n"),
    ],
)
def test_existing_class_is_frozen(fix: str) -> None:
    assert len(_reasons(CLASSY, fix)) == 1
    assert len(_reasons(CLASSY, f"{CLASSY}\n    def test_y(self):\n        pass\n")) == 1


@pytest.mark.parametrize(
    "statement",
    [
        "pytestmark = pytest.mark.usefixtures('seed')\n",
        "@pytest.fixture(autouse=True)\ndef _seed():\n    pass\n",
    ],
)
def test_hidden_module_statement_refused(statement: str) -> None:
    base = f"import pytest\n\n{statement}\n\ndef test_old():\n    pass\n"
    fix = base.replace(statement, f'"""\n{statement}"""\n')

    # The order check also refuses this fix, so ask for this check's own reason.
    (reason,) = _reasons(base, fix)
    assert "is gone" in reason


SHARED = """\
import importlib
import os
import signal
import subprocess
import sys
from unittest.mock import patch

import pytest

from harness import case_count
from tests import mod


def test_old():
    pass
"""


@pytest.mark.parametrize(
    "body",
    [
        "global LIMIT",
        "mod.x = fake",
        "del mod.x",
        'mod.D["k"] = 1',
        "mod.D.update(a=1)",
        "m = mod.D\n    m.clear()",
        'd = {}\n    d["a"]["b"] = 1',
        "rows.append(1)",
        'setattr(mod, "x", 1)',
        's = setattr\n    s(mod, "x", 1)',
        'os.chdir("/")',
        'os.environ["A"] = "1"',
        'case_count.os.chdir("/")',
        'from os import chdir as c\n    c("/")',
        'sys.modules.pop("x")',
        'sys.path.insert(0, "x")',
        "signal.signal(1, fake)",
        "importlib.reload(mod)",
        'patch("x.y").start()',
        'from unittest.mock import patch as p\n    p("x").start()',
        'pytest.MonkeyPatch().setattr(mod, "x", 1)',
        "mod.f.__code__ = fake",
    ],
)
def test_shared_state_write_refused(body: str) -> None:
    fix = f"{SHARED}\n\ndef test_new(rows):\n    {body}\n"

    assert len(_reasons(SHARED, fix)) == 1


def test_shared_state_write_refused_across_methods_of_a_new_class() -> None:
    added = (
        "class TestNew:\n"
        "    def test_a(self):\n        x = []\n        x.append(1)\n\n"
        "    def test_b(self):\n        x.append(1)\n"
    )

    assert len(_reasons(SHARED, f"{SHARED}\n\n{added}")) == 1


@pytest.mark.parametrize(
    "body",
    [
        "calls = []\n\n    def fake(value):\n        calls.append(value)",
        'env = dict(os.environ)\n    env["A"] = "1"',
        'monkeypatch.setattr(os, "getcwd", fake)',
        'monkeypatch.setitem(sys.modules, "x", None)',
        'with patch.object(mod, "f"):\n        pass',
        'os.path.join("a", "b")',
        'subprocess.run([sys.executable, "-c", "1"], check=True)',
    ],
)
def test_own_state_write_accepted(body: str) -> None:
    fix = f"{SHARED}\n\ndef test_new(monkeypatch: pytest.MonkeyPatch):\n    {body}\n"

    assert _reasons(SHARED, fix) == []


@pytest.mark.parametrize(
    "added",
    [
        "class TestNew:\n    from unittest import mock\n\n    def test_a(self):\n        self.mock.patch('m.f', 1).start()\n",
        "class TestNew:\n    from os import putenv\n\n    def test_a(self):\n        self.putenv('A', '1')\n",
        "class TestNew:\n    class TestIn:\n        from os import putenv\n\n        def test_a(self):\n            self.putenv('A', '1')\n",
        "def test_new():\n    class Box:\n        from os import putenv\n\n    Box.putenv('A', '1')\n",
        "def test_new():\n    class Box:\n        if True:\n            from os import putenv\n\n    Box().putenv('A', '1')\n",
    ],
)
def test_import_in_a_class_body_refused(added: str) -> None:
    assert len(_reasons(SHARED, f"{SHARED}\n\n{added}")) == 1


@pytest.mark.parametrize(
    "line",
    [
        "from conftest import fake_repo",
        "import conftest",
        "from tests.helpers import make",
        "from . import helpers",
        "import test_other",
        "from harness import test_other",
    ],
)
@pytest.mark.parametrize(
    "shape",
    [
        "def test_new():\n    {}\n",
        "def test_new():\n    def load():\n        {}\n\n    load()\n",
        "class TestNew:\n    def test_a(self):\n        {}\n",
    ],
)
def test_helper_import_inside_a_new_test_refused(shape: str, line: str) -> None:
    assert len(_reasons(SHARED, f"{SHARED}\n\n{shape.format(line)}")) == 1


@pytest.mark.parametrize(
    ("header", "refused"),
    [
        ('@pytest.mark.parametrize("a", [Path("x"), pytest.param(1), dict(b=2)])\ndef test_new(a):', False),
        ("@pytest.mark.slow(3)\ndef test_new():", False),
        ('@pytest.mark.parametrize("a", [sorted([1])])\ndef test_new(a):', True),
        ('@pytest.mark.parametrize("a", [b for b in (1, 2)])\ndef test_new(a):', True),
        ('@pytest.mark.slow(Path("x"))\ndef test_new():', True),
        ('def test_new(a=Path("x")):', True),
        ("def test_new(a: str(1)):", True),
    ],
)
def test_call_in_a_new_header(header: str, refused: bool) -> None:
    base = f"from pathlib import Path\n{SHARED}"

    assert bool(_reasons(base, f"{base}\n\n{header}\n    pass\n")) is refused


@pytest.mark.parametrize("line", ["import json", "from harness import case_count as counted", "from pathlib import Path"])
def test_safe_import_inside_a_new_test_accepted(line: str) -> None:
    assert _reasons(SHARED, f"{SHARED}\n\ndef test_new():\n    {line}\n") == []


def test_repeat_of_an_old_helper_import_inside_a_new_test_accepted() -> None:
    base = f"from conftest import fake_repo\n{SHARED}"

    assert _reasons(base, f"{base}\n\ndef test_new():\n    from conftest import fake_repo\n") == []


def test_import_in_a_method_of_a_new_class_accepted() -> None:
    added = "class TestNew:\n    LIMIT = 3\n\n    def test_a(self):\n        import json\n        assert json.loads('3') == self.LIMIT\n"

    assert _reasons(SHARED, f"{SHARED}\n\n{added}") == []


def test_own_state_write_accepted_on_self_in_a_new_class() -> None:
    added = "class TestNew:\n    def test_a(self):\n        self.x = 1\n"

    assert _reasons(SHARED, f"{SHARED}\n\n{added}") == []


@pytest.mark.parametrize(
    "source",
    [
        "from harness import case_count\n\ncase_count.compare = lambda *a: []\n",
        "import sys\n\nsys.path.insert(0, \"x\")\n",
        "if True:\n    import x\n",
        "pytest_plugins = [\"x\"]\n",
        "def setup_module():\n    pass\n",
        "from x import *\n",
        "from threading import settrace as setup_module\n",
        "from threading import settrace as setUpModule\n",
        "import threading as pytest_plugins\n",
        "def tearDownModule():\n    pass\n",
        "test_a = print\n",
        "y = []\nfor x in y:\n    pass\n",
        "import os\n\n\ndef helper():\n    os.environ[\"A\"] = \"1\"\n",
    ],
)
def test_new_file_import_time_code_refused(source: str) -> None:
    assert new_file_additions("tests/test_new.py", source.encode())


@pytest.mark.parametrize("name", ["setup_module", "setUpModule", "tearDownModule"])
def test_import_bound_to_a_hook_name_refused(name: str) -> None:
    added = f"from threading import settrace as {name}\n"
    assert _reasons(BASE, f"{added}{BASE}\n\ndef test_new():\n    assert 1\n")


def test_reads_named_like_container_methods_accepted() -> None:
    added = "\n\ndef test_new():\n    made = dict.fromkeys(['a'], 1)\n    assert made\n"
    assert _reasons(BASE, BASE + added) == []


def test_new_file_ordinary_shapes_accepted() -> None:
    source = '''\
"""Docstring."""
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def thing(tmp_path):
    yield tmp_path


def helper(name, size=3):
    return name * size


class TestShapes(unittest.TestCase):
    def test_a(self):
        self.assertTrue(helper("a"))


@pytest.mark.parametrize("value", [1, 2])
def test_b(thing, value):
    assert value
'''
    assert new_file_additions("tests/test_new.py", source.encode()) == []


@pytest.mark.parametrize(
    "body",
    [
        "    x = LIMIT\n    x += [2]\n",
        "    e = os.environ\n    e |= {\"A\": \"b\"}\n",
        "    self = os.path\n    self.sep = 1\n",
    ],
)
def test_write_through_an_alias_refused(body: str) -> None:
    after = BASE + "\n\ndef test_new():\n" + body

    assert unsafe_additions("tests/test_x.py", BASE.encode(), after.encode())


def test_local_counter_accepted() -> None:
    after = BASE + "\n\ndef test_new():\n    total = 0\n    total += 1\n    assert total\n"

    assert unsafe_additions("tests/test_x.py", BASE.encode(), after.encode()) == []


FAKES = f"""{SHARED}

class Fake:
    def wipe(self):
        self.CHECKS = []


class TestOld:
    items = []

    def test_a(self):
        pass
"""


def _added_test(body: str, base: str = FAKES) -> list[str]:
    return _reasons(base, f"{base}\n\ndef test_new(client, monkeypatch):\n    {body}\n")


def _added_method(body: str) -> list[str]:
    return _reasons(FAKES, f"{FAKES}\n\nclass TestNew:\n    def test_b(self):\n        {body}\n")


@pytest.mark.parametrize(
    "body",
    [
        "def wipe(self):\n        self.CHECKS = []\n    wipe(mod)",
        "import json as self\n    self.CHECKS = []",
        "from tests import mod as self\n    self.CHECKS = []",
        "match mod:\n        case self:\n            self.CHECKS = []",
        "match [mod]:\n        case [*self]:\n            self.CHECKS = []",
        "match {}:\n        case {**self}:\n            self.CHECKS = []",
        "try:\n        pass\n    except ValueError as self:\n        self.CHECKS = []",
        "with mod as self:\n        self.CHECKS = []",
        "for self in [mod]:\n        self.CHECKS = []",
        "(self := mod)\n    self.CHECKS = []",
        "class self:\n        pass\n    self.CHECKS = []",
        "def wipe(*, self):\n        self.CHECKS = []\n    wipe(self=mod)",
        "def wipe(x, self):\n        self.CHECKS = []\n    wipe(1, mod)",
        "def wipe(*self):\n        self.CHECKS = []",
        "async def wipe(self):\n        self.CHECKS = []",
        "wipe = lambda self: [0 for self.CHECKS in [1]]\n    wipe(mod)",
        "class F:\n        @staticmethod\n        def go(self):\n            self.CHECKS = []\n    F.go(mod)",
        "class F:\n        @classmethod\n        def go(self):\n            self.CHECKS = []\n    F.go()",
        "class F:\n        def __new__(cls):\n            return mod\n        def go(self):\n            self.CHECKS = []",
        "class F:\n        def go(self):\n            self.CHECKS = []\n    F.go(mod)",
        "Fake.wipe(mod)",
        "type(Fake()).wipe(mod)",
        "f = Fake\n    f.wipe(mod)",
        "for f in [Fake]:\n        f.wipe(mod)",
        "match Fake:\n        case object(wipe=w):\n            w(mod)",
        "match mod.D:\n        case object(clear=wipe):\n            wipe()",
        "import os as monkeypatch\n    monkeypatch.chdir('/')",
        "from os import chdir as patch\n    with patch('/'):\n        pass",
    ],
)
def test_shared_state_write_through_a_bound_name_refused(body: str) -> None:
    assert len(_added_test(body)) == 1


def test_shared_state_write_through_self_in_a_plain_function_refused() -> None:
    assert len(_reasons(SHARED, f"{SHARED}\n\ndef test_new(self):\n    self.x = 1\n")) == 1
    assert new_file_additions("tests/test_new.py", b"def wipe(self):\n    self.CHECKS = []\n")


@pytest.mark.parametrize("added", ["import os as monkeypatch\n", "import json as self\n"])
def test_shared_state_name_imported_by_the_module_refused(added: str) -> None:
    fix = f"{SHARED}\n{added}\n\ndef test_new():\n    monkeypatch.chdir('/')\n    self.x = 1\n"

    assert _reasons(SHARED, fix)


@pytest.mark.parametrize(
    "body",
    [
        "self.items += [1]",
        "self.items |= {1}",
        "self.items *= 2",
        "self.items += 'ab'",
        "self.items += (1,)",
        "self.items[0] += [1]",
        "self.items += [1]\n        self.items = []",
        "if mod:\n            self.items = []\n        self.items += [1]",
        "self.items = []\n        self.reset()\n        self.items += [1]",
        "self.items = TestOld.items\n        self.items += [1]",
        "d = {'k': mod.L}\n        d['k'] += [1]",
        "def f():\n            x = []\n        class I:\n            x += [1]",
        "list = mod.get\n        x = list()\n        x.append(1)",
        "from mod import get as dict\n        x = dict()\n        x.clear()",
    ],
)
def test_shared_state_augmented_write_refused(body: str) -> None:
    assert len(_added_method(body)) == 1


@pytest.mark.parametrize(
    "body",
    [
        "self.items = []\n        self.items += [1]",
        "self.seen = {}\n        self.seen |= {'a': 1}",
        "self.count = 0\n        self.count += 1",
        "self.count = 0\n        def hit():\n            self.count += 1",
        "d = {}\n        d['k'] = 0\n        d['k'] += 1",
        "class F:\n            def go(self):\n                self.calls = 1\n        f = F()\n        f.go()",
        "fake = lambda self: 1",
        "f = Fake()\n        f.wipe()",
    ],
)
def test_own_state_write_on_self_accepted(body: str) -> None:
    assert _added_method(body) == []


@pytest.mark.parametrize(
    "body",
    [
        "import re\n    assert re.compile('a')",
        "from re import compile\n    assert compile('a')",
        "import urllib.request\n    assert urllib.request.Request('http://x')",
        "from urllib import request\n    assert request.Request('http://x')",
        "client.request('GET', '/')",
        "client.patch('/a')",
        "c = Fake()\n    c.patch('/a')",
        "assert client.vars",
        "assert client.eval('1')",
        "assert mod.compile('a')",
        "assert client.exec('a')",
        "vars = 1\n    assert vars",
        "assert client.warnings",
        "from os.path import join\n    assert join('a', 'b')",
        "import os.path as p\n    assert p.join('a', 'b')",
        "with patch('a.b'):\n        pass",
        "import unittest.mock\n    with unittest.mock.patch('a.b'):\n        pass",
        "import types\n    ns = types.SimpleNamespace(a=1)\n    ns.a = 2",
        "import ast\n    assert ast.keyword and ast.operator and ast.Name._fields",
        "import collections\n    assert collections.abc.Mapping",
        "assert case_count._private(1)",
        "from collections import namedtuple\n    Row = namedtuple('Row', 'a')\n    assert Row(1)._replace(a=2) and Row._fields",
        "d = dict()\n    d['a'] = case_count.load()\n    client.patch('/a')",
        "class A:\n        def f(self):\n            self.LIMIT = 1\n        def g(self):\n            self.f()\n    A().g()",
        "class A:\n        @property\n        def f(self):\n            self.LIMIT = 1\n    assert A().f is None",
        "reader = io.StringIO('a')\n    reader.skip(3)",
    ],
)
def test_own_state_harmless_spelling_accepted(body: str) -> None:
    assert _added_test(body) == []


@pytest.mark.parametrize(
    "body",
    [
        "compile('a', 'b', 'exec')",
        "eval('1')",
        "vars(mod)",
        "[0 for eval in []]\n    eval('1')",
        "def f():\n        eval = 1\n    eval('1')",
        "class I:\n        eval = eval",
        "import unittest.mock\n    unittest.mock.patch('a.b').start()",
        "from unittest import mock\n    m = mock\n    m.patch('a.b').start()",
        "case_count.patch('a.b').start()",
        "m = case_count\n    m.patch('a.b').start()",
        "m = client.get(case_count)\n    m.patch('a.b').start()",
        # A container hands the module back.
        "from unittest import mock\n    d = dict()\n    d['m'] = mock\n    d['m'].patch('a.b', 1).start()",
        "from unittest import mock\n    from types import SimpleNamespace\n    s = SimpleNamespace()\n    s.m = mock\n    s.m.patch('a.b', 1).start()",
        "from unittest import mock\n    d = {}\n    d['m'] = mock\n    d.get('m').patch('a.b', 1).start()",
        "from unittest import mock\n    d = {}\n    d['m'] = mock\n    m = d.get('m')\n    m.patch('a.b', 1).start()",
        "from unittest import mock\n    d = dict()\n    d['m'] = mock\n    next(iter(d.values())).patch('a.b', 1).start()",
        "from unittest import mock\n    def lend():\n        return mock\n    lend().patch('a.b', 1).start()",
        "from unittest import mock\n    lend = lambda: mock\n    m = lend()\n    m.patch('a.b', 1).start()",
        # A class body can call its own method, or give it a second name.
        "class A:\n        def f(self):\n            self.LIMIT = 1\n        g = f\n    A.g(case_count)",
        "class A:\n        def f(self):\n            self.LIMIT = 1\n        f(case_count)",
        "class A:\n        def f(self):\n            self.LIMIT = 1\n        def h(self, run=f):\n            run(case_count)",
        "m = case_count\n    m.signal.signal(1, None)",
        "case_count.warnings.simplefilter('ignore')",
        "client.setattr(mod, 'x', 1)",
        "client.request.config",
        "r = client.request",
        "import os.path as p\n    p.os.chdir('/')",
        "import os.path\n    os.chdir('/')",
        "import tempfile\n    tempfile._os.putenv('A', '1')",
        "from tempfile import _os\n    _os.putenv('A', '1')",
        "import urllib.request\n    urllib.request._os.putenv('A', '1')",
        "import unittest\n    unittest.case.skip('x')(mod.T)",
        "import unittest\n    unittest .skip('x')(mod.T)",
        "from unittest import case\n    case.skip('x')(mod.T)",
        "from unittest import skipIf\n    skipIf(True, 'x')(mod.T)",
        "import unittest\n    u = unittest\n    hide = u.case.expectedFailure\n    hide(mod.T.test_a)",
        "from unittest import mock\n    mock._patch_dict(mod.D, {'X': '1'}).start()",
        "from unittest import mock\n    mock._patch_object(mod, 'x', 1).start()",
        "from unittest import mock as m\n    m._importer('a.b')",
        "from unittest import mock\n    m = mock\n    m._patch_dict(mod.D, {'X': '1'}).start()",
        "import unittest.mock\n    unittest.mock._patch_dict(mod.D, {'X': '1'}).start()",
        "import json\n    json.codecs.register(None)",
        "from json import codecs\n    codecs.register(None)",
        "import xml.sax\n    xml.sax.codecs.register(None)",
        "import shutil\n    shutil.register_archive_format('a', print)",
        "import threading\n    threading.settrace(print)",
        # Each of these registers something for the whole process, or writes the class or function it gets.
        "from collections.abc import Sequence\n    Sequence.register(mod.C)",
        "import collections.abc\n    collections.abc.Sequence.register(mod.C)",
        "from collections.abc import Sequence\n    add = Sequence.register\n    add(mod.C)",
        "mod.render.register(int, print)",
        "from functools import singledispatch\n    singledispatch(mod.f).register(int)",
        "import enum\n    enum.global_enum(mod.Color)",
        "from enum import global_enum\n    global_enum(mod.Color)",
        "from enum import global_enum as spread\n    spread(mod.Color)",
        "import unittest\n    unittest.addModuleCleanup(print)",
        "import unittest\n    unittest.enterModuleContext(mod.held())",
        "import unittest\n    unittest.registerResult(mod.RESULT)",
        "from unittest.signals import removeHandler\n    removeHandler()",
        "import typing\n    typing.no_type_check(mod.C)",
        "from typing import no_type_check\n    no_type_check(mod.C)",
        "import typing\n    typing.override(mod.f)",
        "import typing\n    typing.dataclass_transform()(mod.C)",
        "import types\n    types.coroutine(mod.f)",
        "import types\n    types = client\n    n = types.SimpleNamespace()\n    n.a = 1",
        'CASES = []\n\n    class C:\n        if True:\n            CASES += ["extra"]',
        'CASES = []\n\n    class C:\n        for _ in (1,):\n            CASES |= {"extra"}',
    ],
)
def test_shared_state_dangerous_spelling_refused(body: str) -> None:
    assert len(_added_test(body)) == 1


@pytest.mark.parametrize("first", ["request = request", "if client:\n        request = client"])
def test_shared_state_through_a_rebound_fixture_refused(first: str) -> None:
    body = f'{first}\n    request.config.addinivalue_line("markers", "x")'

    assert len(_reasons(FAKES, f"{FAKES}\n\ndef test_new(request, client):\n    {body}\n")) == 1


@pytest.mark.parametrize("name", sorted(f"{top}.{attr}" for top, attrs in PROCESS_READS.items() for attr in attrs))
def test_every_allowed_process_read_accepted(name: str) -> None:
    top, attr = name.split(".")
    for line in (f"import {top}\n\n\ndef test_new():\n    assert {name}\n",
                 f"from {top} import {attr}\n\n\ndef test_new():\n    assert {attr}\n"):
        assert new_file_additions("t.py", line.encode()) == []


@pytest.mark.parametrize("name", ["os.pty", "sys.modules"])
def test_other_process_read_refused(name: str) -> None:
    source = f"import {name.split('.')[0]}\n\n\ndef test_new():\n    assert {name}\n"

    assert len(new_file_additions("t.py", source.encode())) == 1


def test_existing_file_constant_with_an_annotation_refused() -> None:
    assert _reasons(BASE, f"{BASE}\n\nOTHER = 5\n") == []
    assert len(_reasons(BASE, f"{BASE}\n\nOTHER: int = 5\n")) == 1


def test_star_string_is_not_a_star_import() -> None:
    base = BASE.replace("LIMIT = 3", 'LIMIT = "*"')

    assert _reasons(base, f"{base}\n\ndef test_new():\n    assert 1\n") == []
    starred = f"from os.path import *\n{base}"
    assert "import *" in _reasons(starred, f"{starred}\n\ndef test_new():\n    assert 1\n")[0]


def test_a_trivial_test_joins_every_harness_test_file() -> None:
    files = sorted(Path(__file__).parent.rglob("test_*.py"))
    added = "\n\ndef test_" + "zq_trivial():\n    assert 1\n"

    refused = [file.name for file in files if _reasons(file.read_text(), file.read_text() + added)]

    assert len(files) > 200
    assert refused == []


PATCHING = "import contextlib\nimport functools\nimport sys\nfrom unittest import mock\n\nimport pytest\n\nimport mod\n"


def _new_file(code: str) -> list[str]:
    return new_file_additions("tests/test_new.py", f"{PATCHING}\n\n{code}\n".encode())


@pytest.mark.parametrize(
    "mark",
    [
        '@pytest.fixture(scope="session", autouse=True)',
        '@pytest.fixture(scope="package")',
        '@pytest.fixture(scope="module")',
        '@pytest.fixture(scope="class")',
        "@pytest.fixture(scope=SCOPE)",
        "@pytest.fixture(**OPTIONS)",
        '@pytest.fixture\n@mod.keep("session")',
        "@contextlib.contextmanager",
        "",
    ],
)
@pytest.mark.parametrize("opener", ['mock.patch("mod.f")', 'contextlib.chdir("/")'])
def test_patch_held_open_by_a_generator_refused(mark: str, opener: str) -> None:
    assert len(_new_file(f"{mark}\ndef held():\n    with {opener}:\n        yield")) == 1


@pytest.mark.parametrize(
    "code",
    [
        'async def held():\n    with mock.patch("mod.f"):\n        await mod.wait()',
        'def held():\n    contextlib.chdir("/").__enter__()',
        'def test_a():\n    cm = contextlib.chdir("/")\n    with cm:\n        pass',
        'def test_a():\n    stack = contextlib.ExitStack()\n    stack.enter_context(contextlib.chdir("/"))',
        "def test_a():\n    functools.update_wrapper(mod.f, print)",
        "def test_a():\n    functools.wraps(print)(mod.f)",
        "def test_a():\n    f = functools.wraps\n    f(print)(mod.f)",
        "def test_a():\n    lib = mod.functools\n    f = lib.wraps\n    f(print)(mod.f)",
        "def test_a():\n    [mod.functools.wraps][0](print)(mod.f)",
        "def test_a():\n    c = mod.COUNTS\n    c.subtract('a')",
        "def test_a():\n    mod.ORDER.move_to_end('a')",
        "from functools import wraps as w\n\n\ndef test_a():\n    w(print)(mod.f)",
        "@pytest.fixture\ndef lent():\n    return mock\n\n\ndef test_a(lent):\n    lent.patch('a.b', 1).start()",
        "@pytest.fixture(name='m')\ndef lent():\n    return mock\n\n\ndef test_a(m):\n    m.patch('a.b', 1).start()",
        "@pytest.mark.parametrize('m', [mock])\ndef test_a(m):\n    m.patch('a.b', 1).start()",
        "def lend():\n    return mock\n\n\ndef test_a():\n    lend().patch('a.b', 1).start()",
        "class T:\n    def set_up(self):\n        self.d = dict(m=mock)\n\n    def go(self):\n        self.d['m'].patch('a.b', 1).start()",
        "class A:\n    def f(self):\n        self.LIMIT = 1\n\n    g = f\n\n\ndef test_a():\n    A.g(mod)",
        "from contextlib import redirect_stdout as r\n\n\ndef test_a():\n    r(sys.executable).__enter__()",
    ],
)
def test_unclosed_or_borrowed_library_writer_refused(code: str) -> None:
    assert _new_file(code)


@pytest.mark.parametrize(
    "code",
    [
        '@pytest.fixture\ndef held():\n    with mock.patch("mod.f"):\n        yield',
        '@pytest.fixture(scope="function", autouse=True)\ndef held():\n    with mock.patch("mod.f") as f:\n        yield f',
        'def test_a(tmp_path):\n    with contextlib.chdir(tmp_path), mock.patch("mod.f"):\n        mod.go()',
        "def test_a():\n    out = mod.Buffer()\n    with contextlib.redirect_stderr(out):\n        mod.go()",
        "def test_a():\n    def rows():\n        yield 1\n\n    with mock.patch(\"mod.f\"):\n        list(rows())",
        "def test_a():\n    @functools.wraps(mod.f)\n    def fake():\n        pass\n\n    fake()",
        "def test_a():\n    import typing\n\n    @typing.no_type_check\n    def fake():\n        pass\n\n    fake()",
        "def test_a():\n    calls: list[str] = []\n    calls.append(\"a\")\n    calls += [\"b\"]",
    ],
)
def test_patch_that_closes_in_the_test_accepted(code: str) -> None:
    assert _new_file(code) == []


@pytest.mark.parametrize(
    "line",
    [
        "r = mod.main\n    assert r.final",
        "assert not mod.ROW.wraps",
        "assert mod.ROW.final == 3 and mod.ROW.wraps == 2",
        "assert [r.final for r in mod.ROWS] == [1]",
        "assert mod.ROW.override and mod.ROW.coroutine is None",
        "r = mod.load()\n    total = r.final\n    assert total",
    ],
)
def test_field_that_shares_a_helper_name_accepted(line: str) -> None:
    assert _new_file(f"def test_a():\n    {line}") == []


@pytest.mark.parametrize(
    ("base", "fix"),
    [
        ("LIMIT = 1\nLIMIT = 2\n", "LIMIT = 2\nLIMIT = 1\n"),
        ("X = 1\n\n\ndef test_a():\n    pass\n\n\nX = 2\n", "X = 2\n\n\ndef test_a():\n    pass\n\n\nX = 1\n"),
    ],
)
def test_reordered_statements_refused(base: str, fix: str) -> None:
    assert any("order" in reason for reason in _reasons(base, fix))


def test_reordered_class_body_refused() -> None:
    assert len(_reasons("class TestA:\n    X = 1\n    X = 2\n", "class TestA:\n    X = 2\n    X = 1\n")) == 1


def test_new_test_between_old_statements_refused() -> None:
    assert len(_reasons("X = 1\nX = 2\n", "X = 1\n\n\ndef test_a():\n    pass\n\n\nX = 2\n")) == 1
    assert _reasons("X = 1\nX = 2\n", "X = 1\nY = 3\nX = 2\n") == []


@pytest.mark.parametrize(
    "code",
    [
        "_X: mod.TABLE.clear() = 1",
        "_X: mod.reset() = 1",
        "_X = mod.reset()",
        "_X = [mod.reset() for _ in (1,)]",
        "_X = (lambda: mod.reset())()",
        "_X = [f() for f in (mod.reset,)]",
        "def list(x):\n    mod.reset()\n\n\n_X = list(1)",
        "_X = sorted([1], key=mod.reset)",
        "_X = pathlib.Path('a').write_text('b')",
        "_X = pytest.mark.skipif(mod.reset(), reason='a')",
        "class TestZ:\n    X = mod.reset()",
        "class TestZ:\n    X: mod.reset() = 1",
        "class TestZ:\n    X: mod.reset()",
        "class TestZ:\n    mod.reset()",
        "class TestZ:\n    if True:\n        X = 1",
        "class TestZ:\n    class Inner:\n        X = mod.reset()",
        "class TestZ(mod.Registry):\n    pass",
        "class TestZ(metaclass=mod.Registry):\n    pass",
        "@mod.enroll\nclass TestZ:\n    pass",
        "@mod.enroll\ndef helper():\n    pass",
        "keep = mod.enroll\n\n\n@keep\ndef helper():\n    pass",
        "def helper(x=mod.reset()):\n    pass",
        "def helper(x: mod.reset()):\n    pass",
        "def helper() -> mod.reset():\n    pass",
        "@pytest.mark.parametrize('x', [1], ids=mod.reset)\ndef test_a(x):\n    pass",
        "@pytest.mark.parametrize('x', mod.reset())\ndef test_a(x):\n    pass",
        "class Fake:\n    def __init_subclass__(cls):\n        mod.reset()",
        "class Fake:\n    __init_subclass__ = mod.reset",
        "_X = pytest.mark .skip(mod.test_must_fail)",
        "_X = pytest.mark.slow(mod.TestThing)",
        "_X = pytest.mark.skip(mod.test_must_fail, **{})",
        "_X = pytest.mark.skip(*[mod.test_must_fail])",
        "_X = pytest.mark.skip(mod.test_must_fail or 'a')",
        "@pytest.mark.skip(mod.test_must_fail)\ndef test_a():\n    pass",
    ],
)
def test_new_file_call_at_import_refused(code: str) -> None:
    assert len(_new_file(f"import pathlib\n\n{code}")) == 1


@pytest.mark.parametrize(
    "code",
    [
        "ROOT = pathlib.Path(__file__).resolve().parents[1]\nTEXT = (ROOT / 'a').name",
        "TEXT = (pathlib.Path(__file__).parent / 'a.md').read_text()",
        "LINES: list[str] = ', '.join(['a', 'b']).split(',') if False else []",
        "PAIRS = [(name, len(name)) for name in sorted({'a', 'b'})]",
        "ROW = dict(key='a', size=mod.SIZE)",
        "KIND = mod.Kind.ONE\nWORD = re.compile('a')",
        "slow = pytest.mark.skipif(shutil.which('go') is None, reason='a')\n\n\n@slow\ndef test_a():\n    pass",
        "@dataclasses.dataclass(frozen=True)\nclass Row:\n    size: int = 1\n    name: str",
        "class Fake(Exception):\n    pass\n\n\nclass Other(Fake):\n    X = 1",
        "class TestZ:\n    @staticmethod\n    def make():\n        return mod.make()",
        "make = lambda: mod.make()",
        "@pytest.mark.parametrize('x', [pytest.param(1, id='a')], ids=['a'])\ndef test_a(x):\n    mod.go(x)",
        "@pytest.mark.usefixtures('seed')\ndef test_a():\n    pass",
        "@pytest.mark.parametrize('x', mod.ROWS)\ndef test_a(x):\n    pass",
        "@pytest.mark.skipif(mod.OLD, reason='a')\ndef test_a():\n    pass",
    ],
)
def test_new_file_values_at_import_accepted(code: str) -> None:
    assert _new_file(f"import dataclasses\nimport pathlib\nimport re\nimport shutil\n\n{code}") == []


@pytest.mark.parametrize("scope", ["session", "package", "module", "class", "function"])
def test_fixture_that_holds_nothing_open_may_have_any_scope(scope: str) -> None:
    assert _new_file(f'@pytest.fixture(scope="{scope}")\ndef rows():\n    x = 1') == []


@pytest.mark.parametrize("code", ["def test_new():\n    assert 1", "class TestNew:\n    def test_x(self):\n        assert 1"])
def test_new_test_function_or_class_in_an_existing_file_accepted(code: str) -> None:
    assert _reasons(BASE, f"{BASE}\n\n{code}\n") == []


@pytest.mark.parametrize(
    ("value", "reasons"),
    [("'a'", 0), ("3", 0), ("[1]", 0), ("{1}", 0), ("[i for i in 'ab']", 0), ("dict()", 0)]
    + [("-1", 1), ("(1,)", 1), ("()", 1), ("f'{os}'", 1)],
)
def test_in_place_operator_needs_a_listed_value(value: str, reasons: int) -> None:
    fix = f"{BASE}\n\ndef test_new():\n    y = [2]\n    x = {value}\n    x += y\n    assert x\n"
    assert len(_reasons(BASE, fix)) == reasons


@pytest.mark.parametrize("head", ["if os.sep:", "for i in [1]:", "while False:", "with open('x'):", "try:"])
def test_module_level_block_in_a_new_file_refused(head: str) -> None:
    tail = "\nfinally:\n    pass" if head == "try:" else ""
    assert len(new_file_additions("t.py", f"import os\n\n{head}\n    pass{tail}\n".encode())) == 1
