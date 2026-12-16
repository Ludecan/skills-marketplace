#!/usr/bin/env python3
"""Link shared and project skills for the selected harnesses."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

PLUGIN_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
SKILL_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
HARNESSES = {"claude", "opencode", "codex", "zed"}


class InstallConflict(Exception):
    """Refuse an installation without an invalid-input error."""


def git(directory: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run a read-only Git command with a time limit."""
    return subprocess.run(
        ["git", "--no-pager", "--no-optional-locks", "-C", str(directory), *arguments],
        capture_output=True,
        text=True,
        env={**os.environ, "LC_ALL": "C"},
        timeout=10,
        check=False,
    )


class ProjectSettings:
    """Prepare plugin selections and an optional settings update before writes."""

    def __init__(self, repository: Path, enable: list[str] | None) -> None:
        self.path = repository / ".claude/settings.json"
        self.needs_write = False
        try:
            if enable is not None:
                self._validate_path()
            try:
                self.original: str | None = self.path.read_text(encoding="utf-8")
                settings: Any = json.loads(self.original)
                original = json.dumps(settings, allow_nan=enable is None)
            except FileNotFoundError:
                self.original = None
                settings = {"enabledPlugins": {}}
                original = None
            if not isinstance(settings, dict):
                raise TypeError(
                    "expected a settings object with an enabledPlugins object"
                )
            if enable is not None:
                settings.setdefault("enabledPlugins", {})
            if "enabledPlugins" not in settings or not isinstance(
                settings["enabledPlugins"], dict
            ):
                raise ValueError(
                    "expected a settings object with an enabledPlugins object"
                )
            self.settings: dict[str, Any] = settings
            # Reject invalid existing selections before a requested plugin replaces them.
            self.plugins = self._selected_plugins()
            if enable is not None:
                self._merge(enable)
                self.plugins = self._selected_plugins()
                self.needs_write = (
                    json.dumps(self.settings, allow_nan=False) != original
                )
                self.replacement = (
                    json.dumps(
                        self.settings, indent=2, ensure_ascii=False, allow_nan=False
                    )
                    + "\n"
                )
        except (OSError, TypeError, ValueError) as error:
            raise ValueError(f"invalid settings: {self.path}: {error}") from error
        if not self.plugins:
            raise ValueError(
                f"No plugins from personal are enabled in {self.path}. "
                "Enable them there and commit the file."
            )

    def _selected_plugins(self) -> list[str]:
        """Validate matching values and select enabled local plugin names."""
        plugins = []
        for key, enabled in self.settings["enabledPlugins"].items():
            if not key.endswith("@personal"):
                continue
            if not isinstance(enabled, bool):
                raise TypeError(f"expected a boolean for {key!r}")
            if enabled:
                name = key.removesuffix("@personal")
                if not PLUGIN_NAME.fullmatch(name):
                    raise ValueError(f"invalid plugin identifier: {name!r}")
                plugins.append(name)
        return plugins

    def _merge(self, enable: list[str]) -> None:
        """Add the known marketplace and requested plugins without other changes."""
        marketplaces = self.settings.setdefault("extraKnownMarketplaces", {})
        if not isinstance(marketplaces, dict):
            raise TypeError("expected an extraKnownMarketplaces object")
        source = {"source": "github", "repo": "Ludecan/skills-marketplace"}
        if "personal" in marketplaces:
            marketplace = marketplaces["personal"]
            if (
                not isinstance(marketplace, dict)
                or "source" not in marketplace
                or marketplace["source"] != source
            ):
                raise ValueError(
                    "conflicting or invalid personal marketplace source; "
                    "expected GitHub repo Ludecan/skills-marketplace"
                )
        else:
            marketplaces["personal"] = {"source": source, "autoUpdate": True}
        for plugin in enable:
            self.settings["enabledPlugins"][f"{plugin}@personal"] = True

    def _validate_path(self) -> None:
        """Refuse symlinks and non-regular settings paths before file access."""
        for path in (self.path.parent, self.path):
            if path.is_symlink():
                raise ValueError(f"refusing settings symlink: {path}")
            if path.exists() and not (
                path.is_file() if path == self.path else path.is_dir()
            ):
                raise ValueError(f"unsafe settings path: {path}")

    def write(self) -> None:
        """Replace changed settings safely and preserve existing file permissions."""
        if not self.needs_write:
            return
        self._validate_path()
        current = self.path.read_text(encoding="utf-8") if self.path.exists() else None
        if current != self.original:
            raise InstallConflict(
                f"refusing: {self.path} changed during installation; rerun the command"
            )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        mode = self.path.stat().st_mode & 0o777 if self.path.exists() else 0o600
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as temporary:
            path = Path(temporary.name)
            try:
                temporary.write(self.replacement)
                temporary.flush()
                path.chmod(mode)
                os.replace(path, self.path)
            finally:
                path.unlink(missing_ok=True)
        print(f"updated {self.path}; commit this settings file in the consumer repo")


