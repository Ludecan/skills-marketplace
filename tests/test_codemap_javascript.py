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
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def show(self, *extra):
        return self.codemap("show", "index.html", "--depth", "2", *extra).stdout

    def test_banners_group_the_functions_in_sections(self):
        out = self.show()
        self.assertIn("index.html  Dice roller", out)
        self.assertIn("  ── state ──  L11-13", out)
        self.assertIn("  ── logic ──  L14-", out)
        self.assertIn("  ── rendering ──  L35-", out)
        self.assertIn("    roll(sides)  L19-23  Roll one die with the given number of sides.", out)
        self.assertIn("[1 classes, 5 functions, 3 sections]", self.codemap("show", "--depth", "2").stdout)

    def test_the_three_kinds_of_doc_comment(self):
        out = self.show()
        self.assertIn("total(rolls)  L27-27  Sum of all the rolls so far.", out)
        self.assertIn("double(x)  L29-29  two times x", out)
        got = self.codemap("get", "index.html::total").stdout
        self.assertIn("Sum of all the rolls so far.\nThe detail of the sum goes here.", got)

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
        page = self.repo / "index.html"
        text = page.read_text()
        block = "function undocumented(a) {\n  const b = a + 1;\n  return b;\n}\n"
        text = text.replace(block, "").replace("// ---- logic ----\n", "// ---- logic ----\n" + block)
        page.write_text(text)
        self.assertIn("== index.html::undocumented  function", self.codemap("get", "index.html::undocumented").stdout)
        self.assertIn("undocumented(a)", self.show().split("── rendering ──")[0])

    def test_check_asks_for_the_undocumented_members(self):
        out = self.codemap("check").stdout
        self.assertIn("index.html::undocumented: no doc comment (4 lines)", out)
        self.assertIn("index.html::Board: no doc comment", out)
        for quiet in ("[state]", "::roll:", "::total", "constructor", "#secret"):
            self.assertNotIn(quiet, out)

    def test_a_js_file_is_described_by_its_first_comment(self):
        (self.repo / "util.js").write_text("// Small helpers for the board.\n\nexport function clamp(v, lo, hi) {\n  return Math.min(hi, Math.max(lo, v));\n}\n")
        out = self.codemap("show", "util.js").stdout
        self.assertIn("util.js  Small helpers for the board.", out)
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
        self.assertIn("  Table  L2-13  The catalog table.", out)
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

    def test_a_top_level_iife_is_listed_once_not_once_per_preceding_blank_line(self):
        # Blank lines above a top-level IIFE used to match it: the _IIFE regex allows
        # whitespace (newlines included) before the opening paren, so every blank line
        # hoisted the functions of the IIFE. In HTML each line outside <script> is blank,
        # so such a page listed its symbols once per blank line.
        (self.repo / "iife.html").write_text(textwrap.dedent("""
            <!doctype html>
            <html>
            <body>
            <script>
            (function () {
              function alpha() { return 1; }
              function beta() { return 2; }
            })();
            </script>
            </body>
            </html>
            """))
        out = self.codemap("show", "iife.html", "--depth", "3").stdout
        self.assertEqual(out.count("alpha()"), 1, out)
        self.assertEqual(out.count("beta()"), 1, out)

    def test_a_leading_semicolon_iife_is_listed_once(self):
        # The defensive `;` of an IIFE can sit alone on the line above it. The `\s*` of the
        # _IIFE regex crossed the newline, so that line hoisted the functions a second time.
        (self.repo / "semi.js").write_text(textwrap.dedent("""\
            var x = 1
            ;
            (function () {
              function alpha() { return 1; }
            })();
            ;(function () {
              function beta() { return 2; }
            })();
            // a comment
            /* and a block comment */
            (() => {
              function gamma() { return 3; }
            })();
            """))
        out = self.codemap("show", "semi.js", "--depth", "2").stdout
        for name in ("alpha()", "beta()", "gamma()"):
            self.assertEqual(out.count(name), 1, out)


class MixedRepoTests(unittest.TestCase):
    """Python, GDScript and JavaScript in one folder: one tree, one folder node, one search."""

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
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_one_tree_and_one_folder_node(self):
        out = self.codemap("show", "--depth", "3").stdout
        self.assertEqual(out.count("game/"), 1)
        for line in ("hud.js", "draw(ctx)", "player.gd", "jump() -> void", "tools.py  Build tools.", "build(a)"):
            self.assertIn(line, out)
        check = self.codemap("check")
        for sid in ("game/hud.js::draw", "game/player.gd::jump", "game/tools.py::build"):
            self.assertIn(sid, check.stdout)
        self.assertIn("in 3 file(s)", check.stdout)
        self.assertNotIn("no code map parser", check.stderr)

    def test_match_searches_every_language(self):
        out = self.codemap("show", "--match", "draw|jump|build").stdout
        for name in ("draw(ctx)", "jump() -> void", "build(a)"):
            self.assertIn(name, out)


if __name__ == "__main__":
    unittest.main()
