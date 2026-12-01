from __future__ import annotations

import csv
import json
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from appearance import Background, Backdrop, import_picture, read_background, save_background
from storage import DATABASE, open_directory, remember, select_at_startup, settings_file
from memory import EXAMPLE, SAMPLE_CARDS, generate, now, parse_cards, prompt_for, read_source

INK, MUTED, GREEN, PAPER = "#22352f", "#536b60", "#1e6654", "#f0f5ed"


UI_FONT = "Microsoft YaHei UI" if sys.platform == "win32" else "PingFang SC"
MULTI_KEY = "Ctrl" if sys.platform == "win32" else "⌘"


def para(parent, text="", **kw):
    return ttk.Label(parent, text=text, justify="left", **kw)


def entry(parent, variable):
    return ttk.Entry(parent, textvariable=variable)


def button(parent, name, action):
    b = ttk.Button(parent, text=name, command=action)
    b.pack(side="left", padx=(0, 6))
    return b


def area(parent, height=8):
    return ScrolledText(parent, height=height, wrap="word", undo=True, font=(UI_FONT, 13),
                        foreground=INK, background="white", insertbackground=INK, padx=10, pady=8)


def read(widget):
    return widget.get("1.0", "end-1c").strip()


def replace(widget, value):
    widget.delete("1.0", "end")
    widget.insert("1.0", value)


def when(iso):
    d = datetime.fromisoformat(iso) if isinstance(iso, str) else iso
    return d.astimezone().strftime("%m月%d日 %H:%M")


