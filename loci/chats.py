"""Exported conversations with AI assistants, read where they lie: ChatGPT, Claude, Claude Code, DeepSeek, Grok, Mistral,
and the plain form `{"messages": [{"role", "content"}]}` that many tools write.

Every maker has its own shape of JSON. A reader turns one shape into conversations of one kind, and nothing is kept: the
file stays the only copy. An export can be hundreds of megabytes, so the reading happens in a process of its own with a
ceiling on memory and time: `python -m loci.chats` reads the file from standard input.
"""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from typing import Callable, Iterator

from .errors import AppError
from .language import MONTHS, say
from .markdown import markdown_to_document
from .system import child, modest, open_plain
from .text_documents import text_to_document


EXTENSIONS = {".json", ".jsonl"}
LARGEST, MEMORY, SECONDS = 300 * 1024**2, 1536 * 1024**2, 90
MOST_SAID = 400 * 1024**2  # what the reader may give back
MOST_LINE = 32 * 1024**2  # of one conversation, read here
KEPT_FILES, KEPT_BYTES = 2, 64 * 1024**2
PAGE = 100
# One of these stands near the beginning of every export; a file without is not read further.
SIGNS = re.compile(rb'"(mapping|chat_messages|contentChunks|responses|messages|sessionId|role)"\s*:')
NOT_A_CHAT = 3


# ---- one message, one conversation -----------------------------------------------------------------------------------

def moment(value: object) -> float | None:
    """Seconds, milliseconds, ISO text or the long form of MongoDB."""
    if isinstance(value, dict):
        value = value.get("$date", value.get("$numberLong"))
        return moment(value)
    if isinstance(value, str):
        if value.isdigit():
            value = int(value)
        else:
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except (ValueError, OverflowError):
                return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return value / 1000 if value > 1e11 else float(value)


def words(value: object, most: int | None = None) -> str:
    """Text out of an export. `most`: for a short one, such as a title or a name, which the export could make as long as it likes."""
    if not isinstance(value, str):
        return ""
    return value.strip() if most is None else value[:most * 4].strip()[:most]


REMOVED = re.compile(r"<(system-reminder|local-command-stdout|command-[a-z]+)>")


def without_tool_talk(text: str) -> str:
    """What a tool told the model in between, out of what someone said; in one pass, also when a tag is never closed."""
    kept, place = [], 0
    while found := REMOVED.search(text, place):
        end = text.find(f"</{found[1]}>", found.end())
        if end < 0:
            break
        kept.append(text[place:found.start()])
        place = end + len(found[1]) + 3
    kept.append(text[place:])
    return "".join(kept)


def message(who: str, text: str, at: object = None, **more: object) -> dict:
    return {"who": who, "text": text, "at": moment(at), **{key: value for key, value in more.items() if value}}


def conversation(title: object, messages: list[dict], at: object = None, **more: object) -> dict | None:
    """None when nobody said anything. Without a title the first question is one."""
    if not any(item["who"] in {"person", "assistant"} for item in messages):
        return None
    first = next((item["text"] for item in messages if item["who"] == "person" and item["text"]), "")
    times = [item["at"] for item in messages if item["at"]]
    line = re.sub(r"[*#`_>]", "", first.split("\n", 1)[0]).strip()
    return {"title": words(title, 200) or line[:80], "at": moment(at) or (times[0] if times else None), "messages": messages, **{key: value for key, value in more.items() if value}}


def blocks(content: object) -> tuple[str, str, list[str]]:
    """Text, thoughts and used tools out of content that is a text or a list of blocks (Claude, Claude Code and others)."""
    if isinstance(content, str):
        return content.strip(), "", []
    text, thoughts, tools = [], [], []
    for item in content if isinstance(content, list) else []:
        if isinstance(item, str):
            text.append(item)
        elif isinstance(item, dict):
            kind = item.get("type")
            if kind in {"text", "input_text", "output_text"}:
                text.append(words(item.get("text")))
            elif kind == "thinking":
                thoughts.append(words(item.get("thinking")))
            elif kind == "tool_use":
                tools.append(words(item.get("name"), 200))
    return "\n\n".join(filter(None, text)).strip(), "\n\n".join(filter(None, thoughts)), [name for name in tools if name]


