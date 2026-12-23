#!/usr/bin/env python3
"""Check Git object snapshots. Exit 1 for violations, 2 for incomplete checks."""
import argparse
from functools import lru_cache
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import subprocess
import sys
from urllib.parse import unquote

BASE = "00_GOVERNANCE/legacy_baseline.json"
SEAL = "00_GOVERNANCE/sealed_artifacts.json"
LIMIT = 2 * 1024 * 1024
CODE = {".py", ".sh", ".r", ".jl", ".c", ".cpp", ".h", ".rs", ".js", ".ts"}
TRACK = re.compile(r"\d+_TRACK_[A-Z]_[A-Z0-9_]+")
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
PRIVATE = re.compile(
    rb"(?i)(?:(?<![.a-z0-9_-])/(?:Users|home)/|[a-z]:[\\/]+Users[\\/]+)(?!<|\$|\{|\[)[^/\\\s'\"<>]+"
    rb"|gh[pousr]_[a-z0-9_]{20,}|github_pat_[a-z0-9_]{20,}|sk-[a-z0-9_-]{20,}"
    rb"|(?:AKIA|ASIA)[A-Z0-9]{16}|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
    rb"|aws_secret_access_key\s*[=:]\s*['\"]?[a-z0-9/+=]{32,}"
)
DENY = {"work", "scratch", "raw", "ticks", ".codex", ".git", ".env", "agents.md",
        "agents.override.md", ".venv", "__pycache__", ".pytest_cache", ".ds_store"}


class Violation(Exception):
    pass


def reject(reason, path=""):
    # Never print an offending line, message, remote URL or sensitive filename.
    if path and not PRIVATE.search(os.fsencode(path)):
        reason += " in " + ascii(path)
    raise Violation(reason)


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args],
                                   stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)


def lines(*args):
    return git(*args).decode("ascii").splitlines()


@lru_cache(maxsize=32)
def snapshot(rev):
    files = {}
    for row in git("ls-tree", "-r", "-z", "--full-tree", rev).split(b"\0"):
        if row:
            header, path = row.split(b"\t", 1)
            mode, kind, oid = header.decode("ascii").split()
            if kind != "blob":
                reject("unsupported Git entry")
            files[os.fsdecode(path)] = (mode, oid)
    return files


@lru_cache(maxsize=64)
def blob(oid):
    return git("cat-file", "blob", oid)


def secret(data, context):
    if PRIVATE.search(data):
        reject("private path or credential [redacted]", context)


def forbidden(path):
    for part in path.casefold().split("/"):
        if (part in DENY or part.startswith(".env.") or
                re.fullmatch(r"gpt_.*_packet\.md", part)):
            reject("forbidden path", path)


def resolve(tree, dirs, base, target):
    """Resolve components using Git symlinks only, including chained redirects."""
    stack = base.split("/")[:-1]
    pending = target.split("/")[::-1]
    hops = 0
    while pending:
        item = pending.pop()
        if item in ("", "."):
            continue
        if item == "..":
            if not stack:
                return False
            stack.pop()
            continue
        stack.append(item)
        name = "/".join(stack)
        mode, oid = tree.get(name, (None, None))
        if mode == "120000":
            hops += 1
            link = os.fsdecode(blob(oid)).replace("\\", "/")
            if hops > 40 or link.startswith("/") or re.match(r"^[A-Za-z]:", link):
                return False
            stack.pop()
            pending.extend(link.split("/")[::-1])
        elif name not in dirs and (pending or name not in tree):
            return False
    return True


LINK = re.compile(r"(?:!?\[[^\]\n]*\]\(\s*|^\s{0,3}\[[^\]]+\]:\s*)(?:<([^>]+)>|([^\s()]+(?:\([^()]*\)[^\s()]*)*))")


