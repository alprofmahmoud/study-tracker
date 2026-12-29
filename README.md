# study-tracker

A command-line Pomodoro tracker for self-study on Linux. It times your study cycles, works out which course you were on, commits your work to Git, and writes a session log to Notion.

## Features

- **Pomodoro cycles** with pause, resume, desktop notifications and sounds.
- **Automatic course detection** from window titles, commands, media and changed files.
- **Git integration:** one commit per session, with a filter for private files and secrets.
- **Notion logbook:** a row per session with a detailed page, plus a parking lot for off-topic ideas.
- **Progress tracking** from Markdown checkboxes in `*-progress.md` files.
- **Snapshots** of the work folder, kept as hidden Git refs (local by default).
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
| Notion (optional) | session logbook; see `[notion] enabled` |

Tested on Debian 13 (Trixie) with KDE Plasma 6.3.

## Installation

```bash
git clone https://github.com/alprofmahmoud/study-tracker.git ~/study-tracker
mkdir -p ~/.local/bin ~/.config/study-tracker
ln -s ~/study-tracker/study ~/.local/bin/study
```

The bundled systemd service expects the project in `~/study-tracker`.

Make sure `~/.local/bin` is in your `PATH`, otherwise the `study` command will not be found.

### 1. Work folder

All courses live in one Git repository (default: `~/Documents/CyberWork`).

```bash
git config --global user.name "Your Name"        # skip if already set
git config --global user.email "you@example.com"
mkdir -p ~/Documents/CyberWork && cd ~/Documents/CyberWork
git init
git remote add origin git@github.com:<user>/<work-repo>.git
```

Keep this repository private: with `push = true`, your work is uploaded automatically.

### 2. Configuration

Every setting lives in `courses.toml`; you never edit the code. It is read from the first of these that exists: the `STUDY_CONFIG` variable, `~/.config/study-tracker/courses.toml`, or the project folder. It is ignored by Git, so create it on each machine from the example:

```bash
cp ~/study-tracker/courses.example.toml ~/.config/study-tracker/courses.toml
nano ~/.config/study-tracker/courses.toml
```

`courses.example.toml` documents every key with its default.

| Table | Controls |
|---|---|
| `[notion]` | on/off, token file, database IDs |
| `[notion.columns]` | column names, if you renamed them in Notion |
| `[settings]` | timer, privacy, course detection, window classes, Obsidian vault, sound and token paths |
| `[git]` | work folder, remote, push, commit message, files never committed |
| `[snap]` | snapshots |

An invalid value is reported by `study doctor` and the default is used.

**Sound.** The alarm file is not part of the repository. Copy your own file to the default path, or point `sound_file` to it (a relative path is inside the project folder):

```bash
mkdir -p ~/.local/share/study-tracker/sounds
cp alarm_digital_fast.mp3 ~/.local/share/study-tracker/sounds/
```

Without the file there is no sound; notifications still work.

### 3. Notion (optional)

To run without Notion, set:

```toml
[notion]
enabled = false
```

Sessions are then saved in `~/.local/state/study-tracker/sessions/` and parked ideas in `ideas.md` next to it. Commit and push work as usual.

To use Notion:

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

3. Put your database IDs in `courses.toml`. The ID is the 32-character part of the database URL, before `?v=`:

   ```toml
   [notion]
   logbook_db_id = "..."
   parking_db_id = "..."
   ```

4. Add the optional columns:

   ```bash
   study setup-notion
   ```

### Lichess (optional)

Used to track puzzles solved during breaks. Save your token in the file below (or set `lichess_token_file`). Without it, puzzles are skipped.

```
~/.config/study-tracker/lichess_token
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

Git does not record an empty folder, so the new course needs at least one file. Start it with a progress file:

```bash
mkdir -p ~/Documents/CyberWork/L1-C1-15-122/L1-C1-15-122-progress
echo "- [ ] Lecture 1" > ~/Documents/CyberWork/L1-C1-15-122/L1-C1-15-122-progress/Lec01-progress.md
study add-course L1-C1-15-122 --description "Imperative programming in C"
study start L1-C1-15-122
study status
study park "read about pointers later"
study stop
```

Example output of `study start`:

```
Session started: cycles of 25 min.
Tracking course: L0-CS50x
Last time (2026-12-25 19:25) stopped at: 00:03:32 · gst
  23:33:26 · vi week1/if.c
  23:58:26 · vi week1/if.c
  00:03:32 · gst
Progress:
L0-CS50x  12/82
  last done: [x] CS50x-Vid12-Week1-06-if  (L0-CS50x-progress.md)
  continue : [ ] CS50x-Vid13-Week1-07-loops  (L0-CS50x-progress.md)
```

Example output of `study status`:

```
Course: L0-CS50x
Cycle 1 - time left: 22m 17s
Finished cycles: 0
Parked ideas: 0
```

## How a session runs

- A cycle is a study part (`pomodoro_min`, 25 min) followed by a break. At the end of the study part the screen is locked; unlocking it starts the next cycle.
- The lock state is read with `loginctl` for `XDG_SESSION_ID`. If that variable is missing or stale, your graphical session (`loginctl show-user`) is used. If the lock cannot be confirmed within 15 seconds, the session ends after the finished cycle.
- A pause or a break longer than `auto_close_hours` closes the session.
- A session is not committed while the work folder has a merge conflict or an unfinished merge, rebase, cherry-pick or revert. Finish or abort it; the changes go into the next session's commit.
- If the background timer crashes you get a notification and the traceback is in `errors.log`; run `study stop`.

## Uploads and retries

A failed Notion upload stays in `queue/`. It is retried by `study check` (the login service) and `study stop` only, so other commands stay offline.

| Error | What happens |
|---|---|
| no network, bad token, rate limit, server error, wrong database ID | stays queued |
| Notion rejects this session, or its page was deleted | moved to `failed/`; fix the cause, then `study retry-failed` |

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
- To add your own patterns use `private_patterns`; to upload no command text at all set `send_commands = false`.
- The KWin script writes every focused window title, unfiltered, to your user journal (`journalctl --user`). The tracker reads them from there.
- Files with private names, oversized files and files containing secret-like strings are not committed. The scan knows common formats only (private keys; GitHub, Notion, AWS, Google, Stripe, Slack and Lichess keys; JWT), in UTF-8 and UTF-16 (with BOM) text. It does not catch plain `password = ...` lines. Exempt a path with `secret_allow`.
- **Snapshots** contain unfinished work. One is taken at the end of every study part and stays on your machine. With `[snap] push = true` they are uploaded as `refs/study/*`; the tool never deletes them, locally or on the remote. `study snap --push` uploads on demand, including earlier snapshots of the session.
- Parked ideas are sent to Notion as written.
- Local state is in `~/.local/state/study-tracker` (mode 700):

| Path | Content |
|---|---|
| `backups/` | copies of `courses.toml` |
| `queue/` | sessions waiting for upload |
| `sessions/`, `ideas.md` | sessions and parked ideas when Notion is off |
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
