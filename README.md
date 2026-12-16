# Shared skills marketplace

This repo holds agent skills that projects share. It serves Claude Code plugins and local skill links for other harnesses.

| Plugin             | What it gives you                                                                                                                                                 |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `engineering-core` | Planning, code writing, code review, PR creation and descriptions, simple English, human review walkthroughs and a guide to set up `AGENTS.md`, for any language. |
| `ml-experiments`   | Experiment tracking: run records, naming, comparison tables, baselines and decisions. It needs an `experiment-profile` skill in the project.                      |
| `python-dev`       | Python rules that add to the core code skill.                                                                                                                     |
| `godot-dev`        | Godot and GDScript rules that add to the core code skill.                                                                                                         |
| `html-dev`         | Rules for plain HTML, CSS and JavaScript pages with no build step, that add to the core code skill.                                                               |

[AGENTS.md](AGENTS.md) defines the layers and skill maintenance rules. This README owns the installation workflow.

## Using OpenCode, Codex and Zed

OpenCode, Codex, and Zed use local links from the installer. The consumer's `.claude/settings.json` selects the shared skills.

### Set up a fresh machine

1. Clone the consumer and this skills repo separately. This example uses `my-project`:

   ```sh
   git clone https://github.com/Ludecan/my-project.git
   git clone https://github.com/Ludecan/skills-marketplace.git
   ```

2. Keep root `AGENTS.md` in consumer Git. Keep real project skills in the consumer's `.claude/skills/`.
3. During installation, approve this rule if the installer asks to add it to the consumer's root `.gitignore`:

   ```gitignore
   /.agents/skills/
   ```

   Review and commit `.gitignore` after installation. For unattended runs, add the rule before installation.
