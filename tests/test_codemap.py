"""Tests of the code map engine: parser discovery, and checks that must not look clean when they could not look."""

import json
import os
import shutil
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


class CodemapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "pkg").mkdir(parents=True)
        (self.repo / "pkg" / "mod.py").write_text(MODULE)

    def run_codemap(self, *args, engine=ENGINE, cwd=None):
        return subprocess.run([sys.executable, "-B", str(engine), "--root", str(self.repo), *args],
                              cwd=cwd or self.tmp, capture_output=True, text=True)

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
        out = self.run_codemap("show", "pkg", "--depth", "2", engine=skills / "codemap" / "assets" / "codemap.py")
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
                       capture_output=True, text=True, check=True)   # no -B: the engine itself must not write .pyc files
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

    # ------------------------------------------------------------ show
    def test_show_depth_counts_levels_below_the_path(self):
        (self.repo / "pkg" / "cls.py").write_text(textwrap.dedent('''\
            """A class module."""


            class Box:
                """Hold a value."""

                def get(self):
                    """Return the value."""
                    v = self.v
                    return v
            '''))
        for ident, text in (("pkg/mod.py", "A module with a documented function."), ("pkg/mod.py::documented", "Add one to a."), ("pkg/cls.py", "A class module."),
                            ("pkg/cls.py::Box", "Hold a value."), ("pkg/cls.py::Box.get", "Return the value.")):
            self.assertEqual(self.run_codemap("set", ident, text).returncode, 0)
        folder = self.run_codemap("show", "pkg").stdout
        self.assertIn("mod.py  A module with a documented function.  [0 classes, 2 functions]", folder)
        module = self.run_codemap("show", "pkg/mod.py").stdout.splitlines()
        self.assertEqual(module[0], "mod.py  A module with a documented function.")
        self.assertIn("  documented(a)  L4-7  Add one to a.", module)
        self.assertEqual(self.run_codemap("show", "pkg/cls.py").stdout.splitlines()[1], "  class Box  L4-10  Hold a value.  [1 members]")
        sym = self.run_codemap("show", "pkg/cls.py::Box").stdout.splitlines()
        self.assertEqual(sym, ["class Box  L4-10  Hold a value.", "  get()  L7-10  Return the value."])

    def test_find_gives_the_id_and_lines_of_a_name(self):
        (self.repo / "pkg" / "cls.py").write_text("class Box:\n    def _get(self):\n        v = 1\n        return v\n")
        self.run_codemap("set", "pkg/mod.py::documented", "Add one to a.")
        out = self.run_codemap("find", "documented")
        self.assertEqual(out.stdout, "pkg/mod.py::documented  function  L4-7  Add one to a.\n")
        self.assertIn("pkg/cls.py::Box._get  method  L2-4", self.run_codemap("find", "_get").stdout)   # private too
        self.assertIn("pkg/cls.py::Box._get", self.run_codemap("find", "Box._get").stdout)
        self.assertEqual(self.run_codemap("find", "documented", "pkg/cls.py").returncode, 1)   # PATH limits the search
        missing = self.run_codemap("find", "nothing_here")
        self.assertEqual((missing.returncode, missing.stdout), (1, "no symbol named nothing_here\n"))
        (self.repo / "pkg" / "broken.py").write_text("def documented(:\n")
        self.assertIn("do not parse and were not searched: pkg/broken.py", self.run_codemap("find", "documented").stderr)

    def test_get_body_prints_the_source_of_a_symbol(self):
        out = self.run_codemap("get", "pkg/mod.py::undocumented", "--body").stdout.splitlines()
        self.assertEqual(out, ["== pkg/mod.py::undocumented  function  L10-13", "def undocumented(a):",
                               "    b = a * 2", "    c = b + 1", "    return c"])

    def test_show_says_when_even_depth_one_is_over_the_budget(self):
        out = self.run_codemap("show", "pkg/mod.py", "--budget", "5")
        self.assertIn("documented(a)", out.stdout)
        self.assertIn("over --budget 5", out.stderr)
        self.assertEqual(self.run_codemap("show", "pkg/mod.py", "--budget", "500").stderr, "")

    # ------------------------------------------------------------ checks that could not look
    def test_check_outside_git_checks_every_symbol(self):
        out = self.run_codemap("check", "--since", "HEAD")
        self.assertEqual(out.returncode, 1)
        self.assertIn("checking every symbol", out.stderr)
        self.assertIn("pkg/mod.py::undocumented: no one-liner", out.stdout)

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
        self.assertIn("pkg/mod.py::added: no one-liner", out.stdout)
        self.assertNotIn("undocumented", out.stdout)

    def test_the_doc_comment_is_never_checked_nor_used_as_the_one_liner(self):
        long_doc = "\n".join(f"    line {i}" for i in range(40))
        (self.repo / "pkg" / "old.py").write_text(f'def legacy(a):\n    """Do the legacy thing.\n\n{long_doc}\n    """\n    b = a\n    return b\n')
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        self.assertIn("pkg/old.py::legacy: no one-liner", self.run_codemap("check").stdout)   # the docstring is no one-liner
        self.assertNotIn("Do the legacy thing.", self.run_codemap("show", "pkg/old.py").stdout)
        self.run_codemap("set", "pkg/old.py::legacy", "Legacy helper.")
        self.assertNotIn("legacy", self.run_codemap("check").stdout)   # a docstring of 40 lines is never an issue
        self.assertIn("Legacy helper.", self.run_codemap("show", "pkg/old.py").stdout)

    def test_editing_the_doc_comment_makes_a_one_liner_stale(self):
        (self.repo / "pkg" / "long.py").write_text('def wordy(a):\n    """Do the thing.\n\n    More text.\n    """\n    b = a\n    return b\n')
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        self.assertIn("pkg/long.py::wordy: no one-liner", self.run_codemap("check").stdout)
        self.assertEqual(self.run_codemap("set", "pkg/long.py::wordy", "Do the thing.").returncode, 0)
        self.assertNotIn("wordy", self.run_codemap("check").stdout)
        path = self.repo / "pkg" / "long.py"
        path.write_text(path.read_text().replace("More text.", "Other text."))   # a new doc comment: the one-liner is stale
        self.assertIn("pkg/long.py::wordy: stale one-liner", self.run_codemap("check").stdout)
        self.run_codemap("set", "pkg/long.py::wordy", "Do the thing.")
        self.assertNotIn("wordy", self.run_codemap("check").stdout)
        path.write_text(path.read_text().replace("b = a\n", "b = a + 1\n"))   # new code: the one-liner is stale too
        self.assertIn("pkg/long.py::wordy: stale one-liner", self.run_codemap("check").stdout)

    def test_get_gives_the_one_liner_the_doc_comment_the_body_or_all(self):
        (self.repo / "pkg" / "both.py").write_text('def both(a):\n    """Short doc line.\n\n    More.\n    """\n    b = a\n    return b\n')
        ident = "pkg/both.py::both"
        self.run_codemap("set", ident, "Summary by the agent.")
        default = self.run_codemap("get", ident).stdout
        self.assertIn("one-liner: Summary by the agent.", default)
        self.assertIn("More.", default); self.assertNotIn("return b", default)
        only_doc = self.run_codemap("get", ident, "--doc").stdout
        self.assertIn("More.", only_doc); self.assertNotIn("one-liner:", only_doc)
        only_body = self.run_codemap("get", ident, "--body").stdout
        self.assertIn("return b", only_body); self.assertNotIn("one-liner:", only_body)
        everything = self.run_codemap("get", ident, "--summary", "--doc", "--body").stdout
        for part in ("one-liner: Summary by the agent.", "More.", "return b"):
            self.assertIn(part, everything)

    def test_check_since_visits_the_same_files_as_check(self):
        (self.repo / ".tool").mkdir()
        (self.repo / "other").mkdir()
        for d in (".tool", "other"):
            (self.repo / d / "t.py").write_text("x = 1\n")
        (self.repo / "native").mkdir()
        (self.repo / ".tool" / "lib.rs").write_text("fn main() {}\n")
        self.git("init", "-q"); self.git("add", "."); self.git("commit", "-qm", "init")
        for d in (".tool", "other"):   # a changed symbol in a dot folder, and one in another folder
            (self.repo / d / "t.py").write_text("def changed(a):\n    b = a\n    return b\n")
        (self.repo / ".tool" / "lib.rs").write_text("fn main() { }\n")
        since = self.run_codemap("check", "--since", "HEAD")
        self.assertIn("other/t.py::changed", since.stdout)
        self.assertNotIn(".tool", since.stdout)
        self.assertNotIn("no code map parser", since.stderr)
        full = [l for l in self.run_codemap("check").stdout.splitlines() if "changed" in l]
        self.assertEqual(full, [l for l in since.stdout.splitlines() if "changed" in l])
        self.assertNotIn("other/", self.run_codemap("check", "pkg", "--since", "HEAD").stdout)   # PATH limits --since too

    def test_check_names_files_that_do_not_parse(self):
        (self.repo / "pkg" / "broken.py").write_text("def oops(:\n")
        out = self.run_codemap("check")
        self.assertIn("do not parse and were not checked: pkg/broken.py", out.stderr)

    def test_map_holds_only_the_files_of_the_repo(self):
        self.git("init", "-q")
        (self.repo / ".gitignore").write_text("build/\n")
        for d in ("build", "vendor/other"):
            (self.repo / d).mkdir(parents=True)
            (self.repo / d / "junk.py").write_text("def junk(): pass\n")
            (self.repo / d / "lib.rs").write_text("fn main() {}\n")
        subprocess.run(["git", "init", "-q", str(self.repo / "vendor" / "other")], check=True)   # a nested repository
        out = self.run_codemap("check")
        self.assertNotIn("junk", out.stdout)
        self.assertNotIn("no code map parser", out.stderr)
        self.assertIn("in 1 file(s)", out.stdout)
        self.assertNotIn("build/", self.run_codemap("show").stdout)

    def test_check_names_code_that_no_parser_reads(self):
        (self.repo / "native").mkdir()
        (self.repo / "native" / "lib.rs").write_text("fn main() {}\n")   # no plugin ships a Rust parser
        out = self.run_codemap("check")
        self.assertIn("no code map parser for 1 .rs file(s)", out.stderr)

    def test_prune_and_stale_keep_the_one_liners_of_other_languages(self):
        foreign = {"id": "native/lib.rs::main", "hash": "abc", "summary": "Entry point."}   # no Rust parser
        gone = {"id": "pkg/gone.py::f", "hash": "abc", "summary": "Gone."}
        (self.repo / ".codemap.jsonl").write_text("\n".join(json.dumps(x) for x in (foreign, gone)) + "\n")
        stale = self.run_codemap("stale")
        self.assertIn("pkg/gone.py::f: GONE", stale.stdout)
        self.assertNotIn("lib.rs", stale.stdout)
        self.run_codemap("prune")
        kept = [json.loads(l)["id"] for l in (self.repo / ".codemap.jsonl").read_text().splitlines()]
        self.assertEqual(kept, ["native/lib.rs::main"])

    # ------------------------------------------------------------ extensions the repo does not map
    def test_ignore_writes_codemapignore_and_silences_the_note(self):
        (self.repo / "native").mkdir()
        (self.repo / "native" / "kernel.cpp").write_text("int main() {}\n")
        (self.repo / ".codemapignore").write_text("# no one-liners for generated code\npkg/gen\n")
        self.assertIn("codemap ignore .cpp", self.run_codemap("check").stderr)
        out = self.run_codemap("ignore", "cpp", "*.h")
        self.assertEqual(out.stdout.strip(), "ignored in this repo: .cpp .h")
        self.assertEqual((self.repo / ".codemapignore").read_text(), "# no one-liners for generated code\npkg/gen\n*.cpp\n*.h\n")
        self.assertNotIn("no code map parser", self.run_codemap("check").stderr)
        self.assertIn("ignored in this repo: .cpp .h", self.run_codemap("parsers").stdout)
        self.run_codemap("ignore", "--remove", ".cpp")
        self.assertEqual((self.repo / ".codemapignore").read_text(), "# no one-liners for generated code\npkg/gen\n*.h\n")

    def test_the_one_liners_file_holds_only_one_liners(self):
        self.run_codemap("ignore", ".cpp")
        self.run_codemap("set", "pkg/mod.py::undocumented", "Double a and add one.")
        self.run_codemap("prune")
        ids = [json.loads(l)["id"] for l in (self.repo / ".codemap.jsonl").read_text().splitlines()]
        self.assertEqual(ids, ["pkg/mod.py::undocumented"])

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

if __name__ == "__main__":
    unittest.main()
