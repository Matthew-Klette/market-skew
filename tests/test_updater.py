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
    assert updater.on_open(friend).startswith("skipped:")
    assert "skipped:" in (friend / "data" / "logs" / "update.log").read_text()


def test_the_start_check_passes_on_this_code_and_fails_on_broken_code(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "_python", lambda root: sys.executable)
    updater.starts(REPO)
    (tmp_path / "market_skew").mkdir()
    (tmp_path / "market_skew" / "cli.py").write_text("def broken(")
    with pytest.raises(RuntimeError):
        updater.starts(tmp_path)
