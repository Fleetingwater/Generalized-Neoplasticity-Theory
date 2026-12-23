#!/usr/bin/env python3
"""Local storage and DRAFT scaffolding. No scientific computation runs here."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GOV = ROOT / "00_GOVERNANCE"
TRACK = re.compile(r"(\d+)_TRACK_([A-Z])_[A-Z][A-Z0-9_]*")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
RULES = """# GNT 本地工作入口
先读 00_GOVERNANCE/REPO_MANAGEMENT_SPEC_v1.0.md。
运行 python3 scripts/repo_setup.py doctor。
仅精简的公开材料进入 Git。
计算缓存只写 ../local/work/，按轨道和运行编号隔离。
私稿与提示词只放 ../local/scratch/。
每个新轨道只维护一份 SPEC.md。
未核验的模板保持 DRAFT，不填写虚构结果。
禁止修改 Track A/B 已封存原件。
蒸馏核验后预览并清理工作缓存。
提交、推送前不得绕过门禁与测试。
禁止 --force 推送或删除 main。
"""
IGNORES = ("**/work/", "**/scratch/", "**/__pycache__/", "**/.pytest_cache/",
           "**/.venv/", ".env", ".env.*", ".DS_Store")
PRIVATE = ("AGENTS.md", "AGENTS.override.md", ".codex/")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def plain(path):
    """Reject redirects, including dangling symlinks in any component."""
    require(not any(p.is_symlink() for p in (path, *path.parents)), "symlink refused")
    return path


def external(path):
    path = plain(path.absolute()).resolve()
    require(path != ROOT and ROOT not in path.parents and path not in ROOT.parents,
            "local storage overlaps the repository")
    for p in (path, *path.parents):
        require(p.name.casefold() != ".git" and not os.path.lexists(p / ".git")
                and not ((p / "HEAD").is_file() and (p / "objects").is_dir()),
                "local storage overlaps a Git repository")
    return path


def layout(base):
    base = external(base)
    require(base != base.parent, "invalid local root")
    work, scratch = external(base / "work"), external(base / "scratch")
    return plain(base / "config.json"), dict(repository_root=str(ROOT),
                                             work_root=str(work), scratch_root=str(scratch))


def read_config():
    result = subprocess.run(["git", "-C", str(ROOT), "config", "--local", "--get",
                             "gnt.localRoot"], text=True, stdout=subprocess.PIPE)
    require(result.returncode in (0, 1), "cannot read Git config")
    config, expected = layout(Path(result.stdout.strip()) if not result.returncode
                              else ROOT.parent / "local")
    require(config.is_file() and json.loads(config.read_text(encoding="utf8")) == expected,
            "missing or inconsistent local/config.json")
    require(all(Path(p).is_dir() for p in expected.values()), "local directory missing")
    return Path(expected["work_root"]), Path(expected["scratch_root"])


def managed(path, entries):
    plain(path)
    start, end = "# BEGIN GNT managed", "# END GNT managed"
    original = path.read_bytes() if path.exists() else b""
    block = ("\n".join([start, *entries, end]) + "\n").encode()
    if start.encode() in original or end.encode() in original:
        require(original.count(start.encode()) == original.count(end.encode()) == 1
                and block in original, "conflicting managed ignore block")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f:
        f.write((b"\n" if original else b"") + block)


def init_local(args):
    config, expected = layout(Path(args.local_root).expanduser())
    agent = plain(ROOT / "AGENTS.md")
    require(not git("ls-files", "--", "AGENTS.md", "AGENTS.override.md", ".codex"),
            "tracked local AI rules")
    if config.exists():
        require(config.is_file() and json.loads(config.read_text(encoding="utf8")) == expected,
                "refusing to replace existing config")
    for key in ("work_root", "scratch_root"):
        Path(expected[key]).mkdir(mode=0o700, parents=True, exist_ok=True)
    if not config.exists():
        write_json(config, expected)
    git("config", "--local", "gnt.localRoot", str(config.parent))
    managed(ROOT / ".gitignore", IGNORES)
    managed(ROOT / git("rev-parse", "--git-path", "info/exclude"), PRIVATE)
    require(git("check-ignore", "AGENTS.md") == "AGENTS.md", "AGENTS.md not excluded")
    if not agent.exists():
        with agent.open("x", encoding="utf8") as f:
            f.write(RULES)
    git("config", "--local", "core.hooksPath", ".githooks")
    print("Local workspace initialized.")


def usage(path):
    """Allocated and apparent bytes, without following symlinks."""
    info = path.lstat()
    disk = getattr(info, "st_blocks", 0) * 512
    size = 0
    if path.is_dir() and not path.is_symlink():
        for child in path.iterdir():
            blocks, length = usage(child)
            disk += blocks
            size += length
    else:
        size = info.st_size
    return disk, size


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def doctor(_):
    work, scratch = read_config()
    require(plain(ROOT / "AGENTS.md").is_file() and not git("ls-files", "--", "AGENTS.md")
            and git("check-ignore", "AGENTS.md") == "AGENTS.md", "AGENTS.md not local-only")
    require(git("config", "--get", "core.hooksPath") == ".githooks", "hooks path inactive")
    for hook in ("pre-commit", "pre-push"):
        path = plain(ROOT / ".githooks" / hook)
        require(path.is_file() and os.access(path, os.X_OK), "missing executable " + hook)
    manifest = GOV / "sealed_artifacts.json"
    name = manifest.relative_to(ROOT).as_posix()
    if git("ls-tree", "HEAD", "--", name):
        require(git("rev-parse", "HEAD:" + name) == git("hash-object", str(manifest)),
                "local seal registry changed")
    entries = json.loads(plain(manifest).read_text(encoding="utf8"))["artifacts"]
    require(isinstance(entries, list), "invalid seal registry")
    for entry in entries:
        p = plain(ROOT / entry["path"])
        require(ROOT in p.resolve().parents and sha(p) == entry["sha256"], "seal mismatch")
    print(f"OK local config, AGENTS.md untracked, hooks active, seals: {len(entries)}")
    for path in (work, scratch):
        disk, size = usage(path)
        print(f"{path.name}: {disk / 1e6:.3f} MB on disk ({size} bytes of files)")
        if max(size, disk) > 100_000_000:
            print("Over 100 MB: preview clean-work for L2. Review scratch manually.")


def valid(value):
    require(NAME.fullmatch(value) and not value.endswith("."), "invalid run or result ID")
    return value


def check_run(path):
    require(path.is_dir() and not path.is_symlink(), "invalid run directory")
    require(not path.is_mount() and not os.path.lexists(path / ".git")
            and not ((path / "HEAD").is_file() and (path / "objects").is_dir()),
            "refusing mounts or nested repositories")
    for p in path.iterdir():
        require(not p.is_symlink() and p.name.casefold() != ".git", "unsafe run content")
        if p.is_dir():
            check_run(p)


def clean_work(args):
    root, _ = read_config()
    if args.track is not None:
        require(re.fullmatch("[A-Z]", args.track), "invalid track ID")
    if args.run_id is not None:
        valid(args.run_id)
    targets = []
    for folder in sorted(root.iterdir()):
        if args.track and folder.name != args.track:
            continue
        if not re.fullmatch("[A-Z]", folder.name):
            continue
        require(not folder.is_symlink() and folder.is_dir() and not folder.is_mount(),
                "unsafe track directory")
        external(folder)
        for path in sorted(folder.iterdir()):
            if args.run_id and path.name != args.run_id:
                continue
            valid(path.name)
            require(external(path).parent.parent == root, "outside work root")
            check_run(path)
            targets.append(path)
    total = 0
    for path in targets:
        size = usage(path)[0]
        total += size
        print(f"{path.relative_to(root)} {size / 1e6:.3f} MB")
        if args.apply:
            require(external(path).parent.parent == root, "outside work root")
            check_run(path)
            shutil.rmtree(path)
    print("removed" if args.apply else "dry-run", len(targets), f"runs, {total / 1e6:.3f} MB")


def write_json(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


def draft(track, distill):
    parser = argparse.ArgumentParser()
    if distill:
        parser.add_argument("--source-run-id", required=True)
        parser.add_argument("--result-id", required=True)
    else:
        parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    match = TRACK.fullmatch(track.name)
    require(match and track.parent == ROOT, "invalid track location")
    work, _ = read_config()
    run = external(work / match[2] / valid(args.source_run_id if distill else args.run_id))
    require(run.parent.parent == work, "outside work root")
    def hashes(folder):
        return {p.relative_to(folder).as_posix(): sha(plain(p))
                for p in sorted(folder.rglob("*")) if p.is_file()}

    if not distill:
        metadata = dict(status="DRAFT", run_id=run.name,
                        source_commit=git("rev-parse", "--verify", "HEAD"),
                        config_sha256=hashes(plain(track / "configs")))
        run.mkdir(parents=True, exist_ok=False)
        write_json(run / "run.json", metadata)
        return
    check_run(run)
    meta = json.loads((run / "run.json").read_text(encoding="utf8"))
    require(meta["run_id"] == run.name, "wrong run metadata")
    result = plain(track / "results") / valid(args.result_id)
    record = dict(schema_version="1.0", status="DRAFT", source_commit=meta["source_commit"],
                  source_run_id=run.name, result_id=result.name,
                  config_sha256=meta["config_sha256"], input_sha256=hashes(run),
                  sample_flow={"identity": "input = included + excluded",
                               "input": None, "included": None, "excluded": None},
                  reproduction_mode="DRAFT")
    result.mkdir(exist_ok=False)
    (result / "SUMMARY.md").write_text("# DRAFT\n\nNo results reported.\n", encoding="utf8")
    (result / "key_metrics.csv").write_text("metric,value,unit\n", encoding="utf8")
    record["output_sha256"] = hashes(result)
    write_json(result / "repro_manifest.json", record)


def new_track(args):
    require(re.fullmatch("[A-Z]", args.id) and re.fullmatch("[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*",
                                                           args.slug), "invalid ID or slug")
    tracks = [m for p in ROOT.iterdir() if (m := TRACK.fullmatch(p.name))]
    require(not any(m[2] == args.id for m in tracks), "duplicate track ID")
    n = 1 + max((int(m[1]) for m in tracks), default=0)
    track = ROOT / f"{n:02d}_TRACK_{args.id}_{args.slug}"
    track.mkdir(exist_ok=False)
    for folder in ("configs", "src", "results", "tests"):
        (track / folder).mkdir()
    files = {"README.md": f"# Track {args.id} · DRAFT\n\n[Design](SPEC.md) · [Sources](SOURCES.md)\n",
             "SPEC.md": "# DRAFT\n\n## Question\n\n## Controls\n\n## Stopping rules\n",
             "SOURCES.md": "# DRAFT\n\nNo registered inputs.\n",
             "configs/default.json": '{"status":"DRAFT"}\n',
             "tests/__init__.py": "",
             "results/SUMMARY.md": "# DRAFT\n\nNo results reported.\n"}
    for name in ("01_compute", "02_distill"):
        files["src/" + name + ".py"] = f'''"""DRAFT. No measurements or synthetic results."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
track = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(track.parent / "scripts"))
from repo_setup import draft

if __name__ == "__main__":
    draft(track, distill={name == "02_distill"})
'''
    for name, text in files.items():
        (track / name).write_text(text, encoding="utf8")
    print(track.name, "DRAFT")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    init = sub.add_parser("init-local")
    init.add_argument("--local-root", default=str(ROOT.parent / "local"))
    init.set_defaults(action=init_local)
    sub.add_parser("doctor").set_defaults(action=doctor)
    new = sub.add_parser("new-track")
    new.add_argument("--id", required=True)
    new.add_argument("--slug", required=True)
    new.set_defaults(action=new_track)
    clean = sub.add_parser("clean-work", allow_abbrev=False)
    clean.add_argument("--track")
    clean.add_argument("--run-id")
    clean.add_argument("--apply", action="store_true")
    clean.set_defaults(action=clean_work)
    args = parser.parse_args()
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == ROOT, "wrong repository")
    args.action(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
