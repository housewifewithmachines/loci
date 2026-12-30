"""Pictures of Loci for a website: the made-up archive of lore_world.py, the start in every theme, light and dark.
`python3 tests/showcase.py <folder>` (with LOCI_ALLOW_INSECURE=yes). Files: <theme>-<light|dark>.png, story-search-*.png, story-evening-*.png."""

from __future__ import annotations

from pathlib import Path
import sys
import time

from cdp import Browser
from helpers import Installation
from lore_world import build

THEMES = ("signature", "saffron", "coral", "sage", "blue", "lavender", "graphite")


def shoot(folder: Path) -> list[str]:
    installation = Installation(upload_bytes=50 * 1024**2)
    browser = Browser()
    try:
        build(installation.root)
        installation.json("POST", "/api/v1/name", {"root": "test", "name": "Home"})
        installation.finished_index()
        address = f"http://127.0.0.1:{installation.port}/"
        browser.viewport(1440, 900, False)
        browser.navigate(address + "#/test")
        browser.evaluate("location.reload()")
        time.sleep(.8)
        browser.wait("!document.querySelector('#file-area').hidden")
        for theme in THEMES:
            for light in ("light", "dark"):
                browser.evaluate(f"document.querySelector('#setting-accent [value={theme}]').click()")
                browser.evaluate(f"(() => {{ const choice = document.querySelector('#setting-theme'); choice.value = '{light}'; choice.dispatchEvent(new Event('change')); }})()")
                time.sleep(.6)
                browser.screenshot(folder / f"{theme}-{light}.png")
        for light in ("dark", "light"):  # the story, in Signature: what you remember, and the picture of that evening
            browser.evaluate("document.querySelector('#setting-accent [value=signature]').click()")
            browser.evaluate(f"(() => {{ const choice = document.querySelector('#setting-theme'); choice.value = '{light}'; choice.dispatchEvent(new Event('change')); }})()")
            browser.evaluate("location.hash = '#/test'")
            browser.wait("document.querySelector('#file-area') && !document.querySelector('#file-area').hidden")
            browser.evaluate("document.querySelector('#global-search').value = 'shoe'; document.querySelector('#search-form').requestSubmit()")
            browser.wait("document.querySelectorAll('mark').length > 0")
            time.sleep(.8)
            browser.screenshot(folder / f"story-search-{light}.png")
            browser.evaluate("""[...document.querySelectorAll('.file-card')].find(card => card.dataset.key.endsWith('IMG_20230812_2347.jpg')).querySelector('.file-open').dispatchEvent(new MouseEvent('click', {bubbles: true, ctrlKey: true}));
              document.querySelector('#file-area').dispatchEvent(new KeyboardEvent('keydown', {key: ' ', bubbles: true}))""")
            browser.wait("document.querySelector('dialog[open]')")
            time.sleep(1)
            browser.screenshot(folder / f"story-evening-{light}.png")
            browser.evaluate("document.querySelector('dialog[open]').close()")
        return browser.errors
    finally:
        browser.close()
        installation.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    found = shoot(Path(sys.argv[1]))
    print(f"errors: {found}" if found else "no errors")
