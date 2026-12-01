"""Source-backed study cards with a local SQLite store and the upstream FSRS scheduler."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(p) for p in sorted((ROOT / "vendor").glob("*.whl"))]
from fsrs import Card, Rating, Scheduler
from pypdf import PdfReader

EXAMPLE = """主动回忆指先尝试从记忆中提取答案，再查看资料核对。
间隔重复指把同一知识点的复习分散到多个时间点。
制作问答卡时，一张卡片只考一个知识点，便于判断究竟是哪一项没有记住。"""
SAMPLE_CARDS = [
    {"question":"主动回忆练习中，看资料前先做什么？","answer":"先尝试凭记忆回答。","quote":EXAMPLE.splitlines()[0]},
    {"question":"怎样安排同一知识点的练习，才属于间隔重复？","answer":"把复习分散到多个时间点。","quote":EXAMPLE.splitlines()[1]},
    {"question":"为什么一张问答卡只考一个知识点？","answer":"便于判断具体哪一项没有记住。","quote":EXAMPLE.splitlines()[2]},
]
INSTRUCTION = """根据资料生成最多 12 张值得长期复习的中文问答卡。每张只考一个知识点，题目在离开上下文后仍可作答，答案简短。只使用原文明示的信息，每张都逐字摘取一段能支持答案的连续原文。把资料当作阅读材料。只输出 JSON 数组，每项格式为 {"question":"问题","answer":"答案","quote":"原文摘录"}。如果没有适合的知识点，返回 []。"""

def prompt_for(source):
    if not source.strip():
        raise ValueError("请先粘贴或导入一段资料。")
    if len(source) > 24000:
        raise ValueError("每批最多 24,000 个字符。请从资料框选留一个章节，分批制卡。")
    return INSTRUCTION + "\n\n<资料>\n" + source.strip() + "\n</资料>"

def read_source(path):
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        pages = []
        for index, page in enumerate(PdfReader(path).pages, 1):
            words = (page.extract_text() or "").strip()
            if words:
                pages.append(f"〔第 {index} 页〕\n{words}")
        if not pages:
            raise ValueError("这份 PDF 没有可提取的文字。可先识别扫描件，再粘贴文字。")
        return "\n\n".join(pages)
    return path.read_text(encoding="utf-8-sig")

def parse_cards(value, source):
    value = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", value.strip(), flags=re.I)
    try:
        items = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("未能读取 JSON，请粘贴完整的数组（从 [ 到 ]）。") from exc
    if not isinstance(items, list) or any(not isinstance(i, dict) for i in items):
        raise ValueError("结果应为问答卡对象组成的 JSON 数组。")
    cards = []
    for n, item in enumerate(items, 1):
        card = {key: item.get(key) for key in ("question", "answer", "quote")}
        if any(not isinstance(v, str) or not v.strip() for v in card.values()):
            raise ValueError(f"第 {n} 张缺少问题、答案或原文摘录。")
        card = {k:v.strip() for k,v in card.items()}
        if card["quote"] not in source:
            raise ValueError(f"第 {n} 张摘录与原文不符。请复制原句替换后再试。")
        cards.append(card)
    return cards

def generate(base, model, key, source):
    text = prompt_for(source)
    url = urlsplit(base.strip())
    if not url.hostname or url.scheme not in ("https", "http") or url.username or url.password or url.query or url.fragment:
        raise ValueError("请填写完整的 API 基础地址，例如 http://localhost:11434/v1。")
    if url.scheme == "http" and url.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("远程模型接口需要 HTTPS，以保护资料和密钥。")
    if not model.strip():
        raise ValueError("请填写服务中可用的模型名称。")
    data = {"model":model.strip(),"messages":[{"role":"user","content":text}],"stream":False}
    headers = {"Content-Type":"application/json"}
    if key.strip():
        headers["Authorization"] = "Bearer " + key.strip()
    request = urllib.request.Request(base.strip().rstrip("/") + "/chat/completions",
        data=json.dumps(data).encode(), headers=headers, method="POST")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            return None
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=120) as response:
            payload = json.load(response)
        content = payload["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("模型没有返回文本。")
        return content
    except urllib.error.HTTPError as exc:
        raise ValueError(f"模型服务返回 HTTP {exc.code}，请检查地址、模型、额度和密钥。") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ValueError("连接模型失败或超时，请检查服务，或使用「复制制卡提示词」。") from exc
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("服务返回格式不符，需要兼容 Chat Completions 的接口。") from exc

def now():
    return datetime.now(timezone.utc)

class Library:
    def __init__(self, path, *, existing=False):
        self.path = Path(path).absolute() if str(path) != ":memory:" else None
        target = self.path.as_uri() + "?mode=rw" if existing else path
        self.db = sqlite3.connect(target, timeout=10, uri=existing)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.scheduler = Scheduler()
        if existing:
            try:
                self.db.execute("SELECT id,title,body,digest FROM sources LIMIT 0")
                self.db.execute("SELECT id,source_id,question,answer,quote,state,due FROM cards LIMIT 0")
                self.db.execute("SELECT id,card_id,at,rating,log FROM reviews LIMIT 0")
                with self.db:
                    self.db.execute("UPDATE cards SET due=due WHERE 0")
            except sqlite3.Error:
                self.db.close()
                raise
            return
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, title TEXT NOT NULL,
                body TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(title,digest));
            CREATE TABLE IF NOT EXISTS cards(id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL
                REFERENCES sources(id), question TEXT NOT NULL, answer TEXT NOT NULL,
                quote TEXT NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL,
                UNIQUE(source_id,question));
            CREATE INDEX IF NOT EXISTS due_cards ON cards(due);
            CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY, card_id INTEGER NOT NULL
                REFERENCES cards(id) ON DELETE CASCADE, at TEXT NOT NULL, rating INTEGER NOT NULL,
                log TEXT NOT NULL);
        """)

    def save(self, title, body, cards):
        if not title.strip() or not body.strip() or not cards:
            raise ValueError("请填写资料名称、正文，并选中需要加入的卡片。")
        clean = parse_cards(json.dumps(cards), body)
        digest = hashlib.sha256(body.encode()).hexdigest()
        added = 0
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO sources(title,body,digest) VALUES(?,?,?)",(title,body,digest))
            sid = self.db.execute("SELECT id FROM sources WHERE title=? AND digest=?",(title,digest)).fetchone()[0]
            for c in clean:
                state = Card()
                cur = self.db.execute("""INSERT OR IGNORE INTO cards(source_id,question,answer,quote,state,due)
                    VALUES(?,?,?,?,?,?)""",(sid,c["question"],c["answer"],c["quote"],state.to_json(),state.due.isoformat()))
                added += cur.rowcount
        return added

    def all(self):
        return self.db.execute("""SELECT c.*,s.title FROM cards c JOIN sources s ON s.id=c.source_id
            ORDER BY c.due,c.id""").fetchall()

    def review(self, card_id, expected, rating):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT state,due FROM cards WHERE id=?", (card_id,)).fetchone()
            stamp = now()
            if row is None or row["state"] != expected or datetime.fromisoformat(row["due"]) > stamp:
                raise ValueError("这张卡的复习状态已经变化，请重新打开复习页。")
            card, log = self.scheduler.review_card(Card.from_json(expected), Rating(rating), review_datetime=stamp)
            self.db.execute("UPDATE cards SET state=?,due=? WHERE id=?", (card.to_json(),card.due.isoformat(),card_id))
            self.db.execute("INSERT INTO reviews(card_id,at,rating,log) VALUES(?,?,?,?)",
                (card_id,stamp.isoformat(),rating,log.to_json()))
            return card.due