4. Define the plugins in [the consumer's project settings](#setup-project-settings), manually or with `--enable`.
5. If the consumer has old shared copies or text `.source` metadata, complete [the manual migration](#migrate-old-copies-once) before installation.
6. Copy the example from the skills checkout:

   ```sh
   cd skills-marketplace
   cp local-repos.example.json local-repos.json
   ```

7. Edit `local-repos.json` with your consumer paths and harnesses. Remove repos that you do not use.
8. Install links for all configured repos, then check them:

   ```sh
   python3 install.py
   python3 install.py --check
   ```

The explicit form also works without `local-repos.json`:

```sh
python3 install.py --harness zed ../my-project
python3 install.py --harness zed --check ../my-project
```

### Setup project settings

The consumer's `.claude/settings.json` defines the plugin selection for both installation routes. The file lives at the Git worktree root in consumer Git. Without `--enable`, the installer requires this file for local links.

This example enables the core and Python plugins:

```json
{
  "extraKnownMarketplaces": {
    "personal": {
      "source": { "source": "github", "repo": "Ludecan/skills-marketplace" },
      "autoUpdate": true
    }
  },
  "enabledPlugins": {
    "engineering-core@personal": true,
    "python-dev@personal": true,
    "ml-experiments@personal": false
  }
}
```

### Enable plugins with the installer

`--enable PLUGINS` accepts comma-separated bare plugin names. It removes duplicates and rejects empty names, invalid names, and unknown plugins. Without an explicit target, it applies the same list to all configured repositories. Target and harness defaults remain unchanged. The option prepares a merge at the target's Git worktree root, even when the target names a subdirectory.

To use, from the skills checkout:

```sh
# Preview the settings merge and installation:
python3 install.py --harness zed --enable engineering-core,python-dev --check ../my-project

# Apply the same request:
python3 install.py --harness zed --enable engineering-core,python-dev ../my-project
```

In the consumer repository, review and commit `.claude/settings.json`.

On apply, the installer removes obsolete managed shared links. It retains project links for the selected harness and leaves unmanaged paths intact.

The local installer selects only keys that end exactly with `@personal`. This fixed namespace comes from `.claude-plugin/marketplace.json`. Other marketplace entries and unrelated settings do not affect local selection.


## Developer defaults and CLI overrides

Git ignores `local-repos.json`. Commit only `local-repos.example.json`.

The installer reads `local-repos.json` beside the resolved `install.py` in the skills checkout, even through a symlink. It never uses the example automatically.

The file contains:

```json
{
  "harnesses": ["zed"],
  "repos": ["../llm_bench", "../dark_legions_recomp"]
}
```

The CLI accepts:

- `--harness HARNESS`
- `--enable PLUGINS`
- `--check`
- Optional `TARGET_REPO`

The target and harness defaults below also apply to `--enable`.

| Arguments                     | Repos                | Harnesses            | Required local fields                           |
| ----------------------------- | -------------------- | -------------------- | ----------------------------------------------- |
| No target or `--harness`      | All configured repos | Configured harnesses | `repos`, `harnesses`                            |
| `TARGET_REPO` only            | Explicit target      | Configured harnesses | `harnesses`                                     |
| `--harness` only              | All configured repos | CLI harnesses        | `repos`                                         |
| `TARGET_REPO` and `--harness` | Explicit target      | CLI harnesses        | None. The installer never reads the local file. |

For multiple harnesses, use a comma-separated list such as `--harness claude,zed`. To use uv instead of `python3`, run:

```sh
uv run --no-project install.py --harness zed ../my-project
```

### What stays local

Shared skills are **relative symlinks** into the separate skills checkout. Keep that checkout available. Edits through a shared link change the shared source. Keep project-only rules in the consumer's `.claude/skills/`.

The fixed destination is `.agents/skills/` inside each target. Project skill sources remain relative to each target. This also applies when the target names a subdirectory. The installer no longer accepts `--dest`. Old custom destinations remain untouched and require manual cleanup.

| Harness selection | Installer behavior                                                                                                                                       |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `opencode`        | Links shared skills. OpenCode reads project skills through its own discovery paths, including `.claude/skills/`. The installer creates no project links. |
| `codex` or `zed`  | Links shared skills and creates relative links to real project skill folders in the consumer's `.claude/skills/`.                                        |
| `claude` only, without `--enable` | Prints plugin instructions without target, Git, or consumer settings access. Local defaults follow the table above. |
| `claude` only, with `--enable` | Validates the worktree and settings, then merges settings or checks them without writes. It ignores local link state. It creates no links and installs no Claude plugins. |

`.source` is a JSON array of unique managed skill names. The installer writes names in canonical sorted order. It records ownership of shared and project links only. It contains no commit, dirty state, kind or plugin records. It does not pin the linked text.

Each consumer's root `.gitignore` contains `/.agents/skills/`. The directory contains generated links and `.source` only. Real project skills stay in `.claude/skills/` in consumer Git. The installer leaves Git's local `info/exclude` unchanged.

The installer checks for the explicit rule as a complete line in the root `.gitignore`. If the rule exists, the installer does not prompt or rewrite the file. If the rule is missing during interactive installation, the installer asks `[y/N]` before any write. Only `y` or `yes`, regardless of case and surrounding whitespace, approves the addition. The installer appends a blank line, `# Skills from skills-marketplace`, and the rule. It prints a reminder to commit `.gitignore`.

A declined or unanswered prompt skips that repository without changes, including `--enable` settings. A missing rule during `--check` or a non-interactive run also skips that repository without a prompt or write. A skip returns status 1. Batches continue with other repositories and return the greatest status. Claude-only runs need no local ignore rule because they create no skill links.

For a subdirectory target, the installer checks the rule relative to the worktree root. For example, `/component/.agents/skills/` covers a `component` target. The installer escapes Git pattern characters in subdirectory names.

`--check` changes no files. It checks settings, ownership metadata, links, and the explicit destination rule. The installer does not evaluate equivalent ignore patterns or conflicting negations. Rules in global files or `info/exclude` do not replace the required line in the root `.gitignore`.

### Update, pin or move the checkouts

- Run `git pull` from the skills checkout to update its source. Existing links expose changed text immediately.
- Rerun the installer for added or removed skills, or changes to plugin or harness selections.
- Keep plugin selections in each consumer's root `.claude/settings.json` and developer defaults in `local-repos.json`.
- To pin the source, check out a tag or commit in the skills repo. Keep `local-repos.json` beside that checkout's `install.py`.
- After a checkout move, update affected paths in `local-repos.json`. Rerun the installer from the skills checkout.
- For explicit commands, use the new target path and `--harness`.
- If a target subdirectory moves, update the consumer's committed ignore rule for the new path.

A text update does not guarantee that a harness reloads skills. Use its supported reload command or start a new session.

### Migrate old copies once
**TODO: Remove this section after all the repos use the new skills system**

Do not remove the whole legacy skills directory. It can contain real project skills or local edits. Back up those files before removal. An ignore rule does not untrack files.

Older installer versions wrote blocks marked `# BEGIN skills-marketplace` and `# END skills-marketplace` to Git's local `info/exclude`. The current installer leaves those blocks unchanged. Linked worktrees share that file.

After committed ignore rules cover all active destinations, optionally remove obsolete installer blocks once. Check other worktrees before removal. Keep unrelated local rules.

Legacy `.source` text formats with `commit`, `shared`, `link` or `skill` records cause status 2 and a manual migration error. The installer has no backward-compatible parser.

1. Back up old `.source`, real legacy copies and all local edits outside the destination.
2. Keep root `AGENTS.md`, real project directories and all Git metadata. Move real project skills into `.claude/skills/`.
3. Identify generated paths from the saved metadata. Verify each symlink's origin and target before removal.
4. For tracked legacy shared paths, use `git rm` only after review and backup. Stage the removals before installation.
5. For untracked paths, remove only verified generated symlinks, never their targets. Manually move preserved real legacy copies out of conflicting paths.
6. Remove old `.source` only after these steps. If Git tracks the metadata, review and stage its removal with `git rm`.
7. Rerun the installer from the skills checkout with the consumer path and `--harness`. Run the same command with `--check`.
8. Review the consumer diff. Commit consumer-specific instructions, settings changes, `.gitignore`, and old-copy removals. Do not add generated links or `.source`.

The `project-instructions` skill is shared guidance, not root `AGENTS.md`.

## Claude Code: project-local plugins

Claude Code uses a separate plugin route. Do not install the same shared skills through both plugins and links for the same harness.

1. Prepare [the consumer's project settings](#setup-project-settings), manually or with this command from the skills checkout:

   ```sh
   python3 install.py --harness claude --enable engineering-core,python-dev ../my-project
   ```

   Review and commit the consumer's `.claude/settings.json`.
2. From the consumer folder, install each enabled plugin with local scope:

   ```sh
   claude plugin install engineering-core@personal --scope local
   claude plugin install python-dev@personal --scope local
   ```

3. Restart the session after installation. For plugin updates, start a new session or use `/reload-plugins`.

Each developer installs the enabled plugins once per project. Settings that enable a plugin do not install it. If the skills are missing in an existing project, run the same install commands.

Use local scope, not the default user scope. Local scope enables the plugin only for this project through `.claude/settings.local.json`, which stays outside Git. User scope enables it across projects and mixes skills from other marketplaces.

`autoUpdate: true` enables marketplace updates. Omit `ref` so that the source follows unpinned `main`. A branch `ref` keeps updates on that branch after merge. Each plugin update needs a higher `version` in its `plugin.json`.

Plugin skills use namespaces such as `engineering-core:planning`. Claude Code keeps its plugin cache outside the project. Other harnesses do not use that cache. Never edit the plugin cache.

## Discovery paths and validation limits

These are the known skill discovery locations. They do not prove compatibility with links outside the consumer checkout.

| Harness     | Project locations                                         | User location                |
| ----------- | --------------------------------------------------------- | ---------------------------- |
| Claude Code | Enabled plugins and `.claude/skills/`                     | `~/.claude/skills/`          |
| OpenCode    | `.opencode/skills/`, `.claude/skills/`, `.agents/skills/` | `~/.config/opencode/skills/` |
| Codex       | `.agents/skills/`                                         | `~/.agents/skills/`          |
| Zed         | `.agents/skills/`                                         | `~/.agents/skills/`          |

Automated Linux fixtures cover installer behavior, not external harness discovery. Windows and discovery through external links in each harness remain unverified.

Run the automated checks from this skills checkout:

```sh
uv run --no-project install.py --help
uv run --no-project python -B -m unittest discover -s tests -p test_install.py -v
```
