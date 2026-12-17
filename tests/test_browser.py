from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import time
import unittest

from cdp import Browser
from chat_world import CLAUDE, chatgpt
from demo_world import build, document, photo
from helpers import Installation
from loci.typeset import print_pdf


PICTURES = os.environ.get("LOCI_PICTURES")
ARTIFACTS = Path(__file__).parent / "artifacts"
CARD = "[...document.querySelectorAll('[data-index]')].find(node => node.dataset.key === 'test:{}')"
# The pairs of colours that carry text. WCAG asks 4.5 for ordinary text.
PAIRS = [("--ink", "--canvas"), ("--ink", "--surface"), ("--ink", "--accent-soft"), ("--muted", "--canvas"), ("--muted", "--surface"), ("--faint", "--surface"),
         ("--accent-ink", "--accent"), ("--sidebar-ink", "--sidebar"), ("--sidebar-muted", "--sidebar"), ("--danger", "--surface"), ("--danger-ink", "--danger")]


def contrast(first: str, second: str) -> float:
    def light(colour):
        channels = [int(colour[place:place + 2], 16) / 255 for place in (1, 3, 5)]
        red, green, blue = (value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in channels)
        return .2126 * red + .7152 * green + .0722 * blue
    high, low = sorted((light(first), light(second)), reverse=True)
    return (high + .05) / (low + .05)


class BrowserCase(unittest.TestCase):
    mobile = False
    places = ()
    collections = None

    @classmethod
    def setUpClass(cls):
        cls.browser = Browser()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()

    def setUp(self):
        more = tempfile.TemporaryDirectory(prefix="loci-places-")
        self.addCleanup(more.cleanup)
        for name in self.places:
            (Path(more.name) / name).mkdir()
        self.installation = Installation(collections=self.collections, upload_bytes=10 * 1024**2, more_roots={name: Path(more.name) / name for name in self.places})
        self.root = self.installation.root
        self.fill()
        self.browser.errors.clear()
        self.browser.requests.clear()
        self.browser.viewport(*((390, 844, True) if self.mobile else (1440, 1000, False)))
        self.browser.navigate(f"http://127.0.0.1:{self.installation.port}/#/test")
        self.shown(len([path for path in self.root.iterdir() if not path.name.startswith(".")]))

    def tearDown(self):
        self.browser.evaluate("sessionStorage.clear()")
        self.browser.navigate("about:blank")
        self.installation.close()
        # In the whole walk through the application no address may have named a file or a word that was searched for.
        self.assertEqual([url for url in self.browser.requests if re.search(r"[?&](root|path|q|name)=|note|image\.jpg|plain\.txt", url.split("#")[0])], [])
        # A refused name and a picture without a thumbnail are answers, which the browser also writes down as errors.
        self.assertEqual([error for error in self.browser.errors if not error.endswith(("409 (Conflict)", "404 (Not Found)", "415 (Unsupported Media Type)"))], [])

    def fill(self):
        (self.root / "Projects").mkdir()
        (self.root / "note.md").write_text("# Welcome\n\nThis is **a trial**.\n\n- [ ] task\n")
        (self.root / "plain.txt").write_text("A small note for Quick Look.\n")
        photo(self.root / "image.jpg", 1, (640, 480))

    def shown(self, count):
        self.browser.wait(f"document.querySelectorAll('[data-index]').length === {count} && !document.querySelector('#file-area').hidden")

    def run_js(self, script):
        return self.browser.evaluate(script)

    def click(self, selector):
        self.run_js(f"document.querySelector({selector!r}).click()")

    def choose(self, *names):
        for name in names:
            self.run_js(f"{CARD.format(name)}.querySelector('.file-open').dispatchEvent(new MouseEvent('click', {{bubbles: true, ctrlKey: true}}))")

    def key(self, key, **options):
        flags = "".join(f", {name}: true" for name in options)
        self.run_js(f"(document.activeElement.closest('#file-area, dialog') ? document.activeElement : document.querySelector('#file-area')).dispatchEvent(new KeyboardEvent('keydown', {{key: {key!r}, bubbles: true, cancelable: true{flags}}}))")

    def toast(self, text):
        self.browser.wait(f"document.querySelector('.toast')?.textContent.includes({text!r})")

    def names(self):
        return self.run_js("[...document.querySelectorAll('.file-name')].map(node => node.textContent)")

    def title(self, text):
        self.browser.wait(f"document.querySelector('#page-title').textContent === {text!r}")

    def name(self, text):
        self.browser.wait("document.querySelector('#name-dialog').open")
        self.run_js(f"document.querySelector('#name-input').value = {text!r}; document.querySelector('#name-submit').click()")


