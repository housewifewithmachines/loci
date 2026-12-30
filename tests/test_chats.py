"""Exports of conversations: every maker's shape, in the order it was said, and nothing that was never shown."""

from __future__ import annotations

import json
import subprocess
import unittest

from loci.chats import _lower, conversations, moment
from chat_world import CLAUDE, CODE, DEEPSEEK, GROK, MISTRAL, PLAIN, chatgpt
from demo_world import photo
from helpers import Installation, printer


API = "/api/v1"


class ReaderTests(unittest.TestCase):
    def read(self, value):
        content = value if isinstance(value, str) else json.dumps(value)
        return [(maker, found["title"], [(item["who"], item["text"]) for item in found["messages"]]) for maker, found in conversations(content.encode())]

    def test_every_maker(self):
        for value, maker, title, said in (
            (CLAUDE, "Claude", "About dragons", [("person", "Do dragons exist?"), ("assistant", "In *stories* they do.")]), (DEEPSEEK, "DeepSeek", "Stars", [("person", "How many stars?"), ("assistant", "Many.")]),
            (GROK, "Grok", "Weather", [("person", "Is it raining?"), ("assistant", "No.")]), (MISTRAL, "Mistral", "What are we eating?", [("person", "What are we eating?"), ("assistant", "Bread.")]),
            (PLAIN, "", "Loose", [("person", "Hi"), ("assistant", "Bye")]), (CODE, "Claude Code", "Write a test", [("person", "Write a test"), ("assistant", "Will do.")]),
        ):
            with self.subTest(maker=maker):
                self.assertEqual(self.read(value), [(maker, title, said)])
                if not isinstance(value, str) and maker not in {"Grok", "Mistral"}:
                    self.assertEqual(self.read([value]), [(maker, title, said)])

    def test_chatgpt_shows_the_branch_that_was_open(self):
        [(_, found)] = conversations(json.dumps([chatgpt()]).encode())
        question, document, answer = found["messages"]
        self.assertEqual((question["text"], question["pictures"], question["files"]), ("How deep should a pond be?", ["file-Abc123"], ["sketch.pdf"]))
        self.assertEqual((document["document"], document["text"], document["model"]), ("Plan", "Dig.", "gpt-example"))
        self.assertEqual((answer["model"], answer["thoughts"], found["branches"]), ("gpt-example", "Thinking about frost for a moment.", 1))
        self.assertNotIn("rejected", json.dumps(found))
        self.assertNotIn("search()", json.dumps(found))
        damaged = chatgpt()
        damaged.pop("current_node")
        self.assertEqual(len(next(conversations(json.dumps(damaged).encode()))[1]["messages"]), 3)

    def test_one_damaged_conversation_does_not_hide_the_others(self):
        broken = {"mapping": {"a": {"parent": "a", "message": {"author": {"role": "user"}, "content": 5}}}, "current_node": "a"}
        self.assertEqual([title for _, title, _ in self.read([chatgpt(), broken, {"mapping": {}}, 7, CLAUDE])], ["Digging a pond", "About dragons"])
        for nothing in ("{}", "[]", "5", "[1, 2]", '{"messages": []}', '{"messages": [5, null, {"role": "user"}]}', "{broken", ""):
            with self.subTest(nothing=nothing):
                self.assertEqual(self.read(nothing), [])

    def test_moments(self):
        self.assertEqual({moment(value) for value in (1.7e9, 1.7e12, "1700000000", {"$date": {"$numberLong": "1700000000000"}}, "2023-11-14T22:13:20Z")}, {1.7e9})
        self.assertEqual({moment(value) for value in (None, "", "x", True, -5, {}, [])}, {None})


class ShownTests(unittest.TestCase):
    def setUp(self):
        self.installation = Installation()
        self.addCleanup(self.installation.close)
        (self.installation.root / "export/pictures").mkdir(parents=True)
        photo(self.installation.root / "export/pictures/file-Abc123-sketch.png", 1, (64, 48))
        (self.installation.root / "export/conversations.json").write_text(json.dumps([chatgpt(), CLAUDE, *(chatgpt(f"Conversation {number}", "gone") for number in range(40))]))
        (self.installation.root / "settings.json").write_text('{"colour": "lavender", "messages": "no conversation"}')

    def ask(self, path, **more):
        return self.installation.json("POST", f"{API}/ask/chat", {"root": "test", "path": path, **more})

    def test_a_list_and_a_conversation_with_its_picture(self):
        status, found = self.ask("export/conversations.json")
        self.assertEqual((status, len(found["conversations"]), found["conversations"][0]["title"]), (200, 42, "About dragons"))
        number = next(place for place, item in enumerate(found["conversations"]) if item["title"] == "Digging a pond")
        _, shown = self.ask("export/conversations.json", number=number)
        question, document, answer = shown["messages"]
        status, headers, _ = self.installation.request("GET", f"{API}/preview?ref={question['pictures'][0]}")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/png"))
        self.assertEqual((document["name"], [block["type"] for block in answer["document"]["blocks"]][:1]), ("Plan", ["paragraph"]))
        other = next(place for place, item in enumerate(found["conversations"]) if item["title"] == "Conversation 5")
        self.assertEqual(self.ask("export/conversations.json", number=other)[1]["messages"][0]["pictures"], [None])
        self.assertEqual(self.ask("export/conversations.json", number=99)[0], 404)

    @printer
    def test_a_conversation_on_paper(self):
        number = next(place for place, item in enumerate(self.ask("export/conversations.json")[1]["conversations"]) if item["title"] == "Digging a pond")
        status, headers, content = self.installation.request("POST", f"{API}/ask/source-pdf", {"root": "test", "path": "export/conversations.json", "number": number, "language": "en"})
        self.assertEqual((status, content[:4]), (200, b"%PDF"))
        self.assertIn("pond", headers["Content-Disposition"])
        text = subprocess.run(["pdftotext", "-", "-"], input=content, capture_output=True, check=True).stdout.decode()
        self.assertNotIn(".json.md", text)
        for expected in ("conversations.json", "Digging a pond", "November 2023", "You", "ChatGPT", "gpt-example", "Waterlily", "sketch.pdf"):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertEqual((text.count("ChatGPT"), text.count("gpt-example"), text.count("Plan\n")), (1, 1, 1))
        self.assertEqual(_lower("# a\n```\n# code\n```\n## b\n```\n# open"), "##### a\n```\n# code\n```\n##### b\n```\n# open\n```")

    def test_what_is_no_conversation_and_what_is_not_theirs(self):
        self.assertEqual(self.ask("settings.json")[1]["error"], "no_chat")
        self.assertEqual(self.ask("../x.json")[0], 400)

    def test_a_long_one_comes_in_parts(self):
        said = [{"role": "user" if number % 2 else "assistant", "content": f"message {number}"} for number in range(250)]
        (self.installation.root / "long.json").write_text(json.dumps({"messages": said}))
        parts = [self.ask("long.json", number=0, offset=offset)[1] for offset in (0, 100, 200)]
        self.assertEqual([(len(part["messages"]), part["more"]) for part in parts], [(100, True), (100, True), (50, False)])

    def test_a_changed_file_is_read_again(self):
        file = self.installation.root / "loose.json"
        for text in ("one", "two two"):
            file.write_text(json.dumps({"title": text, "messages": [{"role": "user", "content": text}]}))
            self.assertEqual(self.ask("loose.json")[1]["conversations"][0]["title"], text)


if __name__ == "__main__":
    unittest.main()
