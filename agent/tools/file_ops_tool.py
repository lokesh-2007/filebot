"""Safe file opening and indexed file search helpers."""
from __future__ import annotations

import os
import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from filebot_config import expand_config_path, path_is_within_roots
from storage.db import Database
from agent.tools.path_rules import leaf_name_problem, trash_entry_name

log = logging.getLogger(__name__)
_CREATABLE_TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".toml", ".ini", ".log",
    ".py", ".pyi", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go",
    ".java", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".cs",
    ".rb", ".php", ".rs", ".html", ".css", ".xml", ".sql",
}
_MAX_CREATE_BYTES = 256_000
_FOLDER_SEARCH_DEPTH = 3
_FOLDER_SEARCH_LIMIT = 2_000
_FOLDER_SEARCH_SKIP = frozenset({".git", ".venv", "appdata", "node_modules", "windows", ".filebot_trash"})
TRASH_DIR_NAME = ".filebot_trash"
_MAX_BATCH_FILES = 500


class FileOpsTool:
    """Handle files inside configured roots with bounded, explicit operations."""
    name = "open_file"
    description = "Open an existing local file in its default Windows application."

    def __init__(self, db: Database | None = None, *, roots: list[str] | None = None) -> None:
        self.db = db
        self.roots = [expand_config_path(root) for root in roots] if roots is not None else None

    def _resolve_new_target(self, path: str) -> Path:
        """Resolve a target's existing parent and enforce root containment."""
        if self.roots is None or not self.roots:
            raise PermissionError("File creation requires configured FileBot roots")
        requested_text = path.strip().strip('"').strip("'")
        if not requested_text or "\x00" in requested_text:
            raise ValueError("Provide a valid file path")
        requested = Path(requested_text).expanduser()
        if not requested.is_absolute():
            root_match = next(
                (root for root in self.roots if requested.parts
                 and requested.parts[0].casefold() == root.name.casefold()),
                None,
            )
            root = root_match or self.roots[0]
            relative = Path(*requested.parts[1:]) if root_match else requested
            requested = root / relative
        if requested.name in {"", ".", ".."}:
            raise ValueError("Provide a filename, not only a folder")
        problem = leaf_name_problem(requested.name)
        if problem:
            raise ValueError(problem)
        parent = requested.parent.resolve(strict=True)
        if not parent.is_dir():
            raise ValueError("The parent path is not a folder")
        if not path_is_within_roots(parent, self.roots):
            raise PermissionError("File path is outside FileBot's configured roots")
        return parent / requested.name

    @staticmethod
    def _folder_key(name: str) -> str:
        """Normalize spacing and punctuation for a user's natural folder name."""
        return "".join(character.casefold() for character in name if character.isalnum())

    def _resolve_configured_folder(self, requested: str) -> Path:
        """Resolve exact paths first, then a bounded unambiguous name under configured roots."""
        if self.roots is None or not self.roots:
            raise PermissionError("Folder access requires configured FileBot roots")
        candidate = Path(requested).expanduser()
        if candidate.is_absolute():
            folder = candidate.resolve(strict=True)
            if not folder.is_dir():
                raise ValueError("The selected path is not a folder")
            if not path_is_within_roots(folder, self.roots):
                raise PermissionError("Folder is outside FileBot's configured roots")
            return folder

        exact: dict[str, Path] = {}
        for root in self.roots:
            try:
                resolved_root = root.resolve(strict=True)
                if not resolved_root.is_dir():
                    continue
                if candidate.parts and len(candidate.parts) == 1 and (
                    resolved_root.name.casefold() == requested.casefold()
                ):
                    exact[str(resolved_root).casefold()] = resolved_root
                possible = (resolved_root / candidate).resolve(strict=True)
                if possible.is_dir() and path_is_within_roots(possible, self.roots):
                    exact[str(possible).casefold()] = possible
            except (OSError, RuntimeError):
                continue
        if len(exact) == 1:
            return next(iter(exact.values()))
        if len(exact) > 1:
            options = "\n".join(
                f"- {path}" for path in sorted(exact.values(), key=lambda item: str(item).casefold())[:10]
            )
            raise ValueError(f"More than one configured folder matches '{requested}':\n{options}")
        if len(candidate.parts) != 1:
            raise FileNotFoundError(f"No configured folder matches '{requested}'")

        query_key = self._folder_key(requested)
        if not query_key:
            raise FileNotFoundError(f"No configured folder matches '{requested}'")
        matches: dict[str, Path] = {}
        queue: list[tuple[Path, int]] = []
        for root in self.roots:
            try:
                resolved_root = root.resolve(strict=True)
                if resolved_root.is_dir() and path_is_within_roots(resolved_root, self.roots):
                    queue.append((resolved_root, 0))
            except (OSError, RuntimeError):
                continue

        visited = 0
        position = 0
        while position < len(queue) and visited < _FOLDER_SEARCH_LIMIT:
            folder, depth = queue[position]
            position += 1
            visited += 1
            if self._folder_key(folder.name) == query_key:
                matches[str(folder).casefold()] = folder
            if depth >= _FOLDER_SEARCH_DEPTH:
                continue
            try:
                with os.scandir(folder) as entries:
                    children = sorted(entries, key=lambda entry: entry.name.casefold())
                for entry in children:
                    if entry.name.casefold() in _FOLDER_SEARCH_SKIP:
                        continue
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                        child = Path(entry.path).resolve(strict=True)
                        if (child.is_dir() and path_is_within_roots(child, self.roots)):
                            queue.append((child, depth + 1))
                    except (OSError, RuntimeError):
                        continue
            except OSError:
                continue

        if len(matches) == 1:
            return next(iter(matches.values()))
        if len(matches) > 1:
            options = "\n".join(
                f"- {path}" for path in sorted(matches.values(), key=lambda item: str(item).casefold())[:10]
            )
            raise ValueError(f"More than one configured folder matches '{requested}':\n{options}")
        raise FileNotFoundError(f"No configured folder matches '{requested}'")

    def create_file(self, path: str, content: str) -> str:
        """Create a new, bounded UTF-8 text file without overwriting anything."""
        target = self._resolve_new_target(path)
        if target.suffix.casefold() not in _CREATABLE_TEXT_EXTENSIONS:
            raise ValueError("FileBot can create text and source files with a supported text extension")
        if not isinstance(content, str):
            raise ValueError("File content must be text")
        encoded = content.encode("utf-8")
        if len(encoded) > _MAX_CREATE_BYTES:
            raise ValueError(f"New file content is limited to {_MAX_CREATE_BYTES:,} bytes")
        try:
            with target.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError as exc:
            raise FileExistsError(f"FileBot will not overwrite an existing file: {target}") from exc
        if self.db is not None:
            try:
                self.db.enqueue_dirty(target, "upsert")
            except Exception:
                # The watcher will still index the new file; do not misreport a
                # successful create as a failed write because queueing failed.
                log.exception("Created file but could not enqueue immediate indexing: %s", target)
        return str(target)

    def stage_delete(self, path: str) -> str:
        """Stage one exact file and return its short-lived confirmation token."""
        if self.db is None:
            raise PermissionError("File deletion requires FileBot's local audit database")
        file = Path(path).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("Only an existing file can be deleted")
        if self.roots is None or not path_is_within_roots(file, self.roots):
            raise PermissionError("File is outside FileBot's configured roots")
        metadata = file.stat()
        return self.db.stage_file_delete(
            file, file_size=metadata.st_size, file_mtime_ns=metadata.st_mtime_ns,
        )

    # ---- recoverable deletes: move into <root>/.filebot_trash, never unlink -------------------------
    def _root_containing(self, file: Path) -> Path:
        if self.roots is None:
            raise PermissionError("File operations require configured FileBot roots")
        for root in self.roots:
            resolved = root.resolve(strict=True)
            if path_is_within_roots(file, [resolved]):
                return resolved
        raise PermissionError("File is outside FileBot's configured roots")

    def _trash_location(self, file: Path) -> Path:
        """A new, collision-free name inside the trash folder of the root that holds ``file``."""
        trash = self._root_containing(file) / TRASH_DIR_NAME
        trash.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        # Retry on the (practically impossible) clash rather than overwrite an existing entry.
        for _ in range(8):
            candidate = trash / trash_entry_name(file.name, stamp, uuid.uuid4().hex[:8])
            if not candidate.exists() and not candidate.is_symlink():
                return candidate
        raise FileExistsError("Could not find a free name in the trash folder; nothing was moved")

    def delete_to_trash(self, path: str, *, expected_size: int, expected_mtime_ns: int) -> str:
        """Move the unchanged, approved file into the trash folder. Returns where it now lives."""
        file = Path(path).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("The approved path is no longer a file")
        if self.roots is None or not path_is_within_roots(file, self.roots):
            raise PermissionError("File is outside FileBot's configured roots")
        metadata = file.stat()
        if metadata.st_size != expected_size or metadata.st_mtime_ns != expected_mtime_ns:
            raise RuntimeError("The file changed after confirmation was requested; nothing was deleted")
        target = self._trash_location(file)
        shutil.move(str(file), str(target))
        if self.db is not None:
            try:
                self.db.enqueue_dirty(file, "delete")
            except Exception:
                log.exception("Moved file to trash but could not enqueue index cleanup: %s", file)
        return str(target)

    # ---- staged move / copy / rename / create-folder --------------------------------------------
    def plan_file_op(self, op: str, src: str, dst: str) -> dict:
        """Validate one file operation and return its exact plan. Nothing is changed here."""
        if self.roots is None or not self.roots:
            raise PermissionError("File operations require configured FileBot roots")
        if op not in ("move", "copy", "rename", "mkdir"):
            raise ValueError(f"Unknown file operation: {op}")
        if op == "mkdir":
            return self._plan_mkdir(dst)
        file = Path(src).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("Only an existing file can be moved, copied or renamed")
        if not path_is_within_roots(file, self.roots) or TRASH_DIR_NAME in file.parts:
            raise PermissionError("File is outside FileBot's configured roots")
        if op == "rename":
            name = dst.strip().strip('"').strip("'")
            if not name or any(sep in name for sep in ("/", "\\")) or name in {".", ".."} or "\x00" in name:
                raise ValueError("A new name must be a plain file name in the same folder")
            final = file.parent / name
        else:
            folder = self._resolve_configured_folder(dst)
            final = folder / file.name
        final = self._checked_new_path(final)
        metadata = file.stat()
        return {"op": op, "src": str(file), "dst": str(final),
                "src_size": metadata.st_size, "src_mtime_ns": metadata.st_mtime_ns}

    def _plan_mkdir(self, dst: str) -> dict:
        text = dst.strip().strip('"').strip("'")
        if not text or "\x00" in text:
            raise ValueError("Give a folder name")
        candidate = Path(text)
        if len(candidate.parts) > 1:
            parent = self._resolve_configured_folder(str(candidate.parent))
            name = candidate.name
        else:
            parent = self._resolve_configured_folder(str(self.roots[0].resolve(strict=True)))
            name = text
        if not name or name in {".", ".."} or any(sep in name for sep in ("/", "\\")):
            raise ValueError("Give a plain folder name")
        final = self._checked_new_path(parent / name)
        return {"op": "mkdir", "src": "", "dst": str(final), "src_size": None, "src_mtime_ns": None}

    def _checked_new_path(self, final: Path) -> Path:
        """A new destination must not exist yet and must stay inside the configured roots."""
        problem = leaf_name_problem(final.name)
        if problem:
            raise ValueError(problem)
        if final.exists() or final.is_symlink():
            raise FileExistsError(f"{final.name} already exists there; nothing was overwritten")
        parent = final.parent.resolve(strict=True)
        if not path_is_within_roots(parent, self.roots or []):
            raise PermissionError("Destination is outside FileBot's configured roots")
        if TRASH_DIR_NAME in final.parts:
            raise PermissionError("Files cannot be placed into FileBot's trash folder")
        return parent / final.name

    def execute_file_op(self, row) -> str:
        """Run one claimed operation, re-checking the source and destination first."""
        op = str(row["op"])
        dst = Path(str(row["dst"]))
        if op == "mkdir":
            parent = dst.parent.resolve(strict=True)
            if not path_is_within_roots(parent, self.roots or []):
                raise PermissionError("Destination is outside FileBot's configured roots")
            dst.mkdir(exist_ok=False)
            return str(dst)
        src = Path(str(row["src"]))
        if not src.is_file():
            raise ValueError("The file is no longer there")
        metadata = src.stat()
        if metadata.st_size != int(row["src_size"]) or metadata.st_mtime_ns != int(row["src_mtime_ns"]):
            raise RuntimeError("The file changed after confirmation was requested; nothing was changed")
        if dst.exists() or dst.is_symlink():
            raise FileExistsError(f"{dst.name} already exists there; nothing was overwritten")
        if not path_is_within_roots(dst.parent.resolve(strict=True), self.roots or []):
            raise PermissionError("Destination is outside FileBot's configured roots")
        if op == "copy":
            shutil.copy2(str(src), str(dst))
        else:
            shutil.move(str(src), str(dst))
        if self.db is not None:
            for path, event in ((src, "delete"), (dst, "upsert")):
                try:
                    self.db.enqueue_dirty(path, event)
                except Exception:
                    log.exception("Changed a file but could not queue indexing: %s", path)
        return str(dst)

    def undo_change(self, change: dict) -> str:
        """Reverse one recorded change. Refuses (and changes nothing) when the reversal is unsafe."""
        kind = str(change["kind"])
        src, current = Path(str(change["src"] or "")), Path(str(change["dst"] or ""))
        if self.roots is None or not path_is_within_roots(current.parent.resolve(strict=True), self.roots):
            raise PermissionError("That change is outside FileBot's configured roots")
        if kind == "mkdir":
            if not current.is_dir() or any(current.iterdir()):
                raise ValueError(f"{current.name} is not empty, so it was left in place")
            current.rmdir()
            return f"removed the folder {current.name}"
        if not current.exists():
            raise ValueError(f"{current.name} is no longer at {current.parent}")
        if kind == "copy":
            target = self._trash_location(current)
            shutil.move(str(current), str(target))
            return f"moved the copy {current.name} to the trash folder"
        if kind in ("delete", "move", "rename"):
            if src.exists() or src.is_symlink():
                raise FileExistsError(f"{src.name} already exists in {src.parent}; nothing was overwritten")
            if not path_is_within_roots(src.parent.resolve(strict=True), self.roots):
                raise PermissionError("Original location is outside FileBot's configured roots")
            shutil.move(str(current), str(src))
            return f"put {src.name} back in {src.parent}"
        raise ValueError(f"Cannot undo a {kind}")

    def open_file(self, path: str) -> None:
        file = Path(path).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("Only existing files can be opened")
        if self.roots is not None and not path_is_within_roots(file, self.roots):
            raise PermissionError("File is outside FileBot's configured index roots")
        if self.db is not None and self.db.get_file(file) is None:
            raise PermissionError("File is not in FileBot's local index")
        os.startfile(str(file))  # type: ignore[attr-defined]
        record_open = getattr(self.db, "record_file_open", None)
        if callable(record_open):
            record_open(file)

    def read_file(self, path: str, *, max_chars: int = 12_000) -> str:
        """Read bounded parser output from an indexed file without opening it."""
        if not 1 <= max_chars <= 12_000:
            raise ValueError("max_chars must be between 1 and 12000")
        file = Path(path).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("Only existing files can be read")
        if self.roots is not None and not path_is_within_roots(file, self.roots):
            raise PermissionError("File is outside FileBot's configured index roots")
        if self.db is None:
            raise PermissionError("File reading requires FileBot's local index")
        record = self.db.get_file(file)
        if record is None or record["status"] != "indexed":
            raise PermissionError("File is not in FileBot's current local index")
        chunks = self.db.indexed_file_chunks(
            file, limit=16, chars_per_chunk=max_chars,
        )
        if not chunks:
            raise ValueError("File has no readable indexed text")
        sections: list[str] = []
        remaining = max_chars
        for chunk in chunks:
            text = str(chunk["snippet"] or "")
            if not text:
                continue
            heading = str(chunk["heading"] or chunk["page_or_line"] or "").strip()
            prefix = f"[{heading}]\n" if heading else ""
            piece = text[:remaining]
            sections.append(prefix + piece)
            remaining -= len(piece)
            if remaining <= 0:
                break
        content = "\n\n".join(sections).strip()
        if not content:
            raise ValueError("File has no readable indexed text")
        suffix = "\n\n[Excerpt shortened to fit FileBot's local read limit.]" if remaining <= 0 else ""
        return f"File: {file}\n{content}{suffix}"

    def read_file_for_summary(
        self, path: str, *, max_chars: int = 6_000, max_file_bytes: int = 50 * 1024 * 1024,
        max_docx_uncompressed_bytes: int = 100 * 1024 * 1024,
    ) -> str:
        """Parse a bounded exact file for summarization, even before indexing completes."""
        if not 1 <= max_chars <= 12_000 or max_file_bytes < 1:
            raise ValueError("Invalid summary file limits")
        file = Path(path).expanduser().resolve(strict=True)
        if not file.is_file():
            raise ValueError("Only existing files can be summarized")
        if self.roots is None or not path_is_within_roots(file, self.roots):
            raise PermissionError("File is outside FileBot's configured roots")
        if file.stat().st_size > max_file_bytes:
            raise ValueError(f"File exceeds FileBot's {max_file_bytes:,}-byte summary limit")
        from retrieval.parsers import parse_file
        chunks = parse_file(
            file, max_chars=max_chars,
            max_docx_uncompressed_bytes=max_docx_uncompressed_bytes,
        )
        remaining = max_chars
        sections: list[str] = []
        for chunk in chunks:
            text = str(chunk.text or "")
            if not text:
                continue
            source = str(chunk.heading or chunk.page_or_line or "").strip()
            prefix = f"[{source}]\n" if source else ""
            sections.append(prefix + text[:remaining])
            remaining -= len(text)
            if remaining <= 0:
                break
        content = "\n\n".join(sections).strip()
        if not content:
            raise ValueError("FileBot could not extract readable text from this file")
        suffix = "\n\n[Excerpt shortened to fit FileBot's local summary limit.]" if remaining <= 0 else ""
        return f"File: {file}\n{content}{suffix}"

    def list_directory(self, path: str | None = None, *, limit: int = 100) -> str:
        """List one configured folder without following links outside its roots."""
        if self.roots is None or not self.roots:
            raise PermissionError("Folder listing requires configured FileBot roots")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        requested = (path or "").strip().strip('"').strip("'")
        if not requested:
            folder = self.roots[0].resolve(strict=True)
        else:
            folder = self._resolve_configured_folder(requested)
        if not folder.is_dir():
            raise ValueError("The selected path is not a folder")
        if not path_is_within_roots(folder, self.roots):
            raise PermissionError("Folder is outside FileBot's configured roots")
        entries = []
        skipped_links = 0
        scanned = 0
        scan_limit = 1000
        scan_capped = False
        for item in folder.iterdir():
            if scanned >= scan_limit:
                scan_capped = True
                break
            scanned += 1
            try:
                resolved = item.resolve(strict=True)
                if not path_is_within_roots(resolved, self.roots):
                    skipped_links += 1
                    continue
                is_dir = resolved.is_dir()
                name = "".join(character if character.isprintable() else " " for character in item.name)
                entries.append((not is_dir, name.casefold(), f"{name}{'/' if is_dir else ''}"))
            except (OSError, RuntimeError):
                continue
        entries.sort()
        visible: list[str] = []
        used_chars = 0
        for entry in entries[:limit]:
            line = entry[2][:255]
            if used_chars + len(line) + 1 > 6000:
                break
            visible.append(line)
            used_chars += len(line) + 1
        if not visible:
            listing = "This folder is empty."
        else:
            listing = "\n".join(visible)
            if len(entries) > len(visible) or scan_capped:
                listing += "\n… additional items omitted from this bounded listing."
        if skipped_links:
            listing += f"\n{skipped_links} link(s) outside configured folders hidden."
        return f"Folder: {str(folder)[:1024]}\n{listing}"

    def open_directory(self, path: str) -> str:
        """Open a named or absolute folder only when it is inside configured roots."""
        requested = path.strip().strip('"').strip("'")
        if not requested or "\x00" in requested:
            raise ValueError("Provide a valid folder path")
        folder = self._resolve_configured_folder(requested)
        if os.name != "nt":
            raise OSError("Opening a folder in Explorer is available only on Windows")
        os.startfile(str(folder))  # type: ignore[attr-defined]
        return str(folder)


