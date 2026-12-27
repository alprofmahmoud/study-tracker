"""Commands about the course list: add-course, progress, where."""
import study_courses as sc

from ..course_progress import progress_part
from ..courses_admin import add_course
from ..progress import print_where
from ..registry import command
from ..settings import cfg, git_settings


def _configure_add(p):
    p.add_argument("id", help="the course id = the folder name in the work folder"
                   ).completer = "unregistered_folders"
    p.add_argument("--description",
                   help="what the course is about (shown in shell completion)")
    p.add_argument("--track", help="Notion Track value (default: the id)")
    p.add_argument("--keyword", action="append",
                   help="keyword regex, may be repeated (default: the escaped id)")
    p.add_argument("--progress", action="store_true",
                   help="upload the progress files to a branch named after the course")


@command("add-course", help="register an existing course folder and commit it",
         configure=_configure_add, group="courses")
def cmd_add_course(args):
    add_course(args.id.strip(), args.track, args.keyword, args.progress,
               description=args.description)


def _configure_progress(p):
    p.add_argument("id", help="the course id").completer = "courses"
    p.add_argument("--publish", action="store_true",
                   help="move the progress files to the current branch (main)")


@command("progress", help="upload a new part of the progress files to the course branch",
         configure=_configure_progress, group="courses")
def cmd_progress(args):
    progress_part(args.id.strip(), args.publish)


def _configure_where(p):
    p.add_argument("id", nargs="?",
                   help="one course (default: every course with progress files)"
                   ).completer = "courses"


@command("where", help="where you stopped in each course (progress files)",
         configure=_configure_where, group="courses")
def cmd_where(args):
    c = cfg()
    if args.id and args.id not in c.courses:
        print(f"Unknown course '{args.id}' (it is not in courses.toml).")
        return
    if print_where(args.id):
        return
    if args.id:
        folder = sc.progress_folder(c, git_settings()["work_dir"], args.id)
        print(f"No progress files for {args.id}. Expected *-progress.md files in: {folder}")
    else:
        print("No course has progress files yet.")