class DeskTests(BrowserCase):
    def test_four_screen_sizes_without_overflow_small_targets_or_nameless_buttons(self):
        for width in (390, 1024, 1440, 1920):
            with self.subTest(width=width):
                self.browser.viewport(width, 900, mobile=width == 390)
                time.sleep(.4)
                self.assertFalse(self.run_js("document.documentElement.scrollWidth > innerWidth"))
                self.assertEqual(self.run_js("[...document.querySelectorAll('button, a, input, select')].filter(e => e.offsetParent && getComputedStyle(e).visibility !== 'hidden' && !(e.innerText?.trim() || e.ariaLabel || e.labels?.length || e.title)).map(e => e.outerHTML.slice(0, 120))"), [])
                self.assertEqual(self.run_js("""[...document.querySelectorAll('button, a, select, input')].filter(e => {
                  if (!e.offsetParent || getComputedStyle(e).visibility === 'hidden') return false;
                  const box = e.getBoundingClientRect(); return box.width < 44 || box.height < 44; }).map(e => e.outerHTML.slice(0, 120))"""), [])
                self.browser.screenshot(ARTIFACTS / f"files-{width}.png")
        address = f"http://127.0.0.1:{self.installation.port}/"
        self.assertEqual([url for url in self.browser.requests if not url.startswith(address)], [])

    def test_every_theme_is_readable(self):
        for accent in ("saffron", "coral", "sage", "blue", "lavender", "graphite", "signature"):
            for theme in ("light", "dark"):
                self.run_js(f"document.querySelector('#setting-accent [value={accent}]').click(); (() => {{ const choice = document.querySelector('#setting-theme'); choice.value = '{theme}'; choice.dispatchEvent(new Event('change')); }})()")
                self.assertEqual(self.run_js("[document.documentElement.dataset.accent, document.documentElement.dataset.theme]"), [accent, theme])
                for first, second in PAIRS:
                    with self.subTest(accent=accent, theme=theme, pair=(first, second)):
                        colours = self.run_js(f"[{first!r}, {second!r}].map(name => getComputedStyle(document.documentElement).getPropertyValue(name).trim())")
                        self.assertGreaterEqual(round(contrast(*colours), 2), 4.5)

    def test_a_taken_name_can_be_corrected(self):
        self.click("#new-folder")
        self.name("Projects")
        self.browser.wait("document.querySelector('#name-error').textContent.includes('already')")
        self.name("Other folder")
        self.toast("Other folder")
        self.assertTrue((self.root / "Other folder").is_dir())

    def test_trash_and_undo(self):
        self.choose("note.md", "plain.txt")
        self.key("Delete")
        self.toast("2 items are in the trash")
        self.shown(2)
        self.browser.wait("document.querySelector('#trash-count').textContent === '2'")
        self.click(".toast-action")
        self.shown(4)
        self.assertTrue((self.root / "note.md").exists())

    def test_the_trash_page(self):
        self.choose("plain.txt")
        self.key("Delete")
        self.shown(3)
        self.click("[data-page='trash']")
        self.title("Trash")
        self.shown(1)
        self.click("[data-file-action='restore']")
        self.toast("is back in its place")
        self.assertTrue((self.root / "plain.txt").exists())
        self.browser.wait("document.querySelector('#empty-title').textContent === 'The trash is empty'")

    def test_everything_in_the_trash_can_be_put_back_by_every_road(self):
        """The buttons on a card were there and could not be seen, and the menu was that of an ordinary file."""
        self.choose("note.md", "plain.txt")
        self.key("Delete")
        self.shown(2)
        self.click("[data-page='trash']")
        self.title("Trash")
        self.shown(2)
        inside = self.run_js("[...document.querySelectorAll('.file-card')].every(card => [...card.querySelectorAll('.trash-actions button')].every(button => button.getBoundingClientRect().bottom <= card.getBoundingClientRect().bottom && button.clientHeight >= 40))")
        self.assertTrue(inside)
        self.key("a", ctrlKey=True)
        self.run_js("document.querySelector('[data-index]').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, clientX: 300, clientY: 300}))")
        self.assertEqual(self.run_js("[...document.querySelectorAll('#context-menu button')].map(button => button.textContent).join()"), "Put back,Erase for good")
        self.run_js("document.querySelector('#context-menu button').click()")
        self.toast("2 items are back in their place")
        self.assertTrue((self.root / "plain.txt").exists() and (self.root / "note.md").exists())

    def test_a_folder_is_not_offered_as_a_place_for_itself(self):
        self.choose("Projects", "note.md")
        self.click("[data-selection='move']")
        self.browser.wait("document.querySelector('#picker-list').children.length > 0")
        self.assertNotIn("Projects", self.run_js("[...document.querySelectorAll('#picker-list .picker-row span')].map(node => node.textContent)"))

    def test_the_list_of_links_is_about_the_links(self):
        self.run_js("fetch('/api/v1/shares', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Loci-Request': 'fetch'}, body: JSON.stringify({root: 'test', path: 'plain.txt', hours: 24, max_downloads: 3, password: 'synthetic-password'})}).then(answer => { window.made = answer.status; })")
        self.browser.wait("window.made === 201")
        self.click("[data-page='shared']")
        self.title("Shared")
        self.shown(1)
        text = self.run_js("document.querySelector('[data-index]').innerText")
        for part in ("Works until", "0 of 3 downloads", "with a password"):
            self.assertIn(part, text)
        self.run_js("document.querySelector('[data-index] .file-open').click()")
        self.key("Delete")
        self.browser.wait("document.querySelector('#confirm-dialog').open")
        self.click("#confirm-submit")
        self.toast("The link no longer works")
        self.assertTrue((self.root / "plain.txt").exists())

    def test_a_pdf_of_a_file_and_of_the_editor_arrives(self):
        """Both buttons did nothing for a while, and no test looked."""
        self.run_js("window.fetched = []; HTMLAnchorElement.prototype.click = function () { if (this.download) fetch(this.href).then(answer => answer.text()).then(text => window.fetched.push([this.download, text.slice(0, 5)])); }")
        self.run_js(f"{CARD.format('note.md')}.querySelector('.file-menu').click()")
        self.run_js("[...document.querySelectorAll('#context-menu button')].find(button => /pdf/i.test(button.textContent)).click()")
        self.browser.wait("window.fetched.length === 1")
        self.run_js(f"{CARD.format('note.md')}.querySelector('.file-open').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        self.run_js("document.querySelector('[data-action=editor-pdf]').click()")
        self.browser.wait("window.fetched.length === 2")
        self.assertEqual(self.run_js("window.fetched"), [["note.pdf", "%PDF-"]] * 2)

    def test_what_was_searched_for_is_not_in_the_address(self):
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = 'secret plan'; box.form.requestSubmit(); })()")
        self.browser.wait("location.hash === '#/search'")
        self.assertEqual(self.run_js("history.state.text"), "secret plan")
        self.run_js("history.back()")
        self.browser.wait("location.hash !== '#/search'")
        self.run_js("history.forward()")
        self.browser.wait("document.querySelector('#global-search').value === 'secret plan'")
        self.assertNotIn("secret", "".join(self.browser.requests))

    def test_pick_up_walk_and_put_down(self):
        self.choose("note.md")
        self.key("x", ctrlKey=True)
        self.browser.wait("!document.querySelector('#hand-bar').hidden")
        self.run_js(f"{CARD.format('Projects')}.querySelector('.file-open').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
        self.title("Projects")
        self.click("#hand-place")
        self.toast("moved")
        self.shown(1)
        self.assertEqual(sorted(path.name for path in self.root.iterdir() if path.name != ".loci"), ["Projects", "image.jpg", "plain.txt"])
        self.assertTrue(self.run_js("document.querySelector('#hand-bar').hidden"))

    def test_move_with_the_folder_picker_and_a_taken_name(self):
        (self.root / "Projects" / "note.md").write_text("already here")
        self.choose("note.md", "plain.txt")
        self.click("[data-selection='move']")
        self.browser.wait("document.querySelector('.picker-row')")
        self.click(".picker-row")
        self.browser.wait("document.querySelector('#picker-trail button:last-child').textContent === 'Projects'")
        self.click("#picker-submit")
        self.browser.wait("document.querySelector('#conflict-dialog').open")
        self.click("#conflict-dialog [value='keep']")
        self.toast("2 items moved")
        self.assertEqual(sorted(path.name for path in (self.root / "Projects").iterdir()), ["note (2).md", "note.md", "plain.txt"])
        self.assertEqual((self.root / "Projects" / "note.md").read_text(), "already here")

    def test_arrows_follow_the_grid(self):
        for number in range(12):
            (self.root / f"extra-{number:02}.txt").write_text("x")
        self.click("[data-action='refresh']")
        self.shown(16)
        columns = self.run_js("(() => { const nodes = [...document.querySelectorAll('[data-index]')]; return nodes.findIndex(node => node.offsetTop !== nodes[0].offsetTop); })()")
        where = "Number(document.querySelector('.selected').dataset.index)"
        self.key("ArrowRight")
        self.assertEqual(self.run_js(where), 0)
        self.key("ArrowDown")
        self.assertEqual(self.run_js(where), columns)
        self.key("ArrowRight", shiftKey=True)
        self.assertEqual(self.run_js("document.querySelectorAll('.selected').length"), 2)

    def test_search_shows_where_and_why_and_back_returns(self):
        (self.root / "Projects" / "garden.txt").write_text("The pond goes on the left.")
        self.installation.finished_index("pond", 1)
        self.run_js("location.hash = '#/test/Projects'")
        self.title("Projects")
        self.choose("Projects/garden.txt")
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = 'POND'; box.dispatchEvent(new Event('input')); })()")
        self.title("‘POND’")
        self.assertEqual(self.run_js("[document.querySelector('mark').textContent, document.querySelector('.file-where').textContent, document.querySelectorAll('.selected').length]"), ["pond", "Test files › Projects", 0])
        self.run_js("history.back()")
        self.title("Projects")
        self.assertEqual(self.run_js("document.querySelector('#global-search').value"), "")

    def test_a_new_search_text_begins_again_with_everything(self):
        """Documents chosen for one question are not a filter on the next: "harbour" names only a folder, and shows it."""
        (self.root / "Projects" / "garden.txt").write_text("The pond goes on the left.")
        (self.root / "Projects" / "Pond").mkdir()
        (self.root / "Harbour").mkdir()
        self.installation.finished_index("harbour", 1)
        typed = "(() => {{ const box = document.querySelector('#global-search'); box.value = {!r}; box.form.requestSubmit(); }})()"
        self.run_js(typed.format("pond"))
        self.title("‘pond’")
        self.browser.wait("[...document.querySelectorAll('#kind-filter .kind')].some(chip => chip.textContent.startsWith('Documents'))")
        self.run_js("[...document.querySelectorAll('#kind-filter .kind')].find(chip => chip.textContent.startsWith('Documents')).click()")
        self.browser.wait("document.querySelector('#kind-filter .kind[aria-pressed=true]')?.textContent.startsWith('Documents')")
        self.shown(1)
        self.run_js(typed.format("harbour"))
        self.title("‘harbour’")
        self.shown(1)
        self.assertEqual(self.names(), ["Harbour"])
        self.assertTrue(self.run_js("document.querySelector('#empty-state').hidden"))

    def test_back_and_forward_to_another_search_text_begin_again_with_everything(self):
        """Typed, then back and forward over a folder in between: every search text comes back on "Everything"."""
        (self.root / "Projects" / "garden.txt").write_text("The pond goes on the left.")
        (self.root / "Projects" / "Pond").mkdir()
        (self.root / "Harbour").mkdir()
        self.installation.finished_index("harbour", 1)
        typed = "(() => {{ const box = document.querySelector('#global-search'); box.value = {!r}; box.form.requestSubmit(); }})()"
        pressed = "document.querySelector('#kind-filter .kind[aria-pressed=true]')?.textContent || ''"
        self.run_js(typed.format("harbour"))
        self.title("‘harbour’")
        self.shown(1)
        self.run_js("location.hash = '#/test/Projects'")
        self.title("Projects")
        self.run_js(typed.format("pond"))
        self.title("‘pond’")
        web = "!!document.querySelector('#kind-filter .kind.off[title=\"Look in Web pages too\"]')"
        self.browser.wait(web)
        self.run_js("document.querySelector('#kind-filter .kind.off[title=\"Look in Web pages too\"]').click()")
        self.browser.wait("!" + web)
        self.browser.wait("[...document.querySelectorAll('#kind-filter .kind')].some(chip => chip.textContent.startsWith('Documents'))")
        self.run_js("[...document.querySelectorAll('#kind-filter .kind')].find(chip => chip.textContent.startsWith('Documents')).click()")
        self.browser.wait("document.querySelector('#kind-filter .kind[aria-pressed=true]')?.textContent.startsWith('Documents')")
        self.shown(1)
        # Back over the folder in one step (the history menu of the browser): the search page stays the search page.
        self.run_js("history.go(-2)")
        self.title("‘harbour’")
        self.shown(1)
        self.assertEqual(self.names(), ["Harbour"])
        self.assertTrue(self.run_js("document.querySelector('#empty-state').hidden"))
        self.assertTrue(self.run_js(web), "web pages, added for 'pond' only, are left out again")
        # Forward again: "pond" with everything it has, not only its documents.
        self.run_js("history.go(2)")
        self.title("‘pond’")
        self.shown(2)
        self.assertFalse(self.run_js(pressed).startswith("Documents"))
        self.assertTrue(self.run_js("document.querySelector('#empty-state').hidden"))
        self.assertTrue(self.run_js(web))

    def test_what_was_chosen_elsewhere_is_not_chosen_here(self):
        self.choose("note.md")
        self.run_js("location.hash = '#/test/Projects'")
        self.title("Projects")
        self.run_js("history.back()")
        self.title("Test files")
        self.shown(4)
        self.assertEqual(self.run_js("document.querySelectorAll('.selected').length"), 0)

    def test_the_places_are_asked_once_and_none_is_not_a_crash(self):
        self.browser.requests.clear()
        self.run_js("window.dispatchEvent(new Event('focus')); document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('focus'))")
        time.sleep(1)
        self.assertEqual(sum("/api/v1/bootstrap" in url for url in self.browser.requests), 1)
        # Every place taken away: a message instead of an error, and the screen keeps asking.
        self.run_js("""const real = window.fetch; window.fetch = (path, options) => String(path).includes('bootstrap')
          ? real(path, options).then(response => response.json()).then(body => new Response(JSON.stringify({...body, roots: []}), {headers: {'Content-Type': 'application/json'}}))
          : real(path, options); window.dispatchEvent(new Event('focus'))""")
        self.browser.wait("document.body.textContent.includes('No folder has been prepared for you yet')")
        self.assertEqual(self.browser.errors, [])

    def test_a_star_shows_at_once(self):
        self.choose("note.md")
        self.run_js(f"{CARD.format('note.md')}.querySelector('.file-menu').click()")
        self.browser.wait("!document.querySelector('#context-menu').hidden")
        self.run_js("[...document.querySelectorAll('#context-menu button')].find(button => button.textContent === 'Give a star').click()")
        self.browser.wait(f"{CARD.format('note.md')}.querySelector('.file-favorite')")

    def drop(self, *files):
        made = ", ".join(f"new File([{content!r}], {name!r})" for name, content in files)
        self.run_js(f"""(() => {{ const transfer = new DataTransfer(); [{made}].forEach(file => transfer.items.add(file));
          const input = document.querySelector('#file-input'); input.files = transfer.files; input.dispatchEvent(new Event('change')); }})()""")

    def test_upload_asks_once_about_taken_names(self):
        self.drop(("plain.txt", "new"), ("note.md", "new"), ("third.txt", "new"))
        self.browser.wait("document.querySelector('#conflict-dialog').open")
        self.run_js("document.querySelector('#conflict-all').checked = true")
        self.click("#conflict-dialog [value='keep']")
        self.toast("3 files uploaded")
        self.shown(7)
        self.assertEqual((self.root / "plain.txt").read_text(), "A small note for Quick Look.\n")
        self.assertEqual((self.root / "plain (2).txt").read_text(), "new")
        self.assertTrue(self.run_js("document.querySelector('#upload-panel').hidden"))

    def test_replace_and_skip(self):
        for choice, expected in (("skip", "A small note for Quick Look.\n"), ("replace", "new")):
            self.drop(("plain.txt", "new"))
            self.browser.wait("document.querySelector('#conflict-dialog').open")
            self.click(f"#conflict-dialog [value='{choice}']")
            self.browser.wait("document.querySelector('#upload-panel').hidden")
            self.assertEqual((self.root / "plain.txt").read_text(), expected)

    def test_editor_changes_only_what_was_changed(self):
        self.choose("note.md")
        self.key("Enter")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        self.assertEqual(self.run_js("document.querySelector('#document-editor pre[data-raw]').textContent"), "- [ ] task")
        self.run_js("""(() => { const page = document.querySelector('#document-editor'); page.querySelector('h1').textContent = 'Improved';
          page.querySelector('h1').insertAdjacentHTML('afterend', '<p>A <strong>bold</strong> line</p>'); page.dispatchEvent(new InputEvent('input', {bubbles: true})); })()""")
        self.click("[data-action='close-editor']")
        self.browser.wait("!document.querySelector('#editor-dialog').open")
        self.assertEqual((self.root / "note.md").read_text(), "# Improved\n\nA **bold** line\n\nThis is **a trial**.\n\n- [ ] task\n")
        self.assertEqual(len(self.installation.application.store.versions("test", "note.md")), 1)

    def test_an_export_of_conversations_reads_as_conversations(self):
        (self.root / "Projects/conversations.json").write_text(json.dumps([chatgpt(), CLAUDE]))
        photo(self.root / "Projects/file-Abc123-x.png", 3, (640, 480))
        (self.root / "Projects/data.json").write_text('{"colour": "lavender"}')
        self.run_js("location.hash = '#/test/Projects'")
        self.shown(3)
        self.run_js(f"{CARD.format('Projects/conversations.json')}.querySelector('.file-open').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
        self.browser.wait("document.querySelectorAll('.chat-row').length === 2")
        self.run_js("(() => { const find = document.querySelector('.chat-list input'); find.value = 'POND'; find.dispatchEvent(new Event('input')); })()")
        self.assertEqual(self.run_js("document.querySelectorAll('.chat-row').length"), 1)
        self.click(".chat-row")
        self.browser.wait("document.querySelector('.chat img')?.naturalWidth === 640 && document.querySelectorAll('.chat-body table td').length === 4")
        self.assertEqual(self.run_js("[...document.querySelectorAll('.chat-message > header')].map(node => node.firstChild.textContent).join()"), "You,ChatGPT")
        self.assertIn("Thinking about frost", self.run_js("document.querySelector('.chat-thoughts').textContent"))
        if PICTURES:
            self.browser.screenshot(Path(PICTURES) / "chat.png")
            self.browser.viewport(390, 844, True)
            self.run_js("document.querySelector('#quicklook-content').scrollTop = 420")
            self.browser.screenshot(Path(PICTURES) / "chat-phone.png")
            self.browser.viewport(1440, 1000, False)
        self.click(".chat > .button-quiet")
        self.browser.wait("document.querySelectorAll('.chat-row').length === 2")
        if PICTURES:
            self.browser.screenshot(Path(PICTURES) / "chat-list.png")
        self.click("#quicklook-next")
        self.browser.wait("document.querySelector('.quicklook-text')?.textContent.includes('lavender')")
        self.click("[data-close='quicklook-dialog']")

    def test_choosing_what_is_read_folder_by_folder(self):
        for path in ("Projects/Vault/Open", "Projects/Garden"):
            (self.root / path).mkdir(parents=True)
        wait, row = self.browser.wait, "[...document.querySelectorAll('.reading-row')].find(node => node.folder.path === {!r})"
        press = lambda path, level: self.run_js(f"{row.format(path)}.querySelector('[data-level={level}]').click()")
        self.click("[data-action='settings']")
        self.click("[data-action='reading']")
        wait(f"{row.format('Projects')}")  # the only root is open already
        self.run_js(f"{row.format('Projects')}.querySelector('.reading-fold').click()")
        wait(f"{row.format('Projects/Vault')}")
        press("Projects/Vault", "none")
        wait(f"{row.format('Projects')}.querySelector('small').textContent === 'except Vault'")
        self.run_js(f"{row.format('Projects/Vault')}.querySelector('.reading-fold').click()")
        wait(f"{row.format('Projects/Vault/Open')}?.querySelector('.on').dataset.level === 'none'")
        press("Projects/Vault/Open", "all")
        wait(f"{row.format('Projects/Vault')}.querySelector('small').textContent === 'except Open'")
        if PICTURES:
            self.browser.screenshot(Path(PICTURES) / "reading.png")
            self.browser.viewport(390, 844, True)
            time.sleep(.4)
            self.browser.screenshot(Path(PICTURES) / "reading-phone.png")
            self.browser.viewport(1440, 1000, False)
        press("Projects", "names")
        wait(f"{row.format('Projects/Garden')}.querySelector('.on').dataset.level === 'names' && {row.format('Projects/Vault')}.querySelector('.on').dataset.level === 'none'")
        self.click("[data-close='reading-dialog'].button-primary")
        self.click("#settings-form [value='default']")
        wait(f"{CARD.format('Projects')}.querySelector('.reading-badge')")
        self.run_js("location.hash = '#/test/Projects'")
        wait(f"{CARD.format('Projects/Vault')}?.querySelector('.reading-badge').title.includes('not')")

    def test_versions_bring_the_old_text_back(self):
        self.choose("plain.txt")
        self.key("Enter")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        self.run_js("(() => { const page = document.querySelector('#document-editor'); page.firstChild.textContent = 'different'; page.dispatchEvent(new InputEvent('input', {bubbles: true})); })()")
        self.click("[data-action='save-editor']")
        self.browser.wait("document.querySelector('#editor-save-state').textContent === 'Saved'")
        self.assertEqual((self.root / "plain.txt").read_text(), "different\n")
        self.click("[data-action='editor-versions']")
        self.browser.wait("document.querySelector('.version-row button')")
        self.click(".version-row button")
        self.browser.wait("document.querySelector('#confirm-dialog').open")
        self.click("#confirm-submit")
        self.toast("The version is back")
        self.assertEqual((self.root / "plain.txt").read_text(), "A small note for Quick Look.\n")
        self.assertIn("small note", self.run_js("document.querySelector('#document-editor').textContent"))

    def test_plain_text_keeps_its_empty_lines(self):
        text = "one\n\n\ntwo\n\n"
        (self.root / "plain.txt").write_text(text)
        self.choose("plain.txt")
        self.key("Enter")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        for word in ("three", "four"):
            self.run_js(f"(() => {{ const page = document.querySelector('#document-editor'); page.children[3].textContent = '{word}'; page.dispatchEvent(new InputEvent('input', {{bubbles: true}})); }})()")
            self.click("[data-action='save-editor']")
            self.browser.wait("document.querySelector('#editor-save-state').textContent === 'Saved'")
            self.assertEqual((self.root / "plain.txt").read_text(), text.replace("two", word))

    def test_quick_look_walks_through_the_files(self):
        (self.root / "paper.pdf").write_bytes(print_pdf(document=document("Paper", "x"), name="Paper"))
        self.click("[data-action='refresh']")
        self.shown(5)
        self.choose("image.jpg")
        self.key(" ")
        self.browser.wait("document.querySelector('#quicklook-content img')?.naturalWidth === 640")
        self.click("#quicklook-next")
        self.browser.wait("document.querySelector('#quicklook-content .document-page h1')?.textContent === 'Welcome'")
        self.assertEqual(self.run_js("document.querySelector('#quicklook-place').textContent"), "2 of 4")
        self.click("#quicklook-next")
        self.browser.wait("document.querySelector('#quicklook-name').textContent === 'paper.pdf'")
        self.browser.wait("document.querySelector('#quicklook-content iframe, #quicklook-content .quicklook-document')")
        self.click("#quicklook-next")
        self.browser.wait("document.querySelector('.quicklook-text')?.textContent.includes('small note')")
        self.assertFalse(self.run_js("document.querySelector('.quicklook-text').textContent.includes('This is the beginning')"))
        self.click("[data-close='quicklook-dialog']")

    def test_photo_becomes_a_new_file(self):
        original = (self.root / "image.jpg").read_bytes()
        (self.root / "image - edited.jpg").write_bytes(b"earlier")
        self.run_js(f"{CARD.format('image.jpg')}.querySelector('.file-menu').click()")
        self.run_js("[...document.querySelectorAll('#context-menu button')].find(button => button.textContent === 'Edit photo').click()")
        self.browser.wait("document.querySelector('#photo-dialog').open && !document.querySelector('#photo-save').disabled")
        self.click("[data-photo-action='right']")
        self.click("#photo-save")
        self.browser.wait("!document.querySelector('#photo-dialog').open")
        self.assertEqual((self.root / "image.jpg").read_bytes(), original)
        self.assertEqual((self.root / "image - edited.jpg").read_bytes(), b"earlier")
        self.assertGreater((self.root / "image - edited (2).jpg").stat().st_size, 500)

    def test_one_click_chooses_and_another_lets_go(self):
        """The owner, 14 December: what was ticked could not be unticked, and would go along unseen."""
        click = lambda name, part, **more: self.run_js(f"{CARD.format(name)}.querySelector('{part}').dispatchEvent(new MouseEvent('click', {{bubbles: true, detail: 1}}))")
        chosen = lambda: self.run_js("[...document.querySelectorAll('[data-index].selected')].map(node => node.dataset.key.slice(5)).sort().join()")
        for part in (".file-open", ".file-check"):
            click("note.md", ".file-open")
            self.assertEqual(chosen(), "note.md")
            click("note.md", part)
            self.assertEqual(chosen(), "")
        click("note.md", ".file-check")
        click("plain.txt", ".file-check")
        self.assertEqual(chosen(), "note.md,plain.txt")
        click("note.md", ".file-check")
        self.assertEqual(chosen(), "plain.txt")

    def test_the_editor_counts_words_per_line_and_a_window_opens_without_a_ring(self):
        self.run_js(f"{CARD.format('note.md')}.querySelector('.file-open').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        self.run_js("(surface => { surface.innerHTML = '<h1>Milk</h1><ul><li>bread</li><li>apples and pears</li></ul>'; surface.dispatchEvent(new InputEvent('input', {bubbles: true})); })(document.querySelector('#document-editor'))")
        self.assertEqual(self.run_js("parseInt(document.querySelector('#editor-word-count').textContent)"), 5)
        self.run_js("(heading => document.getSelection().setPosition(heading.firstChild, 2))(document.querySelector('#document-editor h1'))")
        self.browser.wait("document.querySelector('#editor-block').value === 'heading-1'")
        self.run_js("document.querySelector('[data-action=editor-versions]').click()")
        self.browser.wait("document.querySelector('#versions-dialog').open")
        self.assertEqual(self.run_js("document.activeElement.id"), "versions-dialog")
        self.run_js("document.querySelector('#versions-dialog').close(); document.querySelector('[data-action=save-editor]').click()")
        self.browser.wait("!document.querySelector('#editor-save-state').classList.contains('dirty')")

    def test_plain_text_offers_no_styles_and_takes_what_is_typed(self):
        self.run_js(f"{CARD.format('plain.txt')}.querySelector('.file-open').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        shown = "(selector => document.querySelector(selector).getClientRects().length > 0)"
        self.assertEqual([self.run_js(f"{shown}({selector!r})") for selector in ("#editor-block", "[data-format=bold]", "[data-format=undo]")], [False, False, True])

    def test_share_and_open_the_link(self):
        self.run_js(f"{CARD.format('plain.txt')}.querySelector('.file-menu').click()")
        self.run_js("[...document.querySelectorAll('#context-menu button')].find(button => button.textContent === 'Share…').click()")
        self.browser.wait("document.querySelector('#share-dialog').open")
        self.click("#share-submit")
        self.browser.wait("!document.querySelector('#share-result').hidden")
        self.browser.navigate(self.run_js("document.querySelector('#share-url').value"))
        self.browser.wait("document.querySelector('#shared-name').textContent === 'plain.txt'")
        self.browser.screenshot(ARTIFACTS / "shared.png")

    def test_privacy_says_what_is_read_and_can_stop_it(self):
        self.installation.finished_index("note", 1)
        self.click("[data-action='settings']")
        self.browser.wait("document.querySelector('.privacy-root small')?.textContent.includes('4 items')")
        self.click("#index-clear")
        self.browser.wait("document.querySelector('#confirm-dialog').open")
        self.click("#confirm-submit")
        self.browser.wait("document.querySelector('#privacy-summary').textContent.includes('is off')")
        self.assertEqual(self.installation.application.index.search("note"), [])

    def test_a_lost_login_is_said_in_plain_words(self):
        self.run_js("window.fetch = async () => new Response('<html>login</html>', {status: 200}); document.querySelector('[data-action=refresh]').click()")
        self.browser.wait("!document.querySelector('#error-state').hidden")
        self.assertIn("Are you still logged in?", self.run_js("document.querySelector('#error-copy').textContent"))


class SidebarTests(BrowserCase):
    mobile = True
    places = ("one", "two", "three", "four", "five")

    def test_a_place_in_the_sidebar_is_dragged_past_several_others(self):
        self.run_js("document.querySelector('[data-action=open-sidebar]').click(); document.querySelector('#order-places').click()")
        time.sleep(.5)
        order = "[...document.querySelectorAll('#root-nav [data-place]')].map(row => row.dataset.place).join()"
        self.assertEqual(self.run_js(order), "test,one,two,three,four,five")
        spot = "(n => {{ const box = document.querySelectorAll('.grip')[n].getBoundingClientRect(); return [box.left + box.width / 2, box.top + box.height / 2]; }})({})"
        (x, start), (_, end) = self.run_js(spot.format(0)), self.run_js(spot.format(4))
        touch = lambda kind, y=None: self.browser.call("Input.dispatchTouchEvent", type=kind, touchPoints=[] if y is None else [{"x": x, "y": y}])  # noqa: E731
        touch("touchStart", start)
        for step in range(1, 25):
            touch("touchMove", start + (end - start + 6) * step / 24)
        touch("touchEnd")
        self.assertEqual(self.run_js(order), "one,two,three,four,test,five")
        self.assertEqual(self.run_js("document.querySelectorAll('.arrange-row.held').length"), 0)
        self.run_js("document.querySelector('#order-places').click()")
        self.assertEqual(self.run_js("[...document.querySelectorAll('#root-nav [data-root]')].map(row => row.dataset.root).join()"), "one,two,three,four,test,five")
        self.assertTrue(self.run_js("(() => { const bar = document.querySelector('#sidebar'); bar.scrollTop = 9999; const end = document.querySelector('.profile-button').getBoundingClientRect(); return end.bottom <= innerHeight; })()"))


class OverviewTests(BrowserCase):
    """The owner, 14 December: the wordmark goes to all places, under the title My files."""
    places = ("one", "two")
    CARDS = "[...document.querySelectorAll('[data-overview]')].map(card => card.dataset.overview).join()"

    def overview(self, expected="test,one,two"):
        self.browser.wait(f"document.querySelector('#page-title').textContent === 'My files' && {self.CARDS} === {expected!r}")

    def test_the_wordmark_shows_every_place_and_a_click_goes_in(self):
        self.click(".brand")
        self.overview()
        self.assertEqual(self.run_js("location.hash"), "#/")
        self.assertTrue(self.run_js("document.querySelector('.file-toolbar').hidden && document.querySelector('#new-folder').hidden && document.querySelector('#load-more').hidden"))
        self.click("[data-overview=test] button")
        self.shown(4)
        self.assertFalse(self.run_js("document.querySelector('.file-toolbar').hidden"))
        self.assertEqual(self.run_js("[...document.querySelectorAll('#breadcrumbs button')].map(button => button.textContent).join()").split(",")[0], "My files")
        self.click("#breadcrumbs button")
        self.overview()
        self.run_js("history.back()")
        self.shown(4)
        self.key("Backspace")
        self.overview()

    def test_it_follows_the_sidebar(self):
        self.click(".brand")
        self.overview()
        self.click("#order-places")
        self.run_js("document.querySelector('#root-nav [data-place=one] button:last-child').click()")
        self.overview("test,two")

    def test_an_emptied_search_with_groups_goes_home(self):
        """The owner, 16 December: after a search with several kinds, emptying the box gave "Cannot read properties of undefined"."""
        (self.root / "Projects" / "beach.txt").write_text("A day at the beach.")
        photo(self.root / "beach.jpg", 3, (64, 48))
        (self.root / "Beach days").mkdir()
        self.installation.finished_index("beach", 3)
        self.browser.navigate("about:blank")
        self.browser.navigate(f"http://127.0.0.1:{self.installation.port}/")
        self.overview()
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = 'beach'; box.form.requestSubmit(); })()")
        self.browser.wait("document.querySelectorAll('.group-head').length > 1")
        self.run_js("document.querySelector('#global-search').focus()")
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = ''; box.dispatchEvent(new Event('input')); })()")
        self.overview()
        self.assertTrue(self.run_js("document.querySelector('#error-state').hidden && !document.querySelector('#file-area').hidden"))
        self.click("[data-overview=test] button")  # and a place after it is not drawn in the groups of the search either
        self.shown(6)
        self.assertEqual(self.run_js("document.querySelectorAll('.group-head').length"), 0)

    def test_loci_opens_there_and_a_search_comes_back_to_it(self):
        self.browser.navigate("about:blank")
        self.browser.navigate(f"http://127.0.0.1:{self.installation.port}/")
        self.overview()
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = 'plain'; box.form.requestSubmit(); })()")
        self.browser.wait("document.querySelector('#page-title').textContent.includes('plain')")
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = ''; box.dispatchEvent(new Event('input')); })()")
        self.overview()