# ---- the readers -----------------------------------------------------------------------------------------------------

def chatgpt(data: dict) -> dict | None:
    """A tree, in which every changed question began a new branch. The branch that was open last is the conversation."""
    mapping = data["mapping"]
    node, chain, seen = data.get("current_node"), [], set()
    if node not in mapping:
        leaves = [key for key, value in mapping.items() if isinstance(value, dict) and not value.get("children")]
        node = max(leaves, key=lambda key: moment((mapping[key].get("message") or {}).get("create_time")) or 0, default=None)
    while node in mapping and node not in seen and isinstance(mapping[node], dict):
        seen.add(node)
        chain.append(mapping[node])
        node = mapping[node].get("parent")
    messages, thoughts = [], ""
    for item in reversed(chain):
        said = item.get("message")
        if not isinstance(said, dict):
            continue
        role, content, about = (said.get("author") or {}).get("role"), said.get("content") or {}, said.get("metadata") or {}
        kind, parts = content.get("content_type"), content.get("parts") or []
        if kind == "thoughts":
            thoughts = "\n\n".join(filter(None, (words(item.get("content")) or "\n".join(map(words, item.get("chunks") or [])) for item in content.get("thoughts") or [] if isinstance(item, dict))))
            continue
        pictures = [str(part.get("asset_pointer", "")).split("://")[-1] for part in parts if isinstance(part, dict) and part.get("content_type") == "image_asset_pointer"]
        text = "\n\n".join(filter(None, (words(part) if isinstance(part, str) else words(part.get("text")) if isinstance(part, dict) else "" for part in parts)))
        if role == "tool" and pictures:
            messages.append(message("assistant", "", said.get("create_time"), pictures=pictures, model=about.get("model_slug")))
            continue
        if role not in {"user", "assistant"} or about.get("is_visually_hidden_from_conversation") or said.get("weight") == 0:
            continue
        if role == "assistant" and said.get("recipient") not in {None, "", "all"}:
            canvas = _canvas(text)
            if canvas:
                messages.append(message("assistant", canvas[1], said.get("create_time"), document=canvas[0], model=about.get("model_slug")))
            continue
        if kind not in {"text", "multimodal_text"} or not (text or pictures):
            continue
        files = [words(file.get("name"), 200) for file in about.get("attachments") or [] if isinstance(file, dict)]
        messages.append(message("person" if role == "user" else "assistant", text, said.get("create_time"), pictures=pictures, files=list(filter(None, files)),
                                model=about.get("model_slug") if role == "assistant" else None, thoughts=thoughts if role == "assistant" else None))
        thoughts = "" if role == "assistant" else thoughts
    _one_model(messages)
    branches = sum(1 for value in mapping.values() if isinstance(value, dict) and len(value.get("children") or []) > 1)
    return conversation(data.get("title"), messages, data.get("create_time"), branches=branches)


def _one_model(messages: list[dict]) -> None:
    """Not every part of an answer says which model it came from. Within one turn it is the same."""
    turn: list[dict] = []
    for item in [*messages, {"who": "person"}]:
        if item["who"] == "assistant":
            turn.append(item)
            continue
        known = next((part["model"] for part in reversed(turn) if part.get("model")), None)
        for part in turn:
            if known and not part.get("model"):
                part["model"] = known
        turn = []


def _canvas(text: str) -> tuple[str, str] | None:
    """A document that was written beside the conversation."""
    try:
        made = json.loads(text)
    except ValueError:
        return None
    if not isinstance(made, dict) or not words(made.get("content")):
        return None
    # Often the document begins with its own name as a title; once is enough.
    name, content = words(made.get("name"), 200), made["content"].strip()
    first, _, rest = content.partition("\n")
    if name and re.sub(r"[\W_]+", "", first.lstrip("# ")).casefold() == re.sub(r"[\W_]+", "", name).casefold():
        content = rest.strip() or content
    return name or "-", content


