"""Select, remember, and copy the directory that holds a complete study library."""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from memory import Library, ROOT

DATABASE = "学习记忆.sqlite3"


def settings_file():
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "ShiYi" / "storage.json"


def last_directory(config):
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    value = data.get("data_directory") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        raise ValueError("保存的数据目录设置无效。")
    return Path(value)


def remember(config, directory):
    config.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=config.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_text(json.dumps({"data_directory": str(directory.resolve())}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, config)
    finally:
        tmp.unlink(missing_ok=True)


def create_library_file(target, source):
    # Publish a complete SQLite snapshot without replacing a competing or existing library.
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".shiyi-", suffix=".tmp", delete=False) as handle:
        staging = Path(handle.name)
    try:
        library = Library(staging)
        try:
            if source is not None:
                source.db.backup(library.db)
            if library.db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("卡片库完整性校验失败。")
        finally:
            library.db.close()
        if os.name == "nt":
            os.rename(staging, target)  # Windows refuses to replace an existing destination.
        else:
            os.link(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def open_directory(directory, *, create=False, source=None):
    directory = Path(directory).resolve(strict=True)
    path = directory / DATABASE
    if create and not path.exists():
        create_library_file(path, source)
    return Library(path, existing=True)


def select_at_startup(root, config):
    from tkinter import filedialog, messagebox

    try:
        saved = last_directory(config)
        if saved is not None:
            return open_directory(saved)
        if (ROOT / DATABASE).is_file() or sys.platform != "win32":
            return open_directory(ROOT, create=True)
        default = config.parent / "Data"
        default.mkdir(parents=True, exist_ok=True)
        chosen = filedialog.askdirectory(parent=root, initialdir=str(default),
                                         title="选择学习数据保存目录，可选 D 盘或其他文件夹")
        if not chosen:
            return None
        library = open_directory(chosen, create=True)
    except (OSError, ValueError, sqlite3.Error) as exc:
        while True:
            if not messagebox.askyesno("打开学习数据", f"无法打开数据目录。\n{exc}\n\n要重新选择已有卡片库所在的文件夹吗？", parent=root):
                return None
            chosen = filedialog.askdirectory(parent=root, title=f"选择包含「{DATABASE}」的目录")
            if not chosen:
                return None
            try:
                library = open_directory(chosen)
                break
            except (OSError, ValueError, sqlite3.Error) as retry_error:
                exc = retry_error
    try:
        remember(config, Path(chosen))
    except Exception:
        library.db.close()
        raise
    return library
