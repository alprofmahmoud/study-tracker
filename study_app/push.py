"""Push of the current branch of the work folder (adapter around study_git)."""
import study_git as sg


def push_current_branch(g):
    """Push the current branch when it has commits the remote lacks.
    Returns (state, text); state: ok | nothing | off | no_remote | no_branch | failed.
    Never raises."""
    if not g["enabled"]:
        return "off", "git is disabled"
    if not g["push"]:
        return "off", "push is off"
    work = g["work_dir"]
    try:
        if not sg.is_repo(work):
            return "off", f"{work} is not a git repo"
        if sg.remote_url(work, g["remote"]) is None:
            return "no_remote", (f"no remote named '{g['remote']}' "
                                 f"(git remote add {g['remote']} git@github.com:USER/REPO.git)")
        ahead = sg.unpushed(work, g["remote"])
        if not ahead["branch"]:
            return "no_branch", "Nothing to push (no commit yet, or HEAD is detached)."
        if ahead["ahead"] == 0:
            return "nothing", ""
        sg.push(work, g["remote"])
        return "ok", f"Pushed {ahead['ahead']} commit(s) to {g['remote']}/{ahead['branch']}."
    except Exception as e:  # a new step must never break the close (GitError included)
        return "failed", str(e)


def push_report(g, sha):
    result, text = push_current_branch(g)
    if result == "ok":
        print(text)
        url = sg.commit_url(g, g["work_dir"], sha)
        if url:
            print(url)
    elif result == "no_remote":
        print("Push skipped: no remote is set, so the commit stays local "
              f"(to set one: git remote add {g['remote']} git@github.com:USER/REPO.git).")
    elif result == "failed":
        print(f"Push FAILED: {text}")
        print("The course stays registered and committed. The commit is pushed at the next "
              "'study stop'.")
    elif result == "off":
        print(f"Push skipped: {text}.")
