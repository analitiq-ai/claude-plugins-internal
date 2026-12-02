"""A spec kept outside the repo under review: a spec folder in a git repo of its own on this computer, for a repo
that cannot hold the spec (one the user may not commit `specs/` to). The user binds a PR to that folder at one commit
by typing `bind-spec owner/repo#N <spec folder>[@<commit>]`; the model never names it. Every round of the PR then
grades the change against that commit's spec.md, read from a copy in the state folder, so nothing is written to the
PR's repo and a later edit in the spec repo changes nothing until the user binds again.

A binding is a dict: `repo`, the spec repo's top folder; `folder`, the spec folder in it; `commit`; `blob`, the blob
id of its spec.md there; and, once bound, `at` and `by`. Reads git; writes only the copy."""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from pathlib import Path, PurePosixPath

import ledger
import specbinding
import worktree

COMMAND = "bind-spec"
USAGE = f"{COMMAND} owner/repo#N <spec folder>[@<commit>]"
# A round that has not ended: its reviewers were told the spec it opened with, and its assessor reads the same one.
UNFINISHED = ("collecting", "awaiting_assessment")
_FILE_MODES = ("100644", "100755")


def describe(binding: dict) -> str:
    return f"{binding['folder']} in {binding['repo']} at commit {binding['commit'][:12]}"


def as_spec(binding: dict) -> specbinding.External:
    return specbinding.External(binding["repo"], binding["folder"], binding["commit"], str(copy_path(binding)))


def resolve(word: str, cwd: str) -> dict:
    """The binding `word`, `<spec folder>[@<commit>]`, means: the folder a path from `cwd` (or `~`) names, in the git
    repo that holds it, at the commit (HEAD when none is named). ValueError saying why when it means none; RuntimeError,
    in git's words, when git cannot read spec.md there."""
    path, rev = _split(word, cwd)
    if not path or not rev:
        raise ValueError(f"`{word}` names no spec folder and commit. Type {USAGE}")
    target = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    near = target
    while not os.path.isdir(near):
        near = os.path.dirname(near)
    top = worktree.git(near, "rev-parse", "--show-toplevel", check=False)
    if not top:
        raise ValueError(f"{target} is in no git repository, and a spec kept outside the repo is bound at a commit")
    top = os.path.realpath(top)
    relative = PurePosixPath(Path(os.path.relpath(target, top)).as_posix())
    if relative.parts[:1] in ((), ("..",), (".",)):
        raise ValueError(f"{target} is not a spec folder inside {top}")
    folder = relative.as_posix()
    problem = specbinding.shape_problem(folder)
    if problem:
        raise ValueError(problem)
    commit = worktree.git(top, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}", check=False)
    if not commit:
        raise ValueError(f"`{rev}` is no commit of {top}")
    blob = worktree.nonempty_blob(top, commit, f"{folder}/spec.md")
    if blob is None:
        raise ValueError(f"{folder}/spec.md is missing or empty at commit {commit[:12]} of {top}. Commit it there, "
                         "then bind")
    return {"repo": top, "folder": folder, "commit": commit, "blob": blob}


def _split(word: str, cwd: str) -> tuple[str, str]:
    """(folder, commit) of `word`: the whole word at HEAD when it names a folder on disk, else what comes before the
    first `@` whose left side does, else what comes before the last `@`. A folder holding `@` needs no commit, and a
    commit holding one (`HEAD@{1}`) is read whole."""
    def on_disk(path: str) -> bool:
        return bool(path) and os.path.isdir(os.path.join(cwd, os.path.expanduser(path)))
    if "@" not in word or on_disk(word):
        return word, "HEAD"
    at = next((i for i, c in enumerate(word) if c == "@" and on_disk(word[:i])), None)
    if at is not None:
        return word[:at], word[at + 1:]
    path, rev = word.rsplit("@", 1)
    return path, rev


def differs_on_disk(binding: dict) -> bool:
    """Whether the spec folder as the spec repo's checkout has it differs from the bound commit."""
    return bool(worktree.git(binding["repo"], "diff", "--name-only", binding["commit"], "--", binding["folder"],
                             check=False))


def unfinished(state: dict) -> dict | None:
    """The PR's round that has not ended; None when every round has."""
    rnd = state["rounds"][-1] if state["rounds"] else None
    return rnd if rnd is not None and rnd["status"] in UNFINISHED else None


def adopt(state: dict, binding: dict) -> None:
    """Puts the user's binding in the PR's ledger. A new one replaces what bound the PR before: the spec folder in
    the repo a launch named, and the hold its changed spec.md put on the PR, which grades nothing now."""
    if state.get("external_spec") == binding:
        return
    for key in ("spec", "spec_blob", "spec_held"):
        state.pop(key, None)
    state["external_spec"] = binding


def copy_path(binding: dict) -> Path:
    """Where the copy of the bound folder is kept: one per commit and folder, whichever PR and spec repo bound it."""
    folder = hashlib.sha256(binding["folder"].encode()).hexdigest()[:12]
    return ledger.state_root() / "specs" / f"{binding['commit']}-{folder}"


def _holds(path: Path, blob: str) -> bool:
    """Whether the file at `path` holds the text whose git blob id is `blob`."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    algorithm = "sha1" if len(blob) == 40 else "sha256"
    return hashlib.new(algorithm, b"blob %d\0" % len(data) + data).hexdigest() == blob


def ensure_copy(binding: dict) -> Path:
    """The copy of the bound folder reviewers read, made again from the spec repo when it is missing or its spec.md
    is not the bound text. RuntimeError saying why and what to do when it cannot be made."""
    dest = copy_path(binding)
    if _holds(dest / "spec.md", binding["blob"]):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(tempfile.mkdtemp(prefix=".partial-", dir=dest.parent))
    try:
        try:
            _write(binding, partial)
        except RuntimeError as exc:
            raise RuntimeError(f"The copy of the spec this PR is bound to, {describe(binding)}, is missing, and it "
                               f"could not be made again from there: {exc}. Next step: stop and ask the user to "
                               f"restore that repo, or to bind the PR again with {USAGE}.") from exc
        if _holds(dest / "spec.md", binding["blob"]):
            return dest  # another hook made it meanwhile
        shutil.rmtree(dest, ignore_errors=True)
        try:
            os.rename(partial, dest)
        except OSError as exc:
            # Another hook made it first.
            if not _holds(dest / "spec.md", binding["blob"]):
                raise RuntimeError(f"The copy of the spec this PR is bound to, {describe(binding)}, could not be put "
                                   f"in {dest}: {exc}") from exc
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    return dest


def _write(binding: dict, into: Path) -> None:
    """Writes every file of the bound folder at the bound commit into `into`; links and submodules are left out."""
    repo, folder = binding["repo"], binding["folder"]
    listing = worktree.git(repo, "ls-tree", "-r", "-z", binding["commit"], "--", f"{folder}/")
    for entry in filter(None, listing.split("\0")):
        meta, _, path = entry.partition("\t")
        mode, kind, blob = meta.split()
        if kind != "blob" or mode not in _FILE_MODES:
            continue
        out = into / PurePosixPath(path).relative_to(folder)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(worktree.blob_bytes(repo, blob))
    if not _holds(into / "spec.md", binding["blob"]):
        raise RuntimeError(f"its spec.md is not blob {binding['blob']} at that commit")
