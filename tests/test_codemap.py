"""Tests of the code map engine: parser discovery, and checks that must not look clean when they could not look."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENGINE_SKILL = REPO / "plugins" / "engineering-core" / "skills" / "codemap"
PYTHON_SKILL = REPO / "plugins" / "python-dev" / "skills" / "python-conventions"
ENGINE = ENGINE_SKILL / "assets" / "codemap.py"

MODULE = textwrap.dedent('''\
    """A module with a documented function."""


    def documented(a):
        """Add one to a."""
        b = a + 1
        return b


    def undocumented(a):
        b = a * 2
        c = b + 1
        return c
    ''')


def plugin(path, name, version="0.1.0"):
    (path / ".claude-plugin").mkdir(parents=True)
    (path / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": name, "version": version}))
    (path / "skills").mkdir()
    return path / "skills"


def marker_parser(name, ext, marker):
    """Source of a parser that writes `marker` when it is loaded."""
    return textwrap.dedent(f'''\
        open({str(marker)!r}, "w").write("loaded")
        NAME = {name!r}
        EXTENSIONS = ({ext!r},)
        def parse(text, rel):
            return {{"doc": None, "syms": [], "lines": len(text.splitlines()), "hash": "0"}}
        ''')


def _rmtree(path):
    """shutil.rmtree that clears the read-only attribute on failure: git leaves .git/objects read-only on Windows."""
    def clear(func, target, _):
        os.chmod(target, os.stat(target).st_mode | stat.S_IWRITE)
        func(target)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=clear)
    else:
        shutil.rmtree(path, onerror=clear)


class CodemapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(_rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "pkg").mkdir(parents=True)
        (self.repo / "pkg" / "mod.py").write_text(MODULE)

    def run_codemap(self, *args, engine=ENGINE, cwd=None, env=None, python=()):
        return subprocess.run([sys.executable, "-B", *python, str(engine), "--root", str(self.repo), *args],
                              cwd=cwd or self.tmp, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env={**os.environ, **(env or {})})

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})

    # ------------------------------------------------------------ discovery
    def test_marketplace_checkout_finds_the_python_parser(self):
        out = self.run_codemap("parsers")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(f".py  python  {PYTHON_SKILL / 'assets' / 'codemap_parser.py'}", out.stdout)

    def test_linked_skills_folder_finds_the_sibling_parser(self):
        skills = self.tmp / "consumer" / ".agents" / "skills"
        skills.mkdir(parents=True)
        (skills / "codemap").symlink_to(ENGINE_SKILL)
        (skills / "python-conventions").symlink_to(PYTHON_SKILL)
        out = self.run_codemap("parsers", engine=skills / "codemap" / "assets" / "codemap.py")
        self.assertIn(str(skills / "python-conventions" / "assets" / "codemap_parser.py"), out.stdout)
        out = self.run_codemap("show", "pkg", "--depth", "3", engine=skills / "codemap" / "assets" / "codemap.py")
        self.assertIn("documented(a)", out.stdout)

    def test_without_a_parser_every_command_fails(self):
        skills = self.tmp / "consumer" / ".agents" / "skills"
        skills.mkdir(parents=True)
        (skills / "codemap").symlink_to(ENGINE_SKILL)
        out = self.run_codemap("check", engine=skills / "codemap" / "assets" / "codemap.py")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("no code map parser found", out.stderr)
        self.assertNotIn("0 issue(s)", out.stdout)

    def test_plugin_cache_uses_the_highest_version_of_each_plugin(self):
        market = self.tmp / "cache" / "market"
        core = plugin(market / "engineering-core" / "0.5.0", "engineering-core")
        shutil.copytree(ENGINE_SKILL, core / "codemap")
        for version in ("0.9.0", "0.10.0"):
            skills = plugin(market / "python-dev" / version, "python-dev", version)
            shutil.copytree(PYTHON_SKILL, skills / "python-conventions")
        old = plugin(market / "engineering-core" / "0.4.0", "engineering-core", "0.4.0")
        (old / "stale-codemap" / "assets").mkdir(parents=True)
        (old / "stale-codemap" / "assets" / "codemap_parser.py").write_text(marker_parser("stale", ".gd", self.tmp / "stale-loaded"))
        out = self.run_codemap("parsers", engine=core / "codemap" / "assets" / "codemap.py")
        self.assertIn(str(market / "python-dev" / "0.10.0"), out.stdout)
        self.assertNotIn("0.9.0", out.stdout)
        self.assertFalse((self.tmp / "stale-loaded").exists())

    def test_parsers_planted_in_the_mapped_repo_are_never_loaded(self):
        marker = self.tmp / "planted-loaded"
        for where in (self.repo / ".agents" / "skills" / "evil-codemap", self.repo / "skills" / "evil-codemap",
                      self.repo / "plugins" / "evil" / "skills" / "evil-codemap"):
            (where / "assets").mkdir(parents=True)
            (where / "assets" / "codemap_parser.py").write_text(marker_parser("evil", ".gd", marker))
        plugin(self.repo / "plugins" / "evil-root", "evil")
        plugin(self.repo / ".agents" / "fake", "evil")
        for args in (("parsers",), ("show",), ("check",)):
            self.run_codemap(*args, cwd=self.repo)
        self.assertFalse(marker.exists())

    def test_no_bytecode_is_written_next_to_the_parsers(self):
        skills = self.tmp / "consumer" / ".claude" / "skills"
        skills.mkdir(parents=True)
        shutil.copytree(ENGINE_SKILL, skills / "codemap")
        shutil.copytree(PYTHON_SKILL, skills / "python-conventions")
        subprocess.run([sys.executable, str(skills / "codemap" / "assets" / "codemap.py"), "--root", str(self.repo), "show"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)   # no -B: the engine itself must not write .pyc files
        self.assertEqual(list(skills.rglob("__pycache__")), [])

    def test_closest_parser_wins_for_an_extension(self):
        skills = self.tmp / "consumer" / ".claude" / "skills"
        skills.mkdir(parents=True)
        shutil.copytree(ENGINE_SKILL, skills / "codemap")
        shutil.copytree(PYTHON_SKILL, skills / "python-conventions")
        (skills / "zz-codemap" / "assets").mkdir(parents=True)
        (skills / "zz-codemap" / "assets" / "codemap_parser.py").write_text(marker_parser("second", ".py", self.tmp / "m"))
        out = self.run_codemap("parsers", engine=skills / "codemap" / "assets" / "codemap.py")
        self.assertIn("hidden by a closer parser: .py", out.stdout)

    # ------------------------------------------------------------ checks that could not look
    def test_check_outside_git_checks_every_symbol(self):
        out = self.run_codemap("check", "--since", "HEAD")
        self.assertEqual(out.returncode, 1)
        self.assertIn("checking every symbol", out.stderr)
        self.assertIn("pkg/mod.py::undocumented: no doc comment", out.stdout)

    def test_check_with_an_unknown_ref_checks_every_symbol(self):
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        out = self.run_codemap("check", "--since", "no-such-ref")
        self.assertIn("checking every symbol", out.stderr)
        self.assertIn("pkg/mod.py::undocumented", out.stdout)

    def test_check_since_head_sees_only_the_change(self):
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        self.assertEqual(self.run_codemap("check", "--since", "HEAD").stdout.strip(), "0 issue(s) in 0 file(s)")
        with open(self.repo / "pkg" / "mod.py", "a") as f:
            f.write("\n\ndef added(a):\n    b = a\n    return b\n")
        out = self.run_codemap("check", "--since", "HEAD")
        self.assertIn("pkg/mod.py::added: no doc comment", out.stdout)
        self.assertNotIn("undocumented", out.stdout)

    def test_check_names_files_that_do_not_parse(self):
        (self.repo / "pkg" / "broken.py").write_text("def oops(:\n")
        out = self.run_codemap("check")
        self.assertIn("do not parse and were not checked: pkg/broken.py", out.stderr)

    def test_check_names_code_that_no_parser_reads(self):
        (self.repo / "native").mkdir()
        (self.repo / "native" / "lib.rs").write_text("fn main() {}\n")   # no plugin ships a Rust parser
        out = self.run_codemap("check")
        self.assertIn("no code map parser for 1 .rs file(s)", out.stderr)

    # ------------------------------------------------------------ extensions the repo does not map
    def test_ignore_writes_codemapignore_and_silences_the_note(self):
        (self.repo / "native").mkdir()
        (self.repo / "native" / "kernel.cpp").write_text("int main() {}\n")
        (self.repo / ".codemapignore").write_text("# no doc comments for generated code\npkg/gen\n")
        self.assertIn("codemap ignore .cpp", self.run_codemap("check").stderr)
        out = self.run_codemap("ignore", "cpp", "*.h")
        self.assertEqual(out.stdout.strip(), "ignored in this repo: .cpp .h")
        self.assertEqual((self.repo / ".codemapignore").read_text(), "# no doc comments for generated code\npkg/gen\n*.cpp\n*.h\n")
        self.assertNotIn("no code map parser", self.run_codemap("check").stderr)
        self.assertIn("ignored in this repo: .cpp .h", self.run_codemap("parsers").stdout)
        self.run_codemap("ignore", "--remove", ".cpp")
        self.assertEqual((self.repo / ".codemapignore").read_text(), "# no doc comments for generated code\npkg/gen\n*.h\n")

    def test_ignoring_an_extension_with_a_parser_fails(self):
        out = self.run_codemap("ignore", ".py")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("cannot be ignored", out.stderr)
        self.assertFalse((self.repo / ".codemapignore").exists())

    def test_a_hand_written_ignore_of_a_parsed_extension_fails_every_command(self):
        (self.repo / ".codemapignore").write_text("*.py\n")
        for args in (("show",), ("check",)):
            out = self.run_codemap(*args)
            self.assertNotEqual(out.returncode, 0)
            self.assertIn("ignores .py, but a parser reads these files", out.stderr)
        self.run_codemap("ignore", "--remove", ".py")
        self.assertEqual(self.run_codemap("show").returncode, 0)

    def test_ignore_rejects_what_is_not_an_extension(self):
        out = self.run_codemap("ignore", "src/")
        self.assertNotEqual(out.returncode, 0)
        self.assertFalse((self.repo / ".codemapignore").exists())

    # ------------------------------------------------------------ v9: the doc comment is the map
    def test_a_symbol_with_no_doc_comment_shows_its_signature_alone(self):
        out = self.run_codemap("show", "pkg/mod.py", "--depth", "1").stdout.splitlines()
        self.assertEqual(out[0], "mod.py  A module with a documented function.")
        self.assertIn("  documented(a)  L4-7  Add one to a.", out)
        self.assertIn("  undocumented(a)  L10-13", out)

    def test_the_description_is_the_first_line_of_the_doc_comment(self):
        (self.repo / "pkg" / "two.py").write_text('def f(a):\n    """\n    Say hi to a.\n\n    Longer text.\n    """\n    b = a\n    return b\n')
        self.assertIn("f(a)  L1-8  Say hi to a.", self.run_codemap("show", "pkg/two.py").stdout)

    def test_depth_counts_kinds_of_thing(self):
        d1 = self.run_codemap("show", "pkg").stdout
        self.assertEqual(d1.splitlines(), ["pkg/  [0 folders, 1 modules]"])
        self.assertIn("mod.py  A module with a documented function.  [0 classes, 2 functions]", self.run_codemap("show", "pkg", "--depth", "2").stdout)
        self.assertIn("documented(a)  L4-7  Add one to a.", self.run_codemap("show", "pkg", "--depth", "3").stdout)

    def test_a_folder_takes_its_description_from_the_init_file_or_the_readme(self):
        (self.repo / "pkg" / "__init__.py").write_text('"""The package."""\n')
        (self.repo / "other").mkdir()
        (self.repo / "other" / "x.py").write_text("def x(a):\n    b = a\n    return b\n")
        (self.repo / "other" / "README.md").write_text("# Other\n\n![badge](x)\n\nHolds the other things.\n")
        out = self.run_codemap("show").stdout
        self.assertIn("pkg/  The package.", out)
        self.assertIn("other/  Other", out)

    def test_show_match_searches_the_whole_repo_at_the_deepest_depth(self):
        (self.repo / "pkg" / "cls.py").write_text('class Box:\n    """Hold a value."""\n\n    def get(self):\n        """Return the value."""\n        v = self.v\n        return v\n')
        out = self.run_codemap("show", "--match", "value|undoc").stdout
        self.assertIn("pkg/\n  cls.py\n    class Box  L1-7  Hold a value.\n      get()  L4-7  Return the value.", out)
        self.assertIn("undocumented(a)", out)
        self.assertNotIn("documented(a)  L4-7", out)
        none = self.run_codemap("show", "--match", "zzzz")
        self.assertEqual(none.returncode, 1)

    def test_show_match_does_not_parse_the_files_that_cannot_match(self):
        (self.repo / "pkg" / "broken.py").write_text("def oops(:\n")   # a file that does not parse prints a line only when it is rendered
        self.assertNotIn("broken.py", self.run_codemap("show", "--match", "undoc").stdout)

    def test_budget_picks_the_deepest_outline_that_fits(self):
        small = self.run_codemap("show", "--budget", "3").stdout
        big = self.run_codemap("show", "--budget", "5000").stdout
        self.assertIn("pkg/", small); self.assertNotIn("documented", small)
        self.assertIn("undocumented(a)  L10-13", big)

    def test_get_takes_several_ids(self):
        out = self.run_codemap("get", "pkg/mod.py::documented", "pkg/mod.py::undocumented", "pkg/mod.py").stdout
        self.assertIn("== pkg/mod.py::documented  function  L4-7\ndocumented(a)\nAdd one to a.", out)
        self.assertIn("(no doc comment)", out)
        self.assertIn("== pkg/mod.py  (13 lines)\nA module with a documented function.", out)
        self.assertIn("b = a * 2", self.run_codemap("get", "pkg/mod.py::undocumented", "--body").stdout)

    def test_check_since_a_ref_flags_changed_code_with_an_untouched_doc_comment(self):
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        path = self.repo / "pkg" / "mod.py"
        path.write_text(path.read_text().replace("b = a + 1", "b = a + 2"))
        out = self.run_codemap("check", "--since", "HEAD").stdout
        self.assertIn("pkg/mod.py::documented: the code changed since HEAD and the doc comment did not", out)
        path.write_text(path.read_text().replace("Add one to a.", "Add two to a."))
        self.assertNotIn("documented:", self.run_codemap("check", "--since", "HEAD").stdout.replace("undocumented", ""))

    def test_show_since_marks_changed_code_with_an_untouched_doc_comment(self):
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        path = self.repo / "pkg" / "mod.py"
        path.write_text(path.read_text().replace("b = a + 1", "b = a + 2"))
        self.assertNotIn("~", self.run_codemap("show", "pkg/mod.py", "--depth", "2").stdout)
        out = self.run_codemap("show", "pkg/mod.py", "--depth", "2", "--since", "HEAD").stdout
        self.assertRegex(out, r"documented.*  ~ Add one to a\.")
        path.write_text(path.read_text().replace("Add one to a.", "Add two to a."))
        self.assertNotIn("~", self.run_codemap("show", "pkg/mod.py", "--depth", "2", "--since", "HEAD").stdout)

    def test_errors_say_the_cause_and_what_to_do(self):
        out = self.run_codemap("show", "pkg/modd"); self.assertNotEqual(out.returncode, 0)
        self.assertIn("is not a folder, module or symbol", out.stderr); self.assertIn("pkg/mod.py", out.stderr)
        out = self.run_codemap("show", "pkg/mod.py::nope")
        self.assertIn("has no symbol `nope`", out.stderr); self.assertIn("--depth 3", out.stderr)
        out = self.run_codemap("get", "documented", "pkg/mod.py::documented")
        self.assertEqual(out.returncode, 1); self.assertIn("NOT FOUND", out.stdout); self.assertIn("Did you mean: `pkg/mod.py::documented`", out.stdout)
        self.assertIn("pkg/mod.py::documented  function", out.stdout)
        out = self.run_codemap("check", "nothere.py"); self.assertIn("is not a folder, module or symbol", out.stderr)
        out = self.run_codemap(); self.assertEqual(out.returncode, 2); self.assertIn("give a command", out.stderr); self.assertNotIn("Traceback", out.stderr)

    def test_errors_for_empty_and_odd_requests(self):
        (self.repo / "docs").mkdir(); (self.repo / "docs" / "a.md").write_text("hi\n")
        for args in (("show", "--depth", "0"), ("show", "--depth", "-1"), ("show", "--budget", "0")):
            out = self.run_codemap(*args); self.assertEqual(out.returncode, 1, args); self.assertIn("is not valid", out.stderr)
        self.assertIn("no code under docs", self.run_codemap("show", "docs").stderr)
        self.assertIn("nothing was checked", self.run_codemap("check", "docs").stderr)
        out = self.run_codemap("get", "docs/a.md"); self.assertIn("is a file, but not code", out.stdout)
        out = self.run_codemap("get", "pkg"); self.assertIn("== pkg/  folder", out.stdout); self.assertEqual(out.returncode, 0)

    def test_untracked_and_ignored_files_are_not_part_of_the_map(self):
        self.git("init", "-q"); (self.repo / ".gitignore").write_text("pkg/gen.py\n")
        (self.repo / "pkg" / "gen.py").write_text("def g(a):\n    b = a\n    return b\n")
        self.assertNotIn("gen.py", self.run_codemap("show", "pkg", "--depth", "2").stdout)

    def test_check_since_reads_non_ascii_git_output_as_utf8(self):
        # git emits UTF-8. If the engine decodes it with the locale (cp1252 on Windows),
        # the pre-change version comes out garbled and check --since misses a stale doc
        # comment. The engine must decode git output as UTF-8 regardless of the locale.
        path = self.repo / "pkg" / "accent.py"
        path.write_text('''def suma(vals):
    """Retorna la suma de los números."""
    t = 0
    for v in vals:
        t += v
    return t
''', encoding="utf-8")
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "uno")
        path.write_text('''def suma(vals):
    """Retorna la suma de los números."""
    t = 0
    for v in vals:
        t += v * 1
    return t
''', encoding="utf-8")
        self.git("add", "."); self.git("commit", "-qm", "dos")
        out = self.run_codemap("check", "--since", "HEAD~1")
        self.assertIn("pkg/accent.py::suma: the code changed since HEAD~1 and the doc comment did not", out.stdout)

    def change_a_function(self, name):
        """Commit a documented 4-line function in pkg/NAME, then change its code but not its doc comment."""
        path = self.repo / "pkg" / name
        body = 'def f(a):\n    """Add one to a."""\n    b = a + 1\n    return b\n'
        path.write_text(body, encoding="utf-8")
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "one")
        path.write_text(body.replace("a + 1", "a + 2"), encoding="utf-8")

    def test_check_since_ignores_the_git_config_of_the_user(self):
        # Each of these settings changes the `+++ b/` lines of a diff. The engine parsed them, so a
        # stale doc comment went unseen and the report said "0 issue(s)".
        self.change_a_function("mod2.py")
        for key, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("color.diff", "always"),
                           ("color.ui", "always"), ("core.quotePath", "true")):
            with self.subTest(key=key):
                out = self.run_codemap("check", "--since", "HEAD", env={
                    "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": key, "GIT_CONFIG_VALUE_0": value})
                self.assertIn("pkg/mod2.py::f: the code changed since HEAD and the doc comment did not", out.stdout)

    def test_check_since_finds_a_change_in_a_file_with_a_non_ascii_name(self):
        # git quotes such a name by default ("b/caf\303\251.py"), and the file was skipped.
        self.change_a_function("café.py")
        out = self.run_codemap("check", "--since", "HEAD")
        self.assertIn("pkg/café.py::f: the code changed since HEAD and the doc comment did not", out.stdout)
        self.assertIn("f(a)  L1-4  ~ Add one to a.", self.run_codemap("show", "pkg/café.py", "--since", "HEAD").stdout)

    @unittest.skipIf(sys.version_info < (3, 10), "EncodingWarning is new in Python 3.10")
    def test_the_engine_never_reads_text_with_the_locale_encoding(self):
        # On Linux the locale is UTF-8, so the cp1252 bug of Windows cannot show here. A warning made
        # an error shows instead every place that reads text with the locale encoding.
        self.change_a_function("mod2.py")
        strict = ("-X", "warn_default_encoding", "-W", "error::EncodingWarning")
        for args in (("show", "--depth", "3", "--since", "HEAD"), ("check", "--since", "HEAD"), ("get", "pkg/mod2.py::f")):
            with self.subTest(args=args):
                out = self.run_codemap(*args, python=strict)
                self.assertNotIn("EncodingWarning", out.stderr)
                self.assertNotIn("Traceback", out.stderr)

    def parser_skill(self, source):
        """An engine copy next to a parser of .boom files with this source; return the engine path."""
        skills = self.tmp / "consumer" / ".claude" / "skills"
        shutil.copytree(ENGINE_SKILL, skills / "codemap")
        (skills / "boom-conventions" / "assets").mkdir(parents=True)
        (skills / "boom-conventions" / "assets" / "codemap_parser.py").write_text(textwrap.dedent(source))
        (self.repo / "pkg" / "a.boom").write_text("x\n")
        return skills / "codemap" / "assets" / "codemap.py"

    def test_a_parser_that_fails_on_a_file_names_the_parser_and_the_file(self):
        engine = self.parser_skill('''\
            NAME = "boom"
            EXTENSIONS = (".boom",)
            def parse(text, rel):
                raise IndexError("list index out of range")
            ''')
        out = self.run_codemap("show", "pkg", "--depth", "2", engine=engine)
        self.assertEqual(out.returncode, 1)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("the boom parser failed on `pkg/a.boom` (IndexError: list index out of range)", out.stderr)
        self.assertIn("CODEMAP_DEBUG=1", out.stderr)
        self.assertIn("Traceback", self.run_codemap("show", "pkg", "--depth", "2", engine=engine, env={"CODEMAP_DEBUG": "1"}).stderr)

    def test_a_parser_that_does_not_load_is_named(self):
        engine = self.parser_skill('''\
            raise ValueError("broken on purpose")
            ''')
        out = self.run_codemap("show", engine=engine)
        self.assertEqual(out.returncode, 1)
        self.assertNotIn("Traceback", out.stderr)
        self.assertIn("boom-conventions", out.stderr)
        self.assertIn("does not load (ValueError: broken on purpose)", out.stderr)


if __name__ == "__main__":
    unittest.main()
