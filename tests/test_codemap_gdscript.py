"""Tests of the GDScript parser of the code map, through the engine."""

import shutil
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


class GdscriptParserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "game"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "src" / "player.gd").write_text(PLAYER)

    def codemap(self, *args):
        return subprocess.run([sys.executable, "-B", str(ENGINE), "--root", str(self.repo), *args],
                              capture_output=True, text=True)

    def show(self):
        return self.codemap("show", "src/player.gd", "--depth", "2", "--private").stdout

    def test_the_tree_has_the_members_and_not_plain_vars_or_consts(self):
        out = self.show()
        for line in ("player.gd\n", "  signal jumped(height: float)  L8-8",
                     "  signal landed", "  enum State {IDLE, WALK}  L11-14",
                     "  @export var speed: float  L17-17\n",
                     "  @export_range(0, 10) var lives", "class Inventory(RefCounted)",
                     "    add(item: String) -> void  L59-61"):
            self.assertIn(line, out)
        for absent in ("_hidden", "GRAVITY", "items", "Walking speed"):   # a doc comment is no one-liner
            self.assertNotIn(absent, out)

    def test_the_doc_comments_of_the_file_and_of_a_member(self):
        self.assertIn("A player that walks and jumps.\n\nThe detail of the class goes here.", self.codemap("get", "src/player.gd", "--doc").stdout)
        self.assertIn("Walking speed, in pixels per second.", self.codemap("get", "src/player.gd::speed", "--doc").stdout)

    def test_a_multi_line_signature_is_one_symbol(self):
        out = self.show()
        self.assertIn("  move(direction: Vector2, delta: float) -> void  L24-27\n", out)
        self.assertIn("Move the player by the input direction.", self.codemap("get", "src/player.gd::move", "--doc").stdout)

    def test_the_doc_can_be_the_first_comment_inside_the_body(self):
        out = self.codemap("get", "src/player.gd::clamp_speed").stdout
        self.assertIn("static clamp_speed(v: float) -> float", out)
        self.assertIn("Keep a speed inside the allowed range.\n\nThe range comes from the design document.", out)

    def test_private_names_are_hidden_except_init(self):
        out = self.codemap("show", "src/player.gd").stdout
        self.assertNotIn("_ready", out)
        self.assertIn("_init() -> void", out)

    def test_check_asks_for_functions_and_classes_documented_or_not(self):
        out = self.codemap("check")
        for asked in ("src/player.gd::undocumented: no one-liner (4 lines)", "src/player.gd::Inventory: no one-liner",
                      "src/player.gd::move: no one-liner", "src/player.gd::clamp_speed: no one-liner"):
            self.assertIn(asked, out.stdout)
        for quiet in ("::landed", "::State", "::_init", "::one_line"):
            self.assertNotIn(quiet, out.stdout)

    def test_a_comment_sign_in_a_string_is_not_a_comment(self):
        out = self.codemap("get", "src/player.gd::undocumented").stdout
        self.assertIn("(no doc comment)", out)

    def test_an_annotation_line_belongs_to_the_next_function(self):
        out = self.show()
        self.assertIn("  one_line(x: int) -> int  L52-52", out)

    def test_a_changed_body_or_doc_makes_a_stored_one_liner_stale_but_a_plain_comment_does_not(self):
        self.codemap("set", "src/player.gd::undocumented", "Add one to a.", "src/player.gd::move", "Move the player.")
        path = self.repo / "src" / "player.gd"
        path.write_text(path.read_text().replace("\tvar text :=", "\t# a new comment\n\tvar text :="))
        self.assertEqual(self.codemap("stale").stdout.strip(), "0 stale one-liner(s)")
        path.write_text(path.read_text().replace("a + 1", "a + 2").replace("by the input direction", "by its input"))
        out = self.codemap("stale").stdout
        self.assertIn("undocumented: CHANGED", out)
        self.assertIn("move: CHANGED", out)   # a new doc comment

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
