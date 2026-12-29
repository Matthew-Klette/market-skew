"""Real git repositories in a temp folder: `github` is the published copy, `friend` is an installed clone."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from market_skew import updater

REPO = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(__import__("shutil").which("git") is None, reason="git is not installed")


def git(folder, *args):
    who = {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.com", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.com"}
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], cwd=folder, env={**os.environ, **who},
                          check=True, capture_output=True, text=True).stdout.strip()


def publish(folder, **files):
    for name, text in files.items():
        path = folder / name.replace("__", "/").replace("_dot_", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(folder, "add", "-A")
    git(folder, "commit", "-m", "change")


@pytest.fixture
def copies(tmp_path):
    github, friend = tmp_path / "github", tmp_path / "friend"
    github.mkdir()
    git(github, "init", "-b", "main")
    publish(github, code_dot_py="one", requirements_dot_txt="pandas", _dot_gitignore="config/\ndata/\n")
    git(tmp_path, "clone", "-q", str(github), str(friend))
    return github, friend


def go(friend, **over):
    calls = []
    steps = {"install": lambda root, text: calls.append(("install", text)), "check": lambda root: calls.append(("check",)),
             "rebuild": lambda root: calls.append(("rebuild",)), **over}
    return updater.update(friend, **steps), calls


def test_a_change_on_github_arrives_and_personal_files_stay(copies):
    github, friend = copies
    (friend / "config").mkdir()
    (friend / "config" / "holdings.json").write_text("mine")
    publish(github, code_dot_py="two")
    said, calls = go(friend)
    assert said.startswith("updated to") and calls == [("check",)]
    assert (friend / "code.py").read_text() == "two" and (friend / "config" / "holdings.json").read_text() == "mine"
    assert go(friend) == ("up to date", [])


def test_a_version_that_does_not_start_is_undone(copies):
    github, friend = copies
    publish(github, code_dot_py="broken")

    def fails(root):
        raise RuntimeError("SyntaxError")
    with pytest.raises(RuntimeError, match="SyntaxError"):
        go(friend, check=fails)
    assert (friend / "code.py").read_text() == "one"
    publish(github, code_dot_py="fixed")
    assert go(friend)[0].startswith("updated") and (friend / "code.py").read_text() == "fixed"


def test_new_packages_go_in_first_and_a_failed_install_changes_nothing(copies):
    github, friend = copies
    publish(github, code_dot_py="two", requirements_dot_txt="pandas\nnumpy")

    def offline(root, text):
        assert (root / "code.py").read_text() == "one" and "numpy" in text
        raise RuntimeError("offline")
    with pytest.raises(RuntimeError, match="offline"):
        go(friend, install=offline)
    assert (friend / "code.py").read_text() == "one"
    assert [c[0] for c in go(friend)[1]] == ["install", "check"]


def test_the_window_is_rebuilt_only_when_it_changed_and_a_failed_build_is_not_fatal(copies):
    github, friend = copies
    publish(github, app__main_dot_swift="new window")

    def no_compiler(root):
        raise RuntimeError("no swiftc")
    said, _ = go(friend, rebuild=no_compiler)
    assert said.startswith("updated to") and "no swiftc" in said
    publish(github, app__main_dot_swift="newer")
    assert go(friend)[1][-1] == ("rebuild",)


def test_a_copy_being_worked_on_is_left_alone(copies, tmp_path):
    github, friend = copies
    publish(github, code_dot_py="two")
    (friend / "code.py").write_text("my edit")
    assert go(friend) == ("has local edits", []) and (friend / "code.py").read_text() == "my edit"
    git(friend, "checkout", "-q", "code.py")
    publish(friend, other_dot_py="mine")
    assert go(friend) == ("has its own commits", [])
    git(friend, "checkout", "-q", "-b", "side")
    assert go(friend) == ("not on main", [])
    assert updater.update(tmp_path) == "not a git copy"


def test_opening_never_fails_and_says_why_in_the_log(copies):
    github, friend = copies
    github.rename(github.with_name("gone"))
    updater.request(friend)
    assert updater.on_open(friend).startswith("skipped:")
    assert "skipped:" in (friend / "data" / "logs" / "update.log").read_text()


def test_the_start_check_passes_on_this_code_and_fails_on_broken_code(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "_python", lambda root: sys.executable)
    updater.starts(REPO)
    (tmp_path / "market_skew").mkdir()
    (tmp_path / "market_skew" / "cli.py").write_text("def broken(")
    with pytest.raises(RuntimeError):
        updater.starts(tmp_path)


def test_an_update_is_offered_first_and_only_installed_after_the_click(copies):
    github, friend = copies
    assert updater.available(friend) == ""
    publish(github, code_dot_py="two")
    assert updater.available(friend) == git(github, "rev-parse", "HEAD")[:7]
    assert updater.on_open(friend) == "" and (friend / "code.py").read_text() == "one"
    updater.page_works(friend)
    updater.request(friend)
    assert updater.on_open(friend, run=lambda root: go(root)[0]).startswith("updated to")
    assert (friend / "code.py").read_text() == "two" and updater.available(friend) == ""
    updater.page_works(friend)
    assert updater.on_open(friend) == ""


def test_a_failed_update_is_tried_once_per_click(copies):
    _, friend = copies
    tries = []

    def fails(root):
        tries.append(1)
        raise RuntimeError("no")
    updater.request(friend)
    assert updater.on_open(friend, run=fails) == "skipped: no"
    updater.page_works(friend)
    assert updater.on_open(friend, run=fails) == "" and tries == [1]


def test_no_update_is_offered_when_it_cannot_be_checked(copies, tmp_path):
    github, friend = copies
    publish(github, code_dot_py="two")
    (friend / "code.py").write_text("my edit")
    assert updater.available(friend) == "" and updater.available(tmp_path) == ""


def test_the_restart_keeps_the_port_of_the_open_window():
    from market_skew.ui import server
    argv = ["python", "-I", "-B", "/x/skew", "ui", "--port", "0", "--exit-with-parent"]
    assert server.restart_command(argv, 5123) == [sys.executable, "-I", "-B", "/x/skew", "ui", "--exit-with-parent", "--port", "5123"]
    assert server.restart_command(["python", "skew", "ui"], 80)[1:] == ["skew", "ui", "--port", "80"]


def test_the_page_hears_how_the_update_went_once(monkeypatch):
    from market_skew.ui import server
    looks = []
    monkeypatch.setattr(server, "_update_seen", {})
    monkeypatch.setattr(updater, "available", lambda: looks.append(1) or "abc1234")
    monkeypatch.setattr(updater, "page_works", lambda: None)
    monkeypatch.setenv(updater.RESULT, "skipped: offline")
    assert server.update_state() == {"version": "abc1234", "last": "failed"}
    assert server.update_state() == {"version": "abc1234", "last": ""} and looks == [1]
    monkeypatch.setenv(updater.RESULT, "updated to abc1234")
    assert server.update_state()["last"] == "done"


def test_a_version_whose_page_never_works_gets_the_fix_without_a_click(copies):
    github, friend = copies
    assert updater.on_open(friend) == ""
    publish(github, code_dot_py="fixed")
    run = lambda root: go(root)[0]  # noqa: E731
    assert updater.on_open(friend, run=run).startswith("updated to") and (friend / "code.py").read_text() == "fixed"
    updater.page_works(friend)
    publish(github, code_dot_py="three")
    assert updater.on_open(friend, run=run) == "" and (friend / "code.py").read_text() == "fixed"


def test_an_update_cut_off_halfway_is_undone_and_done_again(copies):
    github, friend = copies
    publish(github, code_dot_py="broken")

    class Killed(BaseException):
        pass

    def killed(root):
        raise Killed
    old = git(friend, "rev-parse", "HEAD")
    with pytest.raises(Killed):
        go(friend, check=killed)
    assert (friend / "code.py").read_text() == "broken"
    (friend / updater.UNDO).write_text(f"{old} {git(friend, 'rev-parse', 'HEAD')}")  # a killed process never reaches the clean-up
    publish(github, code_dot_py="fixed")
    assert updater.on_open(friend, run=lambda root: go(root)[0]).startswith("updated to")
    assert (friend / "code.py").read_text() == "fixed" and not (friend / updater.UNDO).exists()


def test_a_second_copy_never_updates_under_an_open_one(copies):
    _, friend = copies
    updater.request(friend)
    assert updater.on_open(friend, run=lambda root: pytest.fail("ran"), busy=True) == "" and (friend / updater.REQUEST).exists()


def cut_off(github, friend):
    """The note an update leaves while it works, with the new version already downloaded."""
    git(friend, "fetch", "-q")
    updater._write(friend / updater.UNDO, f"{git(friend, 'rev-parse', 'HEAD')} {git(github, 'rev-parse', 'HEAD')}")


def real(root):
    return go(root)[0]


def test_an_edit_made_after_a_cut_off_update_is_never_lost(copies):
    github, friend = copies
    publish(github, code_dot_py="two")
    cut_off(github, friend)
    (friend / "code.py").write_text("my edit")
    (friend / ".gitignore").write_text("mine")  # not part of the update, so it stays where it is
    assert updater.on_open(friend) == "has local edits" and (friend / ".gitignore").read_text() == "mine"
    assert [p.read_text() for p in (friend / updater.SET_ASIDE).rglob("code.py")] == ["my edit"]
    git(friend, "checkout", "-q", ".gitignore")
    publish(friend, code_dot_py="my commit")
    updater._write(friend / updater.UNDO, f"{git(github, 'rev-parse', 'HEAD~1')} {git(github, 'rev-parse', 'HEAD')}")
    assert updater.on_open(friend) == "has its own commits" and (friend / "code.py").read_text() == "my commit"


@pytest.mark.parametrize("half", ["two", "tw", ""])
def test_files_half_written_by_a_cut_off_update_are_put_back(copies, half):
    github, friend = copies
    publish(github, code_dot_py="two", other_dot_py="new")
    cut_off(github, friend)
    (friend / "code.py").write_text(half)
    (friend / "other.py").write_text("ne")
    assert updater.on_open(friend, run=real).startswith("updated to")
    assert (friend / "code.py").read_text() == "two" and (friend / "other.py").read_text() == "new"


@pytest.mark.parametrize("note", [True, False])
def test_a_git_lock_is_waited_for_while_fresh_and_removed_once_old(copies, note):
    github, friend = copies
    publish(github, code_dot_py="two")
    if note:
        cut_off(github, friend)
        (friend / "code.py").write_text("tw")
    lock = friend / ".git" / "index.lock"
    lock.touch()
    updater.request(friend)
    assert "busy" in updater.on_open(friend, run=real) and lock.exists() and (friend / updater.UNDO).exists() == note
    os.utime(lock, (1, 1))
    updater.request(friend)
    assert updater.on_open(friend, run=real).startswith("updated to") and (friend / "code.py").read_text() == "two"


def test_a_merge_that_dies_halfway_is_cleaned_up_at_once(copies, monkeypatch):
    github, friend = copies
    publish(github, code_dot_py="two", other_dot_py="new")
    plain = updater._git

    def dies(root, *args, **more):
        if args[0] == "merge":
            (friend / "code.py").write_text("tw")
            (friend / "other.py").write_text("n")
            raise RuntimeError("timed out")
        return plain(root, *args, **more)
    monkeypatch.setattr(updater, "_git", dies)
    with pytest.raises(RuntimeError, match="timed out"):
        go(friend)
    assert (friend / "code.py").read_text() == "one" and not (friend / "other.py").exists() and not (friend / updater.UNDO).exists()
    monkeypatch.setattr(updater, "_git", plain)
    assert go(friend)[0].startswith("updated to")


@pytest.mark.parametrize("note", ["", "nonsense", "deadbeef deadbeef"])
def test_an_unusable_note_does_not_block_the_update(copies, note):
    github, friend = copies
    publish(github, code_dot_py="two")
    updater._write(friend / updater.UNDO, note)
    assert updater.on_open(friend, run=lambda root: go(root)[0]).startswith("updated to")


@pytest.mark.parametrize("moved", [True, False])
def test_an_update_cut_off_after_git_listed_the_new_files_is_recovered(copies, moved):
    github, friend = copies
    publish(github, code_dot_py="two", other_dot_py="new")
    cut_off(github, friend)
    git(friend, "read-tree", "FETCH_HEAD")  # git's list is the new one, the files are half there
    if moved:
        git(friend, "update-ref", "refs/heads/main", "FETCH_HEAD")
    (friend / "code.py").write_text("tw")
    (friend / "other.py").write_text("new")
    assert updater.on_open(friend, run=real).startswith("updated to") and git(friend, "status", "--porcelain", "--untracked-files=no") == ""
    assert (friend / "code.py").read_text() == "two" and (friend / "other.py").read_text() == "new"


def test_a_recovery_that_fails_is_tried_again_at_the_next_open(copies, monkeypatch):
    github, friend = copies
    publish(github, code_dot_py="two")
    cut_off(github, friend)
    (friend / "code.py").write_text("tw")
    plain = updater._git

    def full(root, *args, **more):
        if args[0] == "checkout":
            raise RuntimeError("No space left on device")
        return plain(root, *args, **more)
    monkeypatch.setattr(updater, "_git", full)
    assert "No space" in updater.on_open(friend, run=real) and (friend / updater.UNDO).exists()
    monkeypatch.setattr(updater, "_git", plain)
    assert updater.on_open(friend, run=real).startswith("updated to")


def test_an_old_lock_on_the_downloaded_version_does_not_hide_updates_for_good(copies):
    github, friend = copies
    publish(github, code_dot_py="two")
    lock = friend / ".git" / "refs" / "remotes" / "origin" / "main.lock"
    lock.touch()
    os.utime(lock, (1, 1))
    assert updater.available(friend) != "" and not lock.exists()
