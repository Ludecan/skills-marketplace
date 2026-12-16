"""Test the installer CLI with temporary checkouts and real Git repositories."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
PLUGINS = ("engineering-core", "python-dev")


class InstallerTests(unittest.TestCase):
    """Keep each installer checkout and target inside one temporary folder."""

    def setUp(self) -> None:
        """Create source skills, project skills, and isolated Git repositories."""
        temporary = tempfile.TemporaryDirectory(prefix="skill installer tests ")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.installer = self.work / "installer"
        self.target = self.work / "renamed-target"
        self.cwd = self.work
        self.common_metadata: Path | None = None
        self.installer.mkdir()
        shutil.copy2(SOURCE / "install.py", self.installer / "install.py")
        self._write_settings({f"{plugin}@personal": True for plugin in PLUGINS})
        for skill in (
            "engineering-core/planning",
            "python-dev/python-conventions",
            "ml-experiments/experiment-tracking",
        ):
            plugin, name = skill.split("/")
            self._write(
                self.installer / "plugins" / plugin / "skills" / name / "SKILL.md",
                f"# {skill}\n",
            )
        self._write(
            self._skill("engineering-core", "planning") / "references/notes.md",
            "# Planning reference\n",
        )
        self._write(
            self.target / ".claude/skills/local-rules/SKILL.md", "# Local rules\n"
        )
        self._write(
            self.target / ".agents/skills/personal/SKILL.md", "# Personal skill\n"
        )
        self._write(self.target / ".gitignore", "/.agents/skills/\n")
        git = shutil.which("git")
        if git is None:
            self.fail("Git is required for these tests")
        self.git = git
        for directory in (self.installer, self.target):
            self._git(directory, "init", "-q", "--template=")
        self._commit(self.installer)

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    @property
    def settings(self) -> Path:
        """Return the settings path for the temporary consumer."""
        return self.target / ".claude/settings.json"

    def _write_settings(self, enabled_plugins: object) -> None:
        """Write plugin selections to the consumer's project settings."""
        self._write(
            self.settings, json.dumps({"enabledPlugins": enabled_plugins}) + "\n"
        )

    def _skill(self, plugin: str, name: str) -> Path:
        return self.installer / "plugins" / plugin / "skills" / name

    @property
    def destination(self) -> Path:
        """Return the fixed destination in the temporary target."""
        return self.target / ".agents/skills"

    def _git(
        self, directory: Path, *arguments: str, status: int = 0
    ) -> subprocess.CompletedProcess[str]:
        """Run Git only in a temporary repository, with a time limit."""
        # Detached maintenance can change metadata after the Git command exits.
        result = subprocess.run(
            [
                self.git,
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "maintenance.auto=false",
                "-c",
                "gc.auto=0",
                "--no-pager",
                "--no-optional-locks",
                "-C",
                str(directory),
                *arguments,
            ],
            env={**os.environ, "GIT_EDITOR": "true"},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def _commit(self, directory: Path) -> None:
        """Commit fixture files without hooks, signing, or an editor."""
        self._git(directory, "add", ".")
        self._git(
            directory,
            "-c",
            "user.name=Installer Tests",
            "-c",
            "user.email=installer-tests@example.invalid",
            "commit",
            "-qm",
            "Test fixture",
        )

    @property
    def exclude(self) -> Path:
        """Ask Git for the actual local exclusion file."""
        return Path(
            self._git(
                self.target,
                "rev-parse",
                "--path-format=absolute",
                "--git-path",
                "info/exclude",
            ).stdout.removesuffix("\n")
        )

    def _assert_ignored(self, path: str, *, ignored: bool = True) -> None:
        self._git(
            self.target,
            "check-ignore",
            "--no-index",
            "-q",
            "--",
            path,
            status=0 if ignored else 1,
        )

    def _assert_git_clean(self) -> None:
        """Check that Git reports no tracked or untracked changes."""
        self.assertEqual(
            self._git(
                self.target, "status", "--porcelain", "--untracked-files=all"
            ).stdout,
            "",
        )

    def _worktree(self) -> Path:
        """Create a linked worktree and retain its common metadata for checks."""
        main = self.target
        self._commit(main)
        self.common_metadata = main / ".git"
        self.target = self.work / "linked worktree"
        self._git(
            main, "worktree", "add", "-q", "-b", "fixture-worktree", str(self.target)
        )
        return main

    @staticmethod
    def _snapshot(
        root: Path, *, metadata: bool = False
    ) -> dict[str, tuple[object, ...]]:
        """Record all entries without traversal through symlinks or access times."""
        snapshot: dict[str, tuple[object, ...]] = {}
        if not root.exists() and not root.is_symlink():
            return snapshot
        paths = [root]
        for directory, folders, files in os.walk(root, followlinks=False):
            paths.extend(Path(directory) / name for name in folders + files)
        for path in paths:
            entry: tuple[object, ...]
            if path.is_symlink():
                entry = ("link", os.readlink(path))
            elif path.is_dir():
                entry = ("directory",)
            elif path.is_file():
                entry = ("file", path.read_bytes())
            else:
                entry = ("special",)
            if metadata:
                stat = path.lstat()
                entry += (stat.st_mode, stat.st_mtime_ns)
            snapshot[str(path.relative_to(root))] = entry
        return snapshot

    def _run_cli(
        self,
        *arguments: str | Path,
        env: dict[str, str] | None = None,
        answer: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run the CLI with closed stdin, or a terminal with preset answers."""
        with ExitStack() as stack:
            stdin = subprocess.DEVNULL
            if answer is not None:
                master, stdin = os.openpty()
                stack.callback(os.close, master)
                stack.callback(os.close, stdin)
                os.write(master, answer.encode())
            return subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(self.installer / "install.py"),
                    *map(str, arguments),
                ],
                cwd=self.cwd,
                env=env,
                stdin=stdin,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )

    def _install(
        self,
        *arguments: str | Path,
        status: int = 0,
        pattern: str | None = None,
        env: dict[str, str] | None = None,
        answer: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Assert CLI status and preserve the whole target on checks or errors."""
        before = self._snapshot(self.target, metadata=True)
        source_before = self._snapshot(self.installer, metadata=True)
        common_before = (
            self._snapshot(self.common_metadata, metadata=True)
            if self.common_metadata is not None
            else None
        )
        result = self._run_cli(*arguments, env=env, answer=answer)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, status, output)
        if pattern is not None:
            self.assertRegex(output, re.compile(pattern, re.IGNORECASE))
        if status != 0 or "--check" in arguments:
            self.assertEqual(before, self._snapshot(self.target, metadata=True))
            if self.common_metadata is not None:
                self.assertEqual(
                    common_before, self._snapshot(self.common_metadata, metadata=True)
                )
        self.assertEqual(source_before, self._snapshot(self.installer, metadata=True))
        return result

    def _batch(
        self,
        *arguments: str | Path,
        targets: tuple[Path, ...],
        unchanged: tuple[Path, ...] = (),
        status: int = 0,
        env: dict[str, str] | None = None,
        answer: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Check every repo on checks, and specified failed repos on apply."""
        roots = (self.installer, *targets)
        if self.common_metadata is not None:
            roots += (self.common_metadata,)
        before = {root: self._snapshot(root, metadata=True) for root in roots}
        result = self._run_cli(*arguments, env=env, answer=answer)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        protected = roots if "--check" in arguments else (self.installer, *unchanged)
        for root in protected:
            with self.subTest(unchanged=root):
                self.assertEqual(before[root], self._snapshot(root, metadata=True))
        return result

    def _consumer(self, name: str, plugin: str = "ml-experiments") -> Path:
        """Create another real Git consumer with its own plugin selection."""
        target = self.work / name
        self._write(
            target / ".claude/settings.json",
            json.dumps({"enabledPlugins": {f"{plugin}@personal": True}}),
        )
        self._write(target / ".claude/skills/other-local/SKILL.md", "# Other local\n")
        self._write(target / ".gitignore", "/.agents/skills/\n")
        self._git(target, "init", "-q", "--template=")
        return target

    def _assert_refused(
        self, *arguments: str | Path, status: int = 2, pattern: str
    ) -> None:
        """Check refusal in install and check modes."""
        for check in ((), ("--check",)):
            with self.subTest(check=check):
                self._install(*arguments, *check, status=status, pattern=pattern)

    def _legacy_copy(
        self, plugin: str = "engineering-core", name: str = "planning"
    ) -> None:
        """Create an old copy and text metadata for refusal tests."""
        source = self._skill(plugin, name)
        path = self.destination / name
        if source.is_symlink():
            path.symlink_to(os.readlink(source), target_is_directory=True)
        else:
            shutil.copytree(source, path, symlinks=True)
        self._write(
            self.destination / ".source", f"commit unknown\nskill {plugin}/{name}\n"
        )

    def _assert_absent(self, path: Path) -> None:
        self.assertFalse(path.exists(), str(path))
        self.assertFalse(path.is_symlink(), str(path))

    def _assert_relative_link(self, link: Path, target: Path) -> None:
        """Check the link type, relative path, and resolved target."""
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), os.path.relpath(target, link.parent))
        self.assertEqual(link.resolve(), target.resolve())

    def _assert_installed(self) -> None:
        """Assert relative links and a sorted JSON list of owned names."""
        for plugin, name in (
            ("engineering-core", "planning"),
            ("python-dev", "python-conventions"),
        ):
            with self.subTest(skill=name):
                self._assert_relative_link(
                    self.destination / name, self._skill(plugin, name)
                )
        link = self.destination / "local-rules"
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), "../../.claude/skills/local-rules")
        self.assertEqual((link / "SKILL.md").read_bytes(), b"# Local rules\n")
        self.assertEqual(
            (self.destination / "personal/SKILL.md").read_bytes(), b"# Personal skill\n"
        )
        self.assertEqual(
            (self.destination / ".source").read_bytes(),
            b'["local-rules", "planning", "python-conventions"]\n',
        )
        self.assertEqual(
            {path.name for path in self.destination.iterdir()},
            {".source", "planning", "python-conventions", "local-rules", "personal"},
        )

    def _without_jq(self) -> dict[str, str]:
        """Give only the installer child a PATH with Git and no jq."""
        tools = self.work / "bin"
        tools.mkdir()
        (tools / "git").symlink_to(self.git)
        env = os.environ.copy()
        env["PATH"] = str(tools)
        self.assertIsNone(shutil.which("jq", path=env["PATH"]))
        return env

    def test_fixture_git_maintenance_disabled(self) -> None:
        """Disable automatic maintenance for fixture Git commands."""
        for name, value in (("maintenance.auto", "false"), ("gc.auto", "0")):
            with self.subTest(setting=name):
                result = self._git(self.installer, "config", "--get", name)
                self.assertEqual(result.stdout, value + "\n")

    def test_marketplace(self) -> None:
        """Validate the real marketplace against its local plugin folders."""
        marketplace = json.loads(
            (SOURCE / ".claude-plugin/marketplace.json").read_text(encoding="utf-8")
        )
        self.assertEqual(marketplace["name"], "personal")
        names = [plugin["name"] for plugin in marketplace["plugins"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(
            set(names), {path.name for path in (SOURCE / "plugins").iterdir()}
        )
        for plugin in marketplace["plugins"]:
            with self.subTest(plugin=plugin["name"]):
                self.assertRegex(plugin["name"], r"\A[a-z0-9][a-z0-9-]*\Z")
                folder = SOURCE / "plugins" / plugin["name"]
                self.assertEqual(SOURCE / plugin["source"], folder)
                self.assertTrue(any((folder / "skills").rglob("SKILL.md")))

    def test_settings_selection(self) -> None:
        """Select true entries and remove obsolete links after settings changes."""
        for plugin, name, obsolete in (
            ("engineering-core", "planning", "python-conventions"),
            ("python-dev", "python-conventions", "planning"),
            ("engineering-core", "planning", "python-conventions"),
        ):
            with self.subTest(plugin=plugin):
                self._write_settings(
                    {f"{name}@personal": name == plugin for name in PLUGINS}
                )
                self._install("--harness", "zed", "--check", self.target, status=1)
                self._install("--harness", "zed", self.target)
                self._assert_relative_link(
                    self.destination / name, self._skill(plugin, name)
                )
                self._assert_absent(self.destination / obsolete)
                self.assertEqual(
                    {path.name for path in self.destination.iterdir()},
                    {name, ".source", "local-rules", "personal"},
                )
                self.assertEqual(
                    (self.destination / ".source").read_text(encoding="utf-8"),
                    json.dumps(sorted([name, "local-rules"])) + "\n",
                )
                self._assert_relative_link(
                    self.destination / "local-rules",
                    self.target / ".claude/skills/local-rules",
                )
                self.assertEqual(
                    (self.destination / "local-rules/SKILL.md").read_bytes(),
                    b"# Local rules\n",
                )
                self.assertEqual(
                    (self.destination / "personal/SKILL.md").read_bytes(),
                    b"# Personal skill\n",
                )
                for ignored in (
                    name,
                    ".source",
                    "local-rules",
                    obsolete,
                    "personal/SKILL.md",
                ):
                    self._assert_ignored(f".agents/skills/{ignored}")
                self._assert_ignored(
                    ".claude/skills/local-rules/SKILL.md", ignored=False
                )
                self._install("--harness", "zed", "--check", self.target)

    def test_origins_are_not_required(self) -> None:
        """Use settings with absent, local, fork, and arbitrary origins."""
        for origin in (
            None,
            "/some/local/repository",
            "https://example.invalid/fork/consumer.git",
            "git@example.invalid:other/consumer.git",
            "not a supported origin",
        ):
            with self.subTest(origin=origin):
                if origin is not None:
                    self._git(self.target, "config", "remote.origin.url", origin)
                self._install("--harness", "zed", self.target)
                self._assert_installed()
                self._install("--harness", "zed", "--check", self.target)

    def test_settings_errors(self) -> None:
        """Reject malformed settings with the settings path before any writes."""
        for text in (
            "not JSON",
            "[]",
            "null",
            "true",
            "1",
            '"settings"',
            "{} {}",
            "{}",
            '{"other": {}}',
            *(
                json.dumps({"enabledPlugins": value})
                for value in (None, [], "engineering-core", True, 1)
            ),
        ):
            with self.subTest(settings=text):
                self.settings.write_text(text + "\n", encoding="utf-8")
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern=re.escape(str(self.settings)),
                )
        self.settings.write_bytes(b"\xff")
        self._assert_refused(
            "--harness", "zed", self.target, pattern=re.escape(str(self.settings))
        )
        self.settings.unlink()
        self._assert_refused(
            "--harness",
            "zed",
            self.target,
            pattern=re.escape(
                f"No plugins from personal are enabled in {self.settings}. "
                "Enable them there and commit the file."
            ),
        )
        self.settings.mkdir()
        self._assert_refused(
            "--harness", "zed", self.target, pattern=re.escape(str(self.settings))
        )

    def test_invalid_settings_preserve_install(self) -> None:
        """Keep installed links intact when project settings become invalid."""
        for harness in ("opencode", "codex", "zed", "claude,zed"):
            self._write_settings(
                {f"{plugin}@personal": True for plugin in PLUGINS}
            )
            self._install("--harness", harness, self.target)
            for text in ("not JSON", "{}", '{"enabledPlugins": null}'):
                with self.subTest(harness=harness, settings=text):
                    self.settings.write_text(text, encoding="utf-8")
                    self._assert_refused(
                        "--harness",
                        harness,
                        self.target,
                        pattern=re.escape(str(self.settings)),
                    )

    def test_matching_values_require_booleans(self) -> None:
        """Reject non-boolean values for this marketplace, even for unknown names."""
        for name in ("python-dev", "unknown-plugin", "../unsafe"):
            for value in (None, "true", "false", "", 0, 1, [], {}):
                with self.subTest(name=name, value=value):
                    self._write_settings(
                        {
                            "engineering-core@personal": True,
                            f"{name}@personal": value,
                        }
                    )
                    self._assert_refused(
                        "--harness",
                        "zed",
                        self.target,
                        pattern=re.escape(str(self.settings)),
                    )

    def test_other_marketplaces_and_settings(self) -> None:
        """Ignore other qualifiers and unrelated settings, not plugin bare names."""
        self._write(
            self.settings,
            json.dumps(
                {
                    "enabledPlugins": {
                        **{f"{plugin}@personal": True for plugin in PLUGINS},
                        "engineering-core@another_marketplace": False,
                        "engineering-core": None,
                        "python-dev@personal-extra": "true",
                        "unknown-plugin@other": True,
                        "../unsafe@other": {},
                        "python-dev@PERSONAL": 1,
                        "python-dev@personal ": [],
                    },
                    "extraKnownMarketplaces": {"personal": {"source": "unused"}},
                    "unrelated": [None, 42],
                }
            ),
        )
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target)

    def test_plugin_identifiers(self) -> None:
        """Reject unsafe enabled plugin names before writes."""
        for plugin in (
            "../engineering-core",
            "/tmp/plugin",
            "python/dev",
            ".",
            "*",
            "engineering core",
            "",
            "engineering-core,python-dev",
            "engineering-core\n",
            "Python-dev",
            "python_dev",
            "other@python-dev",
        ):
            with self.subTest(plugin=plugin):
                self._write_settings({f"{plugin}@personal": True})
                self._assert_refused(
                    "--harness", "zed", self.target, pattern="plugin identifier"
                )

    def test_unknown_plugins(self) -> None:
        """Reject enabled unknown plugins before writes, but skip disabled names."""
        self._write_settings(
            {
                "engineering-core@personal": True,
                "unknown-plugin@personal": True,
            }
        )
        self._assert_refused("--harness", "zed", self.target, pattern="no such plugin")
        self._write_settings(
            {
                **{f"{plugin}@personal": True for plugin in PLUGINS},
                "unknown-plugin@personal": False,
                "../unsafe@personal": False,
            }
        )
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target)

    def test_empty_settings_selection(self) -> None:
        """Refuse absent or empty selections without changes to installed links."""
        unmanaged = self.destination / "unmanaged-link"
        unmanaged.symlink_to("personal", target_is_directory=True)
        for enabled in (
            None,
            {},
            {
                "engineering-core@personal": False,
                "unknown-plugin@personal": False,
            },
            {"engineering-core@other": True, "python-dev@other": "true"},
        ):
            for harness in ("zed", "codex", "opencode", "claude,zed"):
                with self.subTest(enabled=enabled, harness=harness):
                    self._write_settings(
                        {f"{plugin}@personal": True for plugin in PLUGINS}
                    )
                    self._install("--harness", harness, self.target)
                    if enabled is None:
                        self.settings.unlink()
                    else:
                        self._write_settings(enabled)
                    self._assert_refused(
                        "--harness",
                        harness,
                        self.target,
                        pattern=re.escape(
                            f"No plugins from personal are enabled in {self.settings}. "
                            "Enable them there and commit the file."
                        ),
                    )

    def test_enable_creates_settings(self) -> None:
        """Create missing settings objects and remove duplicate plugin names."""
        for case, text in (
            ("missing", None),
            ("empty", "{}"),
            ("plugins-only", '{"enabledPlugins": {}}'),
            ("marketplaces-only", '{"extraKnownMarketplaces": {}}'),
            ("missing-parent", None),
        ):
            with self.subTest(case=case):
                self.settings.unlink(missing_ok=True)
                if case == "missing-parent":
                    shutil.rmtree(self.settings.parent)
                elif text is not None:
                    self._write(self.settings, text)
                self._install(
                    "--enable",
                    "engineering-core,python-dev,engineering-core",
                    "--harness",
                    "zed",
                    self.target,
                )
                self.assertEqual(
                    json.loads(self.settings.read_text(encoding="utf-8")),
                    {
                        "enabledPlugins": {
                            f"{plugin}@personal": True for plugin in PLUGINS
                        },
                        "extraKnownMarketplaces": {
                            "personal": {
                                "source": {
                                    "source": "github",
                                    "repo": "Ludecan/skills-marketplace",
                                },
                                "autoUpdate": True,
                            }
                        },
                    },
                )
                for plugin, name in (
                    ("engineering-core", "planning"),
                    ("python-dev", "python-conventions"),
                ):
                    self._assert_relative_link(
                        self.destination / name, self._skill(plugin, name)
                    )
                names = ["planning", "python-conventions"]
                if case != "missing-parent":
                    names.append("local-rules")
                self.assertEqual(
                    json.loads((self.destination / ".source").read_text()),
                    sorted(names),
                )

    def test_enable_merges_plugins_and_settings(self) -> None:
        """Keep unrelated values and link all plugins in the merged selection."""
        settings = {
            "enabledPlugins": {
                "engineering-core@personal": True,
                "python-dev@personal": False,
                "ml-experiments@personal": True,
                "unknown-plugin@personal": False,
                "../unsafe@personal": False,
                "python-dev@other": {"unchanged": 1},
                "engineering-core": None,
                "python-dev@personal-extra": "true",
            },
            "extraKnownMarketplaces": {
                "other": {"source": {"source": "directory", "path": "local"}},
                "unrelated": False,
            },
            "permissions": {"allow": ["Read"]},
            "unrelated": [None, 42],
        }
        self._write(self.settings, json.dumps(settings))
        self._install("--enable", "python-dev", "--harness", "zed", self.target)
        settings["enabledPlugins"]["python-dev@personal"] = True
        settings["extraKnownMarketplaces"]["personal"] = {
            "source": {"source": "github", "repo": "Ludecan/skills-marketplace"},
            "autoUpdate": True,
        }
        self.assertEqual(
            json.loads(self.settings.read_text(encoding="utf-8")), settings
        )
        for plugin, name in (
            ("engineering-core", "planning"),
            ("python-dev", "python-conventions"),
            ("ml-experiments", "experiment-tracking"),
        ):
            self._assert_relative_link(
                self.destination / name, self._skill(plugin, name)
            )
        self.assertEqual(
            json.loads((self.destination / ".source").read_text()),
            ["experiment-tracking", "local-rules", "planning", "python-conventions"],
        )

    def test_enable_preserves_existing_marketplace(self) -> None:
        """Keep marketplace fields and an explicit false autoUpdate value."""
        marketplace = {
            "source": {"source": "github", "repo": "Ludecan/skills-marketplace"},
            "autoUpdate": False,
            "installLocation": "local-marketplace",
            "unrelated": {"keep": [1, 2]},
        }
        settings = {
            "enabledPlugins": {"engineering-core@personal": False},
            "extraKnownMarketplaces": {"personal": marketplace},
        }
        self._write(self.settings, json.dumps(settings))
        self._install("--enable", "engineering-core", "--harness", "zed", self.target)
        settings["enabledPlugins"]["engineering-core@personal"] = True
        self.assertEqual(
            json.loads(self.settings.read_text(encoding="utf-8")), settings
        )
        self._assert_relative_link(
            self.destination / "planning", self._skill("engineering-core", "planning")
        )

    def test_enable_rejects_settings_documents(self) -> None:
        """Reject malformed JSON and invalid settings object types without writes."""
        documents = ["not JSON", "{} {}", "[]", "null", "true", "1", '"settings"']
        for field in ("enabledPlugins", "extraKnownMarketplaces"):
            documents.extend(
                json.dumps({field: value}) for value in (None, [], "plugins", True, 1)
            )
        for text in documents:
            with self.subTest(settings=text):
                self.settings.write_text(text, encoding="utf-8")
                self._install(
                    "--enable",
                    "python-dev",
                    "--harness",
                    "zed",
                    self.target,
                    status=2,
                    pattern=re.escape(str(self.settings)),
                )
        self.settings.write_bytes(b"\xff")
        self._install(
            "--enable",
            "python-dev",
            "--harness",
            "zed",
            self.target,
            status=2,
            pattern=re.escape(str(self.settings)),
        )
        self.settings.unlink()
        self.settings.mkdir()
        self._install(
            "--enable",
            "python-dev",
            "--harness",
            "zed",
            self.target,
            status=2,
            pattern=re.escape(str(self.settings)),
        )

    def test_enable_rejects_nonfinite_settings_json(self) -> None:
        """Reject nonfinite numbers in unrelated settings before any writes."""
        for value in ("NaN", "Infinity", "-Infinity", "1e400"):
            with self.subTest(value=value):
                self.settings.write_text(
                    f'{{"enabledPlugins": {{}}, "unrelated": [{{"value": {value}}}]}}',
                    encoding="utf-8",
                )
                self._install(
                    "--enable",
                    "python-dev",
                    "--harness",
                    "zed",
                    self.target,
                    status=2,
                    pattern=re.escape(str(self.settings)),
                )

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO support is required")
    def test_enable_rejects_settings_fifo(self) -> None:
        """Refuse a settings FIFO without a reader or any target writes."""
        self.settings.unlink()
        os.mkfifo(self.settings)
        self._install(
            "--enable",
            "python-dev",
            "--harness",
            "zed",
            self.target,
            status=2,
            pattern="regular|unsafe|settings|file",
        )

    def test_enable_refuses_concurrent_settings_edit(self) -> None:
        """Preserve an external settings edit and refuse all installer writes."""
        self._write_settings(
            {
                "engineering-core@personal": True,
                "python-dev@personal": False,
            }
        )
        external = json.loads(self.settings.read_text(encoding="utf-8"))
        external["permissions"] = {"deny": ["Bash(rm:*)"]}
        external_text = json.dumps(external) + "\n"
        env = self._without_jq()
        tool = self.work / "bin/git"
        tool.unlink()
        # The tracked-path check follows the initial settings read.
        self._write(
            tool,
            f"#!{sys.executable} -B\n"
            "import subprocess, sys\n"
            "from pathlib import Path\n"
            "if 'ls-files' in sys.argv[1:]:\n"
            f"    Path({str(self.settings)!r}).write_text(\n"
            f"        {external_text!r}, encoding='utf-8')\n"
            f"result = subprocess.run([{self.git!r}, *sys.argv[1:]],\n"
            "                        timeout=10, check=False)\n"
            "raise SystemExit(result.returncode)\n",
        )
        tool.chmod(0o755)
        expected = self._snapshot(self.target)
        expected[".claude/settings.json"] = ("file", external_text.encode("utf-8"))
        git_before = self._snapshot(self.target / ".git", metadata=True)
        source_before = self._snapshot(self.installer, metadata=True)
        result = self._run_cli(
            "--enable", "python-dev", "--harness", "zed", self.target, env=env
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn(str(self.settings), output)
        self.assertRegex(output, re.compile("changed|concurrent", re.IGNORECASE))
        self.assertEqual(self.settings.read_text(encoding="utf-8"), external_text)
        self.assertEqual(expected, self._snapshot(self.target))
        self.assertEqual(
            git_before, self._snapshot(self.target / ".git", metadata=True)
        )
        self.assertEqual(source_before, self._snapshot(self.installer, metadata=True))

    def test_enable_rejects_matching_plugin_values(self) -> None:
        """Reject non-boolean matching values, even for a requested plugin."""
        for name in ("python-dev", "engineering-core", "unknown-plugin", "../unsafe"):
            for value in (None, "true", "false", "", 0, 1, [], {}):
                with self.subTest(name=name, value=value):
                    self._write_settings({f"{name}@personal": value})
                    self._install(
                        "--enable",
                        "python-dev",
                        "--harness",
                        "zed",
                        self.target,
                        status=2,
                        pattern=re.escape(str(self.settings)),
                    )

    def test_enable_rejects_marketplace_conflicts(self) -> None:
        """Reject invalid marketplace objects and sources that do not match exactly."""
        source = {"source": "github", "repo": "Ludecan/skills-marketplace"}
        marketplaces = [None, [], "marketplace", False, 1, {}]
        marketplaces.extend(
            {"source": value}
            for value in (
                None,
                [],
                "github",
                True,
                1,
                {},
                {"source": "github"},
                {"repo": "Ludecan/skills-marketplace"},
                {"source": "git", "repo": "Ludecan/skills-marketplace"},
                {"source": "github", "repo": "other/skills-marketplace"},
                {**source, "ref": "main"},
            )
        )
        for marketplace in marketplaces:
            with self.subTest(marketplace=marketplace):
                self._write(
                    self.settings,
                    json.dumps(
                        {
                            "enabledPlugins": {},
                            "extraKnownMarketplaces": {"personal": marketplace},
                        }
                    ),
                )
                self._install(
                    "--enable",
                    "python-dev",
                    "--harness",
                    "zed",
                    self.target,
                    status=2,
                    pattern="personal",
                )

    def test_enable_rejects_cli_names(self) -> None:
        """Reject empty, unsafe, qualified, and unknown names before any writes."""
        self.settings.unlink()
        self._write(self.installer / "plugins/file-plugin", "not a plugin folder\n")
        for plugins in (
            "",
            ",",
            "engineering-core,",
            ",engineering-core",
            "engineering-core,,python-dev",
            "unknown-plugin",
            "engineering-core,unknown-plugin",
            "file-plugin",
            "../engineering-core",
            "/tmp/plugin",
            "python/dev",
            ".",
            "*",
            "engineering core",
            " python-dev",
            "python-dev ",
            "python-dev\n",
            "Python-dev",
            "python_dev",
            "python-dev@personal",
        ):
            with self.subTest(plugins=plugins):
                result = self._install(
                    "--enable",
                    plugins,
                    "--harness",
                    "zed",
                    self.target,
                    status=2,
                    pattern="--enable|plugin",
                )
                self.assertNotIn("unrecognized arguments", result.stderr)

    def test_enable_validates_install_conflicts_before_settings(self) -> None:
        """Check all conflicts before an ignore prompt or a settings write."""
        self._write_settings({"engineering-core@personal": True})
        (self.target / ".gitignore").unlink()
        for path, text, status, pattern, tracked in (
            (
                self.destination / "python-conventions",
                "unmanaged",
                1,
                "refusing",
                False,
            ),
            (self.destination / ".source", "not JSON", 2, "metadata|source", False),
            (
                self._skill("python-dev", "planning") / "SKILL.md",
                "# Duplicate\n",
                2,
                "duplicate.*skill|skill.*duplicate",
                False,
            ),
            (
                self.target / ".claude/skills/python-conventions/SKILL.md",
                "# Project conflict\n",
                2,
                "conflict",
                False,
            ),
            (self.destination / "python-conventions", "tracked", 1, "tracked", True),
        ):
            with self.subTest(path=path, tracked=tracked):
                self._write(path, text)
                if tracked:
                    self._git(
                        self.target,
                        "add",
                        "-f",
                        "--",
                        str(path.relative_to(self.target)),
                    )
                try:
                    result = self._install(
                        "--enable",
                        "python-dev",
                        "--harness",
                        "zed",
                        self.target,
                        status=status,
                        pattern=pattern,
                        answer="y\n",
                    )
                    self.assertNotIn("[y/N]", result.stdout + result.stderr)
                finally:
                    if tracked:
                        self._git(
                            self.target,
                            "rm",
                            "--cached",
                            "--",
                            str(path.relative_to(self.target)),
                        )
                    path.unlink()
                    if path.name == "SKILL.md":
                        path.parent.rmdir()

    def test_enable_rejects_settings_symlinks(self) -> None:
        """Refuse settings and parent directory symlinks without changes outside."""
        for case in ("settings", "directory"):
            with self.subTest(case=case):
                external = self.work / f"external-{case}"
                if case == "settings":
                    self.settings.rename(external)
                    self.settings.symlink_to(external)
                else:
                    self.settings.parent.rename(external)
                    self.settings.parent.symlink_to(external, target_is_directory=True)
                before = self._snapshot(external, metadata=True)
                try:
                    self._install(
                        "--enable",
                        "python-dev",
                        "--harness",
                        "zed",
                        self.target,
                        status=2,
                        pattern="symlink|symbolic",
                    )
                    self.assertEqual(before, self._snapshot(external, metadata=True))
                finally:
                    if case == "settings":
                        self.settings.unlink()
                        external.rename(self.settings)
                    else:
                        self.settings.parent.unlink()
                        external.rename(self.settings.parent)

    def test_enable_uses_worktree_root_settings(self) -> None:
        """Merge only the linked worktree root settings for a target subdirectory."""
        main = self._worktree()
        self._write(main / ".claude/settings.json", "not JSON\n")
        self.cwd = main
        self._write_settings(
            {
                "engineering-core@personal": True,
                "python-dev@personal": False,
            }
        )
        nested = self.target / "component"
        local_settings = nested / ".claude/settings.json"
        self._write(local_settings, "not JSON\n")
        self._write(
            self.target / ".gitignore", "/.agents/skills/\n/component/.agents/skills/\n"
        )
        main_before = self._snapshot(main / ".claude", metadata=True)
        local_before = self._snapshot(local_settings, metadata=True)
        self._install("--enable", "python-dev", "--harness", "zed", nested)
        self.assertEqual(
            json.loads(self.settings.read_text())["enabledPlugins"],
            {f"{plugin}@personal": True for plugin in PLUGINS},
        )
        self.assertEqual(
            json.loads(self.settings.read_text())["extraKnownMarketplaces"],
            {
                "personal": {
                    "source": {"source": "github", "repo": "Ludecan/skills-marketplace"},
                    "autoUpdate": True,
                }
            },
        )
        for plugin, name in (
            ("engineering-core", "planning"),
            ("python-dev", "python-conventions"),
        ):
            self._assert_relative_link(
                nested / ".agents/skills" / name, self._skill(plugin, name)
            )
        self.assertEqual(main_before, self._snapshot(main / ".claude", metadata=True))
        self.assertEqual(local_before, self._snapshot(local_settings, metadata=True))
        self._assert_absent(self.destination / "planning")

    def test_enable_repeat_preserves_mode_and_git_visibility(self) -> None:
        """Keep settings permissions and Git visibility without a repeated write."""
        self._write_settings(
            {
                "engineering-core@personal": True,
                "python-dev@personal": False,
            }
        )
        self.settings.chmod(0o640)
        self.settings.parent.chmod(0o750)
        self._commit(self.target)
        arguments = (
            "--enable",
            "python-dev,python-dev",
            "--harness",
            "zed",
            self.target,
        )
        self._install(*arguments)
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.settings.parent.stat().st_mode & 0o777, 0o750)
        self._assert_installed()
        self._assert_ignored(".claude/settings.json", ignored=False)
        self.assertEqual(
            self._git(
                self.target, "status", "--porcelain", "--untracked-files=all"
            ).stdout,
            " M .claude/settings.json\n",
        )
        os.utime(self.settings, ns=(1_000_000_000, 1_000_000_000))
        before = self._snapshot(self.settings, metadata=True)
        inode = self.settings.stat().st_ino
        self._install(*arguments)
        self.assertEqual(before, self._snapshot(self.settings, metadata=True))
        self.assertEqual(self.settings.stat().st_ino, inode)

    def test_enable_is_opt_in(self) -> None:
        """Keep the existing settings behavior when the CLI omits enable."""
        self.settings.unlink()
        self._install(
            "--harness",
            "zed",
            self.target,
            status=2,
            pattern="No plugins from personal are enabled",
        )
        self._write(
            self.settings,
            json.dumps(
                {
                    "enabledPlugins": {
                        f"{plugin}@personal": True for plugin in PLUGINS
                    },
                    "extraKnownMarketplaces": ["ignored without --enable"],
                }
            ),
        )
        before = self._snapshot(self.settings, metadata=True)
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self.assertEqual(before, self._snapshot(self.settings, metadata=True))

    def test_enable_modes_settings_only_check(self) -> None:
        """Report a settings-only change when all existing links are healthy."""
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target)
        arguments = ("--enable", "python-dev", "--harness", "zed", self.target)
        self._install(
            *arguments, "--check", status=1, pattern=r"\.claude/settings\.json"
        )
        self._install(*arguments)
        self._assert_installed()
        self._install(*arguments, "--check")
        (self.destination / "local-rules").unlink()
        result = self._install(*arguments, "--check", status=1, pattern="local-rules")
        self.assertNotIn(".claude/settings.json", result.stdout)

    def test_enable_modes_missing_settings_check(self) -> None:
        """Check absent settings and parents without creation, then apply them."""
        for parent in (False, True):
            with self.subTest(missing_parent=parent):
                self.target = self._consumer(f"missing settings {parent}")
                if parent:
                    shutil.rmtree(self.settings.parent)
                else:
                    self.settings.unlink()
                arguments = (
                    "--enable",
                    "engineering-core",
                    "--harness",
                    "zed",
                    self.target,
                )
                self._install(
                    *arguments, "--check", status=1, pattern=r"\.claude/settings\.json"
                )
                self._assert_absent(self.settings)
                if parent:
                    self._assert_absent(self.settings.parent)
                self._assert_absent(self.destination)
                self._install(*arguments)
                self._install(*arguments, "--check")

    def test_enable_modes_merged_selection_check(self) -> None:
        """Report settings and new links for the merged mixed-harness selection."""
        self._write_settings({"engineering-core@personal": True})
        self._install("--harness", "zed", self.target)
        self._write(self.installer / "local-repos.json", "not JSON\n")
        arguments = ("--enable", "python-dev", "--harness", "claude,zed", self.target)
        result = self._install(*arguments, "--check", status=1)
        self.assertIn(".claude/settings.json", result.stdout)
        self.assertIn("python-conventions", result.stdout)
        self._assert_absent(self.destination / "python-conventions")
        self._install(*arguments)
        self._assert_installed()
        self._install(*arguments, "--check")

    def test_enable_modes_claude_settings_only(self) -> None:
        """Update only settings despite absent ignore rules and invalid link state."""
        (self.target / ".gitignore").unlink()
        self._write(self.destination / ".source", "not JSON\n")
        self._write(self.destination / "planning", "unmanaged\n")
        self._write(self.target / ".claude/skills/planning/SKILL.md", "# Conflict\n")
        self._write(self.installer / "local-repos.json", "not JSON\n")
        before = self._snapshot(self.target, metadata=True)
        arguments = ("--enable", "ml-experiments", "--harness", "claude", self.target)
        self._install(
            *arguments, "--check", status=1, pattern=r"\.claude/settings\.json"
        )
        self._install(*arguments, pattern="--scope local")
        self.assertEqual(
            json.loads(self.settings.read_text())["enabledPlugins"],
            {
                f"{plugin}@personal": True
                for plugin in (*PLUGINS, "ml-experiments")
            },
        )
        after = self._snapshot(self.target, metadata=True)
        for path in (".claude", ".claude/settings.json"):
            before.pop(path)
            after.pop(path)
        self.assertEqual(before, after)
        self._install(*arguments, "--check", pattern="--scope local")

    def test_enable_modes_claude_linked_root_and_aliases(self) -> None:
        """Merge linked root settings once for duplicate subdirectory aliases."""
        main = self._worktree()
        self._write(main / ".claude/settings.json", "not JSON\n")
        nested = self.target / "component"
        self._write(nested / ".claude/settings.json", "not JSON\n")
        alias = self.work / "component alias"
        alias.symlink_to(nested, target_is_directory=True)
        self._write_config(
            repos=[str(nested), str(alias), str(nested)], harnesses=["claude"]
        )
        main_before = self._snapshot(main / ".claude", metadata=True)
        nested_before = self._snapshot(nested, metadata=True)
        for check, status in ((("--check",), 1), ((), 0), (("--check",), 0)):
            with self.subTest(check=check, status=status):
                result = self._batch(
                    "--enable",
                    "ml-experiments",
                    *check,
                    targets=(main, self.target),
                    unchanged=(main,),
                    status=status,
                )
                self.assertEqual(
                    re.findall(r"^target: (.+)$", result.stdout, re.MULTILINE),
                    [str(nested)],
                )
                self.assertEqual(result.stdout.count("--scope local"), 1)
                if status == 1:
                    self.assertIn(str(self.settings), result.stdout)
        self.assertEqual(
            json.loads(self.settings.read_text())["enabledPlugins"],
            {
                f"{plugin}@personal": True
                for plugin in (*PLUGINS, "ml-experiments")
            },
        )
        self.assertEqual(main_before, self._snapshot(main / ".claude", metadata=True))
        self.assertEqual(nested_before, self._snapshot(nested, metadata=True))
        self._assert_absent(self.destination / ".source")

    def test_enable_modes_claude_rejects_invalid_requests(self) -> None:
        """Reject invalid targets, JSON, and marketplace sources in both modes."""
        non_git = self.work / "non-git"
        non_git.mkdir()
        file = self.work / "target file"
        file.write_text("user data", encoding="utf-8")
        for target in (self.work / "absent", non_git, file):
            with self.subTest(target=target):
                self._assert_refused(
                    "--enable",
                    "python-dev",
                    "--harness",
                    "claude",
                    target,
                    pattern=re.escape(str(target)),
                )
        self._assert_refused(
            "--enable",
            "python-dev",
            "--harness",
            "claude",
            pattern="local-repos.json",
        )
        for text in (
            "not JSON",
            json.dumps(
                {
                    "enabledPlugins": {},
                    "extraKnownMarketplaces": {
                        "personal": {
                            "source": {"source": "github", "repo": "other/skills"}
                        }
                    },
                }
            ),
        ):
            with self.subTest(settings=text):
                self.settings.write_text(text, encoding="utf-8")
                self._assert_refused(
                    "--enable",
                    "python-dev",
                    "--harness",
                    "claude",
                    self.target,
                    pattern=re.escape(str(self.settings)),
                )

    def test_enable_modes_batch_merge_defaults(self) -> None:
        """Merge the same names in distinct repos and keep each repo's keys."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        originals = {}
        for target in targets:
            settings = target / ".claude/settings.json"
            data = json.loads(settings.read_text())
            data["permissions"] = {"allow": [target.name]}
            data["extraKnownMarketplaces"] = {"other": {"keep": target.name}}
            self._write(settings, json.dumps(data))
            originals[target] = data
        self._write_config(
            repos=[str(self.target), str(other), str(self.target), str(other)],
            harnesses=["claude", "zed"],
        )
        arguments = ("--enable", "engineering-core,python-dev,python-dev")
        for check, status in ((("--check",), 1), ((), 0), (("--check",), 0)):
            with self.subTest(check=check, status=status):
                result = self._batch(*arguments, *check, targets=targets, status=status)
                self.assertEqual(
                    re.findall(r"^target: (.+)$", result.stdout, re.MULTILINE),
                    [str(target) for target in targets],
                )
                if status == 1:
                    for target in targets:
                        self.assertIn(
                            str(target / ".claude/settings.json"), result.stdout
                        )
        for target in targets:
            data = json.loads((target / ".claude/settings.json").read_text())
            expected = originals[target]["enabledPlugins"] | {
                f"{plugin}@personal": True for plugin in PLUGINS
            }
            self.assertEqual(data["enabledPlugins"], expected)
            self.assertEqual(data["permissions"], originals[target]["permissions"])
            self.assertEqual(
                data["extraKnownMarketplaces"]["other"], {"keep": target.name}
            )
            for plugin, name in (
                ("engineering-core", "planning"),
                ("python-dev", "python-conventions"),
            ):
                self._assert_relative_link(
                    target / ".agents/skills" / name, self._skill(plugin, name)
                )
        self._assert_relative_link(
            other / ".agents/skills/experiment-tracking",
            self._skill("ml-experiments", "experiment-tracking"),
        )

    def test_enable_modes_batch_max_status_and_continuation(self) -> None:
        """Return the greatest status and continue after errors without check writes."""
        self._install("--enable", "python-dev", "--harness", "zed", self.target)
        drift = self._consumer("settings drift", "python-dev")
        self._install("--harness", "zed", drift)
        invalid = self._consumer("invalid settings")
        (invalid / ".claude/settings.json").write_text("not JSON\n", encoding="utf-8")
        targets = (self.target, drift, invalid)
        for order, status in (
            ((self.target,), 0),
            ((drift, self.target), 1),
            ((self.target, drift), 1),
            ((invalid, drift, self.target), 2),
            ((self.target, drift, invalid), 2),
        ):
            with self.subTest(order=order):
                self._write_config(
                    repos=[str(target) for target in order], harnesses=["claude", "zed"]
                )
                result = self._batch(
                    "--enable", "python-dev", "--check", targets=targets, status=status
                )
                self.assertEqual(
                    re.findall(r"^target: (.+)$", result.stdout, re.MULTILINE),
                    [str(target) for target in order],
                )
                if drift in order:
                    self.assertIn(str(drift / ".claude/settings.json"), result.stdout)
                if invalid in order:
                    self.assertIn(str(invalid / ".claude/settings.json"), result.stderr)
        self._write_config(
            repos=[str(invalid), str(drift), str(self.target)],
            harnesses=["claude", "zed"],
        )
        result = self._batch(
            "--enable",
            "python-dev",
            targets=targets,
            unchanged=(invalid, self.target),
            status=2,
        )
        self.assertIn(str(invalid), result.stderr)
        settings = json.loads((drift / ".claude/settings.json").read_text())
        self.assertIn("personal", settings["extraKnownMarketplaces"])
        self._batch("--enable", "python-dev", "--check", targets=targets, status=2)

    def test_removed_plugin_argument(self) -> None:
        """Reject the old positional plugin argument through argparse."""
        for harness in ("zed", "claude", "claude,zed"):
            for plugins in ("engineering-core", "engineering-core,python-dev", ""):
                with self.subTest(harness=harness, plugins=plugins):
                    self._assert_refused(
                        "--harness",
                        harness,
                        plugins,
                        self.target,
                        pattern="unrecognized arguments",
                    )

    def test_skill_collisions(self) -> None:
        """Reject duplicate shared skill names before changes to an install."""
        self._install("--harness", "zed", self.target)
        self._write(self._skill("python-dev", "planning") / "SKILL.md", "# Collision\n")
        self._assert_refused(
            "--harness", "zed", self.target, pattern="duplicate.*skill|skill.*duplicate"
        )

    def test_project_settings_scope(self) -> None:
        """Read only consumer project settings despite other configuration files."""
        self.installer = self.installer.rename(self.work / "installer checkout")
        self.cwd = self.work / "elsewhere"
        self.cwd.mkdir()
        for directory in (self.cwd, self.installer):
            self._write(directory / ".claude/settings.json", "not JSON\n")
        self._write(self.target / ".claude/settings.local.json", "not JSON\n")
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target)
        self.settings.unlink()
        self._assert_refused(
            "--harness", "zed", self.target, pattern=re.escape(str(self.settings))
        )

    def test_worktree_settings(self) -> None:
        """Use the linked worktree settings, not the main worktree settings."""
        main = self._worktree()
        self._write(main / ".claude/settings.json", "not JSON\n")
        self.cwd = main
        self._write_settings({"python-dev@personal": True})
        project = main / ".claude"
        main_before = self._snapshot(project, metadata=True)
        self._install("--harness", "zed", self.target)
        self._assert_absent(self.destination / "planning")
        self._assert_relative_link(
            self.destination / "python-conventions",
            self._skill("python-dev", "python-conventions"),
        )
        self._install("--harness", "zed", "--check", self.target)
        self.assertEqual(main_before, self._snapshot(project, metadata=True))

    def test_settings_without_jq(self) -> None:
        """Install and check with only Git on the child PATH."""
        env = self._without_jq()
        self._install("--harness", "zed", self.target, env=env)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target, env=env)

    def test_link_check_links(self) -> None:
        """Keep live shared links, repair project links, and remove obsolete links."""
        self._install("--harness", "claude,zed", self.target)
        self._assert_installed()
        installed = self._snapshot(self.target, metadata=True)
        self._install("--harness", "zed", self.target)
        self.assertEqual(installed, self._snapshot(self.target, metadata=True))
        self._install("--harness", "zed", "--check", self.target)
        original = self._skill("engineering-core", "planning") / "SKILL.md"
        original.write_bytes(original.read_bytes() + b"# Updated\n")
        self._install("--harness", "zed", "--check", self.target)
        self._install("--harness", "zed", self.target)
        self.assertIn(
            b"# Updated\n", (self.destination / "planning/SKILL.md").read_bytes()
        )
        (self.destination / "local-rules").unlink()
        self._install(
            "--harness",
            "zed",
            "--check",
            self.target,
            status=1,
            pattern="local-rules",
        )
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._write_settings({"engineering-core@personal": True})
        self._install("--harness", "zed", self.target)
        self._assert_absent(self.destination / "python-conventions")
        self.assertEqual(
            (self.destination / "personal/SKILL.md").read_bytes(), b"# Personal skill\n"
        )
        (self.target / ".claude/skills/local-rules").rename(
            self.target / ".claude/skills/renamed-rules"
        )
        self._install("--harness", "zed", self.target)
        self._assert_absent(self.destination / "local-rules")
        self.assertEqual(
            os.readlink(self.destination / "renamed-rules"),
            "../../.claude/skills/renamed-rules",
        )
        self.assertEqual(
            (self.destination / "renamed-rules/SKILL.md").read_bytes(),
            b"# Local rules\n",
        )
        self._install("--harness", "opencode", self.target)
        self._assert_absent(self.destination / "renamed-rules")
        self.assertEqual(
            (self.target / ".claude/skills/renamed-rules/SKILL.md").read_bytes(),
            b"# Local rules\n",
        )
        self.assertEqual(
            (self.destination / "personal/SKILL.md").read_bytes(), b"# Personal skill\n"
        )
        self.assertEqual(
            (self.destination / "planning").resolve(),
            self._skill("engineering-core", "planning").resolve(),
        )
        self.assertEqual(
            (self.destination / ".source").read_text(encoding="utf-8"),
            '["planning"]\n',
        )

    def test_settings_check_missing_install(self) -> None:
        """Report missing links, then install and check without Git changes."""
        self._commit(self.target)
        self._install(
            "--harness",
            "zed",
            "--check",
            self.target,
            status=1,
            pattern="planning|python-conventions|local-rules",
        )
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target)
        self._assert_git_clean()

    def test_shared_without_project_links(self) -> None:
        """OpenCode links shared skills, and Zed accepts absent project skills."""
        self._install("--harness", "opencode", self.target)
        self._assert_absent(self.destination / "local-rules")
        self.assertTrue((self.destination / "planning/SKILL.md").is_file())
        self.assertTrue((self.destination / "planning").is_symlink())
        self._install("--harness", "opencode", "--check", self.target)
        shutil.rmtree(self.target / ".claude/skills")
        self._install("--harness", "zed", self.target)
        self._install("--harness", "zed", "--check", self.target)
        self._assert_absent(self.destination / "local-rules")
        self.assertTrue((self.destination / "python-conventions/SKILL.md").is_file())
        self.assertEqual(
            (self.destination / "personal/SKILL.md").read_bytes(), b"# Personal skill\n"
        )

    def test_unmanaged_copy(self) -> None:
        """Preserve an unmanaged copy that conflicts with a shared skill."""
        self._write(self.destination / "planning/SKILL.md", "# User copy\n")
        self._install(
            "--harness",
            "zed",
            self.target,
            status=1,
            pattern="planning|not managed",
        )

    def test_unmanaged_link(self) -> None:
        """Preserve both unmanaged links and copies at a project link path."""
        link = self.destination / "local-rules"
        link.symlink_to("../../.claude/skills/local-rules", target_is_directory=True)
        self._install("--harness", "zed", self.target, status=1, pattern="local-rules")
        link.unlink()
        self._write(link / "SKILL.md", "# User copy\n")
        self._install("--harness", "zed", self.target, status=1, pattern="local-rules")

    def test_claude_only(self) -> None:
        """Claude-only requests need no target repository, settings, or Git tool."""
        env = self._without_jq()
        (self.work / "bin/git").unlink()
        shutil.rmtree(self.target / ".git")
        for settings in ("invalid", "absent"):
            if settings == "invalid":
                self.settings.write_text("not JSON\n", encoding="utf-8")
            else:
                self.settings.unlink()
            before = self._snapshot(self.target, metadata=True)
            for target in (self.target, self.work / "absent-target"):
                for check in ((), ("--check",)):
                    with self.subTest(settings=settings, target=target, check=check):
                        self._install(
                            "--harness",
                            "claude",
                            *check,
                            target,
                            env=env,
                            pattern=r"\.claude/settings\.json.*--scope local",
                        )
                        self.assertEqual(
                            before, self._snapshot(self.target, metadata=True)
                        )
                        self._assert_absent(self.destination / ".source")
                        self._assert_absent(self.work / "absent-target")

    def test_claude_only_without_target_resolution(self) -> None:
        """Keep inaccessible and symlink targets informational without resolution."""
        env = self._without_jq()
        (self.work / "bin/git").unlink()
        self.settings.unlink()
        self._write(self.installer / "local-repos.json", "not JSON\n")
        loop = self.work / "loop"
        loop.symlink_to(loop)
        alias = self.work / "target alias"
        alias.symlink_to(self.target, target_is_directory=True)
        denied = self.work / "denied"
        denied.mkdir()
        denied.chmod(0)
        try:
            for target in (loop, denied / "consumer", alias, Path(alias.name)):
                for check in ((), ("--check",)):
                    with self.subTest(target=target, check=check):
                        result = self._install(
                            "--harness", "claude", *check, target, env=env
                        )
                        self.assertIn(
                            f"target: {(self.cwd / target).absolute()}\n", result.stdout
                        )
                        self.assertEqual(result.stdout.count("--scope local"), 1)
            self.assertEqual(os.readlink(loop), str(loop))
            self.assertEqual(os.readlink(alias), str(self.target))
            self.assertEqual(denied.stat().st_mode & 0o777, 0)
        finally:
            denied.chmod(0o700)

    def test_cli_errors(self) -> None:
        """Reject missing values, invalid harnesses, and unknown or extra arguments."""
        for values in ((), ("",), ("--check",)):
            with self.subTest(values=values):
                self._install("--harness", *values, status=2, pattern="--harness|usage")
        for value in ("", ",zed", "zed,", "zed,,claude", "zed claude", "*"):
            with self.subTest(harness=value):
                self._install(
                    "--harness", value, self.target, status=2, pattern="harness|value"
                )
        for arguments, pattern in (
            (("--harness", "zed"), "local-repos.json"),
            (("--harness", "zed", self.target, "extra"), "usage"),
            ((self.target,), "local-repos.json"),
            (("--harness", "zed", "--unknown", self.target), "unknown|unrecognized"),
        ):
            with self.subTest(arguments=arguments):
                self._install(*arguments, status=2, pattern=pattern)

    def _write_config(self, **fields: object) -> None:
        """Write developer defaults beside the temporary installer."""
        self._write(self.installer / "local-repos.json", json.dumps(fields) + "\n")

    def test_local_config_precedence(self) -> None:
        """Use each CLI value instead of its corresponding configured default."""
        for arguments, fields, project_links in (
            ((), {"repos": ["../renamed-target"], "harnesses": ["zed"]}, True),
            (
                (self.target,),
                {"repos": ["/unused/absent/repo"], "harnesses": ["opencode"]},
                False,
            ),
            (
                ("--harness", "zed"),
                {"repos": [str(self.target)], "harnesses": ["invalid"]},
                True,
            ),
            (
                (self.target,),
                {"repos": {"unused": "invalid"}, "harnesses": ["opencode"]},
                False,
            ),
            (
                ("--harness", "zed", self.target),
                {"repos": False, "harnesses": ["opencode"]},
                True,
            ),
        ):
            with self.subTest(arguments=arguments, fields=fields):
                self._write_config(**fields)
                self._install(*arguments)
                self._install(*arguments, "--check")
                self.assertEqual(
                    (self.destination / "local-rules").is_symlink(), project_links
                )
                self._assert_relative_link(
                    self.destination / "planning",
                    self._skill("engineering-core", "planning"),
                )

    def test_local_config_explicit_bypass(self) -> None:
        """Do not read local configuration when both CLI values are explicit."""
        config = self.installer / "local-repos.json"
        for content in (None, b"not JSON\n", b"[]\n", b"\xff\n"):
            with self.subTest(content=content):
                if content is not None:
                    config.write_bytes(content)
                self._install("--harness", "zed", self.target)
                self._install("--harness", "zed", self.target, "--check")
                self._assert_installed()
        config.unlink()
        config.mkdir()
        self._install("--harness", "zed", self.target)

    def test_local_config_missing(self) -> None:
        """Explain how to create missing defaults without an automatic fallback."""
        self._write(
            self.installer / "local-repos.example.json",
            json.dumps({"repos": [str(self.target)], "harnesses": ["zed"]}),
        )
        config = self.installer / "local-repos.json"
        for arguments in ((), (self.target,), ("--harness", "zed")):
            with self.subTest(arguments=arguments):
                self._assert_refused(
                    *arguments,
                    pattern=(
                        re.escape(str(config))
                        + r".*Copy .*local-repos\.example\.json to .*local-repos\.json"
                    ),
                )
                self._assert_absent(config)

    def test_local_config_document_errors(self) -> None:
        """Reject unreadable JSON and non-object configuration before writes."""
        self._install("--harness", "zed", self.target)
        config = self.installer / "local-repos.json"
        for content in (b"{broken\n", b"[]", b"null", b"1", b'"text"', b"\xff"):
            with self.subTest(content=content):
                config.write_bytes(content)
                self._assert_refused(
                    pattern="invalid local configuration: " + re.escape(str(config))
                )
        config.unlink()
        config.mkdir()
        self._assert_refused(
            pattern="invalid local configuration: " + re.escape(str(config))
        )

    def test_local_config_default_fields(self) -> None:
        """Validate only consumed fields as nonempty arrays of nonempty strings."""
        invalid = (None, False, {}, "zed", [], [None], [""], [" \t"], ["zed", 4])
        for field in ("repos", "harnesses"):
            arguments = (self.target,) if field == "harnesses" else ("--harness", "zed")
            for value in ("missing", *invalid):
                with self.subTest(field=field, value=value):
                    self._write_config(**({} if value == "missing" else {field: value}))
                    self._assert_refused(
                        *arguments, pattern=rf"local-repos\.json.*{field}"
                    )
        for harness in ("unknown", "zed,codex", " zed"):
            with self.subTest(harness=harness):
                self._write_config(harnesses=[harness])
                self._assert_refused(self.target, pattern=r"local-repos\.json.*harness")

    def test_local_config_validation_before_writes(self) -> None:
        """Validate all required defaults before the first target changes."""
        for fields in (
            {"repos": [str(self.target), ""], "harnesses": ["zed"]},
            {"repos": [str(self.target)], "harnesses": ["zed", "unknown"]},
            {"repos": [str(self.target)], "harnesses": []},
        ):
            with self.subTest(fields=fields):
                self._write_config(**fields)
                self._assert_refused(pattern="local-repos.json")

    def test_local_config_paths(self) -> None:
        """Resolve configured paths at the real checkout, not the current folder."""
        self._write_config(repos=["../renamed-target"], harnesses=["zed"])
        actual = self.installer
        self.installer = self.work / "alias" / "checkout"
        self.installer.parent.mkdir()
        self.installer.symlink_to(actual, target_is_directory=True)
        self.cwd = self.work / "unrelated working folder"
        self.cwd.mkdir()
        self._write(self.cwd / "local-repos.json", "not JSON\n")
        self._install()
        self._install("--check")
        self.installer = actual
        self._assert_installed()

    def test_local_config_cli_relative_target(self) -> None:
        """Keep CLI target paths relative to the current folder."""
        self._write_config(repos=["/unused/absent/repo"], harnesses=["zed"])
        self._install(self.target.name)
        self._install(self.target.name, "--check")
        self._assert_installed()

    def test_local_config_example(self) -> None:
        """Keep the source example valid without access to its consumer paths."""
        example = json.loads(
            (SOURCE / "local-repos.example.json").read_text(encoding="utf-8")
        )
        self.assertIsInstance(example, dict)
        for field in ("repos", "harnesses"):
            with self.subTest(field=field):
                values = example[field]
                self.assertIsInstance(values, list)
                self.assertTrue(values)
                for value in values:
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())
        self.assertLessEqual(
            set(example["harnesses"]), {"claude", "opencode", "codex", "zed"}
        )
        self._write_config(**example)
        self._install(self.target)
        self._install(self.target, "--check")

    def test_local_config_ignore_rule(self) -> None:
        """Ignore only root developer configuration, not the tracked example."""
        shutil.copy2(SOURCE / ".gitignore", self.installer / ".gitignore")
        for path, status in (
            ("local-repos.json", 0),
            ("local-repos.example.json", 1),
            ("nested/local-repos.json", 1),
        ):
            with self.subTest(path=path):
                self._git(
                    self.installer,
                    "-c",
                    f"core.excludesFile={os.devnull}",
                    "check-ignore",
                    "--no-index",
                    "-q",
                    "--",
                    path,
                    status=status,
                )

    def test_batch_defaults(self) -> None:
        """Install each consumer's own plugin selection in configured order."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        self._write_config(repos=[str(target) for target in targets], harnesses=["zed"])
        result = self._batch(targets=targets)
        self.assertEqual(
            re.findall(r"^target: (.+)$", result.stdout, re.MULTILINE),
            [str(target) for target in targets],
        )
        self._assert_installed()
        self._assert_relative_link(
            other / ".agents/skills/experiment-tracking",
            self._skill("ml-experiments", "experiment-tracking"),
        )
        self._assert_relative_link(
            other / ".agents/skills/other-local", other / ".claude/skills/other-local"
        )
        self.assertEqual(
            (other / ".agents/skills/.source").read_bytes(),
            b'["experiment-tracking", "other-local"]\n',
        )
        self._assert_absent(other / ".agents/skills/planning")
        self._batch("--check", targets=targets)

    def test_batch_cli_precedence(self) -> None:
        """Replace configured targets and harnesses with explicit CLI values."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        self._write_config(
            repos=[str(target) for target in targets], harnesses=["opencode"]
        )
        self._batch(self.target, targets=targets, unchanged=(other,))
        self._assert_absent(self.destination / "local-rules")
        self._assert_absent(other / ".agents")
        self._batch("--harness", "zed", targets=targets)
        self._assert_installed()
        self.assertTrue((other / ".agents/skills/other-local").is_symlink())
        self._write_config(
            repos=[str(target) for target in targets], harnesses=["zed", "claude"]
        )
        self._batch("--harness", "opencode", targets=targets)
        self._assert_absent(self.destination / "local-rules")
        self._assert_absent(other / ".agents/skills/other-local")
        self._batch("--harness", "opencode", "--check", targets=targets)

    def test_batch_destination_and_mixed_harnesses(self) -> None:
        """Run each target once with one complete desired set and destination."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        self._write_config(
            repos=[str(target) for target in targets],
            harnesses=["opencode", "zed", "claude", "codex"],
        )
        for arguments in ((), ("--harness", "opencode,zed,claude,codex")):
            with self.subTest(arguments=arguments):
                result = self._batch(*arguments, targets=targets)
                self.assertEqual(result.stdout.count("linked "), 2)
                for target, local in (
                    (self.target, "local-rules"),
                    (other, "other-local"),
                ):
                    self.assertEqual(result.stdout.count(f"target: {target}\n"), 1)
                    destination = target / ".agents/skills"
                    self.assertTrue((destination / local).is_symlink())
                    names = json.loads((destination / ".source").read_text())
                    self.assertIn(local, names)
                self._batch(*arguments, "--check", targets=targets)

    def test_batch_deduplicates_targets(self) -> None:
        """Canonicalize duplicate absolute, relative, and symlink target paths."""
        other = self._consumer("other consumer")
        alias = self.work / "target alias"
        alias.symlink_to(self.target, target_is_directory=True)
        self._write_config(
            repos=[
                str(other),
                str(self.target),
                "../renamed-target",
                str(self.target / ".claude/.."),
                str(alias),
                str(other),
            ],
            harnesses=["zed", "zed"],
        )
        for check in ((), ("--check",)):
            result = self._batch(*check, targets=(self.target, other))
            self.assertEqual(
                re.findall(r"^target: (.+)$", result.stdout, re.MULTILINE),
                [str(other), str(self.target)],
            )
        self._assert_installed()

    def test_invalid_target_parent_components(self) -> None:
        """Reject file and absent path components before a parent traversal."""
        self._write(self.target / "README.md", "# Consumer\n")
        for component in ("README.md", "absent"):
            with self.subTest(component=component):
                target = self.target / component / ".."
                self._assert_refused(
                    "--harness", "zed", target, pattern=re.escape(str(target))
                )
        self._assert_absent(self.destination / ".source")

    def test_batch_invalid_target_parent_components(self) -> None:
        """Preserve invalid targets and still visit a later valid consumer."""
        self._write(self.target / "README.md", "# Consumer\n")
        invalid = tuple(
            self.target / component / ".." for component in ("README.md", "absent")
        )
        other = self._consumer("later consumer")
        self._write_config(
            repos=[*(str(target) for target in invalid), str(other)], harnesses=["zed"]
        )
        for check in (("--check",), ()):
            with self.subTest(check=check):
                result = self._batch(
                    *check,
                    targets=(self.target, other),
                    unchanged=(self.target,),
                    status=2,
                )
                for target in invalid:
                    self.assertIn(str(target), result.stderr)
                self.assertIn(f"target: {other}\n", result.stdout)
                self._assert_absent(self.destination / ".source")
        self._assert_relative_link(
            other / ".agents/skills/experiment-tracking",
            self._skill("ml-experiments", "experiment-tracking"),
        )

    def test_batch_refusal_continues(self) -> None:
        """Leave a refused consumer intact and still apply later consumers."""
        other = self._consumer("other consumer")
        self._write(self.destination / "planning/SKILL.md", "# User copy\n")
        targets = (self.target, other)
        self._write_config(repos=[str(target) for target in targets], harnesses=["zed"])
        result = self._batch(targets=targets, unchanged=(self.target,), status=1)
        self.assertIn(str(self.target), result.stderr)
        self.assertIn("not managed", result.stderr)
        self.assertTrue((other / ".agents/skills/experiment-tracking").is_symlink())
        self._batch("--check", targets=targets, status=1)

    def test_batch_errors_continue(self) -> None:
        """Continue after path errors, invalid settings, and ownership refusals."""
        missing = self.work / "missing consumer"
        file = self.work / "not a directory"
        file.write_text("user data", encoding="utf-8")
        non_git = self.work / "not a repo"
        non_git.mkdir()
        self.settings.write_text("not JSON\n", encoding="utf-8")
        refused = self._consumer("refused", "engineering-core")
        self._write(refused / ".agents/skills/planning/SKILL.md", "# User copy\n")
        other = self._consumer("last consumer")
        failed = (missing, file, non_git, self.target, refused)
        targets = (*failed, other)
        self._write_config(
            repos=[str(missing), *(str(target) for target in targets)],
            harnesses=["zed"],
        )
        result = self._batch(targets=targets, unchanged=failed, status=2)
        self.assertEqual(result.stderr.count(f"error: {missing}:"), 2)
        for target in failed:
            self.assertIn(str(target), result.stderr)
        self.assertTrue((other / ".agents/skills/experiment-tracking").is_symlink())
        self._batch("--check", targets=targets, status=2)

    def test_batch_unresolvable_and_unreadable_targets(self) -> None:
        """Report path failures individually and still visit a later consumer."""
        loop = self.work / "loop"
        loop.symlink_to(loop)
        unreadable = self.work / "unreadable"
        unreadable.mkdir()
        unreadable.chmod(0)
        targets = (loop, unreadable, self.target)
        try:
            self._write_config(
                repos=[str(target) for target in targets], harnesses=["zed"]
            )
            result = self._batch(
                targets=targets, unchanged=(loop, unreadable), status=2
            )
            self.assertIn(str(loop), result.stderr)
            self.assertIn(str(unreadable), result.stderr)
            self._assert_installed()
            self._batch("--check", targets=targets, status=2)
        finally:
            unreadable.chmod(0o700)

    def test_batch_git_os_errors(self) -> None:
        """Report an unavailable Git tool for every target without changes."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        env = self._without_jq()
        (self.work / "bin/git").unlink()
        self._write_config(repos=[str(target) for target in targets], harnesses=["zed"])
        for check in ((), ("--check",)):
            result = self._batch(
                *check, targets=targets, unchanged=targets, status=2, env=env
            )
            for target in targets:
                self.assertIn(str(target), result.stderr)
                self.assertIn("git", result.stderr)

    def test_batch_git_timeout_continues(self) -> None:
        """Leave a timed-out target intact and apply the next real Git consumer."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        env = self._without_jq()
        tool = self.work / "bin/git"
        tool.unlink()
        # Delay only the first target. All other calls use the real Git tool.
        self._write(
            tool,
            f"#!{sys.executable} -B\n"
            "import os, sys, time\n"
            f"if sys.argv[sys.argv.index('-C') + 1] == {str(self.target)!r}:\n"
            "    time.sleep(30)\n"
            f"os.execv({self.git!r}, [{self.git!r}, *sys.argv[1:]])\n",
        )
        tool.chmod(0o755)
        self._write_config(repos=[str(target) for target in targets], harnesses=["zed"])
        for check in ((), ("--check",)):
            result = self._batch(
                *check, targets=targets, unchanged=(self.target,), status=2, env=env
            )
            self.assertIn(str(self.target), result.stderr)
            self.assertRegex(result.stderr, "timed out|timeout")
            self.assertIn(str(other), result.stdout)
            self.assertTrue((other / ".agents/skills/experiment-tracking").is_symlink())

    def test_batch_combined_check_status(self) -> None:
        """Return the greatest status after every target check, in either order."""
        drift = self._consumer("drift")
        invalid = self._consumer("invalid")
        (invalid / ".claude/settings.json").unlink()
        self._install("--harness", "zed", self.target)
        targets = (self.target, drift, invalid)
        for order, status in (
            ((self.target,), 0),
            ((self.target, drift), 1),
            ((drift, self.target), 1),
            ((invalid, self.target), 2),
            ((self.target, invalid), 2),
            ((invalid, drift, self.target), 2),
            ((drift, self.target, invalid), 2),
        ):
            with self.subTest(order=order):
                self._write_config(
                    repos=[str(target) for target in order], harnesses=["zed"]
                )
                result = self._batch("--check", targets=targets, status=status)
                self.assertEqual(
                    re.findall(r"^target: (.+)$", result.stdout, re.MULTILINE),
                    [str(target) for target in order],
                )

    def test_batch_invalid_defaults_preserve_every_target(self) -> None:
        """Reject invalid required defaults before any consumer or metadata changes."""
        other = self._consumer("other consumer")
        targets = (self.target, other)
        for repos, harnesses in (
            ([str(target) for target in targets], ["zed", "unknown"]),
            ([str(self.target), "", str(other)], ["zed"]),
        ):
            with self.subTest(repos=repos, harnesses=harnesses):
                self._write_config(repos=repos, harnesses=harnesses)
                self._batch(targets=targets, unchanged=targets, status=2)
                self._batch("--check", targets=targets, status=2)

    def test_batch_linked_worktree_selections_preserve_metadata(self) -> None:
        """Keep independent selections without changes to shared Git metadata."""
        main = self._worktree()
        self._write_settings({"ml-experiments@personal": True})
        self._commit(self.target)
        targets = (main, self.target)
        self._write_config(repos=[str(target) for target in targets], harnesses=["zed"])
        assert self.common_metadata is not None
        before = self._snapshot(self.common_metadata, metadata=True)
        self._batch("--check", targets=targets, status=1)
        for check in ((), ("--check",), ()):
            self._batch(*check, targets=targets)
            self.assertEqual(
                before, self._snapshot(self.common_metadata, metadata=True)
            )
        self._assert_git_clean()
        self._assert_relative_link(
            main / ".agents/skills/python-conventions",
            self._skill("python-dev", "python-conventions"),
        )
        self._assert_relative_link(
            self.destination / "experiment-tracking",
            self._skill("ml-experiments", "experiment-tracking"),
        )
        main_links = self._snapshot(main / ".agents/skills", metadata=True)
        self._write_settings({"engineering-core@personal": True})
        self._batch(targets=targets)
        self._batch("--check", targets=targets)
        self.assertEqual(before, self._snapshot(self.common_metadata, metadata=True))
        self.assertEqual(
            main_links, self._snapshot(main / ".agents/skills", metadata=True)
        )
        self._assert_relative_link(
            self.destination / "planning", self._skill("engineering-core", "planning")
        )
        self._assert_absent(self.destination / "experiment-tracking")
        self._assert_absent(self.destination / "python-conventions")

    def test_batch_claude_only(self) -> None:
        """Keep default Claude-only batches informational without Git or settings."""
        missing = self.work / "missing consumer"
        self.settings.unlink()
        env = self._without_jq()
        (self.work / "bin/git").unlink()
        targets = (self.target, missing)
        self._write_config(
            repos=[str(target) for target in targets], harnesses=["claude"]
        )
        for check in ((), ("--check",)):
            result = self._batch(*check, targets=targets, unchanged=targets, env=env)
            self.assertEqual(result.stdout.count("--scope local"), 2)
        self._assert_absent(missing)
        self._assert_absent(self.destination / ".source")

    def test_removed_options(self) -> None:
        """Reject removed repo, copy, and destination options."""
        for arguments, pattern in (
            (("--repo", "example.invalid/fixtures/consumer"), "repo"),
            (("--copy", "engineering-core,python-dev"), "copy"),
            (("--dest", ".agents/skills"), "unrecognized arguments: --dest"),
        ):
            with self.subTest(arguments=arguments):
                self._install(
                    "--harness",
                    "zed",
                    *arguments,
                    self.target,
                    status=2,
                    pattern=pattern,
                )

    def test_unsafe_destinations(self) -> None:
        """Reject fixed-path links and files before prompts or writes anywhere."""
        shutil.rmtree(self.target / ".agents")
        (self.target / ".gitignore").unlink()
        outside = self.work / "outside"
        self._write(outside / "keep.md", "# Keep outside\n")
        outside_before = self._snapshot(outside, metadata=True)
        for relative in (".agents", ".agents/skills"):
            path = self.target / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            for kind in ("symlink", "dangling", "file"):
                with self.subTest(path=relative, kind=kind):
                    if kind == "file":
                        path.write_text("Keep user file\n", encoding="utf-8")
                    else:
                        path.symlink_to(
                            outside if kind == "symlink" else outside / "missing",
                            target_is_directory=True,
                        )
                    try:
                        for check in ((), ("--check",)):
                            result = self._install(
                                "--harness",
                                "zed",
                                "--enable",
                                "ml-experiments",
                                *check,
                                self.target,
                                status=2,
                                pattern="unsafe|destination",
                                answer="y\n",
                            )
                            self.assertNotIn("[y/N]", result.stdout + result.stderr)
                            self.assertEqual(
                                outside_before, self._snapshot(outside, metadata=True)
                            )
                    finally:
                        path.unlink()

    def test_malformed_source_records(self) -> None:
        """Reject invalid JSON and invalid ownership names before any writes."""
        metadata = self.destination / ".source"
        for text in (
            "",
            "not JSON\n",
            "[",
            '["planning",]',
            '["planning"] []',
            '["planning", "plann\\u0069ng"]',
            *(
                json.dumps(value)
                for value in (
                    None,
                    True,
                    1,
                    "planning",
                    {},
                    {"planning": True},
                    {"skills": ["planning"]},
                    [None],
                    [True],
                    [1],
                    [{}],
                    [[]],
                    ["planning", None],
                    ["planning", "planning"],
                    [""],
                    ["."],
                    [".."],
                    [".source"],
                    ["../personal"],
                    ["/absolute"],
                    ["engineering-core/planning"],
                    ["nested/planning"],
                    ["planning\\name"],
                    ["planning name"],
                    ["planning\tname"],
                    ["planning\n"],
                    ["planning\rname"],
                    ["planning\x00name"],
                    ["planning*"],
                    ["planning?"],
                    ["planning[1]"],
                    ["-planning"],
                    [".hidden"],
                    ["plánning"],
                )
            ),
        ):
            metadata.write_text(text, encoding="utf-8")
            with self.subTest(metadata=text):
                self._assert_refused(
                    "--harness", "zed", self.target, pattern=r"metadata|\.source"
                )

    def test_source_metadata_symlinks_and_nonfiles(self) -> None:
        """Refuse metadata links, directories, and pipes without target changes."""
        metadata = self.destination / ".source"
        outside = self.work / "outside-metadata"
        outside.write_bytes(b"[]\n")
        outside.chmod(0o640)
        for target in (outside, self.work / "absent-metadata", self.destination):
            metadata.symlink_to(target)
            with self.subTest(target=target):
                self._assert_refused(
                    "--harness", "zed", self.target, pattern=r"metadata|\.source"
                )
            metadata.unlink()
        metadata.mkdir()
        self._write(metadata / "keep.txt", "Keep this file\n")
        self._assert_refused(
            "--harness", "zed", self.target, pattern=r"metadata|\.source"
        )
        shutil.rmtree(metadata)
        os.mkfifo(metadata)
        self._assert_refused(
            "--harness", "zed", self.target, pattern=r"metadata|\.source"
        )
        self.assertEqual(outside.read_bytes(), b"[]\n")
        self.assertEqual(outside.stat().st_mode & 0o777, 0o640)
        self._assert_absent(self.work / "absent-metadata")

    def test_legacy_text_metadata(self) -> None:
        """Require manual migration for all old text records without any writes."""
        self._legacy_copy()
        (self.destination / "local-rules").symlink_to(
            "../../.claude/skills/local-rules", target_is_directory=True
        )

        metadata = self.destination / ".source"
        records = (
            "",
            "skill engineering-core/planning\n",
            "shared engineering-core/planning\n",
            "link local-rules\n",
            "shared engineering-core/planning\nlink local-rules\n",
            "skill engineering-core/planning\nlink local-rules\n",
        )
        for commit in ("unknown", "unknown-dirty", "a" * 40, "b" * 64 + "-dirty"):
            for record in records:
                metadata.write_text(f"commit {commit}\n{record}", encoding="utf-8")
                for check in ((), ("--check",)):
                    with self.subTest(commit=commit, record=record, check=check):
                        result = self._install(
                            "--harness",
                            "zed",
                            *check,
                            self.target,
                            status=2,
                            pattern="invalid|unsupported",
                        )
                        output = result.stdout + result.stderr
                        self.assertRegex(output, r"(?i)metadata|\.source")
                        self.assertRegex(output, r"(?i)manual.*migrat|migrat.*manual")
        for record in records[1:]:
            metadata.write_text(record, encoding="utf-8")
            with self.subTest(record=record):
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern="manual.*migrat|migrat.*manual",
                )

    def test_shared_link_text_metadata_refusal(self) -> None:
        """Preserve old shared and project links, including obsolete links."""
        outside = self.work / "keep-old-link-target"
        self._write(outside / "keep.txt", "Keep this file\n")
        outside_before = self._snapshot(outside, metadata=True)
        for name, target in (
            ("planning", self._skill("engineering-core", "planning")),
            ("local-rules", self.target / ".claude/skills/local-rules"),
            ("obsolete", outside),
            ("broken", self.work / "missing-old-link-target"),
        ):
            (self.destination / name).symlink_to(target, target_is_directory=True)
        metadata = self.destination / ".source"
        metadata.write_text(
            f"commit {'a' * 40}\n"
            "shared engineering-core/planning\n"
            "link local-rules\n"
            "shared old-plugin/obsolete\n"
            "link broken\n",
            encoding="utf-8",
        )
        metadata.chmod(0o640)

        self._write_settings({"ml-experiments@personal": True})
        self._assert_refused(
            "--harness",
            "zed",
            self.target,
            pattern="manual.*migrat|migrat.*manual",
        )
        self.assertEqual(outside_before, self._snapshot(outside, metadata=True))
        self._assert_absent(self.work / "missing-old-link-target")

    def test_source_metadata_canonical_names(self) -> None:
        """Accept safe names and write a sorted JSON array with a final newline."""
        names = ["z-last", "A_name.v2", "_local", "0-first", "planning"]
        for name in names[:-1]:
            self._write(self._skill("engineering-core", name) / "SKILL.md", "# Skill\n")
        self._write_settings({"engineering-core@personal": True})
        self._install("--harness", "opencode", self.target)
        metadata = self.destination / ".source"
        expected = json.dumps(sorted(names)) + "\n"
        self.assertEqual(metadata.read_text(encoding="utf-8"), expected)
        metadata.write_text(
            json.dumps(list(reversed(names)), indent=2), encoding="utf-8"
        )
        self._install("--harness", "opencode", "--check", self.target)
        self._install("--harness", "opencode", self.target)
        self.assertEqual(metadata.read_text(encoding="utf-8"), expected)

    def test_conflicts_and_dangling_links(self) -> None:
        """Preserve shared/project conflicts and unmanaged dangling links."""
        conflict = self.target / ".claude/skills/planning"
        self._write(conflict / "SKILL.md", "# Project planning\n")
        self._assert_refused(
            "--harness", "zed", self.target, pattern="planning|conflict"
        )
        shutil.rmtree(conflict)
        for name in ("planning", "local-rules"):
            with self.subTest(name=name):
                missing = self.work / f"missing-{name}"
                link = self.destination / name
                link.symlink_to(missing, target_is_directory=True)
                self._install("--harness", "zed", self.target, status=1, pattern=name)
                self._assert_absent(missing)
                link.unlink()

    def test_managed_symlink_cleanup(self) -> None:
        """Remove obsolete managed symlinks without removal of their targets."""
        self._install("--harness", "zed", self.target)
        keep = self.work / "keep"
        self._write(keep / "SKILL.md", "# Keep symlink target\n")
        keep_before = self._snapshot(keep, metadata=True)
        project = self.target / ".claude/skills"
        project_before = self._snapshot(project, metadata=True)
        for name, target in (
            ("planning", self._skill("engineering-core", "planning")),
            ("python-conventions", keep),
        ):
            path = self.destination / name
            path.unlink()
            path.symlink_to(target, target_is_directory=True)
        self._write_settings({"ml-experiments@personal": True})
        self._install("--harness", "opencode", self.target)
        for name in ("planning", "python-conventions", "local-rules"):
            self._assert_absent(self.destination / name)
        self.assertEqual(keep_before, self._snapshot(keep, metadata=True))
        self.assertEqual(project_before, self._snapshot(project, metadata=True))
        self.assertEqual(
            (self.destination / "experiment-tracking").resolve(),
            self._skill("ml-experiments", "experiment-tracking").resolve(),
        )
        self.assertEqual(
            (self.destination / "personal/SKILL.md").read_bytes(), b"# Personal skill\n"
        )
        self._install("--harness", "opencode", "--check", self.target)

    def test_check_same_stat_bytes(self) -> None:
        """Refuse old metadata even when copy size and modification time match."""
        original = self._skill("engineering-core", "planning") / "SKILL.md"
        copied = self.destination / "planning/SKILL.md"
        original.write_bytes(b"aaaa\n")
        self._legacy_copy()
        copied.write_bytes(b"bbbb\n")
        stat = original.stat()
        os.utime(copied, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(original.stat().st_size, copied.stat().st_size)
        self.assertEqual(original.stat().st_mtime_ns, copied.stat().st_mtime_ns)
        self._assert_refused(
            "--harness", "zed", self.target, pattern="manual.*migrat|migrat.*manual"
        )

    def test_nested_symlink_copy_check(self) -> None:
        """Expose source links live and preserve all links in a refused old copy."""
        skill = self._skill("engineering-core", "planning")
        copied = self.destination / "planning"
        links = (
            ("references/latest.md", "notes.md"),
            ("references/dangling.md", "missing.md"),
            ("reference-link", "references"),
        )
        for name, target in links:
            (skill / name).symlink_to(
                target, target_is_directory=name == "reference-link"
            )
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        for name, target in links:
            self.assertEqual(os.readlink(copied / name), target)
        self._install("--harness", "zed", "--check", self.target)
        copied.unlink()
        self._legacy_copy()
        (copied / "references/latest.md").unlink()
        (copied / "references/latest.md").symlink_to("./notes.md")
        self._assert_refused(
            "--harness", "zed", self.target, pattern="manual.*migrat|migrat.*manual"
        )

    def test_moved_source_checkout(self) -> None:
        """Repair shared targets after a source move without old checkout writes."""
        self._install("--harness", "zed", self.target)
        old = self.installer
        self.installer = old.rename(self.work / "moved installer checkout")
        self.assertFalse((self.destination / "planning").exists())
        self._install("--harness", "zed", "--check", self.target, status=1)
        self._install("--harness", "zed", self.target)
        self._assert_installed()
        self._assert_absent(old)
        self._install("--harness", "zed", "--check", self.target)

    def test_source_commit_updates_are_live(self) -> None:
        """Source updates need no reinstall or metadata rewrite to pass check."""
        self._install("--harness", "zed", self.target)
        before = self._snapshot(self.target, metadata=True)
        skill = self._skill("engineering-core", "planning") / "SKILL.md"
        skill.write_bytes(b"# New source revision\n")
        self._commit(self.installer)
        self._install("--harness", "zed", "--check", self.target)
        self._install("--harness", "zed", self.target)
        self.assertEqual(before, self._snapshot(self.target, metadata=True))
        self.assertEqual(
            (self.destination / "planning/SKILL.md").read_bytes(), skill.read_bytes()
        )

    def test_source_skill_symlinks(self) -> None:
        """Link the selected source entry, not its raw target or resolved folder."""
        alias = self._skill("engineering-core", "alias")
        alias.symlink_to("planning", target_is_directory=True)
        self._install("--harness", "zed", self.target)
        output = self.destination / "alias"
        self.assertEqual(os.readlink(output), os.path.relpath(alias, self.destination))
        self.assertEqual(output.resolve(), alias.resolve())
        alias.unlink()
        alias.symlink_to(
            "../../python-dev/skills/python-conventions", target_is_directory=True
        )
        self.assertEqual(output.resolve(), alias.resolve())
        self._install("--harness", "zed", "--check", self.target)

    def test_ownership_metadata_drift(self) -> None:
        """Report absent or extra ownership names even when all links are correct."""
        self._install("--harness", "zed", self.target)
        metadata = self.destination / ".source"
        names = ["local-rules", "planning", "python-conventions"]
        for changed in (
            ["local-rules", "python-conventions"],
            ["planning", "python-conventions"],
            [*names, "obsolete"],
            [],
        ):
            with self.subTest(metadata=changed):
                metadata.write_text(json.dumps(changed) + "\n", encoding="utf-8")
                self._install(
                    "--harness",
                    "zed",
                    "--check",
                    self.target,
                    status=1,
                    pattern="ownership|metadata",
                )
        metadata.unlink()
        self._install("--harness", "zed", "--check", self.target, status=1)
        self._install("--harness", "zed", self.target, status=1, pattern="managed")

    def test_plugin_selection_drift(self) -> None:
        """Detect added and obsolete selections, even if obsolete links are absent."""
        self._write_settings({"engineering-core@personal": True})
        self._install("--harness", "zed", self.target)
        self._write_settings({f"{plugin}@personal": True for plugin in PLUGINS})
        self._install("--harness", "zed", "--check", self.target, status=1)
        self._install("--harness", "zed", self.target)
        (self.destination / "python-conventions").unlink()
        self._write_settings({"engineering-core@personal": True})
        self._install("--harness", "zed", "--check", self.target, status=1)
        self._install("--harness", "zed", self.target)
        self._install("--harness", "zed", "--check", self.target)
        self._write_settings({"ml-experiments@personal": True})
        self._install("--harness", "opencode", "--check", self.target, status=1)
        self._install("--harness", "opencode", self.target)
        self._assert_absent(self.destination / "planning")
        self._assert_absent(self.destination / "local-rules")

    def test_tracked_generated_entries(self) -> None:
        """Refuse tracked shared links, project links, and metadata before writes."""
        self._install("--harness", "zed", self.target)
        self._write_settings({"ml-experiments@personal": True})
        for name in ("planning", "local-rules", ".source"):
            with self.subTest(name=name):
                relative = f".agents/skills/{name}"
                self._git(self.target, "add", "-f", "--", f":(literal){relative}")
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    status=1,
                    pattern="tracked",
                )
                self._git(self.target, "rm", "--cached", "--", f":(literal){relative}")

    def test_missing_tracked_generated_entry(self) -> None:
        """A tracked link remains protected after its worktree entry disappears."""
        self._install("--harness", "zed", self.target)
        self._git(self.target, "add", "-f", "--", ".agents/skills/planning")
        (self.destination / "planning").unlink()
        self._install("--harness", "zed", self.target, status=1, pattern="tracked")

    def test_tracked_copy_descendant(self) -> None:
        """Protect tracked copy descendants with valid ownership metadata."""
        shutil.copytree(
            self._skill("engineering-core", "planning"), self.destination / "planning"
        )
        self._write(self.destination / ".source", '["planning"]\n')
        self._git(
            self.target,
            "add",
            "-f",
            "--",
            ".agents/skills/planning/references/notes.md",
        )
        self._assert_refused(
            "--harness", "zed", self.target, status=1, pattern="tracked"
        )

    def test_tracked_project_sources(self) -> None:
        """Keep tracked real project folders and the index unchanged on install."""
        self._git(self.target, "add", "--", ".claude/skills")
        project = self.target / ".claude/skills"
        before = self._snapshot(project, metadata=True)
        index = (self.target / ".git/index").read_bytes()
        self._install("--harness", "codex", self.target)
        self._assert_installed()
        self._install("--harness", "codex", "--check", self.target)
        self.assertEqual(before, self._snapshot(project, metadata=True))
        self.assertEqual(index, (self.target / ".git/index").read_bytes())

    def test_identical_legacy_migration_refusal(self) -> None:
        """Preserve exact old copies and their nested links for manual migration."""
        skill = self._skill("engineering-core", "planning")
        (skill / "latest").symlink_to("references", target_is_directory=True)
        (skill / "dangling").symlink_to("missing")
        self._legacy_copy()
        self._assert_refused(
            "--harness", "zed", self.target, pattern="manual.*migrat|migrat.*manual"
        )
        self.assertFalse((self.destination / "planning").is_symlink())

    def test_modified_legacy_migration_refusal(self) -> None:
        """Refuse modified old copies before any new link appears."""
        self._legacy_copy()
        copied = self.destination / "planning"
        original = (copied / "SKILL.md").read_bytes()
        for change in ("content", "extra", "missing", "source"):
            with self.subTest(change=change):
                if change == "content":
                    (copied / "SKILL.md").write_bytes(b"# User changes\n")
                elif change == "extra":
                    (copied / "extra.txt").write_bytes(b"User file\n")
                elif change == "missing":
                    (copied / "SKILL.md").unlink()
                else:
                    (
                        self._skill("engineering-core", "planning") / "SKILL.md"
                    ).write_bytes(b"# Source changes\n")
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern="manual.*migrat|migrat.*manual",
                )
                (copied / "SKILL.md").write_bytes(original)
                (copied / "extra.txt").unlink(missing_ok=True)

    def test_legacy_permission_modes(self) -> None:
        """Preserve mode-only changes to legacy files and directories."""
        source = self._skill("engineering-core", "planning")
        self._write(source / "run.sh", "#!/bin/sh\nexit 0\n")
        (source / "run.sh").chmod(0o644)
        source.chmod(0o755)
        (source / "references").chmod(0o755)
        self._legacy_copy()
        for relative, source_mode, modes in (
            ("run.sh", 0o644, (0o755, 0o600, 0o444)),
            (".", 0o755, (0o700, 0o775)),
            ("references", 0o755, (0o700, 0o775)),
        ):
            copied = self.destination / "planning" / relative
            for mode in modes:
                with self.subTest(path=relative, mode=oct(mode)):
                    copied.chmod(mode)
                    self._assert_refused(
                        "--harness",
                        "zed",
                        self.target,
                        pattern="manual.*migrat|migrat.*manual",
                    )
                    if relative == "run.sh":
                        self.assertFalse((self.destination / "planning").is_symlink())
                    copied.chmod(source_mode)

    def test_obsolete_legacy_safety(self) -> None:
        """Preserve obsolete copies whether their old source exists or not."""
        self._legacy_copy()
        self._write_settings({"ml-experiments@personal": True})
        source = self._skill("engineering-core", "planning")
        moved = source.with_name("renamed")
        for source_exists in (False, True):
            if source_exists:
                moved.rename(source)
            else:
                source.rename(moved)
            with self.subTest(source_exists=source_exists):
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern="manual.*migrat|migrat.*manual",
                )
        self.assertFalse((self.destination / "planning").is_symlink())
        self.assertTrue(source.is_dir())

    def test_legacy_recorded_plugin(self) -> None:
        """Refuse old text records even when a new plugin has the same skill."""
        self._legacy_copy()
        self._write(
            self._skill("python-dev", "planning") / "SKILL.md", "# New plugin\n"
        )
        (self.destination / "planning/SKILL.md").write_bytes(b"# New plugin\n")
        self._write_settings({"python-dev@personal": True})
        self._assert_refused(
            "--harness",
            "zed",
            self.target,
            pattern="manual.*migrat|migrat.*manual",
        )

    def test_managed_replacement_directories(self) -> None:
        """Never remove a real directory at a path formerly owned as a link."""
        self._install("--harness", "zed", self.target)
        for name in ("planning", "local-rules"):
            with self.subTest(name=name):
                self._write_settings(
                    {f"{plugin}@personal": True for plugin in PLUGINS}
                )
                path = self.destination / name
                relative = os.readlink(path)
                path.unlink()
                self._write(path / "user.txt", "User replacement\n")
                self._install("--harness", "zed", "--check", self.target, status=1)
                self._install("--harness", "zed", self.target, status=1, pattern=name)
                self._write_settings({"ml-experiments@personal": True})
                self._install(
                    "--harness",
                    "opencode",
                    self.target,
                    status=1,
                    pattern=name,
                )
                shutil.rmtree(path)
                path.symlink_to(relative, target_is_directory=True)

    def test_managed_broken_and_wrong_links(self) -> None:
        """Repair shared and project links without writes to their old targets."""
        self._install("--harness", "zed", self.target)
        keep = self.work / "keep target"
        self._write(keep / "SKILL.md", "# Keep target\n")
        before = self._snapshot(keep, metadata=True)
        for name in ("planning", "local-rules"):
            for wrong in (keep, self.work / "absent target"):
                with self.subTest(name=name, target=wrong):
                    path = self.destination / name
                    path.unlink()
                    path.symlink_to(wrong, target_is_directory=True)
                    self._install(
                        "--harness",
                        "zed",
                        "--check",
                        self.target,
                        status=1,
                        pattern=name,
                    )
                    self._install("--harness", "zed", self.target)
                    self._assert_installed()
        self.assertEqual(before, self._snapshot(keep, metadata=True))
        self._assert_absent(self.work / "absent target")

    def test_opencode_project_collision(self) -> None:
        """Reject shared/project collisions even when no project links are needed."""
        self._write(self.target / ".claude/skills/planning/SKILL.md", "# Project\n")
        self._install(
            "--harness", "opencode", self.target, status=2, pattern="conflict"
        )

    def test_legacy_source_symlink(self) -> None:
        """Preserve an old source link without traversal of its target."""
        alias = self._skill("engineering-core", "alias")
        alias.symlink_to("planning", target_is_directory=True)
        self._legacy_copy("engineering-core", "alias")
        self._assert_refused(
            "--harness", "zed", self.target, pattern="manual.*migrat|migrat.*manual"
        )
        self.assertEqual(os.readlink(self.destination / "alias"), "planning")

    def test_tracked_replacement_descendant(self) -> None:
        """Protect descendants at a managed link path before any output changes."""
        self._install("--harness", "zed", self.target)
        path = self.destination / "local-rules"
        path.unlink()
        self._write(path / "user.txt", "Tracked replacement\n")
        self._git(self.target, "add", "-f", "--", ".agents/skills/local-rules/user.txt")
        self._write_settings({"ml-experiments@personal": True})
        self._install(
            "--harness",
            "opencode",
            self.target,
            status=1,
            pattern="tracked",
        )

    def test_failed_git_discovery(self) -> None:
        """Refuse a broken Git repository before any writes."""
        (self.target / ".git/HEAD").unlink()
        self._assert_refused("--harness", "zed", self.target, pattern="Git|tracked")

    def test_nested_git_destination_boundary(self) -> None:
        """Refuse nested destinations and non-Git targets without any writes."""
        nested = self.target / ".agents"
        self._git(nested, "init", "-q", "--template=")
        for outer_git in (True, False):
            if not outer_git:
                shutil.rmtree(self.target / ".git")
            with self.subTest(outer_git=outer_git):
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern=(
                        "Git.*boundary|boundary.*Git"
                        if outer_git
                        else "Git|worktree|repository"
                    ),
                )

    def test_tracked_nested_git_destination_boundary(self) -> None:
        """Protect generated outputs after a nested repository takes ownership."""
        self._install("--harness", "zed", self.target)
        nested = self.target / ".agents"
        self._git(nested, "init", "-q", "--template=")
        self._git(
            nested,
            "add",
            "-f",
            "--",
            "skills/.source",
            "skills/planning",
        )
        for check in (("--check",), ()):
            with self.subTest(check=check):
                self._write_settings(
                    {
                        f"{plugin}@personal": True
                        for plugin in (PLUGINS if check else ("ml-experiments",))
                    }
                )
                self._install(
                    "--harness",
                    "zed",
                    *check,
                    self.target,
                    status=2,
                    pattern="Git.*boundary|boundary.*Git",
                )

    def test_nested_worktree_destination_boundary(self) -> None:
        """Preserve nested worktrees and common metadata outside the target."""
        main = self.work / "nested-worktree-source"
        main.mkdir()
        self._git(main, "init", "-q", "--template=")
        self._write(main / "keep.txt", "Keep this fixture\n")
        self._commit(main)
        shutil.rmtree(self.destination)
        self._git(
            main,
            "worktree",
            "add",
            "-q",
            "-b",
            "nested-fixture",
            str(self.destination),
        )
        self.common_metadata = main / ".git"
        for outer_git in (True, False):
            if not outer_git:
                shutil.rmtree(self.target / ".git")
            with self.subTest(outer_git=outer_git):
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern=(
                        "Git.*boundary|boundary.*Git"
                        if outer_git
                        else "Git|worktree|repository"
                    ),
                )

    def test_broken_nested_git_destination_boundary(self) -> None:
        """Reject broken nested markers even when Git falls back to the outer repo."""
        for outer_git in (True, False):
            if not outer_git:
                shutil.rmtree(self.target / ".git")
            for relative in (".agents", ".agents/skills"):
                marker = self.target / relative / ".git"
                for kind in ("directory", "gitfile", "symlink"):
                    with self.subTest(outer_git=outer_git, path=relative, kind=kind):
                        if kind == "directory":
                            marker.mkdir()
                        elif kind == "gitfile":
                            self._write(
                                marker, f"gitdir: {self.work / 'missing-metadata'}\n"
                            )
                        else:
                            marker.symlink_to(
                                self.work / "missing-metadata", target_is_directory=True
                            )
                        try:
                            self._assert_refused(
                                "--harness", "zed", self.target, pattern="Git|boundary"
                            )
                        finally:
                            if kind == "directory":
                                marker.rmdir()
                            else:
                                marker.unlink()

    def test_empty_ownership_metadata(self) -> None:
        """Accept an empty ownership array and reject an empty metadata file."""
        metadata = self.destination / ".source"
        for text in ("[]\n", " [ ] "):
            with self.subTest(metadata=text):
                metadata.write_text(text, encoding="utf-8")
                self._install(
                    "--harness",
                    "opencode",
                    "--check",
                    self.target,
                    status=1,
                    pattern="ownership metadata differs",
                )
        self._install("--harness", "opencode", self.target)
        self.assertEqual(metadata.read_bytes(), b'["planning", "python-conventions"]\n')
        self._install("--harness", "opencode", "--check", self.target)
        metadata.write_bytes(b"")
        self._assert_refused(
            "--harness", "opencode", self.target, pattern=r"metadata|\.source"
        )

    def test_non_git_target(self) -> None:
        """Require a Git worktree for all link harnesses, selections, and checks."""
        shutil.rmtree(self.target / ".git")
        for harness in ("zed", "codex", "opencode", "claude,zed"):
            for plugins in (PLUGINS, ()):
                with self.subTest(harness=harness, plugins=plugins):
                    self._write_settings(
                        {f"{plugin}@personal": True for plugin in plugins}
                    )
                    self._assert_refused(
                        "--harness",
                        harness,
                        self.target,
                        pattern="Git|worktree|repository",
                    )

    def test_bare_git_target(self) -> None:
        """Refuse a bare repository because it has no worktree."""
        self.target = self.work / "bare-target"
        self.target.mkdir()
        self._git(self.target, "init", "--bare", "-q", "--template=")
        self._assert_refused(
            "--harness", "zed", self.target, pattern="Git|worktree|repository"
        )

    def test_install_and_check_preserve_local_exclude(self) -> None:
        """Leave absent files, existing bytes, and damaged old blocks unchanged."""
        self._commit(self.target)
        self._install("--harness", "zed", self.target)
        self._assert_git_clean()
        exclude = self.exclude
        owner = json.dumps(str(self.destination)).encode()
        for contents in (
            None,
            b"# Keep rules\r\n*.bak\r\n!keep.bak\r\n# Non-UTF8: \xff",
            b"# BEGIN skills-marketplace "
            + owner
            + b"\n/obsolete\n# END skills-marketplace "
            + owner
            + b"\n",
            b"# BEGIN skills-marketplace " + owner + b"\n/obsolete\n",
            b"# END skills-marketplace invalid owner\n",
        ):
            for check in ((), ("--check",)):
                with self.subTest(contents=contents, check=check):
                    exclude.unlink(missing_ok=True)
                    if contents is not None:
                        self._write(exclude, "")
                        exclude.write_bytes(contents)
                    before = self._snapshot(exclude, metadata=True)
                    self._install("--harness", "zed", *check, self.target)
                    self.assertEqual(before, self._snapshot(exclude, metadata=True))

    def test_missing_ignore_rule_skips_without_terminal(self) -> None:
        """Skip apply and check without changes when the root rule is absent."""
        (self.target / ".gitignore").unlink()
        for enable in ((), ("--enable", "ml-experiments")):
            for check in ((), ("--check",)):
                with self.subTest(enable=enable, check=check):
                    result = self._install(
                        "--harness", "zed", *enable, *check, self.target, status=1
                    )
                    output = result.stdout + result.stderr
                    self.assertIn("/.agents/skills/", output)
                    self.assertIn(str(self.target / ".gitignore"), output)
                    self.assertNotIn("[y/N]", output)

    def test_missing_ignore_rule_terminal_answers(self) -> None:
        """Accept only y or yes after spaces and case normalization."""
        for index, (answer, accepted) in enumerate(
            (
                ("y\n", True),
                ("  YES  \n", True),
                ("n\n", False),
                ("\n", False),
                ("sure\n", False),
                ("y es\n", False),
                ("\x04", False),
            )
        ):
            with self.subTest(answer=answer):
                self.target = self._consumer(f"answer-{index}", "engineering-core")
                ignore = self.target / ".gitignore"
                ignore.unlink()
                result = self._install(
                    "--harness",
                    "zed",
                    "--enable",
                    "python-dev",
                    self.target,
                    answer=answer,
                    status=0 if accepted else 1,
                )
                output = result.stdout + result.stderr
                self.assertIn(str(ignore), output)
                self.assertIn("/.agents/skills/", output)
                self.assertIn("[y/N]", output)
                if accepted:
                    self.assertEqual(
                        ignore.read_bytes(),
                        b"\n# Skills from skills-marketplace\n/.agents/skills/\n",
                    )
                    for name in ("planning", "python-conventions"):
                        self.assertTrue((self.destination / name).is_symlink())

    def test_ignore_rule_requires_complete_canonical_line(self) -> None:
        """Reject equivalent patterns, comments, and rules outside the root file."""
        self._write(self.exclude, "/.agents/skills/\n")
        self._write(self.target / ".agents/.gitignore", "/skills/\n")
        for rule in (
            "*\n",
            ".agents/skills/\n",
            "/.agents/skills\n",
            "# /.agents/skills/\n",
            "# Keep\r/.agents/skills/\n",
            "/.agents/skills/extra\n",
            "/.agents/skills/ \n",
        ):
            with self.subTest(rule=rule):
                self._write(self.target / ".gitignore", rule)
                for check in ((), ("--check",)):
                    result = self._install(
                        "--harness",
                        "zed",
                        *check,
                        self.target,
                        status=1,
                        pattern=re.escape("/.agents/skills/"),
                    )
                    self.assertNotIn("[y/N]", result.stdout + result.stderr)

    def test_missing_ignore_rule_check_reports_link_drift(self) -> None:
        """Require the rule even for correct links and retain link diagnostics."""
        self._install("--harness", "zed", self.target)
        (self.target / ".gitignore").unlink()
        for drift in (False, True):
            with self.subTest(drift=drift):
                if drift:
                    (self.destination / "planning").unlink()
                    self._write(
                        self.destination / "planning", "unmanaged replacement\n"
                    )
                result = self._install(
                    "--harness",
                    "zed",
                    "--check",
                    self.target,
                    status=1,
                    answer="y\n",
                    pattern=re.escape("/.agents/skills/"),
                )
                output = result.stdout + result.stderr
                self.assertNotIn("[y/N]", output)
                self.assertNotIn("up to date", output)
                if drift:
                    self.assertIn("link differs or missing: planning", output)
                    self.assertNotIn("refusing", output)

    def test_existing_ignore_rule_preserves_file(self) -> None:
        """Accept complete lines without a prompt or a file rewrite."""
        ignore = self.target / ".gitignore"
        for contents in (
            b"# Non-UTF8: \xff\n/.agents/skills/",
            b"# Keep\r\n/.agents/skills/\r\n*.bak\r\n",
        ):
            with self.subTest(contents=contents):
                ignore.write_bytes(contents)
                ignore.chmod(0o640)
                before = self._snapshot(ignore, metadata=True)
                for check in ((), ("--check",)):
                    result = self._install(
                        "--harness", "zed", *check, self.target, answer="n\n"
                    )
                    self.assertNotIn("[y/N]", result.stdout + result.stderr)
                    self.assertEqual(before, self._snapshot(ignore, metadata=True))

    def test_approved_ignore_rule_preserves_bytes_and_mode(self) -> None:
        """Append a blank line, comment, and rule once without changes to prior bytes or mode."""
        ignore = self.target / ".gitignore"
        block = b"\n# Skills from skills-marketplace\n/.agents/skills/\n"
        for contents, suffix in (
            (None, block),
            (b"", block),
            (b"*.bak\n", block),
            (b"# Non-UTF8: \xff", b"\n" + block),
            (b"*.bak\r\n", block.replace(b"\n", b"\r\n")),
            (b"# Keep\r\n*.bak", b"\r\n" + block.replace(b"\n", b"\r\n")),
            (b"# No final newline", b"\n" + block),
        ):
            with self.subTest(contents=contents):
                ignore.unlink()
                if contents is not None:
                    ignore.write_bytes(contents)
                    ignore.chmod(0o640)
                self._install(
                    "--harness",
                    "zed",
                    "--enable",
                    "ml-experiments",
                    self.target,
                    answer="y\n",
                )
                self.assertEqual(ignore.read_bytes(), (contents or b"") + suffix)
                if contents is not None:
                    self.assertEqual(ignore.stat().st_mode & 0o777, 0o640)
                self.assertTrue((self.destination / "experiment-tracking").is_symlink())
                before = self._snapshot(ignore, metadata=True)
                for check in ((), ("--check",)):
                    result = self._install(
                        "--harness", "zed", *check, self.target, answer="n\n"
                    )
                    self.assertNotIn("[y/N]", result.stdout + result.stderr)
                    self.assertEqual(before, self._snapshot(ignore, metadata=True))

    def test_unsafe_ignore_file_refuses_without_changes(self) -> None:
        """Refuse symlinks, hardlinks, directories, and FIFOs before a prompt."""
        ignore = self.target / ".gitignore"
        referent = self.work / "external-ignore"
        for kind in ("symlink", "dangling", "hardlink", "directory", "fifo"):
            for contents in (b"# Keep\n", b"/.agents/skills/\n"):
                with self.subTest(kind=kind, contents=contents):
                    ignore.unlink(missing_ok=True)
                    referent.write_bytes(contents)
                    if kind == "symlink":
                        ignore.symlink_to(referent)
                    elif kind == "dangling":
                        ignore.symlink_to(self.work / "absent-ignore")
                    elif kind == "hardlink":
                        os.link(referent, ignore)
                    elif kind == "directory":
                        ignore.mkdir()
                    else:
                        os.mkfifo(ignore)
                    before = self._snapshot(referent, metadata=True)
                    try:
                        for check in ((), ("--check",)):
                            result = self._install(
                                "--harness",
                                "zed",
                                "--enable",
                                "ml-experiments",
                                *check,
                                self.target,
                                status=2,
                                answer="y\n",
                                pattern=r"\.gitignore",
                            )
                            self.assertNotIn("[y/N]", result.stdout + result.stderr)
                            self.assertEqual(
                                before, self._snapshot(referent, metadata=True)
                            )
                    finally:
                        if kind == "directory":
                            ignore.rmdir()
                        else:
                            ignore.unlink()

    def test_ignore_rule_batch_skips_and_continues(self) -> None:
        """Continue after skips and errors, and use one answer per missing rule."""
        skipped = self._consumer("skipped")
        accepted = self._consumer("accepted")
        invalid = self._consumer("invalid ignore")
        (skipped / ".gitignore").unlink()
        (invalid / ".gitignore").unlink()
        (invalid / ".gitignore").mkdir()
        targets = (skipped, self.target)
        self._write_config(repos=[str(path) for path in targets], harnesses=["zed"])
        self._batch(targets=targets, unchanged=(skipped,), status=1)
        self._assert_installed()
        for error in (False, True):
            with self.subTest(error=error):
                (accepted / ".gitignore").unlink()
                targets = (
                    skipped,
                    accepted,
                    *((invalid,) if error else ()),
                    self.target,
                )
                self._write_config(
                    repos=[str(path) for path in targets], harnesses=["zed"]
                )
                result = self._batch(
                    targets=targets,
                    unchanged=(skipped, *((invalid,) if error else ())),
                    status=2 if error else 1,
                    answer="n\ny\n",
                )
                self.assertEqual((result.stdout + result.stderr).count("[y/N]"), 2)
                self.assertEqual(
                    (accepted / ".gitignore").read_bytes(),
                    b"\n# Skills from skills-marketplace\n/.agents/skills/\n",
                )
                self.assertTrue(
                    (accepted / ".agents/skills/experiment-tracking").is_symlink()
                )
                self._batch("--check", targets=targets, status=2 if error else 1)

    def test_ignore_rule_uses_literal_worktree_root_path(self) -> None:
        """Use root rules for nested targets with Git pattern escapes."""
        root = self.target
        for component, rule, unrelated in (
            (
                "component",
                "/component/.agents/skills/",
                "other/.agents/skills/planning",
            ),
            (
                "literal[1]*?\\ ",
                r"/literal\[1\]\*\?\\\ /.agents/skills/",
                "literal1ab /.agents/skills/planning",
            ),
        ):
            with self.subTest(component=component):
                self.target = root / component
                self.target.mkdir()
                self._write(self.target / ".gitignore", "/.agents/skills/\n")
                self._write(root / ".gitignore", "/.agents/skills/\n")
                arguments = ("--harness", "zed", self.target)
                self._install(*arguments, status=1, pattern=re.escape(rule))
                self._install(*arguments, answer="y\n")
                expected = (
                    b"/.agents/skills/\n\n# Skills from skills-marketplace\n"
                    + rule.encode()
                    + b"\n"
                )
                self.assertEqual((root / ".gitignore").read_bytes(), expected)
                before = self._snapshot(root / ".gitignore", metadata=True)
                self._install(*arguments, answer="n\n")
                self._install(*arguments, "--check")
                self.assertEqual(
                    before, self._snapshot(root / ".gitignore", metadata=True)
                )
                self._assert_ignored(".agents/skills/planning")
                self.target = root
                self._assert_ignored(unrelated, ignored=False)

    def test_install_and_check_without_ignore_commands(self) -> None:
        """Read the root rule without Git ignore commands or local exclusion I/O."""
        exclude = self.exclude
        exclude.unlink(missing_ok=True)
        exclude.parent.mkdir(parents=True, exist_ok=True)
        os.mkfifo(exclude)
        env = self._without_jq()
        tool = self.work / "bin/git"
        tool.unlink()
        self._write(
            tool,
            f"#!{sys.executable} -B\n"
            "import os, sys\n"
            "if {'check-ignore', 'info/exclude'}.intersection(sys.argv[1:]):\n"
            "    raise SystemExit('unexpected Git ignore command')\n"
            f"os.execv({self.git!r}, [{self.git!r}, *sys.argv[1:]])\n",
        )
        tool.chmod(0o755)
        self._install("--harness", "zed", self.target, env=env)
        self._assert_installed()
        self._install("--harness", "zed", "--check", self.target, env=env)
        exclude.unlink()
        for name in ("planning", "local-rules", ".source", "personal/SKILL.md"):
            with self.subTest(name=name):
                self._assert_ignored(f".agents/skills/{name}")

    def test_help_omits_local_exclusions(self) -> None:
        """Describe checks without local exclusion management."""
        result = self._install("--help")
        help_text = " ".join(result.stdout.split())
        self.assertIn("ignore rules", help_text)
        self.assertNotIn("local exclusions", help_text)

    def test_target_subdirectory_links(self) -> None:
        """Use root settings for nested targets and preserve their unmanaged files."""
        root = self.target
        self._write(
            root / ".gitignore",
            "/.agents/skills/\n/nested\\ \\[project\\]\\*\\?/.agents/skills/\n",
        )
        for linked in (False, True):
            with self.subTest(linked=linked):
                if linked:
                    self.target = root
                    self._worktree()
                root = self.target
                self.target = root / "nested [project]*?"
                self._write(self.settings, "not JSON\n")
                self._write(
                    self.target / ".claude/skills/local-rules/SKILL.md", "# Local\n"
                )
                personal = self.destination / "personal/SKILL.md"
                self._write(personal, "# Keep nested personal\n")
                before = self._snapshot(personal, metadata=True)
                self._install("--harness", "zed", "--check", self.target, status=1)
                self._install("--harness", "zed", self.target)
                self._assert_relative_link(
                    self.destination / "local-rules",
                    self.target / ".claude/skills/local-rules",
                )
                self._assert_relative_link(
                    self.destination / "planning",
                    self._skill("engineering-core", "planning"),
                )
                self._assert_ignored(".agents/skills/planning")
                self._assert_ignored(
                    ".claude/skills/local-rules/SKILL.md", ignored=False
                )
                self._install("--harness", "zed", "--check", self.target)
                self.assertEqual(before, self._snapshot(personal, metadata=True))
                root_settings = root / ".claude/settings.json"
                original = root_settings.read_bytes()
                root_settings.unlink()
                self._write_settings({"engineering-core@personal": True})
                self._assert_refused(
                    "--harness",
                    "zed",
                    self.target,
                    pattern=re.escape(str(root_settings)),
                )
                root_settings.write_bytes(original)

    def test_newline_target_paths(self) -> None:
        """Reject CR and newline characters in target paths without changes."""
        for character in ("\n", "\r"):
            with self.subTest(character=character):
                self.target = self.target.rename(self.work / f"target{character}name")
                self._assert_refused(
                    "--harness", "zed", self.target, pattern="path|newline"
                )

    def test_enable_requires_value(self) -> None:
        """Reject a missing plugin list before any target changes."""
        for harness in ("zed", "claude", "claude,zed"):
            with self.subTest(harness=harness):
                self._assert_refused(
                    "--harness",
                    harness,
                    self.target,
                    "--enable",
                    pattern="--enable: expected one argument",
                )

    def test_help(self) -> None:
        """Show the enable option, commit reminder, and settings check behavior."""
        result = self._install("--help")
        for option in (
            "--harness",
            "--enable PLUGINS",
            "--check",
            "TARGET_REPO",
            ".claude/settings.json",
            "local-repos.json",
        ):
            with self.subTest(option=option):
                self.assertIn(option, result.stdout)
        help_text = " ".join(result.stdout.split())
        self.assertIn("Commit settings.json", help_text)
        self.assertIn("ignore rules", help_text)
        for obsolete in (
            "--dest",
            "PLUGIN[",
            "repositories.json",
            "origin",
            "local exclusions",
        ):
            with self.subTest(obsolete=obsolete):
                self.assertNotIn(obsolete, result.stdout)


if __name__ == "__main__":
    unittest.main()
