"""Integration tests use disposable local Git histories with no remote."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SETUP = "scripts/repo_setup.py"
CHECK = "scripts/pre_push_check.py"
GOV = Path("00_GOVERNANCE")
SEALED = GOV / "sealed_artifacts.json"
LEGACY = "02_TRACK_A_OLD/outputs/v0.1/data.csv"
ZERO = "0" * 40


def run(*args, stdin="", code=0):
    result = subprocess.run(args, text=True, input=stdin, capture_output=True)
    output = result.stdout + result.stderr
    assert result.returncode == code, (result.returncode, output)
    return output.strip()


def git(*args):
    return run("git", *args)


def setup(*args, **kwargs):
    return run(sys.executable, "-B", SETUP, *args, **kwargs)


def index(code=1):
    return run(sys.executable, "-B", CHECK, "--mode", "index", code=code)


def update(old, new="HEAD", ref="refs/heads/main"):
    return f"HEAD {git('rev-parse', new) if new != ZERO else ZERO} {ref} {old}\n"


def push(line, code=1):
    return run(".githooks/pre-push", "fixture", "local-only", stdin=line, code=code)


def put(path, data):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data, encoding="utf8")
    return target


def save(message="fixture"):
    git("add", "-A")
    git("commit", "-qm", message)
    return git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    git("init", "-q", "-b", "main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    for name in (CHECK, SETUP, ".githooks/pre-commit", ".githooks/pre-push"):
        Path(name).parent.mkdir(exist_ok=True)
        shutil.copy2(ROOT / name, name)
    put("test_smoke.py", "def test_ok(): assert True\n")
    put("03_TRACK_B_OLD/README.md", "Historical track\n")
    put(LEGACY, "x" * 204801)
    seal = put("fixed.txt", "fixed")
    baseline = save()
    put(GOV / "legacy_baseline.json", json.dumps(dict(
        baseline_commit=baseline, exceptions=[dict(path=LEGACY, reason="old layout",
                                                   blob_oid=git("rev-parse", "HEAD:" + LEGACY))])))
    put(SEALED, json.dumps(dict(artifacts=[dict(path=str(seal), basis="fixture",
                     sha256=hashlib.sha256(seal.read_bytes()).hexdigest())])))
    return save()


def test_draft_distill_and_push(repo):
    setup("init-local")
    setup("new-track", "--id", "C", "--slug", "TOPIC")
    track = Path("04_TRACK_C_TOPIC")
    assert "DRAFT" in (track / "SPEC.md").read_text()
    assert not list(track.glob("SPEC_*"))
    save()
    run(sys.executable, track / "src/01_compute.py", "--run-id", "r1")
    run(sys.executable, track / "src/02_distill.py", "--source-run-id", "r1", "--result-id", "s1")
    results = track / "results/s1"
    manifest = json.loads((results / "repro_manifest.json").read_text())
    assert manifest["source_commit"] == git("rev-parse", "HEAD")
    assert manifest["status"] == "DRAFT" and manifest["sample_flow"]["input"] is None
    assert manifest["config_sha256"] and manifest["input_sha256"]
    for key, digest in manifest["output_sha256"].items():
        assert digest == hashlib.sha256((results / key).read_bytes()).hexdigest()
    assert not (track / "work").exists()
    save()
    assert "pytest passed" in push(update(repo), code=0)


@pytest.mark.parametrize("name", ["AGENTS.md", "nested/work/trace", "x/.env.test",
                                  "x/.codex/a", "x/GPT_REVIEW_PACKET.md", "x/raw/run"])
def test_forbidden_even_when_forced(repo, name):
    put(name, "not for Git")
    git("add", "-f", name)
    index()
    save()
    assert "forbidden" in push(update(repo))


def test_limits_and_cumulative_history(repo):
    path = put("04_TRACK_C_TEST/table.csv", "x" * 204801)
    git("add", ".")
    assert "200 KiB" in index()
    path.unlink()
    for i in range(11):
        put(f"04_TRACK_C_TEST/{i}.csv", str(i) + "x" * 200000)
    git("add", "-A")
    assert "2 MiB" in index()
    save()
    shutil.rmtree(path.parent)
    save()
    assert "2 MiB" in push(update(repo))


def test_total_across_individually_small_commits(repo):
    for i in range(3):
        put("source.py", str(i) + " " * 710000)
        save()
    assert "2 MiB" in push(update(repo))


def test_deleted_secret_and_redaction(repo):
    token = "gh" + "p_" + "a" * 36
    p = put("notes.txt", "clean prefix\n" + token)
    git("add", ".")
    assert token not in index()
    save()
    p.unlink()
    save()
    out = push(update(repo))
    assert "redacted" in out and token not in out


def test_both_file_and_manifest_changed(repo):
    p = put("fixed.txt", "changed")
    data = json.loads(SEALED.read_text())
    data["artifacts"][0]["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    put(SEALED, json.dumps(data))
    git("add", ".")
    index()
    save()
    push(update(repo))


def test_seal_changed_only_in_intermediate_commit(repo):
    put("fixed.txt", "changed")
    save()
    put("fixed.txt", "fixed")
    save()
    assert "sealed" in push(update(repo))


def test_markdown_checks_index_not_disk(repo):
    put("notes/README.md", "[detail](../only%20local.md#row)")
    put("only local.md", "local")
    git("add", "notes")
    assert "Markdown" in index()
    git("add", "only local.md")
    index(0)
    save()
    git("rm", "only local.md")
    index()
    save()
    push(update(repo))


def test_markdown_examples_and_symlinks(repo):
    put("README.md", "~~~\n[x](no.md)\n~~~\n[site](https://example.org/home/docs)\n")
    Path("link").symlink_to("fixed.txt")
    git("add", ".")
    index(0)
    Path("link").unlink()
    Path("link").symlink_to("../outside")
    git("add", ".")
    index()


def test_legacy_is_exact_pair(repo):
    put("notes.txt", "small")
    git("add", ".")
    index(0)
    put(LEGACY, "y" * 204801)
    git("add", ".")
    index()
    save()
    push(update(repo))


def test_setup_cleanup_and_bad_config(repo):
    setup("init-local")
    files = [Path(n) for n in (".gitignore", ".git/info/exclude", "AGENTS.md",
                                "../local/config.json")]
    before = [p.read_bytes() for p in files]
    setup("init-local")
    assert [p.read_bytes() for p in files] == before
    assert not git("ls-files", "AGENTS.md")
    assert "hooks active" in setup("doctor")
    setup("init-local", "--local-root", ".git/nested", code=1)
    setup("new-track", "--id", "C", "--slug", "DEMO")
    setup("new-track", "--id", "C", "--slug", "ANOTHER", code=1)
    setup("new-track", "--id", "D", "--slug", "../escape", code=1)
    target = put("../local/work/C/r1/log", "cache")
    other = put("../local/work/C/r2/log", "keep")
    scratch = put("../local/scratch/note", "private")
    args = ("clean-work", "--track", "C", "--run-id", "r1")
    assert "dry-run" in setup(*args) and target.exists()
    setup("clean-work", "--run-id", "", "--apply", code=1)
    setup("clean-work", "--track", "", "--apply", code=1)
    setup(*args, "--a", code=2)
    setup("clean-work", "--run-id", "../scratch", "--apply", code=1)
    trap = Path("../local/work/C/redirect")
    trap.symlink_to(Path.cwd())
    setup("clean-work", "--apply", code=1)
    assert target.exists()
    trap.unlink()
    nested = target.parent / "sub/.git"
    nested.mkdir(parents=True)
    setup(*args, "--apply", code=1)
    nested.rmdir()
    setup(*args, "--apply")
    assert not target.exists() and other.exists() and scratch.exists()
    assert Path("fixed.txt").read_text() == "fixed"
    files[-1].unlink()
    run(sys.executable, "04_TRACK_C_DEMO/src/01_compute.py", "--run-id", "r3", code=1)
    assert not Path("../local/work/C/r3").exists()


def test_multiple_updates_tags_messages_and_protocol(repo):
    token = "sk" + "-" + "z" * 40
    git("tag", "-a", "v1", "-m", token)
    out = push(update(repo) + update(ZERO, "v1", "refs/tags/v1"))
    assert "redacted" in out and token not in out
    push(update(repo, ZERO))
    push(update(repo, "HEAD^"))
    push("invalid\n", code=2)
    put("ok.txt", "ordinary change")
    save(token)
    out = push(update(repo))
    assert "redacted" in out and token not in out


def test_privacy_and_placeholder(repo):
    path = put("example.txt", "/usr/bin/env python3\n/" + "home/<author>/file")
    git("add", ".")
    index(0)
    for sample in ("/" + "Users/" + "someone", "/" + "home/" + "someone",
                   "C:" + "\\Users\\" + "someone", "AK" + "IA" + "A" * 16,
                   "-----BEGIN " + "PRIVATE KEY-----"):
        put(path, sample)
        git("add", ".")
        out = index()
        assert "redacted" in out and sample not in out

def test_dirty_tree_and_failing_suite(repo):
    put("new.txt", "work in progress")
    assert "clean" in push(update(repo))
    put("test_smoke.py", "def test_fail(): assert False\n")
    save()
    assert "pytest failed" in push(update(repo))


def test_cumulative_new_branch_and_unsafe_config(repo):
    put("new.txt", "ok")
    save()
    assert "pytest passed" in push(update(ZERO), code=0)
    setup("init-local")
    config = Path("../local/config.json")
    data = json.loads(config.read_text())
    data["work_root"] = str(Path.cwd())
    put(config, json.dumps(data))
    setup("doctor", code=1)
    setup("clean-work", "--apply", code=1)
    assert Path("fixed.txt").is_file()