def deepseek(data: dict) -> dict | None:
    mapping, messages = data["mapping"], []
    node, seen = "root" if "root" in mapping else next(iter(mapping), None), set()
    while node in mapping and node not in seen:
        seen.add(node)
        said = mapping[node].get("message") or {}
        thoughts = ""
        for piece in said.get("fragments") or []:
            text, kind = words(piece.get("content")), piece.get("type")
            if kind == "THINK":
                thoughts = text
            elif text and kind in {"REQUEST", "RESPONSE"}:
                messages.append(message("person" if kind == "REQUEST" else "assistant", text, said.get("inserted_at"), thoughts=thoughts, model=said.get("model") if kind == "RESPONSE" else None))
                thoughts = ""
        following = mapping[node].get("children") or []
        node = following[-1] if following else None
    return conversation(data.get("title"), messages, data.get("inserted_at"))


def claude(data: dict) -> dict | None:
    messages = []
    for said in data["chat_messages"]:
        who = {"human": "person", "assistant": "assistant"}.get(said.get("sender"))
        text, thoughts, tools = blocks(said.get("content"))
        files = [words(file.get("file_name") or file.get("name"), 200) for key in ("attachments", "files") for file in said.get(key) or [] if isinstance(file, dict)]
        text = text or words(said.get("text"))
        if who and (text or files):
            messages.append(message(who, text, said.get("created_at"), thoughts=thoughts, tools=tools, files=list(dict.fromkeys(filter(None, files)))))
    return conversation(data.get("name"), messages, data.get("created_at"))


def grok(data: dict) -> dict | None:
    about, messages = data["conversation"], []
    for item in data["responses"]:
        said = item.get("response") or {}
        who = {"human": "person", "assistant": "assistant"}.get(str(said.get("sender")).lower())
        if who and words(said.get("message")):
            messages.append(message(who, words(said["message"]), said.get("create_time"), model=words(said.get("model"), 200) if who == "assistant" else None, thoughts=words(said.get("thinking_trace"))))
    return conversation(about.get("title"), messages, about.get("create_time"))


def mistral(data: list) -> dict | None:
    messages = []
    for said in sorted(data, key=lambda item: str(item.get("createdAt") or "")):
        text = blocks(said.get("contentChunks"))[0] or words(said.get("content"))
        if said.get("role") in {"user", "assistant"} and text:
            messages.append(message("person" if said["role"] == "user" else "assistant", text, said.get("createdAt")))
    return conversation("", messages)


def plain(data: dict) -> dict | None:
    messages = []
    for said in data["messages"]:
        if not isinstance(said, dict) or said.get("role") not in {"user", "human", "assistant", "model"}:
            continue
        text, thoughts, tools = blocks(said.get("content"))
        who = "person" if said["role"] in {"user", "human"} else "assistant"
        if text:
            messages.append(message(who, text, said.get("create_time") or said.get("timestamp") or said.get("created_at"), thoughts=thoughts or words(said.get("thinking")), tools=tools,
                                    model=said.get("model_slug") or said.get("model")))
    return conversation(data.get("title") or data.get("name"), messages, data.get("create_time") or data.get("created_at"), maker=words(data.get("source"), 200))


def claude_code(lines: list[dict]) -> dict | None:
    """A session: one line for each event. What tools gave back is left out; which were used is told."""
    messages, title = [], ""
    for line in lines:
        title = words(line.get("customTitle"), 200) or title or words(line.get("summary"), 200)
        said = line.get("message")
        if line.get("type") not in {"user", "assistant"} or not isinstance(said, dict) or line.get("isMeta") or line.get("isSidechain"):
            continue
        text, thoughts, tools = blocks(said.get("content"))
        text = without_tool_talk(text).strip()
        who = "person" if line["type"] == "user" else "assistant"
        if who == "assistant" and messages and messages[-1]["who"] == who and messages[-1].get("turn") == said.get("id"):
            # One answer is written in pieces.
            last = messages[-1]
            last["text"] = "\n\n".join(filter(None, (last["text"], text)))
            last["tools"] = last.get("tools", []) + tools
            last["thoughts"] = "\n\n".join(filter(None, (last.get("thoughts"), thoughts)))
        elif text or tools or thoughts:
            messages.append(message(who, text, line.get("timestamp"), thoughts=thoughts, tools=tools, model=said.get("model"), turn=said.get("id")))
    for item in messages:
        item.pop("turn", None)
    return conversation(title, [item for item in messages if item["text"] or item.get("tools")])


