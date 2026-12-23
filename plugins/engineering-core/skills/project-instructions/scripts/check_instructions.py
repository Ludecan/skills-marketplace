"""Mechanical checks for agent instruction files: sizes, missing paths, broken
section citations and dated incident sentences. Prints candidates; a human or
agent confirms each one.

    check_instructions.py --root REPO [--shared FILE ...] FILE [FILE ...]

Files given with --shared are generic skills from another source. Their example
names (`CLAUDE.md`, `pyproject.toml`) are placeholders, so for them only Markdown
links are checked, relative to the file itself.
"""

import argparse
import re
import subprocess
from pathlib import Path

PATH_RE = re.compile(
    r"`([A-Za-z0-9_.~-][^`\s]*/[^`\s]*|[A-Za-z0-9_-]+\.(?:md|py|sh|json|toml|gd|js|ts|txt|yml|yaml))`"
)
LINK_RE = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
CITE_RE = re.compile(r"([A-Za-z0-9_./-]+\.md)\\?\"? \\?\"([^\"\\]{3,80})\\?\"")
DATE_STORY_RE = re.compile(r"[^.;(]*\b20\d\d-\d\d-\d\d\b[^.;)]*:[^.;)]*\d[^.;)]*[.;)]")
GLOB_CHARS = set("*<>{}[]$|")
CODE_SPAN_RE = re.compile(r"`[^`]*`")


def prose_lines(text):
    """(line number, line) outside fenced code blocks."""
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced:
            yield n, line


def headings(text):
    return [line.lstrip("#").strip() for line in text.splitlines() if line.startswith("#")]


def paragraphs(text):
    """(first line number, text joined into one line) per paragraph or list item."""
    out, start, lines = [], 0, []
    for n, line in enumerate(text.splitlines() + [""], 1):
        new_item = (
            line.lstrip().startswith(("- ", "* ", "|")) or line.lstrip()[:3].rstrip(".").isdigit()
        )
        if (not line.strip() or new_item) and lines:
            out.append((start, " ".join(part.strip() for part in lines)))
            lines = []
        if line.strip():
            if not lines:
                start = n
            lines.append(line)
    return out


def sections(text):
    """Word count per heading, in file order."""
    out, name, words = [], "(top)", 0
    for line in text.splitlines():
        if line.startswith("#"):
            out.append((name, words))
            name, words = line.lstrip("#").strip(), 0
        else:
            words += len(line.split())
    out.append((name, words))
    return out


def tracked_names(root):
    """Base names of every tracked file, or None outside git."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return {Path(line).name for line in out.stdout.splitlines()}


def missing(root, source, ref, names):
    """True when ref names a repo file or folder that does not exist.

    A bare file name counts as present when any tracked file has that name. A path
    counts only when its first folder is in the repo: other paths are outputs,
    runtime folders or placeholders, which this check cannot judge.
    """
    if "://" in ref or ref.startswith(("~", "/")):
        return False
    ref = ref.split(":", 1)[0].rstrip(".,")
    if any(c in GLOB_CHARS for c in ref):
        return False
    if "/" not in ref.rstrip("/"):
        if ref.endswith("/") or names is None:
            return False
        # Bare data names (review.json, report.txt) are mostly files a tool writes.
        if ref.endswith((".json", ".txt")):
            return False
        return ref not in names and not (source.parent / ref).exists()
    if (root / ref).exists() or (source.parent / ref).exists():
        return False
    first = ref.split("/", 1)[0]
    if first not in ("..", ".") and ignored(root, first):
        return False
    return (root / first).exists() or first in ("..", ".")


def ignored(root, path):
    """True when git ignores path: an output or private folder, not repo structure."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", path], capture_output=True
        )
    except OSError:
        return False
    return result.returncode == 0


def show(path, root):
    return path.relative_to(root) if path.is_relative_to(root) else path


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--top", type=int, default=8, help="largest sections to list per file")
    parser.add_argument(
        "--shared",
        action="append",
        default=[],
        metavar="FILE",
        help="a shared skill file: check only its Markdown links (repeatable)",
    )
    parser.add_argument("files", nargs="*")
    args = parser.parse_args()
    if not args.files and not args.shared:
        parser.error("give at least one FILE")
    root = Path(args.root).resolve()
    shared = {Path(f).resolve() for f in args.shared}
    texts = {
        Path(f).resolve(): Path(f).read_text(encoding="utf-8") for f in args.files + args.shared
    }

    print("== sizes (words)")
    for path, text in texts.items():
        print(f"{len(text.split()):6d}  {show(path, root)}")
        for name, words in sorted(sections(text), key=lambda s: -s[1])[: args.top]:
            print(f"        {words:5d}  {name}")

    print("== missing paths")
    names = tracked_names(root)
    prose = {(path, n) for path, text in texts.items() for n, _ in prose_lines(text)}
    code_lines = {
        (path, n)
        for path, text in texts.items()
        for n in range(1, len(text.splitlines()) + 1)
        if (path, n) not in prose
    }
    for path, text in texts.items():
        for n, line in enumerate(text.splitlines(), 1):
            if path in shared:
                # Links in code are examples; only real links must resolve.
                prose = "" if (path, n) in code_lines else CODE_SPAN_RE.sub("", line)
                for ref in LINK_RE.findall(prose):
                    if "://" not in ref and not (path.parent / ref).exists():
                        print(f"{show(path, root)}:{n}: {ref}")
                continue
            for ref in PATH_RE.findall(line) + LINK_RE.findall(line):
                if missing(root, path, ref, names):
                    print(f"{show(path, root)}:{n}: {ref}")

    print("== section citations")
    for path, text in texts.items():
        for n, line in enumerate(text.splitlines(), 1):
            for target, section in CITE_RE.findall(line):
                if path in shared:
                    # A shared skill cites its own files; other names belong to the consumer.
                    candidate = path.parent / target
                    if not candidate.exists():
                        continue
                    cited = candidate.resolve()
                else:
                    cited = next((p for p in texts if p.name == Path(target).name), None)
                if cited is None:
                    candidate = root / target
                    cited = candidate if candidate.exists() else None
                if cited is None:
                    continue
                body = texts.get(cited) or cited.read_text(encoding="utf-8")
                if not any(section.lower() in h.lower() for h in headings(body)):
                    print(f'{show(path, root)}:{n}: {target} "{section}" has no such heading')

    print("== dated incident sentences (keep user rulings, drop stories)")
    for path, text in texts.items():
        for n, paragraph in paragraphs(text):
            for match in DATE_STORY_RE.findall(paragraph):
                print(f"{show(path, root)}:{n}: {match.strip()[:160]}")


if __name__ == "__main__":
    main()
