"""Nothing falls off the screen, whatever the names are: every page, window, bar and message, with names that cannot break.

Repairing such things one by one only adds more. So this looks at all of them at once. `MEASURE` tells what is wider than the screen, wider than its own box, below the edge, too
small to press, or lies over something else that floats. What scrolls or shows dots on purpose is left out.
"""
import json
import time
import unittest

from test_browser import BrowserCase

LONG = "Screenshot_20250101_120000_AVeryLongNameWithoutAnyPlaceToBreakItInTwo_And_Then_Some_More"
SCROLLS = ".breadcrumbs, .photo-toolbar, .editor-toolbar, .kind-filter, .where-filter, pre, table"
MEASURE = """(() => {
  const W = innerWidth, H = innerHeight, out = [], SCROLLS = '%s';
  const name = node => node.id ? '#' + node.id : node.tagName.toLowerCase() + (typeof node.className === 'string' && node.className ? '.' + node.className.trim().split(/\\s+/).join('.') : '');
  const seen = node => { const box = node.getBoundingClientRect(), style = getComputedStyle(node); return box.width > 1 && box.height > 1 && style.visibility !== 'hidden' && !node.closest('[aria-hidden=true], .sr-only, .skip-link, #sidebar:not(.open)'); };
  const phone = W <= 720;
  const parents = function* (node) { for (let at = node.parentElement; at; at = at.parentElement) yield at; };
  const dots = node => [...parents(node)].some(at => getComputedStyle(at).textOverflow === 'ellipsis' && getComputedStyle(at).overflowX !== 'visible');
  if (W !== WIDTH) out.push('the page grew to ' + W);
  const top = [...document.querySelectorAll('dialog[open]')].at(-1);
  for (const node of [...(top || document.body).querySelectorAll('*')].filter(seen)) {
    const own = node.getBoundingClientRect();
    if (node.matches('select') && own.width < 60) out.push(name(node) + ' squeezed to ' + Math.round(own.width));
    if (node.matches('.button svg') && own.height > 30) out.push('a picture of ' + Math.round(own.height) + ' in a button, ' + name(node.closest('.button')));
    if (node.closest('svg') || node.closest(SCROLLS) || (!phone && node.closest('#sidebar'))) continue;
    const box = node.getBoundingClientRect(), style = getComputedStyle(node);
    if ((box.right > W + 1 || box.left < -1) && !dots(node)) out.push(name(node) + ' off the screen: ' + Math.round(box.left) + '..' + Math.round(box.right));
    if (node.clientWidth && node.scrollWidth > node.clientWidth + 1 && style.display !== 'inline' && !node.matches('input, textarea, select, .modal-head, .modal > form, .command-input') && !(style.textOverflow === 'ellipsis' && style.overflowX !== 'visible')) out.push(name(node) + ' too narrow for what is in it: ' + node.scrollWidth + ' > ' + node.clientWidth);
    if (node.matches('button, a') && (box.height < 30 || box.width < 30) && !node.closest('.list-header, .document-page')) out.push(name(node) + ' too small to press');
  }
  const floating = top ? [] : ['.toast', '#selection-bar', '#hand-bar', '#upload-panel', '.mobile-nav', '#context-menu'].map(which => [which, document.querySelector(which)]).filter(([, node]) => node && seen(node)).map(([which, node]) => [which, node.getBoundingClientRect()]);
  for (const [one, a] of floating) {
    if (a.bottom > H + 1 || a.top < -1) out.push(one + ' above or below the screen');
    for (const [other, b] of floating) if (one < other && ![one, other].includes('#context-menu') && a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) out.push(one + ' lies over ' + other);
  }
  return [...new Set(out)].slice(0, 8);
})()""" % SCROLLS


