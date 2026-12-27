# study-tracker

A command-line Pomodoro tracker for self-study on Linux. It times your study cycles, works out which course you were on, commits your work to Git, and writes a session log to Notion.

## Features

- **Pomodoro cycles** with pause, resume, desktop notifications and sounds.
- **Automatic course detection** from window titles, commands, media and changed files.
- **Git integration:** one commit per session, with a filter for private files and secrets.
- **Notion logbook:** a row per session with a detailed page, plus a parking lot for off-topic ideas.
- **Progress tracking** from Markdown checkboxes in `*-progress.md` files.
- **Snapshots** of the work folder, kept as hidden Git refs.
- **Resilience:** failed uploads are queued and retried; `courses.toml` is backed up before edits.

## Requirements

| Requirement | Used for |
|---|---|
| Linux with KDE Plasma 6 | window tracking (KWin script) |
| Python 3.11+ | runtime (standard library only) |
| Git | commits and snapshots |
| `atuin` | command history |
| `journalctl`, `loginctl`, `qdbus6` | window log, screen lock, KWin |
| `notify-send`, `paplay` | notifications and sounds |
| `playerctl` (optional) | tracking playing media |

## Installation

```bash
git clone https://github.com/<user>/<repo>.git ~/study-tracker
mkdir -p ~/.local/bin ~/.config/study-tracker
ln -s ~/study-tracker/study ~/.local/bin/study
```

The bundled systemd service expects the project in `~/study-tracker`.

### 1. Work folder

All courses live in one Git repository (default: `~/Documents/CyberWork`).

```bash
mkdir -p ~/Documents/CyberWork && cd ~/Documents/CyberWork
git init
git remote add origin git@github.com:<user>/<work-repo>.git
```

### 2. Configuration

`courses.toml` is read from the first of these that exists: the `STUDY_CONFIG` variable, `~/.config/study-tracker/courses.toml`, or the project folder. It is ignored by Git, so create it on each machine:

```toml
[settings]
auto_close_hours = 4

[git]
enabled = true
work_dir = "~/Documents/CyberWork"
remote = "origin"
push = true
```

### 3. Notion

1. Create a Notion integration and save its token:

   ```bash
   install -m 600 /dev/null ~/.config/study-tracker/notion_token
   nano ~/.config/study-tracker/notion_token
   ```

2. Create two databases and share both with the integration.

   | Database | Required columns |
   |---|---|
   | Logbook | `Session` (title), `Started` (date), `Stopped At` (text) |
   | Parking | `Idea` (title), `Status` (select), `Captured` (date), `Session` (relation to Logbook) |

3. Put your database IDs in `study_app/notion/schema.py` (`LOGBOOK_DB_ID`, `PARKING_DB_ID`).
4. Add the optional columns:

   ```bash
   study setup-notion
   ```

### 4. Login service and completion

```bash
mkdir -p ~/.config/systemd/user
cp ~/study-tracker/systemd/study-check.service ~/.config/systemd/user/
systemctl --user enable study-check
study completion --install      # bash, zsh or fish
```

### 5. Verify

```bash
study doctor
```

## Quick start

```bash
mkdir ~/Documents/CyberWork/L1-C1-15-122
study add-course L1-C1-15-122 --description "Imperative programming in C"
study start L1-C1-15-122
study status
study park "read about pointers later"
study stop
```

## Commands

| Command | Description |
|---|---|
| `start [course]` | start a session (`--minutes` overrides the cycle length) |
| `pause [reason]`, `resume` | pause and resume the timer |
| `status`, `stop` | show or end the session |
| `park <idea>` | save an off-topic idea |
| `note <name>` | force the course, unit or topic |
| `add-course <id>` | register a course folder (`--description`, `--track`, `--keyword`, `--progress`) |
| `progress <id>` | upload progress files (`--publish` moves them to the current branch) |
| `where [id]` | show where you stopped |
| `snap [message]`, `snaps` | take or list snapshots |
| `explain`, `match <text>` | inspect course detection |
| `doctor` | check the setup |
| `check`, `retry-failed` | retry queued or rejected uploads |
| `completion`, `setup-notion` | shell completion and Notion columns |

Run `study <command> -h` for details.

## Course detection

Signals are matched against each course in this order: custom `[[course.rule]]` regexes, the course ID, then keywords. Test a rule with:

```bash
study match "some window title"
study match --path ~/Documents/CyberWork/<course-id>/code/x.c
```

## Privacy and data

- Commands and titles that look sensitive are filtered before upload. Pattern filtering cannot catch every secret, so configure `atuin`'s own history filters too.
- Files with private names, oversized files and files containing secret-like strings are not committed.
- Parked ideas are sent to Notion as written.
- Local state is in `~/.local/state/study-tracker` (mode 700):

| Path | Content |
|---|---|
| `backups/` | copies of `courses.toml` |
| `queue/` | sessions waiting for upload |
| `failed/` | sessions Notion rejected |
| `errors.log` | tracebacks of handled errors |

## Development

```bash
pip install pytest
python3 -m pytest -q
```

The project layout and design decisions are described in [DESIGN.md](DESIGN.md).

## License

Released under the [MIT License](LICENSE).
