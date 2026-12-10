"""Auto-update: version files agree, release_tag.sh gate (real temporary git repos), and a Python mirror of the pure logic in
scripts/update_windows.ps1 (Compare-SemVer, Select-LatestTag, Select-UpdateAction).  The PowerShell itself needs Windows: see docs/AUTO_UPDATE.md."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "release_tag.sh"
TAG_RE = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")      # same pattern as $script:ReleaseTagPattern in update_windows.ps1


# ---- Python mirror of the PowerShell functions (keep in step with scripts/update_windows.ps1) ----
def compare_semver(a: str, b: str) -> int:
    def parts(t):
        m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", t.strip())
        if not m:
            raise ValueError(f"not a version: {t!r}")
        return tuple(int(x) for x in m.groups())
    pa, pb = parts(a), parts(b)
    return (pa > pb) - (pa < pb)


def select_latest_tag(tags):
    best = None
    for t in tags:
        if TAG_RE.match(t) and (best is None or compare_semver(t, best) > 0):
            best = t
    return best


def select_update_action(installed, latest, skipped=(), force=False):
    if not latest or not installed:
        return "none"
    if compare_semver(latest, installed) <= 0:
        return "none"
    if latest in skipped and not force:
        return "none"
    return "offer"


def test_semver_is_numeric_not_string_order():
    assert compare_semver("v0.10.0", "v0.9.0") == 1
    assert compare_semver("0.3.0", "v0.3.0") == 0
    assert compare_semver("v1.0.0", "v0.99.99") == 1
    assert compare_semver("v0.2.0", "v0.2.1") == -1
    with pytest.raises(ValueError):
        compare_semver("v1.2", "v1.0.0")


def test_only_release_tags_are_considered():
    tags = ["v0.1.0", "v0.9.0", "v0.10.0", "v0.11.0-rc1", "main", "v1.0", "release-2", "vv0.12.0", "v0.10.0-fix", "v01.0.0"]
    assert select_latest_tag(tags) == "v0.10.0"
    assert select_latest_tag(["main", "nightly"]) is None


def test_update_action():
    assert select_update_action("0.3.0", "v0.4.0") == "offer"
    assert select_update_action("0.4.0", "v0.4.0") == "none"
    assert select_update_action("0.5.0", "v0.4.0") == "none"                    # a newer dev install is never "updated" backwards
    assert select_update_action("0.3.0", "v0.4.0", skipped=["v0.4.0"]) == "none"
    assert select_update_action("0.3.0", "v0.4.0", skipped=["v0.4.0"], force=True) == "offer"
    assert select_update_action("0.3.0", "v0.5.0", skipped=["v0.4.0"]) == "offer"   # skipping 0.4.0 does not skip 0.5.0
    assert select_update_action(None, "v0.4.0") == "none"


def test_ps1_defines_the_same_tag_pattern_and_functions():
    ps = (ROOT / "scripts" / "update_windows.ps1").read_text(encoding="utf-8")
    assert r"'^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$'" in ps
    for fn in ("Get-LatestTag", "Compare-SemVer", "Get-InstalledVersion", "Invoke-UpdateBuild", "Confirm-Update", "Install-Update", "Invoke-Rollback"):
        assert re.search(rf"^function {fn}\b", ps, re.M), fn


# ---- the real repo's version files agree (this is what the release gate enforces for a tag) ----
def _versions(root: Path):
    rd = lambda p: (root / p).read_text(encoding="utf-8")
    return {
        "launcher": re.search(r'^APP_VERSION = "([^"]+)"', rd("desktop/launcher.py"), re.M).group(1),
        "installer": re.search(r'^\s*#define AppVer "([^"]+)"', rd("desktop/installer.iss"), re.M).group(1),
        "main": re.search(r'FastAPI\(.*version="([^"]+)"', rd("backend/dronecad/app/main.py")).group(1),
        "pyproject": re.search(r'^version = "([^"]+)"', rd("pyproject.toml"), re.M).group(1),
    }


def test_repo_version_files_agree():
    v = _versions(ROOT)
    assert len(set(v.values())) == 1, v


# ---- release_tag.sh in a temporary git repo ----
def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True,
                          env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                               "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(cwd)}).stdout


def make_repo(tmp_path, version="0.4.0", tests=("test_a.py", "test_b.py")):
    origin = tmp_path / "origin.git"; git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    w = tmp_path / "work"; w.mkdir()
    git(w, "init", "-q", "-b", "main")
    for rel, text in {
        "desktop/launcher.py": f'APP_VERSION = "{version}"\n',
        "desktop/installer.iss": f'#ifndef AppVer\n  #define AppVer "{version}"\n#endif\n',
        "backend/dronecad/app/main.py": f'    app = FastAPI(title="DroneCAD API", version="{version}")\n',
        "pyproject.toml": f'[project]\nname = "x"\nversion = "{version}"\n',
        **{f"backend/tests/{t}": "def test_x():\n    pass\n" for t in tests},
    }.items():
        (w / rel).parent.mkdir(parents=True, exist_ok=True); (w / rel).write_text(text)
    git(w, "add", "-A"); git(w, "commit", "-qm", "init")
    git(w, "remote", "add", "origin", str(origin)); git(w, "push", "-q", "origin", "main")
    return w, origin


def results(tmp_path, names=("test_a.py", "test_b.py"), extra="", done=True):
    f = tmp_path / "res.txt"
    f.write_text("".join(f"tests/{n} 10:00:00 10:00:05 3 passed in 1.2s\n" for n in names) + extra + ("ALL_DONE 10:01:00\n" if done else ""))
    return f


def _bash():
    """POSIX bash with git on PATH.  On Windows a bare "bash" resolves to WSL's System32\bash.exe, which has no git: use Git for Windows' bash."""
    if os.name != "nt":
        return "bash"
    g = shutil.which("git")
    for d in Path(g).resolve().parents if g else ():                  # git.exe is in Git\cmd or Git\mingw64\bin
        if (d / "bin" / "bash.exe").exists() and (d / "usr" / "bin").exists():
            return str(d / "bin" / "bash.exe")
    pytest.skip("Git for Windows bash not found")


def run(w, tag, res, *extra):
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(w), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run([_bash(), str(SCRIPT), tag, "--results", str(res), *extra], cwd=w, capture_output=True, text=True, env=env)


def test_release_tag_happy_path_creates_annotated_tag_without_pushing(tmp_path):
    w, origin = make_repo(tmp_path)
    r = run(w, "v0.4.0", results(tmp_path))
    assert r.returncode == 0, r.stderr
    assert git(w, "cat-file", "-t", "v0.4.0").strip() == "tag"                  # annotated
    assert "v0.4.0" not in git(tmp_path, "-C", str(origin), "tag", "--list")    # not pushed
    r2 = run(w, "v0.4.0", results(tmp_path))
    assert r2.returncode != 0 and "already exists" in r2.stderr


def test_release_tag_push_flag_pushes(tmp_path):
    w, origin = make_repo(tmp_path)
    assert run(w, "v0.4.0", results(tmp_path), "--push").returncode == 0
    assert "v0.4.0" in git(tmp_path, "-C", str(origin), "tag", "--list")


@pytest.mark.parametrize("case", ["badtag", "dirty", "branch", "unpushed", "mismatch", "failed", "unfinished", "missingfile", "errorline"])
def test_release_tag_refuses(tmp_path, case):
    w, origin = make_repo(tmp_path)
    tag, res = "v0.4.0", results(tmp_path)
    if case == "badtag": tag = "v0.4"
    if case == "dirty": (w / "desktop" / "launcher.py").write_text('APP_VERSION = "0.4.0"\n# edit\n')
    if case == "branch": git(w, "checkout", "-q", "-b", "feature")
    if case == "unpushed": (w / "x.txt").write_text("x"); git(w, "add", "-A"); git(w, "commit", "-qm", "x")
    if case == "mismatch": tag = "v0.5.0"
    if case == "failed": res = results(tmp_path, extra="tests/test_c.py 1 2 1 failed, 2 passed in 1s\n")
    if case == "unfinished": res = results(tmp_path, done=False)
    if case == "missingfile": res = results(tmp_path, names=("test_a.py",))
    if case == "errorline": res = results(tmp_path, extra="tests/test_b.py 1 2 2 errors in 1s\n")
    r = run(w, tag, res)
    assert r.returncode != 0 and "REFUSED" in r.stderr, (case, r.stderr)
    assert git(w, "tag", "--list").strip() == ""
