"""
test_file_actions.py — _is_within_safe_root, _is_blocked și validarea package_name de la /install.
Totul se întâmplă în tmp_path; nu se apelează execute_delete/execute_move/execute_install.
"""

import os
import subprocess
import sys

import pytest

import file_actions
from file_actions import ActionNotAllowed

windows_only = pytest.mark.skipif(os.name != "nt", reason="protected folders are Windows paths")


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    """Un Desktop fals, singurul folder sigur în test (folderele din Settings sunt goale prin conftest)."""
    folder = tmp_path / "Desktop"
    folder.mkdir()
    monkeypatch.setattr(file_actions, "DEFAULT_SAFE_ROOTS", [str(folder)])
    return folder


def make_dir_link(link, target):
    """Symlink de folder; pe Windows fără drepturi de admin, junction (merge fără admin)."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("cannot create a directory symlink here")
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


# ---- _is_within_safe_root ----

def test_file_inside_safe_root_is_allowed(desktop):
    notes = desktop / "windows_notes.txt"
    notes.write_text("x")
    assert file_actions._is_within_safe_root(str(notes)) is True


def test_nested_file_inside_safe_root_is_allowed(desktop):
    assert file_actions._is_within_safe_root(str(desktop / "a" / "b" / "c.txt")) is True


def test_dot_dot_escaping_safe_root_is_refused(desktop, tmp_path):
    (tmp_path / "outside.txt").write_text("x")
    assert file_actions._is_within_safe_root(str(desktop / ".." / "outside.txt")) is False
    assert file_actions._is_within_safe_root(str(desktop / "sub" / ".." / ".." / "outside.txt")) is False


def test_dot_dot_staying_inside_safe_root_is_allowed(desktop):
    assert file_actions._is_within_safe_root(str(desktop / "sub" / ".." / "file.txt")) is True


def test_sibling_folder_with_same_prefix_is_refused(desktop, tmp_path):
    # "Desktop2" începe cu "Desktop", dar nu e în interiorul lui
    assert file_actions._is_within_safe_root(str(tmp_path / "Desktop2" / "file.txt")) is False


def test_symlink_leaving_safe_root_is_refused(desktop, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("x")
    make_dir_link(desktop / "link", outside)
    assert file_actions._is_within_safe_root(str(desktop / "link" / "secret.txt")) is False
    with pytest.raises(ActionNotAllowed):
        file_actions.preview_delete(str(desktop / "link" / "secret.txt"))


def test_preview_delete_outside_safe_root_is_refused_and_deletes_nothing(desktop, tmp_path):
    outside = tmp_path / "keep.txt"
    outside.write_text("x")
    with pytest.raises(ActionNotAllowed):
        file_actions.preview_delete(str(outside))
    assert outside.exists()


# ---- _is_blocked ----

@windows_only
@pytest.mark.parametrize("path", [
    r"C:\Windows\System32\drivers\etc\hosts",
    r"c:\WINDOWS\notepad.exe",
    r"C:\Program Files\Git\bin\git.exe",
    r"C:\Program Files (x86)\Steam\steam.exe",
    r"C:\ProgramData\x.txt",
    r"C:\Users\Public\Desktop\x.lnk",
])
def test_protected_locations_are_blocked(path):
    assert file_actions._is_blocked(path) is True


@windows_only
def test_windows_word_in_a_normal_path_is_not_blocked(desktop):
    assert file_actions._is_blocked(str(desktop / "windows_notes.txt")) is False
    assert file_actions._is_blocked(str(desktop / "program files backup" / "a.zip")) is False
    assert file_actions._is_blocked(r"C:\WindowsApps_fake\x.exe") is False


@windows_only
def test_dot_dot_into_windows_is_blocked(desktop):
    depth = len(desktop.parts) - 1
    escape = os.path.join(str(desktop), *[".."] * depth, "Windows", "x.exe")
    assert file_actions._is_blocked(escape) is True


@windows_only
def test_missing_env_vars_fall_back_to_windows_defaults():
    # proces separat: BLOCKED_ROOTS se calculează la import, iar un reload aici ar strica clasa ActionNotAllowed
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ("SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA")}
    code = (
        "import file_actions as f; "
        r"assert 'C:\\Windows' in f.BLOCKED_ROOTS and 'C:\\Program Files' in f.BLOCKED_ROOTS, f.BLOCKED_ROOTS; "
        r"assert f._is_blocked('C:\\Windows\\x.exe')"
    )
    project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    result = subprocess.run([sys.executable, "-c", code], cwd=project, env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


# ---- /install: validarea package_name ----

@pytest.mark.parametrize("package", ["Git.Git", "Mozilla.Firefox", "7zip.7zip", "Python.Python.3_11", "a-b_c.d"])
def test_valid_winget_ids_match(package):
    assert file_actions.WINGET_ID_PATTERN.match(package)


@pytest.mark.parametrize("package", [
    "", "--help", "-x", ".hidden", "Git.Git & calc", "Git.Git;calc", "foo/bar", r"foo\bar",
    "Git Git", "Git.Git\n", "$(calc)", "Git.Git|more", "pkg\"quote",
])
def test_invalid_package_names_are_refused_before_winget_runs(package, monkeypatch):
    def winget_must_not_run(*args, **kwargs):
        raise AssertionError("winget was called with an invalid package name")
    monkeypatch.setattr(file_actions.subprocess, "run", winget_must_not_run)
    with pytest.raises(ActionNotAllowed):
        file_actions.preview_install(package)


def fake_winget(stdout, returncode=0):
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")
    return run


def test_valid_package_preview_uses_exact_id_and_parses_name_version(monkeypatch):
    calls = []
    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="Found Git [Git.Git]\nVersion: 2.56.1\n", stderr="")
    monkeypatch.setattr(file_actions.subprocess, "run", run)
    assert file_actions.preview_install("Git.Git") == {"package": "Git.Git", "name": "Git", "version": "2.56.1"}
    assert calls == [["winget", "show", "--id", "Git.Git", "--exact"]]


def test_preview_refuses_when_winget_returns_another_package(monkeypatch):
    monkeypatch.setattr(file_actions.subprocess, "run", fake_winget("Found Evil [Evil.Git]\nVersion: 1.0\n"))
    with pytest.raises(ActionNotAllowed):
        file_actions.preview_install("Git.Git")


def test_preview_refuses_unknown_package(monkeypatch):
    monkeypatch.setattr(file_actions.subprocess, "run", fake_winget("", returncode=1))
    with pytest.raises(ActionNotAllowed):
        file_actions.preview_install("Not.A.Package")