def reader(data: object) -> tuple[str, Callable] | None:
    """Who made this, by its shape. `data` is one conversation."""
    if isinstance(data, list):
        return ("Mistral", mistral) if data and isinstance(data[0], dict) and "chatId" in data[0] and "role" in data[0] else None
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("mapping"), dict):
        apart = any("fragments" in (node.get("message") or {}) for node in data["mapping"].values() if isinstance(node, dict))
        return ("DeepSeek", deepseek) if apart else ("ChatGPT", chatgpt)
    if isinstance(data.get("chat_messages"), list):
        return "Claude", claude
    if isinstance(data.get("responses"), list) and isinstance(data.get("conversation"), dict):
        return "Grok", grok
    if isinstance(data.get("messages"), list):
        return "", plain
    return None


def conversations(content: bytes) -> Iterator[tuple[str, dict]]:
    """Every conversation in a file, with its maker. One that is damaged does not keep the others away."""
    text = content.decode("utf-8-sig")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        lines = []
        for line in text.splitlines():
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                lines.append(value)
        if any("sessionId" in line for line in lines[:50]):
            found = claude_code(lines)
            if found:
                yield "Claude Code", found
            return
        data = lines
    if isinstance(data, dict) and isinstance(data.get("conversations"), list):
        data = data["conversations"]
    for item in data if isinstance(data, list) and not reader(data) else [data]:
        known = reader(item)
        if not known:
            continue
        try:
            found = known[1](item)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if found:
            yield found.pop("maker", "") or known[0], found


def main() -> int:
    modest(MEMORY)
    found = list(conversations(sys.stdin.buffer.read()))
    if not found:
        return NOT_A_CHAT
    found.sort(key=lambda item: item[1]["at"] or 0, reverse=True)
    out = sys.stdout
    json.dump([{"title": item["title"], "at": item["at"], "count": len(item["messages"]), "maker": maker} for maker, item in found], out, ensure_ascii=True)
    for _, item in found:
        out.write("\n")
        json.dump(item, out, ensure_ascii=True)
    return 0


# ---- on paper --------------------------------------------------------------------------------------------------------

def for_paper(found: dict, language: str) -> list[dict]:
    """The messages of one conversation, ready to be set: names, days and times in the language of the reader."""
    result, model = [], None
    for item in found["messages"]:
        started = datetime.fromtimestamp(item["at"]) if item["at"] else None
        result.append({
            "who": item["who"], "name": say("You", language) if item["who"] == "person" else found.get("maker") or say("Assistant", language),
            # Who answers is always called the same; the model is told when it is another one than before.
            "model": item["model"] if item.get("model") and item["model"] != model else "",
            "day": f"{started.day} {say(MONTHS[started.month - 1], language)} {started.year}" if started else "", "time": f"{started:%H:%M}" if started else "",
            "title": item.get("document", ""), "text": _lower(item["text"]), "pictures": item.get("pictures", []),
            "things": [*item.get("files", ()), *dict.fromkeys(item.get("tools", ()))],
        })
        model = item.get("model") or model
    return result


def _lower(text: str) -> str:
    """Titles within an answer stand below those of the conversation; what looks like one in code is left alone."""
    lines, fence = [], ""
    for line in text.split("\n"):
        mark = re.match(r" {0,3}(```+|~~~+)", line)
        if mark and not fence:
            fence = mark.group(1)
        elif fence and line.strip().startswith(fence):
            fence = ""
        elif not fence:
            line = re.sub(r"^ {0,3}#{1,6}(?=\s)", "#####", line)
        lines.append(line)
    return "\n".join(lines) + (f"\n{fence}" if fence else "")


# ---- seen from the application ---------------------------------------------------------------------------------------

