# Study Tracker: design and project map

Companion to the original spec (what the tool does). This file explains **how the code is organised** and **how to change it**.

## 1. Folder map

```
~/study-tracker/
├── study                  entry point (15 lines): sets sys.path, calls study_app.main
├── study_courses.py       facade over the three modules below
├── study_config.py        courses.toml, matching, text helpers
├── study_decide.py        which course / unit / topic
├── study_progress_files.py  *-progress.md parsing
├── study_git.py           git operations
├── study_gitproc.py       how git is started (shared with study_snap)
├── study_snap.py          (optional) snapshots
├── courses.toml           all course data and settings (see courses.example.toml)
├── completions/           generated shell scripts (bash, zsh, fish)
├── tests/                 pytest suite (real modules; fakes/ is for child-process tests)
└── study_app/             everything that used to be the 2548-line `study` file
    ├── main.py            builds the argparse parser FROM the registry, dispatches
    ├── registry.py        @command decorator, command discovery
    ├── hooks.py           event bus: how optional features plug into the core
    ├── settings.py        paths, timings, cached courses.toml (cfg())
    ├── privacy.py         sensitive-word filter, what may leave the machine
    ├── state.py           session.json: atomic save, lock, watcher liveness
    ├── cycles.py          PURE cycle math: pauses, study seconds, totals
    ├── merge.py           PURE merge of two study parts
    ├── desktop.py         notify, sound, screen lock, KWin collector
    ├── capture/           what happened: commands (atuin), windows, media, puzzles
    ├── detection.py       which course: forced hit, file hits, decide + store
    ├── progress.py        *-progress.md progress (study where)
    ├── watcher.py         the background process: study -> break -> study ...
    ├── closing/           stop pipeline: open_cycle, git_steps, session (close_session, upload_closed)
    ├── notion/            schema, client, blocks, report, logbook, recap, ideas, columns
    ├── courses_admin.py   add-course logic (validate, commit, push)
    ├── course_file.py     edits courses.toml (backup in the state folder)
    ├── course_progress.py `study progress`
    ├── models.py          TypedDicts of session.json
    ├── errlog.py          tracebacks of swallowed errors (errors.log)
    ├── completion.py      shell completion engine + providers + shell scripts
    ├── commands/          one module per family of commands
    └── features/          optional plug-ins (snapshots)
```

## 2. Layers (dependencies point down only)

```
commands/  features/            user-facing: CLI and plug-ins
    │            │
watcher.py   closing/           use cases: run a session, close a session
    │            │
capture/  notion/  detection  progress  courses_admin    adapters to the outside world
    │
state.py  desktop.py  settings.py  privacy.py            infrastructure
    │
cycles.py  merge.py  hooks.py                            pure logic, no I/O
```

Rules that keep it clean:
- `cycles.py` and `merge.py` never touch files, time (except `remaining_sec` default) or the network, so they are tested without mocks.
- The core never imports `features/`. Features listen to events in `hooks.py`.
- The session stays a plain JSON dict (the helper modules and old sessions depend on that); all access goes through small functions.

## 3. How to extend

**Add a command**: create a function anywhere in `study_app/commands/*.py`:
```python
@command("hello", help="say hello", configure=lambda p: p.add_argument("who"))
def cmd_hello(args): print("hello", args.who)
```
It appears in `study --help`, in `study hello`, and in shell completion. Nothing else to edit.

**Remove a command/feature**: delete the function or module. Deleting `study_snap.py` (or `features/snapshots.py`) removes `snap`, `snaps` and every snapshot hook; nothing else changes.

**Complete an argument**: set `action.completer = "courses"` on the argument. New value source: `@provider("name")` in `completion.py` returning `[(value, description)]`.

**Add a doctor check**: a function decorated with `@check` in `commands/doctor.py`.

**React to a session event** (a new optional feature): `hooks.on(hooks.SESSION_CLOSING, fn)`. Events: `study_part_ended`, `open_cycle_merged`, `session_closing`, `session_committed`, `close_push`, `snapshot_blocks`. A failing listener only notifies; it never breaks a session.

**Rename a Notion column**: `[notion.columns]` in courses.toml. **Add a setting**: `DEFAULTS` in `study_config.py`, read it with `settings.opt()`. **Change the page body**: `notion/report.py` (one small function per section).

## 4. New features