def markdown(text, path, tree, dirs):
    fence = ""
    for line in text.splitlines():
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = ""
            continue
        start = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if start:
            fence = start[1]
            continue
        if line.startswith(("    ", "\t")):
            continue
        for match in LINK.finditer(re.sub(r"(\x60+).*?\1", "", line)):
            href = (match[1] or match[2]).strip()
            if re.match(r"(?i)^(?:https?://|ftp://|mailto:|//|#)", href):
                continue
            dest = unquote(re.split("[?#]", href)[0]).replace("\\", "/")
            if dest and not resolve(tree, dirs, "" if dest.startswith("/") else path, dest):
                reject("untracked or broken Markdown link", path)


def registry(anchor, key, field):
    mode, oid = anchor[key]
    doc = json.loads(blob(oid))
    if mode != "100644" or not isinstance(doc, dict) or not isinstance(doc[field], list):
        raise ValueError()
    return doc


class Policy:
    def __init__(self, anchor):
        # Pin both documents to their introduction, never to an incoming edit.
        self.docs = snapshot(anchor)
        base = registry(self.docs, BASE, "exceptions")
        self.baseline = base["baseline_commit"]
        if not OID.fullmatch(self.baseline):
            raise ValueError()
        initial = snapshot(self.baseline)
        self.old = set()
        for row in base["exceptions"]:
            p, oid = row["path"], row["blob_oid"]
            if not row["reason"] or initial[p][1] != oid or not TRACK.fullmatch(p.split("/")[0]):
                raise ValueError()
            self.old.add((p, oid))
        self.seals = {}
        for row in registry(self.docs, SEAL, "artifacts")["artifacts"]:
            p, value = row["path"], row["sha256"]
            if p in self.seals or not row["basis"] or not re.fullmatch("[0-9a-f]{64}", value):
                raise ValueError()
            self.seals[p] = value
        self.initial = {oid for _, oid in initial.values()}
        self.sizes = {}
        self.added = set()
        self.scanned = set()

    def check(self, tree, previous, historical=False):
        for name in (BASE, SEAL):
            if tree.get(name) != self.docs[name] and not (historical and name not in tree):
                reject("policy registry changed", name)
        for name, value in self.seals.items():
            mode, oid = tree.get(name, (None, None))
            if mode != "100644" or hashlib.sha256(blob(oid)).hexdigest() != value:
                reject("sealed artifact changed", name)
        unseen = {oid for _, oid in tree.values()} - self.sizes.keys()
        if unseen:
            sizes = subprocess.check_output(
                ["git", "--no-replace-objects", "cat-file", "--batch-check=%(objectname) %(objectsize)"],
                input="".join(x + "\n" for x in unseen).encode(), stderr=subprocess.DEVNULL)
            for line in sizes.decode().splitlines():
                oid, size = line.split()
                self.sizes[oid] = int(size)
        dirs = {str(p) for path in tree for p in PurePosixPath(path).parents}
        totals = {}
        previous_oids = {oid for _, oid in previous.values()}
        for path, (mode, oid) in tree.items():
            forbidden(path)
            secret(os.fsencode(path), "")
            p = PurePosixPath(path)
            track = p.parts[0]
            legacy = (path, oid) in self.old
            size = self.sizes[oid]
            if not legacy:
                if p.suffix.lower() not in CODE and size > 200 * 1024:
                    reject("artifact exceeds 200 KiB", path)
                if TRACK.fullmatch(track):
                    if ("outputs" in p.parts or "scripts" in p.parts or
                            re.search(r"(?i)(?:^|[_/.-])v\d+\.\d+", path) or
                            (p.parent == PurePosixPath(track) and p.suffix.lower() == ".md"
                             and p.name not in {"SPEC.md", "SOURCES.md", "README.md"})):
                        reject("legacy layout or versioned name", path)
                    totals[track] = totals.get(track, 0) + size
                    if totals[track] > LIMIT:
                        reject("track exceeds 2 MiB", track)
                if oid not in previous_oids and oid not in self.initial:
                    self.added.add(oid)
        if sum(self.sizes[x] for x in self.added) > LIMIT:
            reject("new blobs exceed 2 MiB")
        for path, (mode, oid) in tree.items():
            if oid not in self.scanned and oid not in previous_oids:
                secret(blob(oid), path)
                self.scanned.add(oid)
            if mode == "120000":
                if not resolve(tree, dirs, path, PurePosixPath(path).name):
                    reject("unsafe or broken symlink", path)
            elif path.lower().endswith(".md"):
                markdown(blob(oid).decode("utf8"), path, tree, dirs)


