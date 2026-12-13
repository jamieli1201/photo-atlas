"""Plan from reviewed IDs only. Stage and verify the entire batch before committing."""

from contextlib import closing, ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
from uuid import uuid4

from . import library, metadata, writer
from .jobs import progress


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular(path):
    if (path.resolve() != path or path.is_symlink() or not path.is_file()
            or getattr(path, "is_junction", lambda: False)()):
        raise ValueError(f"Cannot safely open {path.name}. Check for links or missing files.")
    return path.stat()


def checked(path, expected):
    regular(path)
    if digest(path) != expected:
        raise ValueError(f"{path.name} has changed. No further files were replaced.")


def record(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        tmp = Path(temp) / "log"
        with tmp.open("x", encoding="utf8") as out:
            tmp.chmod(0o600)
            json.dump(data, out, ensure_ascii=False, allow_nan=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)


def roots(folders):
    unique = list(dict.fromkeys(Path(p) for p in folders))
    result = [p for p in unique if not any(q in p.parents for q in unique)]
    for p in result:
        if (not p.is_absolute() or not p.name or p.resolve() != p
                or any(q.suffix.lower() == ".photoslibrary" for q in (p, *p.parents))):
            raise ValueError("Choose a regular trip folder outside Apple Photos.")
    return result


def plan(root, sources, *, clock=True, estimates=False):
    state = library.review(root)
    with closing(library.connect(root)) as db:
        records = {r["id"]: r for r in db.execute("SELECT id,path,lat,lon FROM media")}
    entries = []
    for item in state["items"]:
        row = records[item["id"]]
        # Only files from the last native selection. Apple Photos and previous
        # trips can provide evidence, never additional write targets.
        original = sources["files"].get(row["path"])
        if not original or item["lat"] is None:
            continue
        level = item["confidence"]
        if level not in ("Verified", "High") and not estimates:
            continue
        pos = [item["lat"], item["lon"]]
        if pos == [row["lat"], row["lon"]]:
            pos = None
        time = item["taken"] if clock and item["taken"] != item["recorded"] else None
        if pos or time:
            entries.append(dict(path=original["path"], sha=original["sha"], position=pos,
                                radius=None if level == "Verified" else item["radius"] or 1,
                                time=time, zone=item["offset"], level=level))
    return dict(entries=entries, folders=sources["folders"], revision=state["revision"])


def sibling(folder):
    return folder.with_name(folder.name + " (with locations)")


def copy_tree(src, dst):
    # Never follow a link into another shoot, cloud archive or application folder.
    for p in src.iterdir():
        progress()
        target = dst / p.name
        if p.is_symlink() or p.resolve() != p or getattr(p, "is_junction", lambda: False)():
            raise ValueError(f"Cannot copy a linked item: {p.name}.")
        if p.is_dir():
            target.mkdir()
            copy_tree(p, target)
        else:
            regular(p)
            shutil.copy2(p, target)
            checked(target, digest(p))


def log_path(store):
    return store / "last-save.json"


def last(store):
    path = log_path(store)
    if path.is_file():
        return json.loads(path.read_text("utf8"))


def discard_backup(store, info):
    if info and info.get("batch"):
        batch = info["batch"]
        if len(batch) == 32 and all(c in "0123456789abcdef" for c in batch):
            path = store / batch
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)


def verify_batch(rows, field):
    for row in rows:
        checked(Path(row["target"]), row[field])


def restore(rows, *, interruptible=True, recover_missing=False):
    """Validate every target first. Also safe to retry after a partial restore."""
    with ExitStack() as stack:
        ready = []
        for i, row in enumerate(rows):
            if interruptible:
                progress("Checking saved files", i, len(rows))
            path = Path(row["target"])
            if (recover_missing and not path.exists() and not path.is_symlink()
                    and path.parent.resolve() == path.parent and path.parent.is_dir()):
                current = None
            else:
                regular(path)
                current = digest(path)
            if current == row["sha"]:
                continue
            if current is not None and current != row["saved"]:
                raise ValueError(f"{path.name} has changed since saving. Undo stopped to protect your edits.")
            source = Path(row["backup"])
            checked(source, row["sha"])
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=path.parent)))
            staged = temp / path.name
            shutil.copy2(source, staged)
            checked(staged, row["sha"])
            ready.append((path, staged, current))
        if interruptible:
            progress("Restoring original tags", len(rows), len(rows))
        for path, staged, current in ready:
            if current is None:
                # Exclusive creation, so recovery never replaces a later edit.
                if os.name == "nt":
                    staged.rename(path)  # Windows refuses an existing target.
                else:
                    os.link(staged, path)
            else:
                checked(path, current)
                os.replace(staged, path)
        verify_batch(rows, "sha")