### 4.1 Pause / resume
`study pause [reason]` / `study resume`. A pause is a record on the running cycle: `{"from", "to", "reason"}` in `cycle["pauses"]` (`to` is `None` while open).
- Study time = wall time minus pauses (`cycles.study_seconds`); wall-clock times stay real.
- The watcher only reads the record: while paused it freezes the clock, stops media polling, and reminds every 30 min. The end of the study part moves by the pause length (`planned_end`).
- Commands and windows are captured **per active segment** (`cycles.active_segments`) and merged, so work done during a pause is not counted. Media is not polled while paused.
- `study stop` while paused closes the pause at that moment; the unfinished part counts only its active time.
- Race handled: if you pause while the watcher is capturing the end of the part, `end_work` sees the pauses changed and retries.
- Notion: the Stats section shows `Paused: N h`; the study time in the cycles table does not include the pause.
- Not allowed during the break (the break ends when you unlock; pause the next cycle then).

### 4.2 `study start <course-id>`
The id is checked against `courses.toml` (typo gives suggestions). It is stored in `session["course"]` and acts as a forced detection like `study note`: `detection.forced_hit` builds it, a `study note` text only adds unit/topic and cannot switch to another course. The recap and the progress summary at start are limited to that course (the recap falls back to any course if the Notion `Course` column is missing).

### 4.3 Autocomplete
`study completion [bash|zsh|fish] [--install]`. The shell scripts are generic; they call `study _complete -- <words>`, which answers from the live argparse parser: commands (with help), options, and values from providers. Course ids come with a description (`description` key of the course if present, else `name`).

### 4.4 Auto-close, upload queue, page layout
- `expiry.py` holds the one check (watcher, `study check` at login, every command). A pause or unfinished break of `auto_close_hours` ends the session at its start.
- A failed Notion write leaves the session in `queue/`; `study check` and `study stop` retry it. A session Notion rejects moves to `failed/`.
- Install the login service: `cp systemd/study-check.service ~/.config/systemd/user/ && systemctl --user enable study-check`.
- Page: callout, then toggles (Commit, Snapshots, Cycles, Commands, Failed commands, Stats). Hook `snapshot_blocks` replaced `cycle_blocks`.
- Progress counts child checkboxes only.

### 4.5 Held progress (`add-course --progress`, `study progress <id>`)
- The progress folder is excluded from the current branch (`.git/info/exclude`) and committed to a branch named after the course, without checkout.
- Each part is one commit: `progress(<id>): part N - files`. Every session close uploads changes.
- `study progress <id> --publish` commits the folder to the current branch.

## 5. Decisions where goals conflicted

| Conflict | Decision |
|---|---|
| Clean code vs. "do not touch the other files" | The calls into `study_courses`/`study_git`/`study_snap` are exactly the same; no signature changed. |
| Clean code vs. behaviour risk (nothing is tested against real Notion/KWin/atuin) | Logic was moved, not redesigned. Notion payloads, git steps and the closing order are the same as before. |
| Global state (`_CLOSE`, `_MEDIA`, `_CFG`) | Replaced by `CloseContext`, `MediaTracker`, `lru_cache` on `cfg()`. |
| Snapshot code mixed into the core | Moved to `features/snapshots.py`, connected by hooks. Unchanged behaviour. |
| Package vs. single file | A package, but `study` is still one executable and the layout stays in one folder. |
| Pause during break | Refused (unlocking already starts the next cycle). |
| New `description` key in courses.toml | Optional. Completion reads it directly; if `study_courses`' validator flags it as unknown, allow it there when that file is reviewed. |
| Constants vs. settings | User-changeable values are in courses.toml; `settings.py` keeps internal paths only. |

## 6. Known limits (new or changed)
- Tested with pytest against the real helper modules and fake desktop tools, plus a real end-to-end run (start, pause, resume, stop). Still untested against real Notion, KWin, atuin, playerctl.
- After a resume, the first window of the new segment is assumed active from the segment start (the journal has no focus event before it), same limitation as at the start of every cycle.
- A forgotten pause is reminded every 30 min and auto-closed after `auto_close_hours` (see 4.4).
- The password filter matches known patterns only; it cannot catch every tool.
- Closing has two steps: `close_session` (state lock, local only) moves the session to `queue/`;
  `upload_closed` (upload lock) pushes and writes Notion. Never take the upload lock while
  holding the state lock.
- `add-course` now also refuses ids containing a backslash.
- Original spec sections 5 to 10 still describe the behaviour.

## 7. State folder (`~/.local/state/study-tracker`, mode 700)
- `backups/`: a timestamped copy of courses.toml before every add-course.
- `failed/`: sessions Notion rejected; fix the cause, then `study retry-failed`.
- `errors.log`: tracebacks of errors that were reported in one line.
