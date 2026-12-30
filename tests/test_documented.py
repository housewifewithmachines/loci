"""Nothing in the code that nobody explains: every key, variable, command and building option is at least named in the
documentation. Whether the explanation is right, only a reader can tell."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

LOCI = Path(__file__).parents[1]
PAPERS = [LOCI / name for name in ("README.md", "SECURITY.md", "android/README.md", *(f"docs/{name}.md" for name in ("AGENTS", "ARCHITECTURE", "FEATURES", "MODELS")))]


def source(*places: str) -> str:
    files = [file for place in places for file in ([LOCI / place] if (LOCI / place).is_file() else sorted((LOCI / place).rglob("*")))]
    texts = []
    for file in files:
        if file.is_file() and "__pycache__" not in file.parts:
            try:
                texts.append(file.read_text(encoding="utf-8"))
            except UnicodeDecodeError:  # a picture
                continue
    return "\n".join(texts)


class DocumentedTests(unittest.TestCase):
    def setUp(self):
        self.papers = "\n".join(paper.read_text(encoding="utf-8") for paper in PAPERS)

    def explained(self, names: set[str], least: int, form: str = r"(?<![\w-]){}(?![\w-])"):
        self.assertGreaterEqual(len(names), least, "this test no longer finds what it looks for")
        self.assertEqual(sorted(name for name in names if not re.search(form.format(re.escape(name)), self.papers)), [])

    def test_every_key_of_the_configuration(self):
        code = source("loci/config.py")
        limits = re.search(r"\{([^{}]*\"json_bytes\"[^{}]*)\}", code)[1]
        self.explained(set(re.findall(r"\b\w+(?:\.get\(|\[)\"([a-z_]+)\"", code)) | set(re.findall(r'"([a-z_]+)":', limits)), 25, r'[`"\].]{}[`"]')

    def test_every_variable(self):
        self.explained(set(re.findall(r"\bLOCI_[A-Z0-9_]+\b", source("loci", "desktop", "packaging"))), 8)

    def test_every_command(self):
        self.explained({f"loci {name}" for name in re.findall(r'sys\.argv\[1:2\] == \["([a-z]+)"\]', source("loci/__main__.py"))}, 5)

    def test_every_building_option_of_the_app(self):
        self.explained({f"-P{name}" for name in re.findall(r'(?:findProperty|hasProperty)\("(\w+)"\)', source("android/app/build.gradle.kts"))}, 4)



@unittest.skipIf(os.name == "nt", "the README tries it out in a shell")
class TryItTests(unittest.TestCase):
    """What a stranger does first: exactly the commands of "Try it", with nothing of this project in the environment."""

    def test_the_commands_of_the_readme_work(self):
        try:
            import PIL  # noqa: F401 (the made-up photos)
        except ImportError:
            self.skipTest("Pillow")
        commands = re.search(r"## Try it\n\n```sh\n(.*?)```", (LOCI / "README.md").read_text(encoding="utf-8"), re.S)[1]
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder:
            script = commands.replace("/tmp/loci", folder).replace("8340", str(port)).replace("python3 ", f"{sys.executable} ").replace("LOCI_ALLOW_INSECURE=yes ", "LOCI_ALLOW_INSECURE=yes exec ")
            clean = {name: value for name, value in os.environ.items() if name != "PYTHONPATH" and not name.startswith("LOCI_")}
            process = subprocess.Popen(["sh", "-ec", script], cwd=LOCI, env=clean, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            try:
                for _ in range(120):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as answer:
                            self.assertEqual(json.load(answer)["roots"], 1)
                        break
                    except OSError:
                        if process.poll() is not None:
                            break
                        time.sleep(.25)
                else:
                    self.fail("Loci does not answer")
                self.assertIsNone(process.poll(), process.poll() is not None and process.stderr.read())
                self.assertTrue((Path(folder) / "files/Groceries.md").exists())
            finally:
                process.terminate()
                process.communicate(timeout=20)

if __name__ == "__main__":
    unittest.main()