class App:
    def __init__(self, root, lib):
        self.root, self.lib = root, lib
        self.cards, self.draft_source, self.current = [], None, None
        self.busy = self.revealed = False
        self.base, self.model, self.key = "http://localhost:11434/v1", "", ""
        self.results = queue.Queue()
        root.title("拾忆 · 个人学习记忆系统")
        width = min(985, root.winfo_screenwidth() - 32)
        height = min(730, root.winfo_screenheight() - 100)
        root.geometry(f"{width}x{height}")
        root.minsize(min(780, width), min(600, height))
        self.wall = Backdrop(root)
        self.wall.pack(fill="both", expand=True)
        self.wall.columnconfigure(0, weight=1)
        self.wall.rowconfigure(1, weight=1)
        self.brand = tk.Label(self.wall, text="拾忆", foreground=GREEN, font=(UI_FONT, 26, "bold"),
                              padx=7, pady=1, borderwidth=0)
        self.brand.grid(row=0, column=0, sticky="w", padx=(22, 0))
        ttk.Button(self.wall, text="外观…", command=self.checked(self.appearance_dialog)).grid(
            row=0, column=1, sticky="e", padx=5)
        ttk.Button(self.wall, text="数据目录…", command=self.checked(self.change_directory)).grid(
            row=0, column=2, sticky="e", padx=(0, 22))
        self.tabs = ttk.Notebook(self.wall)
        self.tabs.grid(row=1, column=0, columnspan=3, sticky="nsew", padx=22)
        self.make, self.study, self.library = [ttk.Frame(self.tabs, padding=14) for _ in range(3)]
        for frame, label in ((self.make,"资料制卡"), (self.study,"到期复习"), (self.library,"卡片库")):
            self.tabs.add(frame, text=label)
        self.status = tk.StringVar(value="可先载入示例，体验从资料到复习的全过程。")
        self.status_bar = tk.Label(self.wall, textvariable=self.status, foreground=INK, anchor="w",
                                   justify="left", wraplength=720, padx=5)
        self.status_bar.grid(row=2, column=0, columnspan=3, sticky="w", padx=22, pady=(5, 8))
        self.wall.bind("<<BackgroundError>>", lambda _: self.status.set("背景图片无法显示，可在「外观」中重新选择。"))
        self.build_make()
        self.build_study()
        self.build_library()
        self.apply_background(read_background(self.lib.db))
        self.refresh()
        self.tabs.bind("<<NotebookTabChanged>>", lambda e:self.refresh())
        self.timer = root.after(500, self.tick)

    def checked(self, fn):
        def handle():
            try:
                return fn()
            except Exception as exc:
                messagebox.showerror("拾忆", str(exc), parent=self.root)
        return handle

    def apply_background(self, background):
        self.wall.show(background)
        self.wall.rowconfigure(0, minsize=104 if background.picture else 64)
        tinted = tuple(round(int(background.color[i:i+2], 16) * .18 + 255 * .82) for i in (1, 3, 5))
        paper = "#%02x%02x%02x" % tinted
        self.sheet.configure(background=PAPER if background == Background() else paper)
        self.brand.configure(background=paper)
        self.status_bar.configure(background=paper)

    def appearance_dialog(self):
        w, panel = self.popup("外观")
        draft = self.wall.background
        name = tk.StringVar()
        para(panel, textvariable=name).pack(anchor="w", pady=(0, 6))
        preview = Backdrop(panel, width=365, height=160)
        preview.pack(fill="x", expand=True)
        def show(value):
            nonlocal draft
            draft = value
            name.set(value.name or ("默认背景" if value == Background() else f"纯色背景　{value.color}"))
            preview.show(value)
        show(draft)
        preview.bind("<<BackgroundError>>", lambda _: name.set("图片预览失败，请重新选择。"))
        def color():
            value = colorchooser.askcolor(color=draft.color, title="选择背景颜色", parent=w)[1]
            if value:
                show(Background(color=value))
        def picture():
            path = filedialog.askopenfilename(parent=w, title="选择背景图片",
                    filetypes=[("背景图片", ("*.jpg", "*.jpeg", "*.png"))])
            if path:
                try:
                    pixels = import_picture(path)
                except Exception as exc:
                    messagebox.showerror("无法载入图片", f"请检查图片是否为可读取的 JPG 或 PNG 文件。\n{exc}", parent=w)
                    return
                show(Background(color=draft.color, name=Path(path).name, picture=pixels))
        def save():
            save_background(self.lib.db, draft)
            self.apply_background(draft)
            w.destroy()
        choices = ttk.Frame(panel)
        choices.pack(anchor="w", pady=(8, 12))
        button(choices, "选择图片…", picture)
        button(choices, "选择颜色…", color)
        button(choices, "恢复默认", lambda: show(Background()))
        actions = ttk.Frame(panel)
        actions.pack(anchor="e")
        button(actions, "取消", w.destroy)
        button(actions, "保存", self.checked(save))

    def change_directory(self):
        current = self.lib.path.parent if self.lib.path else Path.home()
        w, panel = self.popup("数据目录")
        para(panel, "卡片、原文和复习记录保存在此文件夹").pack(anchor="w")
        path_entry = ttk.Entry(panel, width=54)
        path_entry.insert(0, str(current))
        path_entry.configure(state="readonly")
        path_entry.pack(fill="x", pady=8)
        para(panel, "选择空目录会复制当前卡片库，原目录会保留一份副本。"
                    "选择含有学习记忆.sqlite3 的目录会打开那里的卡片库。", wraplength=460).pack(anchor="w")
        def choose():
            name = filedialog.askdirectory(parent=w, initialdir=str(current), title="选择学习数据目录")
            if not name:
                return
            folder = Path(name).resolve()
            if folder == current:
                w.destroy()
                return
            exists = (folder / DATABASE).exists()
            if exists and not messagebox.askyesno("打开已有卡片库", f"打开此目录中已有的卡片和复习记录？\n{folder}", parent=w):
                return
            new = open_directory(folder, create=not exists, source=self.lib)
            try:
                remember(settings_file(), folder)
            except Exception:
                new.db.close()
                raise
            self.lib.db.close()
            self.lib = new
            self.apply_background(read_background(self.lib.db))
            self.current = None
            self.revealed = False
            w.destroy()
            self.refresh()
            self.status.set(f"学习数据已保存到 {folder}")
        ttk.Button(panel, text="选择其他目录…", command=self.checked(choose)).pack(anchor="e", pady=(10, 0))

    def build_make(self):
        panel = self.make
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(2, weight=3)
        panel.rowconfigure(5, weight=2)
        head = ttk.Frame(panel)
        head.grid(row=0, column=0, sticky="ew")
        para(head,"资料名称").pack(side="left")
        self.title = tk.StringVar()
        entry(head,self.title).pack(side="left",fill="x",expand=True,padx=8)
        button(head,"导入文件…",self.checked(self.import_file))
        button(head,"载入示例",self.checked(self.example))
        para(panel,"资料正文   ·   可粘贴文字，或导入 TXT、Markdown 和文字版 PDF。",foreground=MUTED).grid(row=1,column=0,sticky="w",pady=(12,3))
        self.source = area(panel)
        self.source.grid(row=2,column=0,sticky="nsew")
        actions = ttk.Frame(panel)
        actions.grid(row=3,column=0,sticky="ew",pady=(9,14))
        self.api_btn = button(actions,"连接模型制卡…",self.checked(self.api_dialog))
        button(actions,"复制制卡提示词",self.checked(self.copy_prompt))
        button(actions,"粘贴 AI 结果…",self.checked(self.paste_dialog))
        para(panel,f"候选卡片   ·   双击核对或修改，按住 {MULTI_KEY} 或 Shift 可多选。",foreground=MUTED).grid(row=4,column=0,sticky="w",pady=(0,4))
        self.drafts = self.tree(panel, ("q","a"),("问题","答案"))
        self.drafts.master.grid(row=5,column=0,sticky="nsew")
        self.drafts.bind("<Double-1>", lambda e:self.checked(self.edit_draft)())
        line = ttk.Frame(panel)
        line.grid(row=6,column=0,sticky="w",pady=(8,0))
        button(line,"核对选中卡片",self.checked(self.edit_draft))
        button(line,"加入选中卡片",self.checked(self.commit))

    def tree(self, parent, ids, labels):
        holder = ttk.Frame(parent)
        tree = ttk.Treeview(holder,columns=ids,show="headings",height=5)
        for col, label in zip(ids,labels):
            tree.heading(col,text=label)
            tree.column(col,width=170 if col!="q" else 300,minwidth=70,anchor="w")
        scroll = ttk.Scrollbar(holder,orient="vertical",command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        tree.pack(fill="both",expand=True)
        return tree

    def popup(self, title):
        w = tk.Toplevel(self.root)
        w.title(title)
        w.transient(self.root)
        w.grab_set()
        wrap = ttk.Frame(w,padding=18)
        wrap.pack(fill="both",expand=True)
        return w,wrap

    def may_replace(self):
        return (not read(self.source) and not self.cards) or messagebox.askyesno("替换草稿","替换当前资料及候选卡片？已入库的卡片会保留。",parent=self.root)

    def import_file(self):
        name = filedialog.askopenfilename(parent=self.root,filetypes=[("学习资料","*.pdf *.md *.markdown *.txt"),("所有文件","*")])
        if not name or not self.may_replace():
            return
        body = read_source(name)
        self.title.set(Path(name).stem)
        replace(self.source,body)
        self.load_cards([],body)
        self.status.set(f"已读取 {len(body):,} 个字符。可编辑资料正文后再制卡。")

    def example(self):
        if self.may_replace():
            self.title.set("学习方法 · 示例")
            replace(self.source,EXAMPLE)
            self.load_cards(SAMPLE_CARDS,EXAMPLE)
            self.status.set("已载入原文和 3 张示例卡。双击可核对原文，或直接加入选中卡片。")

    def copy_prompt(self):
        text = prompt_for(read(self.source))
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set("已复制提示词和原文。发给常用 AI，再点「粘贴 AI 结果」。")

    def paste_dialog(self, value=""):
        w, p = self.popup("粘贴 AI 结果")
        para(p,"粘贴 AI 返回的 JSON 数组。每张卡须包含 question、answer 和 quote。").pack(anchor="w",pady=(0,6))
        box = area(p,14)
        box.pack(fill="both",expand=True)
        replace(box,value)
        def use():
            body = read(self.source)
            if not body:
                raise ValueError("请先输入资料正文。")
            cards = parse_cards(read(box),body)
            self.load_cards(cards,body)
            w.destroy()
            self.status.set(f"已核对 {len(cards)} 张卡片的原文摘录。请检查答案，再加入卡片库。")
        ttk.Button(p,text="读取并核对摘录",command=self.checked(use)).pack(anchor="e",pady=(8,0))
        box.focus_set()

    def load_cards(self, cards, body):
        self.draft_source = body
        self.cards = [dict(c) for c in cards]
        self.drafts.delete(*self.drafts.get_children())
        for i,c in enumerate(self.cards):
            self.drafts.insert("","end",iid=str(i),values=(c["question"],c["answer"]))
        self.drafts.selection_set(self.drafts.get_children())

    def edit_draft(self):
        selected = self.drafts.selection()
        if not selected:
            raise ValueError("请先选择一张卡片。")
        focus = self.drafts.focus()
        i = int(focus if focus in selected else selected[0])
        c = self.cards[i]
        w,p = self.popup("核对卡片")
        fields = {}
        for label,key in (("问题","question"),("答案","answer"),("原文摘录","quote")):
            para(p,label).pack(anchor="w",pady=(6,2))
            fields[key] = area(p,3)
            fields[key].pack(fill="both",expand=True)
            replace(fields[key],c[key])
        def save():
            new = {k:read(v) for k,v in fields.items()}
            parse_cards(json.dumps([new]),self.draft_source)
            self.cards[i] = new
            self.drafts.item(str(i),values=(new["question"],new["answer"]))
            w.destroy()
        ttk.Button(p,text="保存修改",command=self.checked(save)).pack(anchor="e",pady=(8,0))

    def commit(self):
        body = read(self.source)
        if body != self.draft_source and self.cards:
            raise ValueError("正文已修改，请根据当前资料重新生成或粘贴卡片。")
        selected = self.drafts.selection()
        count = self.lib.save(self.title.get().strip(),body,[self.cards[int(i)] for i in selected])
        self.status.set(f"新增 {count} 张卡片，跳过 {len(selected)-count} 张重复卡。打开「到期复习」即可开始。")
        self.refresh()

    def api_dialog(self):
        body = read(self.source)
        prompt_for(body)
        if self.busy:
            return
        w,p = self.popup("连接模型制卡")
        para(p,"点击生成会把当前资料发送到下方地址。支持本地 Ollama 和兼容 Chat Completions 的模型服务。",wraplength=470).pack(anchor="w")
        values = []
        for label,initial,hide in (("API 基础地址（含 /v1 或服务指定的前缀）",self.base,False),("模型名称",self.model,False),("API 密钥（本地服务可留空，仅在本次运行中保存）",self.key,True)):
            para(p,label).pack(anchor="w",pady=(10,2))
            field = ttk.Entry(p,show="•" if hide else "",width=48)
            field.insert(0,initial)
            field.pack(fill="x")
            values.append(field)
        def send():
            base, model, key = [v.get().strip() for v in values]
            if not base or not model:
                raise ValueError("请填写 API 基础地址和模型名称。")
            self.base,self.model,self.key = base,model,key
            self.busy = True
            self.api_btn.state(["disabled"])
            w.destroy()
            self.status.set("正在生成候选卡片…")
            def run():
                try:
                    result = generate(base,model,key,body)
                    self.results.put((body,result,None))
                except Exception as exc:
                    self.results.put((body,None,str(exc)))
            threading.Thread(target=run,daemon=True).start()
        ttk.Button(p,text="发送资料并生成",command=self.checked(send)).pack(anchor="e",pady=(12,0))

    def build_study(self):
        p = self.study
        self.due_label = para(p,foreground=MUTED)
        self.due_label.pack(anchor="w",pady=(0,12))
        self.sheet = ScrolledText(p,font=(UI_FONT,16),wrap="word",height=9,relief="flat",background=PAPER,
                                  foreground=INK,padx=22,pady=18,state="disabled")
        self.sheet.pack(fill="both",expand=True)
        self.sheet.tag_configure("small",font=(UI_FONT,12),foreground=MUTED)
        self.sheet.tag_configure("question",font=(UI_FONT,20,"bold"),foreground=INK)
        self.sheet.tag_configure("answer",font=(UI_FONT,17),foreground=GREEN)
        controls = ttk.Frame(p)
        controls.pack(anchor="w",pady=(12,0))
        self.reveal_btn = button(controls,"显示答案",self.reveal)
        self.ratings = []
        for value,name in enumerate(("忘了","困难","记得","轻松"),1):
            self.ratings.append(button(controls,name,self.checked(lambda v=value:self.rate(v))))

    def paint_study(self):
        c = self.current
        parts = []
        if c:
            parts = [(c["title"]+"\n\n","small"),(c["question"]+"\n\n","question")]
            if self.revealed:
                parts.extend([(c["answer"]+"\n\n","answer"),("原文摘录\n"+c["quote"],"small")])
            else:
                parts.append(("先试着说出答案，再翻面核对。","small"))
        else:
            parts = [("当前没有到期卡片。","question")]
        self.sheet.configure(state="normal")
        self.sheet.delete("1.0","end")
        for words,tag in parts:
            self.sheet.insert("end",words,tag)
        self.sheet.configure(state="disabled")
        self.reveal_btn.state(["!disabled" if c and not self.revealed else "disabled"])
        for btn in self.ratings:
            btn.state(["!disabled" if c and self.revealed else "disabled"])

    def reveal(self):
        if self.current:
            self.revealed = True
            self.paint_study()

    def rate(self, rating):
        if self.current and self.revealed:
            due = self.lib.review(self.current["id"],self.current["state"],rating)
            self.status.set("已记录反馈。这张卡下次复习时间为 "+when(due)+"。")
            self.current = None
            self.refresh()

    def build_library(self):
        p = self.library
        self.total = para(p,foreground=MUTED)
        self.total.pack(anchor="w",pady=(0,8))
        self.stored = self.tree(p,("q","s","d"),("问题","资料来源","下次复习"))
        self.stored.master.pack(fill="both",expand=True)
        self.stored.bind("<Double-1>", lambda e:self.checked(self.detail)())
        line = ttk.Frame(p)
        line.pack(anchor="w",pady=(10,0))
        button(line,"查看卡片",self.checked(self.detail))
        button(line,"导出全部卡片…",self.checked(self.export))

    def detail(self):
        selection = self.stored.selection()
        if not selection:
            raise ValueError("请选择一张卡片。")
        c = self.lib.db.execute("""SELECT c.*,s.title FROM cards c JOIN sources s ON s.id=c.source_id
                                 WHERE c.id=?""",(int(selection[0]),)).fetchone()
        if not c:
            return
        w,p = self.popup("卡片详情")
        box = area(p,16)
        box.pack(fill="both",expand=True)
        replace(box,f"{c['question']}\n\n{c['answer']}\n\n原文摘录\n{c['quote']}\n\n来源　{c['title']}\n下次复习　{when(c['due'])}")
        box.configure(state="disabled")

    def export(self):
        rows = self.lib.all()
        if not rows:
            raise ValueError("卡片库是空的。")
        dest = filedialog.asksaveasfilename(parent=self.root,defaultextension=".csv",initialfile="拾忆卡片.csv")
        if dest:
            with open(dest,"w",encoding="utf-8-sig",newline="") as f:
                writer = csv.writer(f)
                writer.writerow(("问题","答案","原文摘录","资料名称","下次复习"))
                writer.writerows([r[k] for k in ("question","answer","quote","title","due")] for r in rows)
            self.status.set(f"已导出 {len(rows)} 张卡片。")

    def refresh(self):
        rows = self.lib.all()
        stamp = now().isoformat()
        due = [r for r in rows if r["due"] <= stamp]
        following = next((r for r in rows if r["due"] > stamp),None)
        tip = f"待复习 {len(due)} 张"
        if following:
            tip += "　·　下一张到期 "+when(following["due"])
        self.due_label.configure(text=tip)
        self.total.configure(text=f"共 {len(rows)} 张卡片　·　双击一张卡片可查看答案和原文")
        if not self.current or not any(r["id"]==self.current["id"] and r["state"]==self.current["state"] for r in due):
            self.current = due[0] if due else None
            self.revealed = False
        self.paint_study()
        selection = self.stored.selection()
        self.stored.delete(*self.stored.get_children())
        for r in rows:
            self.stored.insert("","end",iid=str(r["id"]),values=(r["question"],r["title"],when(r["due"])))
        self.stored.selection_set([i for i in selection if self.stored.exists(i)])

    def tick(self):
        try:
            body,result,error = self.results.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            self.api_btn.state(["!disabled"])
            if error:
                self.status.set(error)
            elif body != read(self.source):
                self.status.set("资料正文已变更，已忽略先前请求的结果。")
            else:
                try:
                    cards = parse_cards(result,body)
                except ValueError as exc:
                    self.status.set(str(exc))
                    self.paste_dialog(result)
                else:
                    self.load_cards(cards,body)
                    self.status.set(f"已生成 {len(cards)} 张候选卡片。请核对后加入卡片库。")
        if self.tabs.select() == str(self.study) and (not self.current):
            self.refresh()
        self.timer = self.root.after(1500,self.tick)


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        db = select_at_startup(root, settings_file())
    except Exception as exc:
        messagebox.showerror("无法打开学习数据", str(exc), parent=root)
        db = None
    if db is None:
        root.destroy()
        return
    app = App(root, db)
    root.deiconify()
    try:
        root.mainloop()
    finally:
        app.lib.db.close()


if __name__ == "__main__":
    main()
