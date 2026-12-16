"""Pictures of every screen, to look at: `python3 tests/screens.py <folder>` (with LOCI_ALLOW_INSECURE=yes)."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import time

from cdp import Browser
from demo_world import build
from helpers import Installation


def click(browser, selector):
    browser.evaluate(f"document.querySelector({selector!r}).click()")


def tour(folder: Path) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="loci-second-") as second:
        installation = Installation(exclude=["Private"], more_roots={"family": Path(second)}, upload_bytes=50 * 1024**2)
        browser = Browser()
        try:
            build(installation.root)
            installation.finished_index("pond", 3)
            address = f"http://127.0.0.1:{installation.port}/"
            ready = "!document.querySelector('#file-area').hidden"

            def take(name):
                time.sleep(.45)
                browser.screenshot(folder / f"{name}.png")

            for label, width, height, mobile, accent in (("desk", 1440, 900, False, None), ("phone", 390, 844, True, None), ("dark", 1440, 900, False, "lavender"), ("tablet", 1024, 768, False, "blue"), ("signature", 1440, 900, False, "signature"), ("signature-dark", 1440, 900, False, "signature"), ("signature-phone", 390, 844, True, "signature")):
                browser.viewport(width, height, mobile)
                browser.navigate(address + "#/test")
                browser.evaluate("location.reload()")
                time.sleep(.8)
                browser.wait(ready)
                if accent:
                    browser.evaluate(f"document.querySelector('#setting-accent [value={accent}]').click()")
                    if label in ("dark", "signature-dark"):
                        browser.evaluate("(() => { const choice = document.querySelector('#setting-theme'); choice.value = 'dark'; choice.dispatchEvent(new Event('change')); })()")
                    else:
                        browser.evaluate("(() => { const choice = document.querySelector('#setting-theme'); choice.value = 'light'; choice.dispatchEvent(new Event('change')); })()")
                take(f"{label}-1-home")
                browser.evaluate("location.hash = '#/test/' + encodeURIComponent('Photos') + '/Summer%202023'")
                browser.wait("document.querySelectorAll('.file-card').length === 14")
                time.sleep(1)
                take(f"{label}-2-photos")
                view = "document.querySelector('[data-index=\"{}\"]')"
                browser.evaluate("".join(f"{view.format(index)}.querySelector('.file-open').dispatchEvent(new MouseEvent('click', {{bubbles: true, ctrlKey: true}}));" for index in (0, 1, 4)) if not mobile else "")
                if mobile:
                    browser.long_press("[data-index='0']")
                    browser.evaluate(f"{view.format(1)}.querySelector('.file-open').click()")
                take(f"{label}-3-chosen")
                click(browser, "[data-selection='cut']")
                browser.evaluate("location.hash = '#/test/House'")
                browser.wait("document.querySelectorAll('.file-card').length === 2")
                take(f"{label}-4-hand")
                click(browser, "#hand-drop")
                browser.evaluate("document.querySelector('#global-search').value = 'pond'; document.querySelector('#search-form').requestSubmit()")
                browser.wait("document.querySelectorAll('mark').length > 0")
                take(f"{label}-5-search")
                click(browser, ".file-menu")
                take(f"{label}-6-menu")
                browser.evaluate("document.querySelector('#context-menu').hidden = true; location.hash = '#/test'")
                browser.wait("document.querySelector('#page-title').textContent === 'Test files'")
                for name, selector in (("7-settings", "[data-action='settings']"), ("8-new", "[data-action='new']")):
                    click(browser, selector)
                    browser.wait("document.querySelector('dialog[open]')")
                    take(f"{label}-{name}")
                    if name == "7-settings":
                        browser.evaluate("document.querySelector('.privacy-section').scrollIntoView()")
                        take(f"{label}-7b-privacy")
                    browser.evaluate("document.querySelector('dialog[open]').close()")
                for name, file, action in (("9-editor", "Groceries.md", "Enter"), ("10-look", "View.jpg", " ")):
                    browser.evaluate(f"""[...document.querySelectorAll('.file-card')].find(card => card.dataset.key.endsWith({file!r})).querySelector('.file-open').dispatchEvent(new MouseEvent('click', {{bubbles: true, ctrlKey: true}}));
                      document.querySelector('#file-area').dispatchEvent(new KeyboardEvent('keydown', {{key: {action!r}, bubbles: true}}))""")
                    browser.wait("document.querySelector('dialog[open]')")
                    time.sleep(.5)
                    take(f"{label}-{name}")
                    click(browser, "dialog[open] [data-action='close-editor'], dialog[open] [data-close]")
                    browser.wait("!document.querySelector('dialog[open]')")
                browser.evaluate("document.querySelector('[data-selection-clear], [data-action=\"selection-clear\"]').click(); document.querySelector('[data-view=\"list\"]').click()")
                take(f"{label}-11-list")
                browser.evaluate("document.querySelector('[data-view=\"grid\"]').click()")
                time.sleep(.5)
            return browser.errors
        finally:
            browser.close()
            installation.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    found = tour(Path(sys.argv[1]))
    print(f"errors: {found}" if found else "no errors")