class CollectionTests(BrowserCase):
    """The owner, 14 December: hits only from her Immich folders, with one tap."""
    collections = {"Immich": "Albums"}

    def fill(self):
        super().fill()
        (self.root / "Albums/beach.txt").write_text("A day at the sea.")
        (self.root / "beach loose.txt").write_text("The sea too.")

    def names(self, *names):
        self.browser.wait(f"[...document.querySelectorAll('[data-index] .file-name')].map(node => node.textContent).sort().join() === {','.join(sorted(names))!r}")

    def test_one_tap_there_and_one_tap_back(self):
        self.installation.finished_index("beach", 2)
        search = "(text => { const box = document.querySelector('#global-search'); box.value = text; box.form.requestSubmit(); })"
        self.run_js(search + "('beach')")
        self.names("beach.txt", "beach loose.txt")
        where = "[...document.querySelectorAll('.where')]"
        self.assertEqual(self.run_js(where + ".map(button => button.textContent).join()"), "Everywhere,Immich")
        self.run_js(where + "[1].click()")
        self.names("beach.txt")
        self.assertEqual(self.run_js(where + ".map(button => button.getAttribute('aria-pressed')).join()"), "false,true")
        self.run_js(search + "('day at the sea')")  # another question stays there
        self.names("beach.txt")
        self.run_js(search + "('loose')")
        self.browser.wait("!document.querySelector('#empty-state').hidden")
        self.run_js(where + "[0].click()")  # and from an empty answer there is a way back
        self.names("beach loose.txt")


