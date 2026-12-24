"""Tests of the JavaScript parser of the code map, through the engine."""

import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENGINE = REPO / "plugins" / "engineering-core" / "skills" / "codemap" / "assets" / "codemap.py"

PAGE = textwrap.dedent('''\
    <!doctype html>
    <html>
    <head>
    <title>Dice  roller</title>
    <script src="vendor.js"></script>
    <script type="application/json" id="data">{"function": "notAFunction() {"}</script>
    </head>
    <body>
    <script>
    'use strict';
    /* ============ state ============ */
    const state = { rolls: [], sides: 6 };

    // ---- logic ----
    /**
     * Roll one die with the given number of sides.
     * @param {number} sides
     */
    function roll(sides) {
      const brace = "}{";
      const re = /[/{]+/g;
      return 1 + Math.floor(Math.random() * sides);
    }

    // Sum of all the rolls so far.
    // The detail of the sum goes here.
    const total = (rolls) => rolls.reduce((a, b) => a + b, 0);

    const double = x => x * 2;  // two times x

    function label(n) {
      return `rolled ${n > 1 ? `${n} dice` : "one die"} {not a brace}`;
    }

    // ==========
    // rendering
    // ==========
    class Board extends Base {
      #count = 0;
      static create() {
        return new Board();
      }
      get size() {
        return this.#count;
      }
      #secret() {
        return 1;
      }
      constructor(el) {
        super();
        this.el = el;
      }
      render(items) {
        if (items) {
          this.el.textContent = items.join(",");
        }
      }
    }

    function undocumented(a) {
      const b = a + 1;
      return b;
    }
    </script>
    </body>
    </html>
    ''')


class JavascriptParserTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        (self.repo / "index.html").write_text(PAGE)

    def codemap(self, *args):
        return subprocess.run([sys.executable, "-B", str(ENGINE), "--root", str(self.repo), *args],
                              capture_output=True, text=True)

    def show(self, *extra):
        return self.codemap("show", "index.html", "--depth", "2", *extra).stdout

    def test_banners_group_the_functions_in_sections(self):
        out = self.show()
        self.assertIn("index.html\n", out)
        self.assertIn("Dice roller", self.codemap("get", "index.html", "--doc").stdout)   # the <title> is the doc comment
        self.assertIn("  ── state ──  L11-13", out)
        self.assertIn("  ── logic ──  L14-", out)
        self.assertIn("  ── rendering ──  L35-", out)
        self.assertIn("    roll(sides)  L19-23\n", out)
        self.assertIn("[1 classes, 5 functions, 3 sections]", self.codemap("show").stdout)

    def test_the_three_kinds_of_doc_comment(self):
        doc = lambda ident: self.codemap("get", ident, "--doc").stdout
        self.assertIn("Roll one die with the given number of sides.", doc("index.html::roll"))   # JSDoc
        self.assertIn("Sum of all the rolls so far.\nThe detail of the sum goes here.", doc("index.html::total"))   # // lines
        self.assertIn("two times x", doc("index.html::double"))   # the comment at the end of the line

    def test_strings_templates_and_regex_literals_do_not_break_the_braces(self):
        out = self.show()
        self.assertIn("label(n)  L31-33", out)
        self.assertNotIn("notAFunction", out)

    def test_class_members(self):
        out = self.codemap("show", "index.html", "--depth", "3", "--private").stdout
        for line in ("class Board(Base)  L38-58", "static create()", "get size()", "#secret()", "constructor(el)",
                     "render(items)  L53-57"):
            self.assertIn(line, out)
        self.assertNotIn("#count", out)
        self.assertNotIn("#secret", self.codemap("show", "index.html", "--depth", "3").stdout)

    def test_an_id_does_not_name_the_section(self):
        self.assertIn("== index.html::Board.render  method  L53-57", self.codemap("get", "index.html::Board.render").stdout)
        self.codemap("set", "index.html::undocumented", "Add one to a.")
        page = self.repo / "index.html"
        text = page.read_text()
        block = "function undocumented(a) {\n  const b = a + 1;\n  return b;\n}\n"
        text = text.replace(block, "").replace("// ---- logic ----\n", "// ---- logic ----\n" + block)
        page.write_text(text)
        self.assertEqual(self.codemap("stale").stdout.strip(), "0 stale one-liner(s)")
        self.assertIn("undocumented(a)", self.show().split("── rendering ──")[0])

    def test_check_asks_for_the_members_documented_or_not(self):
        out = self.codemap("check").stdout
        for asked in ("index.html::undocumented: no one-liner (4 lines)", "index.html::Board: no one-liner", "index.html::roll: no one-liner"):
            self.assertIn(asked, out)
        for quiet in ("[state]", "::total", "constructor", "#secret"):
            self.assertNotIn(quiet, out)

    def test_a_js_file_is_described_by_its_first_comment(self):
        (self.repo / "util.js").write_text("// Small helpers for the board.\n\nexport function clamp(v, lo, hi) {\n  return Math.min(hi, Math.max(lo, v));\n}\n")
        out = self.codemap("show", "util.js").stdout
        self.assertIn("Small helpers for the board.", self.codemap("get", "util.js", "--doc").stdout)
        self.assertIn("clamp(v, lo, hi)  L3-5", out)

    def test_unclosed_code_does_not_parse(self):
        (self.repo / "comment.js").write_text("/* never closed\nfunction f() {}\n")
        (self.repo / "brace.js").write_text("function f() {\n  if (x) {\n}\n")
        (self.repo / "string.js").write_text("const s = 'open\nfunction f() {}\n")
        out = self.codemap("check")
        self.assertIn("3 file(s) do not parse", out.stderr)

    def test_module_pattern_and_iife(self):
        (self.repo / "table.js").write_text(textwrap.dedent('''\
            // The catalog table.
            const Table = (() => {
                function render(mods) {
                    const html = mods.join("");
                    return html;
                }

                function renderRow(mod) {
                    return `<tr>${mod}</tr>`;
                }

                return { render };
            })();
            '''))
        (self.repo / "boot.js").write_text("(function () {\n  'use strict';\n  function start() {\n    const a = 1;\n    return a;\n  }\n  start();\n})();\n")
        out = self.codemap("show", "table.js", "--depth", "2").stdout
        self.assertIn("  Table  L2-13\n", out)
        self.assertIn("The catalog table.", self.codemap("get", "table.js::Table", "--doc").stdout)
        self.assertIn("    renderRow(mod)  L8-10", out)
        self.assertIn("render(mods)", self.codemap("get", "table.js::Table.render").stdout)
        self.assertIn("start()  L3-6", self.codemap("show", "boot.js").stdout)
        self.assertIn("== boot.js::start  function", self.codemap("get", "boot.js::start").stdout)

    def test_test_and_minified_files_need_no_one_liners(self):
        (self.repo / "board.test.js").write_text("function testRoll() {\n  const a = 1;\n  return a;\n}\n")
        (self.repo / "lib.min.js").write_text("function a(){return 1}function b(){return 2}\n")
        out = self.codemap("check").stdout
        self.assertNotIn("board.test.js", out)
        self.assertNotIn("lib.min.js", out)