def skill_directories(folder: Path, *, project: bool = False) -> list[Path]:
    """Find skill folders with safe names. Skip project symlinks."""
    if not folder.is_dir():
        if project:
            return []
        raise ValueError(f"no such plugin: {folder.parent.name}")
    skills = []
    for path in sorted(folder.iterdir()):
        if (
            path.name.startswith(".")
            or not path.is_dir()
            or (project and path.is_symlink())
        ):
            continue
        if not SKILL_NAME.fullmatch(path.name):
            raise ValueError(f"invalid skill name: {path.name!r}")
        skills.append(path)
    return skills


def collect_links(
    source: Path,
    target: Path,
    destination: Path,
    plugins: list[str],
    link_project: bool,
) -> tuple[dict[Path, str], int]:
    """Collect installed paths and relative targets, then count shared skills."""
    wanted: dict[Path, Path] = {}
    for plugin in plugins:
        folder = source / "plugins" / plugin / "skills"
        for skill in skill_directories(folder):
            path = destination / skill.name
            if path in wanted:
                raise ValueError(
                    f"duplicate skill: {skill.name} ({wanted[path]} and {skill})"
                )
            wanted[path] = skill
    shared_count = len(wanted)
    for skill in skill_directories(target / ".claude" / "skills", project=True):
        path = destination / skill.name
        if path in wanted:
            raise ValueError(f"shared/project skill name conflict: {skill.name}")
        if link_project:
            wanted[path] = skill
    # Keep the source entry in each target, even when that entry is a symlink.
    links = {
        path: os.path.relpath(skill, destination) for path, skill in wanted.items()
    }
    return links, shared_count