def ancestor(old, new):
    code = subprocess.run(["git", "--no-replace-objects", "merge-base", "--is-ancestor", old, new],
                          stderr=subprocess.DEVNULL).returncode
    if code not in (0, 1):
        raise ValueError()
    return code == 0


def peel(oid):
    while True:
        kind = lines("cat-file", "-t", oid)[0]
        if kind == "commit":
            return oid
        if kind != "tag":
            reject("ref must point to a commit")
        tag = git("cat-file", "tag", oid)
        secret(tag.partition(b"\n\n")[2], "tag message")
        oid = tag.splitlines()[0].split()[1].decode("ascii")


def push(policy, updates):
    checked = set()
    for line in updates:
        local, new, remote, old = line.split()
        if not (OID.fullmatch(new) and OID.fullmatch(old) and remote.startswith("refs/")):
            raise ValueError()
        if not int(new, 16):
            if remote == "refs/heads/main":
                reject("main deletion")
            continue
        secret(os.fsencode(remote), "")
        tip = peel(new)
        revisions = [tip]
        if int(old, 16):
            if old != new and (remote.startswith("refs/tags/") or not ancestor(old, tip)):
                reject("non-fast-forward update")
            revisions.append("^" + old)
        commits = lines("rev-list", "--topo-order", "--reverse", *revisions)
        for commit in commits or [tip]:
            if commit in checked and commit != tip:
                continue
            obj = git("cat-file", "commit", commit)
            headers, _, message = obj.partition(b"\n\n")
            secret(message, "commit message")
            parents = [r[7:].decode("ascii") for r in headers.splitlines() if r.startswith(b"parent ")]
            tree = snapshot(commit)
            historical = (commit != tip and SEAL not in tree and
                          ancestor(commit, policy.baseline))
            policy.check(tree, snapshot(parents[0]) if parents else {}, historical)
            checked.add(commit)
    if not checked:
        return
    if git("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        reject("pytest needs a clean working tree")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k not in ("B1_AUDIT_LOG", "PYTEST_ADDOPTS")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=env)
    if result.returncode:
        if result.returncode == 1 and b"No module named pytest" not in result.stdout:
            reject("pytest failed; inspect locally")
        raise ValueError()
    if git("status", "--porcelain=v1", "-z", "--untracked-files=all"):
        reject("working tree changed during pytest")
    print(f"policy: {len(checked)} commit(s), pytest passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["index", "push"], required=True)
    parser.add_argument("--remote-name")
    parser.add_argument("--remote-url")
    args = parser.parse_args()
    if lines("rev-parse", "--is-shallow-repository") != ["false"]:
        raise ValueError()
    root = git("rev-parse", "--show-toplevel").decode().strip()
    os.chdir(root)
    head = git("rev-parse", "--verify", "--quiet", "HEAD").strip().decode()
    history = lines("rev-list", "--reverse", head, "--", SEAL)
    if args.mode == "index":
        index = lines("write-tree")[0]
        Policy(history[0] if history else index).check(snapshot(index), snapshot(head))
    else:
        if not args.remote_name or not args.remote_url or not history:
            raise ValueError()
        push(Policy(history[0]), sys.stdin)


if __name__ == "__main__":
    try:
        main()
    except Violation as error:
        sys.exit("policy: " + str(error))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        print("policy: incomplete check; verify Git history, registries and test environment",
              file=sys.stderr)
        sys.exit(2)
