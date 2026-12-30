"""Made-up exports, in the shape of each maker. Nobody ever said any of this."""

from __future__ import annotations

import json


ANSWER = "That can **work very well**.\n\n| Plant | Depth |\n|---|---|\n| Waterlily | 60 cm |\n| Marsh marigold | 10 cm |\n\n```python\ndepth = 60\n```\n\n- dig first\n- then the liner"


def chatgpt(title="Digging a pond", picture="file-Abc123"):
    made = []

    def node(name, parent, children, role=None, parts=(), kind="text", **more):
        said = {"author": {"role": role}, "create_time": 1.7e9 + 60 * len(made.append(name) or made), "content": {"content_type": kind, "parts": list(parts)}, "metadata": more.pop("metadata", {}), **more} if role else None
        return {"id": name, "parent": parent, "children": children, "message": said}
    nodes = {
        "r": node("r", None, ["s"]), "s": node("s", "r", ["q1", "q2"], "system", [""]),
        "q1": node("q1", "s", ["a1"], "user", ["A rejected question"]), "a1": node("a1", "q1", [], "assistant", ["A rejected answer"]),
        "q2": node("q2", "s", ["t"], "user", [{"content_type": "image_asset_pointer", "asset_pointer": f"file-service://{picture}"}, "How deep should a pond be?"], "multimodal_text", metadata={"attachments": [{"id": "x", "name": "sketch.pdf"}]}),
        "t": node("t", "q2", ["w"], "assistant", (), "thoughts"), "w": node("w", "t", ["c"], "assistant", ["search()"], recipient="web"),
        "c": node("c", "w", ["a2"], "assistant", [json.dumps({"name": "Plan", "content": "# Plan\nDig."})], recipient="canmore.create_textdoc"),
        "a2": node("a2", "c", [], "assistant", [ANSWER], metadata={"model_slug": "gpt-example"}),
    }
    nodes["t"]["message"]["content"]["thoughts"] = [{"summary": "x", "content": "Thinking about frost for a moment."}]
    return {"title": title, "create_time": 1.7e9, "mapping": nodes, "current_node": "a2", "id": title}


CLAUDE = {"uuid": "u", "name": "About dragons", "created_at": "2026-03-04T10:00:00Z", "chat_messages": [
    {"sender": "human", "created_at": "2026-03-04T10:00:00Z", "text": "Do dragons exist?", "content": [{"type": "text", "text": "Do dragons exist?"}], "attachments": [{"file_name": "dragon.txt"}]},
    {"sender": "assistant", "created_at": "2026-03-04T10:01:00Z", "content": [{"type": "thinking", "thinking": "Be kind."}, {"type": "tool_use", "name": "web_search"}, {"type": "text", "text": "In *stories* they do."}]}]}
DEEPSEEK = {"id": "d", "title": "Stars", "inserted_at": "2026-01-01T10:00:00+08:00", "mapping": {
    "root": {"children": ["1"], "message": None}, "1": {"children": ["2"], "message": {"fragments": [{"type": "REQUEST", "content": "How many stars?"}], "inserted_at": "2026-01-01T10:00:00+08:00"}},
    "2": {"children": [], "message": {"model": "deep", "fragments": [{"type": "THINK", "content": "Counting"}, {"type": "RESPONSE", "content": "Many."}]}}}}
GROK = {"conversations": [{"conversation": {"id": "g", "title": "Weather", "create_time": "2026-02-02T10:00:00Z"}, "responses": [
    {"response": {"sender": "human", "message": "Is it raining?", "create_time": {"$date": {"$numberLong": "1770026400000"}}}}, {"response": {"sender": "ASSISTANT", "message": "No.", "model": "grok-x"}}]}]}
MISTRAL = [{"chatId": "m", "role": "assistant", "createdAt": "2026-02-02T10:01:00Z", "content": "Bread.", "contentChunks": []},
           {"chatId": "m", "role": "user", "createdAt": "2026-02-02T10:00:00Z", "content": "", "contentChunks": [{"type": "text", "text": "What are we eating?"}]}]
PLAIN = {"title": "Loose", "messages": [{"role": "system", "content": "x"}, {"role": "user", "content": "Hi", "timestamp": 1.75e12}, {"role": "assistant", "content": "Bye", "model": "local"}]}
CODE = "\n".join(json.dumps(line) for line in [
    {"type": "user", "sessionId": "s", "timestamp": "2026-05-05T10:00:00Z", "message": {"role": "user", "content": "Write a test<system-reminder>do not show</system-reminder>"}},
    {"type": "assistant", "sessionId": "s", "timestamp": "2026-05-05T10:00:05Z", "message": {"id": "z", "model": "claude-x", "content": [{"type": "text", "text": "Will do."}]}},
    {"type": "assistant", "sessionId": "s", "message": {"id": "z", "model": "claude-x", "content": [{"type": "tool_use", "name": "Bash"}]}},
    {"type": "user", "sessionId": "s", "message": {"role": "user", "content": [{"type": "tool_result", "content": "output"}]}}, {"type": "assistant", "isSidechain": True, "message": {"content": "side track"}}])