def undo(store):
    info = last(store)
    if not info or info.get("undone"):
        raise ValueError("There is no save to undo.")
    restore(info["files"], recover_missing=not info["copy"])
    info["undone"] = True
    record(log_path(store), info)
    discard_backup(store, info)
    return info


def save(plan, store, *, copy):
    folders = roots(plan["folders"])
    if not folders or (not copy and not plan["entries"]):
        raise ValueError("No files need changes with these settings.")
    for p in folders:
        if not p.is_dir() or store.is_relative_to(p) or p.is_relative_to(store):
            raise ValueError("Reconnect the original trip folder and try again.")
        if copy and (sibling(p).exists() or sibling(p).is_symlink()):
            raise ValueError(f"{sibling(p).name} already exists. Rename it first. Nothing was replaced.")
    previous = last(store)
    batch = uuid4().hex
    pending = store / "pending.json"
    if pending.exists():
        raise ValueError("Recover the interrupted save before continuing.")
    backup = store / batch
    rows = []
    staged = []
    completed = []
    moved = []
    info = dict(copy=copy, batch=batch, files=rows, folders=[str(sibling(p) if copy else p) for p in folders])
    with ExitStack() as stack:
        def stage(parent):
            return Path(stack.enter_context(tempfile.TemporaryDirectory(dir=parent, prefix=".atlas-")))

        try:
            destinations = {}
            if copy:
                progress("Copying the full folder")
                for folder in folders:
                    dest = stage(folder.parent) / sibling(folder).name
                    dest.mkdir()
                    copy_tree(folder, dest)
                    destinations[folder] = dest
            else:
                backup.mkdir(parents=True, mode=0o700)
            for index, item in enumerate(plan["entries"]):
                path = Path(item["path"])
                progress("Verifying " + path.name, index, len(plan["entries"]))
                parent = next((p for p in folders if p in path.parents), None)
                if not parent or path.suffix.lower() not in metadata.SUPPORTED:
                    raise ValueError("Choose the trip folder again.")
                checked(path, item["sha"])
                if not copy and (path.stat().st_nlink != 1 or not path.stat().st_mode & stat.S_IWUSR):
                    raise ValueError(f"{path.name} is linked or read-only. Save a copy instead.")
                if copy:
                    temp = destinations[parent] / path.relative_to(parent)
                    target = sibling(parent) / path.relative_to(parent)
                    source = path
                    checked(temp, item["sha"])
                    temp.chmod(temp.stat().st_mode | stat.S_IWUSR)
                else:
                    source = backup / str(index)
                    shutil.copy2(path, source)
                    checked(source, item["sha"])
                    target = path
                    temp = stage(path.parent) / path.name
                    shutil.copy2(source, temp)
                fields = writer.write(temp, item)
                with temp.open("rb+") as stream:
                    os.fsync(stream.fileno())
                shutil.copystat(path, temp)
                rows.append(dict(target=str(target), backup=str(source), sha=item["sha"],
                                 saved=digest(temp), fields=fields, level=item["level"]))
                staged.append((temp, path))
            progress("Finishing save", len(rows), len(rows))
            # No cancellation point inside the commit. The journal precedes
            # the first swap, so startup can offer undo after a process crash.
            if rows:
                record(pending, info)
            if copy:
                for folder, temp in destinations.items():
                    target = sibling(folder)
                    if target.exists() or target.is_symlink():
                        raise ValueError(f"{target.name} already exists.")
                    temp.rename(target)
                    moved.append((target, temp))
            else:
                for (temp, path), row in zip(staged, rows):
                    checked(path, row["sha"])
                    os.replace(temp, path)
                    completed.append(row)
            # A successful rename alone is not a receipt. Reopen every final
            # destination while all rollback material is still available.
            verify_batch(rows, "saved")
            if rows:
                os.replace(pending, log_path(store))
        except BaseException:
            if completed:
                restore(completed, interruptible=False, recover_missing=True)
            for target, temp in reversed(moved):
                target.rename(temp)
            pending.unlink(missing_ok=True)
            discard_backup(store, info)
            raise
    if rows:
        discard_backup(store, previous)
    return info


def interrupted(store):
    """Promote a committed subset to an undoable save after a crash."""
    pending = store / "pending.json"
    if not pending.is_file():
        return
    info = json.loads(pending.read_text("utf8"))
    if info["copy"]:
        info["files"] = [row for row in info["files"] if Path(row["target"]).exists()]
    if info["files"]:
        info["interrupted"] = True
        previous = last(store)
        record(log_path(store), info)
        if previous and previous["batch"] != info["batch"]:
            discard_backup(store, previous)
    pending.unlink()