class Layout:
    width, language, letters = 360, "nl", None

    def look(self, where):
        time.sleep(.25)
        with self.subTest(where=where):
            self.assertEqual(self.run_js(MEASURE.replace("WIDTH", str(self.width))), [])

    def close(self):
        self.run_js("[...document.querySelectorAll('dialog[open]')].reverse().forEach(dialog => dialog.close()); document.querySelector('.toast .icon-button')?.click(); document.querySelector('.inspector.open [data-action=close-inspector]')?.click()")
        time.sleep(.1)

    def go(self, where):
        self.run_js(f"location.hash = '{where}'")
        time.sleep(.5)

    def prepare(self):
        place = f"First/Second folder/{LONG[:58]}/A folder whose name has many words (and some more)/2025"
        folder = self.root / place
        (folder / "Empty").mkdir(parents=True)
        picture = (self.root / "image.jpg").read_bytes()
        text = f"# {LONG}\n\n| a | b |\n|---|---|\n| {LONG} | x |\n\n```\n{LONG * 3}\n```\n"
        for ending, content in ((".jpg", picture), (".md", text.encode()), (".txt", LONG.encode()), (".zip", b"x")):
            (folder / f"{LONG}{ending}").write_bytes(content)
        for number in range(4):
            (folder / f"IMG_{number}.jpg").write_bytes(picture)
        items = [{"root": "test", "path": f"{place}/{LONG}{ending}"} for ending in (".jpg", ".txt", ".zip")]
        self.run_js("""(async () => {
          const {api} = await import('/static/api.js'), [one, two, three] = %s;
          for (const item of [one, two]) { await api.post('favorite', {...item, enabled: true}); await api.post('shares', {...item, hours: 24}); }
          await api.post('trash', {items: [three]});
          await api.put('settings', {language: '%s', view: 'list'});
          window.ready = true;
        })(); 1""" % (json.dumps(items), self.language))
        self.browser.wait("window.ready")
        self.browser.viewport(self.width, 800, self.width <= 900)
        self.run_js("location.reload()")
        self.browser.wait(f"document.documentElement?.lang === '{self.language}' && document.querySelectorAll('[data-index]').length > 0")
        if self.letters:
            self.run_js(f"document.documentElement.style.setProperty('--font', '{self.letters}')")
        self.run_js("import('/static/ui.js').then(module => { window.ui = module; }); 1")
        self.browser.wait("window.ui")
        return "#/test/" + place.replace(" ", "%20")

    def test_everything_stays_within_the_screen(self):
        deep = self.prepare()
        message = json.dumps(f"‘{LONG}.jpg’ is in the trash now, and this is said in some more words")
        for where in ("#/", "#/test", deep, deep + "/Empty", "#/recent", "#/starred", "#/shared", "#/trash"):
            self.go(where)
            for view in ("list", "grid", "gallery"):
                self.run_js(f"document.querySelector('[data-view={view}]').click()")
                self.look(f"{where[:12]} {view}")
        self.go(deep)
        self.run_js("document.querySelector('[data-view=list]').click(); (box => { box.value = 'AVeryLongName'; box.form.requestSubmit(); })(document.querySelector('#global-search'))")
        time.sleep(.8)
        self.look("search")
        self.go(deep)
        dots = "[...document.querySelectorAll('[data-index]')].find(node => node.dataset.key.endsWith('More.jpg')).querySelector('.file-menu').click()"
        self.run_js(dots)
        self.look("menu")
        words = self.run_js("[...document.querySelectorAll('#context-menu button')].map(button => button.textContent)")
        self.assertGreater(len(words), 8)
        self.run_js("window.lociBack()")
        self.run_js(dots)
        self.go("#/test")
        self.assertTrue(self.run_js("document.querySelector('#context-menu')?.hidden ?? true"), "the menu of a file stays open in another folder")
        self.go(deep)
        for index, word in enumerate(words):
            if any(part in word for part in ("Download", "prullenbak", "trash", "Ster", "tar")):
                continue
            self.run_js(f"{dots}; document.querySelectorAll('#context-menu button')[{index}].click()")
            time.sleep(.4)
            self.look(f"menu: {word}")
            self.close()
            self.run_js("document.querySelector('[data-action=selection-clear]').click(); document.querySelector('#hand-drop').click()")
            self.go(deep)
        for window in ("settings", "people", "log", "reading", "command", "shortcuts", "new"):
            self.run_js(f"document.querySelector('[data-action={window}]')?.click()")
            time.sleep(.35)
            self.look(f"window: {window}")
            self.close()
        self.go("#/test")
        for name in ("note.md", "plain.txt"):
            one = f"[data-key='test:{name}'] .file-open"
            if self.mobile:
                self.browser.tap(one)
            else:
                self.run_js(f"document.querySelector(\"{one}\").dispatchEvent(new MouseEvent('dblclick', {{bubbles: true}}))")
            self.browser.wait("document.querySelector('#editor-dialog').open")
            self.look(f"editor: {name}")
            self.run_js("document.querySelector('[data-action=close-editor]').click()")
            self.browser.wait("!document.querySelector('#editor-dialog').open")
        self.go(deep)
        if self.width <= 720:
            self.run_js("document.querySelector('.mobile-menu').click()")
            time.sleep(.3)
            self.look("sidebar")
            self.run_js("window.lociBack()")
        for kind in ("{}", "{action: {label: 'Take it back', run() {}}}", "{error: true}"):
            say = f"ui.toast({message}, {kind}); 1"
            self.run_js(say)
            self.look(f"message {kind[:8]}")
            self.run_js("document.querySelector('#choose-start').click(); document.querySelector('#choose-all').click()")
            self.look(f"message {kind[:8]} and what is chosen")
            self.run_js("document.querySelector('[data-selection=copy]').click(); document.querySelector('#upload-panel').hidden = false; document.querySelector('#upload-text').textContent = '" + LONG + "'")
            self.run_js(say)
            self.look(f"message {kind[:8]}, upload and hand")
            self.run_js("document.querySelector('#upload-panel').hidden = true; document.querySelector('#hand-drop').click()")
            self.close()
        self.run_js(f"ui.askConflict('{LONG}', {{more: true}}); ui.toast({message}, {{error: true}}); 1")
        self.look("a message over a window")
        self.assertTrue(self.run_js("document.querySelector('#conflict-dialog').contains(document.querySelector('.toast'))"))
        self.close()
        self.browser.errors.clear()


class PhoneLayout(Layout, BrowserCase):
    mobile = True


class SmallPhoneLayout(PhoneLayout):  # as well a phone with larger letters
    width = 320


class WideLettersLayout(PhoneLayout):  # every phone brings its own letters; these are among the widest there are
    letters = "DejaVu Sans, Verdana, sans-serif"


class SmallWideLettersLayout(WideLettersLayout):
    width = 320


class TabletLayout(PhoneLayout):
    width = 768


class DeskLayout(Layout, BrowserCase):
    width, language = 1280, "en"


if __name__ == "__main__":
    unittest.main()
