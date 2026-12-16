import os
import stat
import subprocess
from pathlib import PurePosixPath
from types import SimpleNamespace

from .scan import EXCLUDED, SOURCE_SUFFIXES


def resolve_commit(run, cwd, ref):
    return run(cwd, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}",
               failure=f"Cannot resolve {ref!r} to an available Git commit.").decode("ascii").strip()


class GitError(Exception):
    pass


def run_git(cwd, *args, failure=None, data=None):
    # Read the named object, even when the local repository defines replacement refs.
    env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    result = subprocess.run(["git", "--no-replace-objects", *args], env=env,
                            cwd=cwd, input=data, capture_output=True, timeout=120)
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(" ".join(filter(None, (failure or f"Git {args[0]} failed.", detail))))
    return result.stdout


MODES = {b"040000": stat.S_IFDIR, b"100644": stat.S_IFREG, b"100755": stat.S_IFREG,
         b"120000": stat.S_IFLNK, b"160000": stat.S_IFLNK}


class CommitTree:
    def __init__(self, repository, commit, project, *, read_sources=True, blob_cache=None):
        self.entries = {PurePosixPath(): (b"040000", b"")}
        self.children = {}
        self.blobs = {}
        args = ["--literal-pathspecs", "ls-tree", "-r", "-t", "-z", "--full-tree", commit]
        if project.parts:
            args.extend(("--", project.as_posix()))
        for line in run_git(repository, *args).split(b"\0"):
            if not line:
                continue
            metadata, name = line.split(b"\t", 1)
            mode, _, oid = metadata.split()
            path = PurePosixPath(name.decode("utf-8", errors="surrogateescape"))
            if mode not in MODES:
                raise GitError(f"Unsupported Git file mode for {path.as_posix()!r}.")
            self.entries[path] = mode, oid
            self.children.setdefault(path.parent, []).append(path)
            for parent in path.parents:
                self.entries.setdefault(parent, (b"040000", b""))

        self.sources = {
            path.relative_to(project).as_posix(): oid
            for path, (mode, oid) in self.entries.items()
            if MODES[mode] == stat.S_IFREG and path.is_relative_to(project)
            and (path == project / "project.godot" or path.suffix.lower() in SOURCE_SUFFIXES
                 or (path.name == "plugin.cfg" and path.relative_to(project).parts[0] == "addons"))
            and not any(part.casefold() in EXCLUDED for part in path.relative_to(project).parts[:-1])
        }
        sidecars = {
            oid for path, (mode, oid) in self.entries.items()
            if MODES[mode] == stat.S_IFREG and path.is_relative_to(project) and path.name.endswith(".uid")
            and not any(part.casefold() in EXCLUDED for part in path.relative_to(project).parts[:-1])
        }
        ids = sorted(set(self.sources.values()) | sidecars)
        self.read_error = None
        if read_sources and ids:
            try:
                if blob_cache is None:
                    self.read_blobs(repository, ids)
                else:
                    self.blobs.update((oid, blob_cache[oid]) for oid in ids if oid in blob_cache)
                    remaining = [oid for oid in ids if oid not in self.blobs]
                    if remaining:
                        self.read_blobs(repository, remaining)
                    blob_cache.update(self.blobs)
            except (GitError, OSError, subprocess.TimeoutExpired) as error:
                self.read_error = str(error)

    def read_blobs(self, repository, ids):
        output = run_git(repository, "cat-file", "--batch", data=b"\n".join(ids) + b"\n")
        offset = 0
        for oid in ids:
            end = output.find(b"\n", offset)
            fields = output[offset:end].split()
            if end < 0 or not fields or fields[0] != oid:
                raise GitError("Invalid response while reading Git blobs.")
            offset = end + 1
            if fields[1:] == [b"missing"]:
                continue
            if len(fields) != 3 or fields[1] != b"blob" or not fields[2].isdigit():
                raise GitError("Expected a Git blob for a project source file.")
            end = offset + int(fields[2])
            if output[end:end + 1] != b"\n":
                raise GitError("Truncated Git blob while reading a project source file.")
            self.blobs[oid] = output[offset:end]
            offset = end + 1


class TreePath:
    """Provide the scanner's path operations directly from Git modes and blobs."""

    def __init__(self, tree, path):
        self.tree = tree
        self.path = path

    @property
    def name(self):
        return self.path.name

    @property
    def suffix(self):
        return self.path.suffix

    @property
    def parent(self):
        return TreePath(self.tree, self.path.parent)

    @property
    def parents(self):
        return (TreePath(self.tree, parent) for parent in self.path.parents)

    def __truediv__(self, name):
        return TreePath(self.tree, self.path / name)

    def __eq__(self, other):
        return isinstance(other, TreePath) and self.tree is other.tree and self.path == other.path

    def __lt__(self, other):
        return self.path < other.path

    def relative_to(self, root):
        return self.path.relative_to(root.path)

    def iterdir(self):
        return (TreePath(self.tree, path) for path in self.tree.children.get(self.path, ()))

    def lstat(self):
        entry = self.tree.entries.get(self.path)
        if entry is None:
            raise FileNotFoundError(2, "Path is absent from the Git tree.", self.path.as_posix())
        return SimpleNamespace(st_mode=MODES[entry[0]], st_gitlink=entry[0] == b"160000")

    def is_dir(self):
        return stat.S_ISDIR(self.lstat().st_mode)

    def read_bytes(self):
        oid = self.tree.entries[self.path][1]
        if oid not in self.tree.blobs:
            raise OSError(5, "Git blob is unavailable.", self.path.as_posix())
        return self.tree.blobs[oid]