# ---- permanent purge of the trash folders (approval-staged by the runtime) ----------------------
def _trash_folders(roots) -> list[Path]:
    folders = []
    for root in roots or []:
        try:
            resolved = Path(root).expanduser().resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        trash = resolved / TRASH_DIR_NAME
        if trash.is_dir() and not trash.is_symlink():
            folders.append(trash)
    return folders


def _size_of(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(dirpath) / name).lstat().st_size
            except OSError:
                continue
    return total


def trash_manifest(roots) -> list[tuple[Path, int, int]]:
    """Top-level trash entries as (path, size, mtime_ns), sorted for a stable fingerprint."""
    entries = []
    for trash in _trash_folders(roots):
        for item in trash.iterdir():
            try:
                entries.append((item, _size_of(item), item.lstat().st_mtime_ns))
            except OSError:
                continue
    return sorted(entries, key=lambda entry: str(entry[0]).casefold())


def manifest_fingerprint(entries) -> str:
    import hashlib
    digest = hashlib.sha256()
    for path, size, mtime in entries:
        digest.update(f"{path}\0{size}\0{mtime}\n".encode("utf-8", "surrogatepass"))
    return digest.hexdigest()


def purge_trash(roots, expected_fingerprint: str) -> int:
    """Permanently remove the trash entries that were confirmed. Refuses if the trash changed since."""
    entries = trash_manifest(roots)
    if manifest_fingerprint(entries) != expected_fingerprint:
        raise RuntimeError("The trash contents changed after confirmation; nothing was deleted")
    allowed = [trash.resolve(strict=True) for trash in _trash_folders(roots)]
    removed = 0
    for path, _size, _mtime in entries:
        parent = path.parent.resolve(strict=True)
        if parent not in allowed or path.name in {".", ".."}:
            continue  # never delete anything that is not directly inside a trash folder
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
        removed += 1
    return removed

