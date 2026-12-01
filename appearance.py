"""Library-specific window background and its local image preview."""
import io
import re
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None


@dataclass(frozen=True)
class Background:
    color: str = "#edf2ed"
    name: str = ""
    picture: bytes = b""


def read_background(db):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='appearance'").fetchone()
    row = db.execute("SELECT color,name,picture FROM appearance WHERE id=1").fetchone() if exists else None
    if not row or not re.fullmatch("#[a-fA-F0-9]{6}", str(row[0])):
        return Background()
    return Background(*row)


def save_background(db, background):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS appearance(
            id INTEGER PRIMARY KEY CHECK(id=1), color TEXT NOT NULL, name TEXT NOT NULL, picture BLOB NOT NULL)""")
        db.execute("INSERT OR REPLACE INTO appearance VALUES(1,?,?,?)",
                   (background.color, background.name, background.picture))


def sips(source, output, *options):
    if sys.platform != "darwin":
        raise ValueError("图片组件不可用，请重新解压完整的拾忆运行包。")
    result = subprocess.run(["/usr/bin/sips", *options, str(source), "--out", str(output)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
    if result.returncode or not output.is_file():
        raise ValueError("无法读取这张图片，请选择有效的 JPG 或 PNG 图片。")


def import_picture(path):
    path = Path(path)
    if Image is None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "image.png"
            sips(path, output, "-s", "format", "png", "-Z", "1800")
            return output.read_bytes()
    with Image.open(path, formats=("JPEG", "PNG")) as raw:
        raw.draft("RGB", (1800, 1800))
        raw.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        picture = ImageOps.exif_transpose(raw).convert("RGBA")
    output = io.BytesIO()
    picture.save(output, "PNG")
    return output.getvalue()


def render_picture(master, data, width, height):
    if Image is not None:
        with Image.open(io.BytesIO(data)) as pic:
            frame = ImageOps.fit(pic, (width, height), method=Image.Resampling.BILINEAR)
        output = io.BytesIO()
        frame.save(output, "PNG", compress_level=1)
        return tk.PhotoImage(master=master, data=output.getvalue())
    # A stock macOS Python can render the same wallpaper with the system image utility.
    w, h = struct.unpack(">II", data[16:24])
    crop_w = min(w, max(1, round(h * width / height)))
    crop_h = min(h, max(1, round(w * height / width)))
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        src, crop, out = [folder / name for name in ("source.png", "crop.png", "render.png")]
        src.write_bytes(data)
        sips(src, crop, "-c", str(crop_h), str(crop_w))
        sips(crop, out, "-z", str(height), str(width))
        return tk.PhotoImage(master=master, file=str(out))


class Backdrop(tk.Canvas):
    def __init__(self, master, **options):
        super().__init__(master, borderwidth=0, highlightthickness=0, **options)
        self.background = Background()
        self.image_item = self.create_image(0, 0, anchor="nw")
        self.photo = None
        self.pending = None
        self.drawn_size = None
        self.bind("<Configure>", self.schedule)
        self.bind("<Destroy>", self.stop)

    def show(self, background):
        self.background = background
        self.configure(background=background.color)
        self.drawn_size = None
        self.itemconfigure(self.image_item, image="")
        self.photo = None
        self.schedule()

    def stop(self, event=None):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None

    def schedule(self, event=None):
        self.stop()
        if self.background.picture:
            self.pending = self.after(100, self.draw)

    def draw(self):
        self.pending = None
        size = self.winfo_width(), self.winfo_height()
        if min(size) < 2 or self.drawn_size == size:
            return
        self.drawn_size = size
        try:
            self.photo = render_picture(self, self.background.picture, *size)
        except (OSError, ValueError, tk.TclError, struct.error, subprocess.SubprocessError):
            self.event_generate("<<BackgroundError>>", when="tail")
            return
        self.itemconfigure(self.image_item, image=self.photo)