class ResultTests(BrowserCase):
    """Walking through everything that was found, by scrolling."""

    def setUp(self):
        from model_world import FakeModel
        self.model = FakeModel()
        self.model.shades = True
        self.addCleanup(self.model.close)
        super().setUp()

    def fill(self):
        super().fill()
        from PIL import Image
        (self.root / "Albums").mkdir()
        for number in range(480):
            Image.new("RGB", (8, 8), (number % 120, 200, number // 120 * 60)).save(self.root / f"Albums/IMG_20260714_{100000 + number}.png")
        (self.root / "forest.txt").write_text("A green forest.")

    def test_scrolling_brings_every_photo(self):
        application = self.installation.application
        from loci.models import ModelService
        application.meaning.services["fake"] = ModelService("fake", "Trial", "loci", self.model.address)
        self.installation.finished_index("note", 1)
        application.meaning.switch_on("fake")
        from loci.meaning import wait_until_done
        wait_until_done(application.meaning)
        self.run_js("(() => { const box = document.querySelector('#global-search'); box.value = 'green forest'; box.form.requestSubmit(); })()")
        self.browser.wait("document.querySelectorAll('.group-head').length > 1")
        chips = "Object.fromEntries([...document.querySelectorAll('#kind-filter .kind')].map(chip => [chip.firstChild.textContent, Number(chip.querySelector('span')?.textContent.replace(/\\D/g, ''))]))"
        photos = self.run_js(chips)["Photos"]
        self.assertGreater(photos, 60)  # more than a page
        self.assertTrue(self.run_js("document.querySelector('#load-more').hidden && document.querySelector('#look-further').hidden"))
        self.run_js("[...document.querySelectorAll('#kind-filter .kind')].find(chip => chip.textContent.startsWith('Photos')).click()")
        self.browser.wait("document.querySelectorAll('[data-index]').length === 50")
        for _ in range(60):
            self.run_js("scrollTo(0, document.body.scrollHeight)")
            time.sleep(.1)
            if self.run_js("document.querySelector('#load-more').hidden"):
                break
        keys = self.run_js("[...document.querySelectorAll('[data-index]')].map(node => node.dataset.key)")
        self.assertEqual((len(keys), len(set(keys))), (photos, photos))
        self.assertFalse(self.run_js("document.querySelector('#look-further').hidden"))
        self.click("#look-further button")
        self.browser.wait(f"document.querySelectorAll('[data-index]').length > {photos}")
        self.assertEqual(self.run_js("[...document.querySelectorAll('[data-index]')].map(node => node.dataset.key)")[:photos], keys)


    def test_pictures_come_a_few_at_a_time_and_a_refused_one_is_asked_again(self):
        import threading
        from loci.errors import AppError
        thumbnails, usual = self.installation.application.thumbnails, self.installation.application.thumbnails.get
        lock, counts = threading.Lock(), {"now": 0, "most": 0, "asked": 0}

        def slow(source, size):
            with lock:
                counts["asked"] += 1
                counts["now"] += 1
                counts["most"] = max(counts["most"], counts["now"])
                refused = counts["asked"] <= 4  # a busy door: the first ones are refused
            try:
                if refused:
                    raise AppError(503, "busy", "Busy.")
                time.sleep(.05)
                return usual(source, size)
            finally:
                with lock:
                    counts["now"] -= 1

        thumbnails.get = slow
        self.addCleanup(setattr, thumbnails, "get", usual)
        self.run_js("location.hash = '#/test/Albums'")
        self.browser.wait("document.querySelectorAll('[data-index] img').length > 20")
        shown = "[...document.querySelectorAll('[data-index]')].filter(node => node.getBoundingClientRect().top < innerHeight)"
        self.browser.wait(f"{shown}.every(node => node.querySelector('img')?.complete && node.querySelector('img').naturalWidth > 0)", seconds=20)
        self.assertLessEqual(counts["most"], 6)
        self.assertGreater(counts["asked"], 4)
        self.browser.errors[:] = [error for error in self.browser.errors if "status of 503" not in error]


class PhoneTests(BrowserCase):
    mobile = True

    def test_a_tap_opens_and_a_long_press_chooses(self):
        self.browser.tap("[data-index='0'] .file-card-copy")
        self.title("Projects")
        self.run_js("history.back()")
        self.shown(4)
        self.browser.long_press("[data-index='2']")
        self.browser.wait("!document.querySelector('#selection-bar').hidden")
        self.browser.tap("[data-index='3'] .file-card-copy")
        self.assertEqual(self.run_js("document.querySelector('#selection-count').textContent"), "2")
        self.assertFalse(self.run_js("!!document.querySelector('dialog[open]')"))
        self.browser.tap("[data-selection='cut']")
        self.browser.tap("[data-index='0'] .file-card-copy")
        self.title("Projects")
        self.browser.tap("#hand-place")
        self.toast("2 items moved")
        self.assertEqual(len(list((self.root / "Projects").iterdir())), 2)

    def test_the_menu_is_a_card_that_fits(self):
        self.browser.tap("[data-index='1'] .file-menu")  # a photo has the longest menu
        self.browser.wait("!document.querySelector('#context-menu').hidden")
        box = self.run_js("(() => { const box = document.querySelector('#context-menu').getBoundingClientRect(); return [box.left, box.width, innerHeight - box.bottom]; })()")
        self.assertEqual(box[:2], [12, 366])
        self.assertGreater(box[2], 70)
        self.assertFalse(self.run_js("(() => { const menu = document.querySelector('#context-menu'); return menu.scrollHeight > menu.clientHeight; })()"))
        self.assertLess(self.run_js("document.querySelector('#context-menu').offsetHeight"), 400)
        self.assertEqual(self.run_js("[...document.querySelectorAll('#context-menu button')].filter(button => button.offsetHeight < 48).length"), 0)

    def test_the_back_button_closes_what_lies_on_top(self):
        back = lambda: self.run_js("window.lociBack()")
        seen = lambda selector: self.run_js(f"document.querySelector({selector!r}).getClientRects().length > 0")
        self.assertFalse(back())  # nothing lies on top: the phone goes a folder back, or out
        self.browser.tap("[data-index='1'] .file-menu")
        self.browser.wait("!document.querySelector('#context-menu').hidden")
        self.assertTrue(back())
        self.assertFalse(seen("#context-menu"))
        self.click("[data-action='settings']")
        self.assertTrue(seen("#settings-dialog"))
        self.assertTrue(back())
        self.assertFalse(seen("#settings-dialog"))
        self.browser.tap(".mobile-menu")
        self.assertTrue(back())
        self.browser.long_press("[data-index='2']")
        self.browser.wait("!document.querySelector('#selection-bar').hidden")
        self.assertTrue(back())
        self.browser.wait("document.querySelector('#selection-bar').hidden")
        self.assertFalse(back())

    def test_back_in_the_editor_asks_about_what_is_not_saved(self):
        self.browser.tap("[data-index='2'] .file-card-copy")
        self.browser.wait("document.querySelector('#editor-dialog').open")
        self.run_js("(surface => { surface.append('more'); surface.dispatchEvent(new InputEvent('input', {bubbles: true})); })(document.querySelector('#document-editor'))")
        self.assertTrue(self.run_js("window.lociBack()"))
        self.browser.wait("document.querySelector('#confirm-dialog').open || !document.querySelector('#editor-dialog').open")

    def test_nothing_is_wider_than_the_screen(self):
        build_root = self.root / "Archive"
        build_root.mkdir()
        build(build_root, photos=2)
        for address in ("#/test", "#/test/Archive", "#/recent", "#/starred", "#/shared", "#/trash"):
            with self.subTest(address=address):
                self.run_js(f"location.hash = {address!r}")
                time.sleep(.4)
                self.assertFalse(self.run_js("document.documentElement.scrollWidth > innerWidth"))
        self.click("[data-action='settings']")
        self.assertFalse(self.run_js("(() => { const box = document.querySelector('#settings-dialog'); return box.scrollWidth > box.clientWidth; })()"))


if __name__ == "__main__":
    unittest.main()