def _parsed(line: bytes):
    """One line of what the reader gave, taken in only when it is of a size that fits: a whole export as one line is not."""
    if len(line) > MOST_LINE:
        raise AppError(413, "too_large", "The file is too large to open here.")
    return json.loads(line)


class Chats:
    """Keeps the last files that were read in memory, so going from one conversation to the next is quick."""

    def __init__(self):
        self.kept: OrderedDict[tuple, list[bytes]] = OrderedDict()
        self.lock, self.reading = threading.Lock(), threading.BoundedSemaphore(1)

    def overview(self, path: Path) -> list[dict]:
        return _parsed(self._read(path)[0])

    def conversation(self, path: Path, number: int, offset: int) -> dict:
        lines = self._read(path)
        if not 0 <= number < len(lines) - 1:
            raise AppError(404, "not_found", "This conversation is not in the file.")
        found, about = _parsed(lines[number + 1]), _parsed(lines[0])[number]
        shown = found["messages"][offset:offset + PAGE]
        for item in shown:
            item["document"], item["name"] = self._set(item.pop("text")), item.get("document")
        return {**about, "number": number, "branches": found.get("branches", 0), "messages": shown, "offset": offset, "more": offset + len(shown) < len(found["messages"])}

    def printable(self, path: Path, number: int, language: str) -> tuple[str, list[dict]]:
        """Title and messages of one conversation as a whole."""
        lines = self._read(path)
        if not 0 <= number < len(lines) - 1:
            raise AppError(404, "not_found", "This conversation is not in the file.")
        found = {**_parsed(lines[0])[number], **_parsed(lines[number + 1])}
        return found["title"] or path.stem, for_paper(found, language)

    @staticmethod
    def _set(text: str) -> dict | None:
        """As the blocks the interface knows how to show; what cannot be read as Markdown is plain text."""
        if not text:
            return None
        content = text.replace("\r\n", "\n").replace("\0", "").encode("utf-8", "replace")
        try:
            return markdown_to_document(content, .5)
        except (AppError, RecursionError):
            return text_to_document(content[:200_000].decode("utf-8", "ignore").encode("utf-8"))

    def _read(self, path: Path) -> list[bytes]:
        info = path.stat()
        key = (str(path), info.st_mtime_ns, info.st_size)
        with self.lock:
            if key in self.kept:
                self.kept.move_to_end(key)
                return self.kept[key]
        # Two large exports are never read at the same moment; the others wait a little, and are then told it is busy.
        if not self.reading.acquire(timeout=5):
            raise AppError(429, "busy", "It is a little busy at the door. Try again in a moment.", {"Retry-After": "10"})
        try:
            lines = self._run(path, info.st_size)
        finally:
            self.reading.release()
        with self.lock:
            if sum(map(len, lines)) <= KEPT_BYTES:
                self.kept[key] = lines
                while len(self.kept) > KEPT_FILES:
                    self.kept.popitem(last=False)
        return lines

    @staticmethod
    def _run(path: Path, size: int) -> list[bytes]:
        with open_plain(path) as handle:
            if path.suffix.lower() not in EXTENSIONS or not SIGNS.search(handle.read(256 * 1024)):
                raise AppError(415, "no_chat", "There is no conversation in this file that Loci can read.")
            if size > LARGEST:
                raise AppError(413, "too_large", "The file is too large to open here.")
            handle.seek(0)
            with tempfile.TemporaryFile() as said:  # on disk first: what comes back is looked at before it is taken in
                try:
                    result = subprocess.run([sys.executable, "-P", "-m", "loci.chats"], stdin=handle, stdout=said, stderr=subprocess.DEVNULL, timeout=SECONDS, **child())
                except subprocess.TimeoutExpired:
                    raise AppError(413, "too_large", "The file is too large to open here.") from None
                if result.returncode:
                    raise AppError(415, "no_chat", "There is no conversation in this file that Loci can read.")
                if said.tell() > MOST_SAID:
                    raise AppError(413, "too_large", "The file is too large to open here.")
                said.seek(0)
                return said.read().split(b"\n")


if __name__ == "__main__":
    sys.exit(main())
