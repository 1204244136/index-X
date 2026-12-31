"""Exception-safe filesystem writes; no publication or EPUB policy."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".extract-write-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _cleanup(path: Path) -> None:
    try:
        shutil.rmtree(path)
    except OSError as exc:
        # Cleanup failure must not turn an already committed operation into failure.
        print(f"Transaction cleanup retained {path}: {exc}", file=sys.stderr)


def validate_output_targets(targets):
    """Reject linked, repeated or nested output targets before touching any of them."""
    resolved = set()
    for item in targets:
        target = Path(item)
        path = target.resolve()
        if target.is_symlink() or (hasattr(target, "is_junction") and target.is_junction()):
            raise OSError(f"Transaction target must not be a link: {target}")
        if not target.name or target.name == ".." or path == Path(path.anchor):
            raise ValueError(f"Invalid output target: {target}")
        for other in resolved:
            if path.is_relative_to(other) or other.is_relative_to(path):
                raise ValueError(f"Overlapping output targets: {path} / {other}")
        resolved.add(path)


@contextmanager
def staged_outputs(targets):
    """Build complete files or trees beside their destinations, then install the batch.

    Each yielded path has the final basename and does not yet exist. A failed
    install restores previous outputs. Like rollback_paths, callers own locking.
    """
    targets = [Path(target) for target in targets]
    validate_output_targets(targets)
    workspaces = {}
    staged = {}
    changed = []
    retained = set()
    try:
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            workspace = Path(tempfile.mkdtemp(prefix=".extract-transaction-", dir=target.parent))
            workspaces[target] = workspace
            (workspace / "new").mkdir()
            staged[target] = workspace / "new" / target.name
        yield staged
        for target, source in staged.items():
            if not (source.is_file() or source.is_dir()):
                raise OSError(f"Missing staged output: {source}")
            if target.exists() and target.is_dir() != source.is_dir():
                raise ValueError(f"Output type differs from existing destination: {target}")

        if len(targets) == 1 and staged[targets[0]].is_file():
            os.replace(staged[targets[0]], targets[0])
            return
        for target, source in staged.items():
            old = workspaces[target] / "original"
            was_dir = target.is_dir()
            if was_dir:
                os.replace(target, old)
                changed.append(target)
            elif target.exists():
                # Keep the file visible until os.replace; large EPUBs need no
                # second copy on filesystems that support hard links.
                try:
                    os.link(target, old)
                except OSError:
                    shutil.copy2(target, old)
            os.replace(source, target)
            if not was_dir:
                changed.append(target)
    except BaseException as exc:
        for target in reversed(changed):
            workspace = workspaces[target]
            try:
                if target.exists():
                    os.replace(target, staged[target])
                if (workspace / "original").exists():
                    os.replace(workspace / "original", target)
            except OSError:
                retained.add(workspace)
        if retained:
            raise OSError(f"Rollback incomplete; recovery directories: {sorted(retained)}") from exc
        raise
    finally:
        for workspace in workspaces.values():
            if workspace not in retained:
                _cleanup(workspace)


@contextmanager
def rollback_paths(paths):
    """Snapshot explicit, non-overlapping targets; restore bytes and metadata.

    Backups live beside targets (same filesystem). On rollback failure, keep
    recovery copies and report their paths. This is not a crash-safe journal
    or a lock against concurrent writers.
    """
    targets = list(dict.fromkeys(Path(p).absolute() for p in paths))
    resolved_targets: list[Path] = []
    for path in targets:
        if path.is_symlink():
            raise OSError(f"Transaction target must not be a symlink: {path}")
        resolved = path.resolve()
        if any(resolved.is_relative_to(other) or other.is_relative_to(resolved)
               for other in resolved_targets):
            raise OSError(f"Overlapping transaction targets: {path}")
        resolved_targets.append(resolved)
    snapshots = []
    try:
        for path in targets:
            path.parent.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix=".extract-transaction-", dir=path.parent))
            snapshots.append((path, directory))
            backup = directory / "original"
            if path.is_dir():
                shutil.copytree(path, backup, symlinks=True)
            elif path.exists():
                shutil.copy2(path, backup)
    except BaseException:
        for _, directory in snapshots:
            _cleanup(directory)
        raise

    try:
        yield
    except BaseException as original_error:
        failures = []
        for path, directory in reversed(snapshots):
            backup, displaced = directory / "original", directory / "failed"
            try:
                if path.exists():
                    os.replace(path, displaced)
                if backup.exists():
                    os.replace(backup, path)
            except OSError as exc:
                # Retain the old version even if the filesystem refuses recovery.
                failures.append(f"{path}: {exc}; recovery={directory}")
                if displaced.exists() and not path.exists():
                    try:
                        os.replace(displaced, path)
                    except OSError:
                        pass
            else:
                _cleanup(directory)
        if failures:
            raise OSError("Rollback incomplete: " + "; ".join(failures)) from original_error
        raise
    else:
        for _, directory in snapshots:
            _cleanup(directory)