def managed_entries(metadata: Path) -> set[str]:
    """Read unique safe skill names from JSON ownership metadata."""
    entries: set[str] = set()
    if metadata.is_symlink() or (metadata.exists() and not metadata.is_file()):
        raise ValueError(f"invalid managed metadata: {metadata}")
    if not metadata.exists():
        return entries
    try:
        names: Any = json.loads(metadata.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError(
            f"invalid managed metadata: {metadata}. Expected a JSON array. "
            "Old text metadata requires manual migration."
        ) from error
    if not isinstance(names, list):
        raise ValueError(
            f"invalid managed metadata: {metadata}. Expected a JSON array."
        )
    for name in names:
        if (
            not isinstance(name, str)
            or not SKILL_NAME.fullmatch(name)
            or name in entries
        ):
            raise ValueError(f"invalid or duplicate name in managed metadata: {name!r}")
        entries.add(name)
    return entries


def repository_root(target: Path) -> Path:
    """Find a valid Git worktree root or raise an error."""
    result = git(target, "rev-parse", "--show-toplevel")
    if result.returncode:
        raise ValueError(f"cannot discover Git worktree: {result.stderr.strip()}")
    root = Path(result.stdout.removesuffix("\n"))
    # Git can skip a broken .git marker and report an outer repository.
    for parent in (target, *target.parents):
        if parent == root:
            break
        marker = parent / ".git"
        if marker.exists() or marker.is_symlink():
            raise ValueError(f"cannot discover Git repository: invalid marker {marker}")
    return root


def tracked_entries(target: Path, paths: list[Path]) -> list[str]:
    """Find tracked outputs and descendants with literal Git paths."""
    result = git(
        target,
        "ls-files",
        "-z",
        "--",
        *(f":(literal){path.relative_to(target).as_posix()}" for path in paths),
    )
    if result.returncode:
        raise ValueError(
            f"cannot check tracked generated paths: {result.stderr.strip()}"
        )
    return result.stdout.strip("\0").split("\0") if result.stdout else []


def ensure_ignore_rule(root: Path, destination: Path, check: bool) -> bool:
    """Require the explicit destination rule and append it only with approval."""
    path = root / ".gitignore"
    if path.is_symlink() or (
        path.exists() and (not path.is_file() or path.stat().st_nlink > 1)
    ):
        raise ValueError(f"unsafe ignore file: {path}")
    original = path.read_bytes() if path.exists() else b""
    relative = destination.relative_to(root).as_posix()
    rule = "/" + re.sub(r"([\\\[*?\]#! \t])", r"\\\1", relative) + "/"
    encoded = rule.encode("utf-8")
    if encoded in (line.removesuffix(b"\r") for line in original.split(b"\n")):
        return True
    print(f"missing ignore rule in {path}: {rule}")
    answer = ""
    if not check and sys.stdin.isatty():
        try:
            answer = input(f"Add {rule} to {path}? [y/N] ")
        except EOFError:
            pass
    if answer.strip().lower() not in {"y", "yes"}:
        print(f"skipped: {destination}")
        return False
    newline = b"\r\n" if b"\r\n" in original else b"\n"
    separator = newline if original and not original.endswith(b"\n") else b""
    with path.open("ab") as output:
        output.write(
            separator
            + newline
            + b"# Skills from skills-marketplace"
            + newline
            + encoded
            + newline
        )
    print(f"updated {path}; review and commit this ignore file in the consumer repo")
    return True


def link_matches(path: Path, relative: str) -> bool:
    """Compare a symlink's raw target text without source resolution."""
    return path.is_symlink() and os.readlink(path) == relative


def check_diagnostics(
    metadata: Path,
    previous: set[Path],
    links: dict[Path, str],
) -> Iterator[str]:
    """Yield each check diagnostic before the next filesystem check."""

    if not metadata.exists() or previous != links.keys():
        yield "ownership metadata differs or is absent"
    for path, relative in links.items():
        if not link_matches(path, relative) or not path.is_dir():
            yield f"link differs or missing: {path.name}"


def check_ownership(previous: set[Path], links: dict[Path, str]) -> None:
    """Refuse replaced managed links and occupied unmanaged paths."""
    for path in previous:
        if path.exists() and not path.is_symlink():
            raise InstallConflict(f"refusing: {path} replaced a managed link")
    for path in links:
        if (path.exists() or path.is_symlink()) and path not in previous:
            raise InstallConflict(
                f"refusing: {path} exists and is not managed by this script"
            )


def apply_links(metadata: Path, previous: set[Path], links: dict[Path, str]) -> None:
    """Update owned links, then write their metadata if it differs."""
    metadata.parent.mkdir(parents=True, exist_ok=True)
    for path in previous - links.keys():
        # Unlink the entry itself. Never remove the target of a symlink.
        path.unlink(missing_ok=True)
    for path, relative in links.items():
        if link_matches(path, relative):
            continue
        if path.is_symlink():
            path.unlink()
        path.symlink_to(relative, target_is_directory=True)
    text = json.dumps(sorted(path.name for path in links)) + "\n"
    if not metadata.exists() or metadata.read_text(encoding="utf-8") != text:
        metadata.write_text(text, encoding="utf-8")


def validate_harnesses(names: list[str]) -> set[str]:
    """Validate a complete harness list and remove duplicate names."""
    harnesses = set(names)
    if not harnesses or not harnesses <= HARNESSES:
        raise ValueError(
            f"unknown --harness list: {','.join(names)}. "
            "Use claude, opencode, codex, zed."
        )
    return harnesses


def local_defaults(source: Path, fields: list[str]) -> dict[str, list[str]]:
    """Read and validate only the developer defaults that the CLI needs."""
    path = source / "local-repos.json"
    try:
        config: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise TypeError("expected a JSON object")
        defaults: dict[str, list[str]] = {}
        for field in fields:
            if field not in config:
                raise ValueError(f"missing {field!r} default")
            values = config[field]
            if (
                not isinstance(values, list)
                or not values
                or any(
                    not isinstance(value, str) or not value.strip() for value in values
                )
            ):
                raise ValueError(
                    f"expected {field!r} to be a nonempty array of nonempty strings"
                )
            defaults[field] = values
        if "harnesses" in defaults:
            validate_harnesses(defaults["harnesses"])
        return defaults
    except FileNotFoundError as error:
        raise ValueError(
            f"missing local configuration: {path}. "
            f"Copy {source / 'local-repos.example.json'} to {path}."
        ) from error
    except (OSError, TypeError, ValueError) as error:
        raise ValueError(f"invalid local configuration: {path}: {error}") from error


def installation_request(arguments: argparse.Namespace) -> tuple[list[Path], set[str]]:
    """Resolve required defaults before any target changes."""
    if arguments.target == "":
        raise ValueError("missing TARGET_REPO")
    harnesses = (
        validate_harnesses(arguments.harness.split(","))
        if arguments.harness is not None
        else None
    )
    source = Path(__file__).resolve().parent
    if arguments.enable is not None:
        names = arguments.enable.split(",")
        for name in names:
            if not PLUGIN_NAME.fullmatch(name):
                raise ValueError(f"invalid --enable plugin identifier: {name!r}")
            skill_directories(source / "plugins" / name / "skills")
        arguments.enable = list(dict.fromkeys(names))
    fields = []
    if arguments.target is None:
        fields.append("repos")
    if arguments.harness is None:
        fields.append("harnesses")
    defaults = local_defaults(source, fields) if fields else {}
    targets = (
        [source / value for value in defaults["repos"]]
        if arguments.target is None
        else [Path(arguments.target)]
    )
    if harnesses is None:
        harnesses = set(defaults["harnesses"])
    return targets, harnesses


def install(arguments: argparse.Namespace, target: Path, harnesses: set[str]) -> int:
    """Validate one target, then check or install its selected skills."""
    claude_only = harnesses == {"claude"}
    if claude_only and arguments.enable is None:
        print(
            "claude only: nothing to link. Enable the plugins in .claude/settings.json "
            "and install them with --scope local (see AGENTS.md)."
        )
        return 0

    source = Path(__file__).resolve().parent
    target = target.resolve(strict=True)
    if not target.is_dir():
        raise ValueError(f"not a target directory: {target}")
    if any(character in str(target) for character in "\r\n"):
        raise ValueError("invalid target path: CR and newlines are not supported")
    repository = repository_root(target)
    settings = ProjectSettings(repository, arguments.enable)
    plugins = settings.plugins
    if arguments.check and settings.needs_write:
        print(f"settings differ: {settings.path}")
    if claude_only:
        for plugin in plugins:
            skill_directories(source / "plugins" / plugin / "skills")
        if arguments.check:
            status = int(settings.needs_write)
            if status == 0:
                print("up to date")
        else:
            settings.write()
            status = 0
        print(
            "claude only: nothing to link. Install the enabled plugins "
            "with --scope local (see AGENTS.md)."
        )
        return status

    destination = target / ".agents" / "skills"
    for path in (destination.parent, destination):
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise ValueError(
                f"unsafe destination: {path}. Use real folders, not symlinks."
            )
    link_project = bool({"codex", "zed"}.intersection(harnesses))
    links, shared_count = collect_links(
        source, target, destination, plugins, link_project
    )
    metadata = destination / ".source"
    previous = {destination / name for name in managed_entries(metadata)}
    ancestor = destination
    while not ancestor.exists():
        ancestor = ancestor.parent
    if repository_root(ancestor) != repository:
        raise ValueError("destination crosses a Git repository boundary")
    tracked = tracked_entries(
        target,
        [metadata, *(previous | links.keys())],
    )
    if tracked:
        raise InstallConflict(
            f"refusing tracked generated paths: {', '.join(tracked)}. "
            "Migrate them manually before installation."
        )

    # Complete every ownership check before the first target write.
    if not arguments.check:
        check_ownership(previous, links)
    ignored = ensure_ignore_rule(repository, destination, arguments.check)
    if arguments.check:
        status = int(settings.needs_write or not ignored)
        for diagnostic in check_diagnostics(metadata, previous, links):
            print(diagnostic)
            status = 1
        if status == 0:
            print("up to date")
        return status

    if not ignored:
        return 1
    settings.write()
    apply_links(metadata, previous, links)
    print(
        f"linked {shared_count} shared skills and "
        f"{len(links) - shared_count} project skills into {destination}"
    )
    return 0


def main() -> int:
    """Run each distinct target and return the greatest target status."""
    parser = argparse.ArgumentParser(
        description=(
            "Link shared skills into Git worktrees. Select plugins from "
            ".claude/settings.json at each worktree root."
        ),
        allow_abbrev=False,
    )
    parser.add_argument(
        "--harness",
        help="comma-separated claude, opencode, codex, zed; default: local-repos.json",
    )
    parser.add_argument(
        "--enable",
        metavar="PLUGINS",
        help="merge comma-separated plugin names into project settings. Commit settings.json",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="change nothing. Exit 1 if settings, links, ownership, or ignore rules differ",
    )

    parser.add_argument(
        "target",
        nargs="?",
        metavar="TARGET_REPO",
        help="target folder; default: all repos in local-repos.json beside install.py",
    )
    arguments = parser.parse_args()
    try:
        targets, harnesses = installation_request(arguments)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    status = 0
    seen: set[Path] = set()
    for target in targets:
        try:
            # Informational Claude-only requests do not inspect the target filesystem.
            target = (
                target.absolute()
                if harnesses == {"claude"} and arguments.enable is None
                else target.resolve(strict=True)
            )
            if target in seen:
                continue
            seen.add(target)
            print(f"target: {target}", flush=True)
            target_status = install(arguments, target, harnesses)
        except InstallConflict as error:
            print(f"{target}: {error}", file=sys.stderr)
            target_status = 1
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
            print(f"error: {target}: {error}", file=sys.stderr)
            target_status = 2
        status = max(status, target_status)
    return status


if __name__ == "__main__":
    sys.exit(main())