class MixedRepoTests(unittest.TestCase):
    """Python, GDScript and JavaScript in one folder: one tree, one folder node, one index."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        (self.repo / "game").mkdir(parents=True)
        (self.repo / "game" / "tools.py").write_text('"""Build tools."""\n\n\ndef build(a):\n    b = a\n    return b\n')
        (self.repo / "game" / "player.gd").write_text("extends Node\n\n\nfunc jump() -> void:\n\tvar h := 1\n\tprint(h)\n")
        (self.repo / "game" / "hud.js").write_text("function draw(ctx) {\n  ctx.save();\n  ctx.restore();\n}\n")

    def codemap(self, *args):
        return subprocess.run([sys.executable, "-B", str(ENGINE), "--root", str(self.repo), *args],
                              capture_output=True, text=True)

    def test_one_tree_and_one_folder_node(self):
        out = self.codemap("show", "--depth", "3").stdout
        self.assertEqual(out.count("game/"), 1)
        for line in ("hud.js", "draw(ctx)", "player.gd", "jump() -> void", "tools.py", "build(a)"):
            self.assertIn(line, out)
        check = self.codemap("check")
        for sid in ("game/hud.js::draw", "game/player.gd::jump", "game/tools.py::build", "game/: folder"):
            self.assertIn(sid, check.stdout)
        self.assertIn("in 3 file(s)", check.stdout)
        self.assertNotIn("no code map parser", check.stderr)

    def test_one_index_for_every_language(self):
        out = self.codemap("set", "game/", "Game code.", "game/hud.js::draw", "Draw the HUD.",
                           "game/player.gd::jump", "Make the player jump.", "game/tools.py::build", "Build a.")
        self.assertIn("stored 4 of 4", out.stdout)
        (self.repo / "game" / "hud.js").unlink()
        self.assertIn("removed 1 one-liner(s)", self.codemap("prune").stdout)
        ids = [l.split('"')[3] for l in (self.repo / ".codemap.jsonl").read_text().splitlines()]
        self.assertEqual(ids, ["game/", "game/player.gd::jump", "game/tools.py::build"])
        self.assertIn("game/: CHANGED", self.codemap("stale").stdout)


if __name__ == "__main__":
    unittest.main()
