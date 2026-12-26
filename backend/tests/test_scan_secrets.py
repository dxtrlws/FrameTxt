"""scripts/scan_secrets.py and the push hook that runs it, on real repositories in a temporary folder."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if not shutil.which("git") or not (ROOT / "scripts" / "scan_secrets.py").exists():
    pytest.skip("needs git and the whole repository (the Docker image has neither)", allow_module_level=True)

# In two halves, so this file has nothing for the scan to find
KEY = "sk-" + "ant-not-a-real-key-0123456789"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository with this one's scan and hook, and a first commit that's pushed."""
    for name in [n for n in os.environ if n.startswith("GIT_")]:  # set when a hook runs these tests
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    here = tmp_path / "repo"
    shutil.copytree(ROOT / ".githooks", here / ".githooks")
    (here / "scripts").mkdir()
    for name in ("scan_secrets.py", "secrets-allowed.txt"):
        shutil.copy(ROOT / "scripts" / name, here / "scripts" / name)
    monkeypatch.chdir(here)
    git("init", "-q", "-b", "main")
    git("init", "-q", "--bare", "../remote")
    git("remote", "add", "origin", "../remote")
    shutil.copy(".githooks/pre-push", ".git/hooks/pre-push")  # as setup.sh does
    git("config", "user.name", "Someone")
    git("config", "user.email", "someone@example.com")
    commit("First")
    assert push().returncode == 0
    return here


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def commit(message):
    git("add", "-A")
    git("commit", "-q", "--allow-empty", "-m", message)


def push(*refs):
    return subprocess.run(["git", "push", "-q", "origin", *(refs or ["main"])], capture_output=True, text=True)


def scan(*args):
    return subprocess.run(["python3", "scripts/scan_secrets.py", *args], capture_output=True, text=True)


def test_a_push_with_a_key_in_it_is_stopped(repo):
    (repo / "notes.txt").write_text(f"one\nkey = {KEY}\n")
    commit("Notes")
    result = push()
    assert result.returncode != 0
    assert "notes.txt:2  AI key  sk-***" in result.stderr and "Nothing was pushed." in result.stderr
    assert KEY not in result.stderr
    assert git("ls-remote", "origin", "main").split()[0] != git("rev-parse", "HEAD").strip()


def test_a_key_taken_out_in_a_later_commit_still_stops_it(repo):
    (repo / "notes.txt").write_text(KEY)
    commit("Notes")
    (repo / "notes.txt").write_text("")
    commit("Take it out")
    assert push().returncode != 0
    git("checkout", "-q", "-b", "other", "origin/main")
    commit("Nothing to see")
    assert push("other").returncode == 0  # only what's being pushed counts
    assert push("other", "main").returncode != 0


@pytest.mark.parametrize("name, content", [
    ("dump.bin", b"\0\1" + KEY.encode()),
    ("notes.txt", KEY.encode("utf-16")),
    ("hidden.txt", KEY.encode()),
])
def test_a_key_in_a_file_git_calls_binary_is_found(repo, name, content):
    (repo / ".gitattributes").write_text("hidden.txt -diff\n")
    (repo / name).write_bytes(content)
    assert f"{name}:" in scan().stdout  # new
    commit("Notes")
    assert push().returncode != 0


@pytest.mark.parametrize("old, new", [("blob.bin", "app.db"), ("notes", ".env"), ("a", 'z"k.pem'), ("b", "é.pem")])
def test_a_file_renamed_to_a_private_one_is_found(repo, old, new):
    (repo / old).write_bytes(b"\0\1\2" * 100)
    commit("Harmless")
    assert push().returncode == 0
    (repo / old).rename(repo / new)
    commit("Rename")
    result = push()
    assert result.returncode != 0 and f"{new}  private file" in result.stderr


def test_a_key_in_a_tags_message_is_found(repo):
    git("tag", "-a", "v1", "-m", f"One\n\n{KEY}")
    assert push("v1").returncode != 0
    git("tag", "-a", "v2", "-m", "Two")
    assert push("v2").returncode == 0
    git("tag", "a-file", "HEAD:scripts/scan_secrets.py")
    assert push("a-file").returncode != 0  # can't be looked at as commits, so it doesn't go


@pytest.mark.parametrize("setting", ["log.diffMerges=off", "log.diffMerges=combined", "log.showRoot=false", "diff.relative=true"])
def test_your_own_git_settings_dont_switch_it_off(repo, setting):
    git("config", *setting.split("="))
    git("checkout", "-q", "--orphan", "fresh")
    (repo / "root.txt").write_text(KEY)
    commit("A first commit with a key")
    git("checkout", "-q", "main")
    git("merge", "-q", "--no-commit", "--allow-unrelated-histories", "fresh")
    (repo / "merge.txt").write_text(KEY)
    commit("Merge")
    out = scan("HEAD").stdout
    assert "root.txt:1" in out and "merge.txt:1" in out


def test_a_commit_that_was_replaced_is_looked_at_as_it_is_pushed(repo):
    (repo / "notes.txt").write_text(KEY)
    commit("Notes")
    git("replace", "HEAD", "HEAD~1")
    assert push().returncode != 0


def test_a_branch_from_before_the_scan_is_stopped(repo):
    git("rm", "-rq", ".githooks", "scripts")
    commit("As it was")
    result = push()
    assert result.returncode != 0 and "Bring main into" in result.stderr


def test_a_very_long_line_is_quick(repo):
    (repo / "long.txt").write_text("a." * 100_000)
    assert subprocess.run(["python3", "scripts/scan_secrets.py"], timeout=10).returncode == 0


def test_deleting_a_branch_is_let_through(repo):
    assert push("main:spare").returncode == 0
    assert push(":spare").returncode == 0


@pytest.mark.parametrize("name", [".env", "backend/.env.local", "data/frametxt.db", "secret.key", "certs/me.pem", "app.db-wal"])
def test_private_files_are_found_whatever_is_in_them(repo, name):
    (repo / name).parent.mkdir(exist_ok=True, parents=True)
    (repo / name).write_bytes(b"")
    assert f"{name}  private file" in scan().stdout  # new
    commit("Oops")
    assert f"{name}  private file" in scan().stdout  # not pushed


def test_everything_not_pushed_is_looked_at(repo):
    (repo / ".env.example").write_text("API_KEY=\n")
    assert scan().returncode == 0
    (repo / "staged.txt").write_text(KEY)
    git("add", "staged.txt")
    (repo / "staged.txt").write_text("")
    (repo / "new.txt").write_text(KEY)
    (repo / "scripts" / "secrets-allowed.txt").open("a").write("# dexter@" + "somewhere.net\n")
    out = scan().stdout
    assert "staged.txt:1" in out and "new.txt:1" in out and "secrets-allowed.txt:" in out
    git("reset", "-q", "--hard")
    (repo / "new.txt").unlink()
    commit("Thanks to dexter@" + "somewhere.net")
    assert "the commit message  email address  d***" in scan().stdout


def test_a_made_up_value_can_be_allowed(repo):
    (repo / "test.txt").write_text(KEY)
    assert scan().returncode == 1
    with (repo / "scripts" / "secrets-allowed.txt").open("a") as f:
        f.write(f"{KEY}\n")
    assert scan().returncode == 0


def test_not_being_able_to_look_is_not_the_same_as_finding_nothing(repo):
    assert scan("no-such-branch").returncode == 2
    (repo / "scripts" / "secrets-allowed.txt").unlink()
    assert scan().returncode == 2
