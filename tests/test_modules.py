"""What a module of the interface uses from another, it has to import: without it a button does nothing, and only when clicked."""

from pathlib import Path
import re
import unittest


STATIC = Path(__file__).resolve().parent.parent / "loci" / "static"
EXPORTED = re.compile(r"^export\s+(?:async\s+)?(?:function\*?|const|let|class)\s+([A-Za-z_$][\w$]*)", re.M)
OWN = re.compile(r"\b(?:const|let|var|function|class)\s+([\w$]+)")
IMPORTED = re.compile(r"^import\s*\{([^}]*)\}", re.M)


def missing(code: str, exported: set[str]) -> set[str]:
    """Names that are called here, come from another module, and are neither imported nor made here."""
    code = re.sub(r"(?<!:)//[^\n]*", "", code)
    code = re.sub(r"'(?:\\.|[^'\\\n])*'", "''", code)
    known = {name for names in IMPORTED.findall(code) for name in re.findall(r"[\w$]+", names)} | set(OWN.findall(code))
    known |= set(re.findall(r"^\s+(?:static\s+)?(?:async\s+)?([\w$]+)\([^\n]*\)\s*\{", code, re.M))  # a method of the same name
    return {name for name in exported - known if re.search(rf"(?<![\w$.#/]){re.escape(name)}[(`]", code)}


class ModuleTests(unittest.TestCase):
    def test_every_function_of_another_module_is_imported(self):
        modules = {path.name: path.read_text() for path in STATIC.glob("*.js")}
        exported = {name: set(EXPORTED.findall(code)) for name, code in modules.items()}
        every = set().union(*exported.values())
        self.assertGreater(len(every), 40)
        self.assertEqual({name: found for name, code in modules.items() if (found := missing(code, every - exported[name]))}, {})

    def test_it_would_have_seen_it(self):
        self.assertEqual(missing("import {api} from './api.js';\ntoast(t('x')); this.element(1); t`y`;", {"t", "toast", "api", "element"}), {"t", "toast"})
