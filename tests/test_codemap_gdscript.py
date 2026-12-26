"""Tests of the GDScript parser of the code map, through the engine."""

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
ENGINE = REPO / "plugins" / "engineering-core" / "skills" / "codemap" / "assets" / "codemap.py"

PLAYER = textwrap.dedent('''\
    @tool
    class_name Player
    extends CharacterBody2D
    ## A player that walks and jumps.
    ##
    ## The detail of the class goes here.

    signal jumped(height: float)
    signal landed

    enum State {
    \tIDLE,
    \tWALK,
    }

    ## Walking speed, in pixels per second.
    @export var speed: float = 120.0
    @export_range(0, 10) var lives := 3
    var _hidden := 0
    const GRAVITY := 980.0


    ## Move the player by the input direction.
    func move(direction: Vector2,
    \t\tdelta: float) -> void:
    \tvelocity = direction * speed
    \tmove_and_slide()


    static func clamp_speed(v: float) -> float:
    \t# Keep a speed inside the allowed range.
    \t#
    \t# The range comes from the design document.
    \treturn clampf(v, 0.0, 300.0)


    func undocumented(a: int) -> int:
    \tvar b := a + 1
    \tvar text := "a # in a string: (not a comment"
    \treturn b


    func _ready() -> void:
    \tpass


    func _init() -> void:
    \tspeed = 100.0


    @warning_ignore("unused_parameter")
    func one_line(x: int) -> int: return 1


    class Inventory extends RefCounted:
    \t## Items the player carries.
    \tvar items: Array = []

    \tfunc add(item: String) -> void:
    \t\titems.append(item)
    \t\tprint(item)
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


class GdscriptParserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(_rmtree, self.tmp)
        self.repo = self.tmp / "game"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "src" / "player.gd").write_text(PLAYER)

    def codemap(self, *args):
        return subprocess.run([sys.executable, "-B", str(ENGINE), "--root", str(self.repo), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def show(self):
        return self.codemap("show", "src/player.gd", "--depth", "2", "--private").stdout

    def test_the_tree_has_the_members_and_not_plain_vars_or_consts(self):
        out = self.show()
        for line in ("player.gd  A player that walks and jumps.", "  signal jumped(height: float)  L8-8",
                     "  signal landed", "  enum State {IDLE, WALK}  L11-14",
                     "  @export var speed: float  L17-17  Walking speed, in pixels per second.",
                     "  @export_range(0, 10) var lives", "class Inventory(RefCounted)",
                     "    add(item: String) -> void  L59-61"):
            self.assertIn(line, out)
        for absent in ("_hidden", "GRAVITY", "items"):
            self.assertNotIn(absent, out)

    def test_a_multi_line_signature_is_one_symbol(self):
        out = self.show()
        self.assertIn("  move(direction: Vector2, delta: float) -> void  L24-27  Move the player by the input direction.", out)

    def test_the_doc_can_be_the_first_comment_inside_the_body(self):
        out = self.codemap("get", "src/player.gd::clamp_speed").stdout
        self.assertIn("static clamp_speed(v: float) -> float", out)
        self.assertIn("Keep a speed inside the allowed range.\n\nThe range comes from the design document.", out)

    def test_private_names_are_hidden_except_init(self):
        out = self.codemap("show", "src/player.gd").stdout
        self.assertNotIn("_ready", out)
        self.assertIn("_init() -> void", out)

    def test_check_asks_for_the_undocumented_function_only(self):
        out = self.codemap("check")
        self.assertIn("src/player.gd::undocumented: no doc comment (4 lines)", out.stdout)
        self.assertIn("src/player.gd::Inventory: no doc comment", out.stdout)
        for quiet in ("::move", "::clamp_speed", "::landed", "::State", "::_init", "::one_line"):
            self.assertNotIn(quiet, out.stdout)

    def test_a_comment_sign_in_a_string_is_not_a_comment(self):
        out = self.codemap("get", "src/player.gd::undocumented").stdout
        self.assertIn("(no doc comment)", out)

    def test_an_annotation_line_belongs_to_the_next_function(self):
        out = self.show()
        self.assertIn("  one_line(x: int) -> int  L52-52", out)

    def test_check_since_asks_about_new_code_under_an_old_doc_comment_but_not_a_new_comment(self):
        git = lambda *a: subprocess.run(["git", "-C", str(self.repo), *a], capture_output=True, check=True)
        git("init", "-q"); git("add", "."); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        path = self.repo / "src" / "player.gd"
        path.write_text(path.read_text().replace("\tmove_and_slide()\n", "\t# a new comment\n\tmove_and_slide()\n"))
        self.assertNotIn("::move", self.codemap("check", "--since", "HEAD").stdout)
        path.write_text(path.read_text().replace("direction * speed", "direction * speed * 2"))
        self.assertIn("src/player.gd::move: the code changed since HEAD and the doc comment did not", self.codemap("check", "--since", "HEAD").stdout)
        self.assertIn("~ Move the player", self.codemap("show", "src/player.gd", "--since", "HEAD").stdout)
        path.write_text(path.read_text().replace("by the input direction", "by twice the input direction"))
        self.assertNotIn("::move", self.codemap("check", "--since", "HEAD").stdout)

    def test_an_unclosed_bracket_or_string_does_not_parse(self):
        (self.repo / "src" / "broken.gd").write_text("extends Node\n\nfunc f(:\n\tpass\n")
        (self.repo / "src" / "string.gd").write_text('extends Node\nvar s := "open\n')
        out = self.codemap("check")
        self.assertIn("2 file(s) do not parse", out.stderr)
        self.assertIn("src/broken.gd", out.stderr)

    def test_a_multi_line_string_and_a_backslash_join_lines(self):
        (self.repo / "src" / "text.gd").write_text(textwrap.dedent('''\
            extends Node
            const HELP := """
            func not_a_function():
            """
            var total := 1 + \\
            \t2

            func real() -> void:
            \tpass
            '''))
        out = self.codemap("show", "src/text.gd").stdout
        self.assertIn("real() -> void  L8-9", out)
        self.assertNotIn("not_a_function", out)

    def test_test_scripts_need_no_one_liners(self):
        (self.repo / "src" / "test_player.gd").write_text("extends SceneTree\n\nfunc run_all() -> void:\n\tvar a := 1\n\tprint(a)\n")
        self.assertNotIn("test_player", self.codemap("check").stdout)


if __name__ == "__main__":
    unittest.main()
