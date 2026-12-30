"""The front door in a real browser: from the first invitation to a second person who sees one folder."""

from __future__ import annotations

import os
from pathlib import Path
import unittest

from cdp import Browser
from helpers import Installation
from loci.store import OWNER


KEY = "document.querySelector('#person-link').value"
PICTURES = os.environ.get("LOCI_PICTURES")  # a folder: keeps what the screens look like


class DoorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.browser = Browser()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()

    def setUp(self):
        self.installation = Installation(own_login=True, log_password="", more={"links": [{"label": "Recipes <b>", "path": "/recipes/"}]})
        for path in ("Noor/Drawings", "Work"):
            (self.installation.root / path).mkdir(parents=True)
        (self.installation.root / "Noor/dragon.md").write_text("# Dragon\n")
        self.address = f"http://127.0.0.1:{self.installation.port}/"
        self.browser.errors.clear()
        self.browser.navigate(self.address)
        self.js("localStorage.clear()")
        self.browser.viewport(1200, 860, False)

    def tearDown(self):
        self.browser.navigate("about:blank")
        self.installation.close()
        refused = ("409 (Conflict)", "401 (Unauthorized)", "403 (Forbidden)", "400 (Bad Request)", "404 (Not Found)")
        self.assertEqual([error for error in self.browser.errors if not error.endswith(refused)], [])

    def js(self, script):
        return self.browser.evaluate(script)

    def click(self, selector):
        self.js(f"document.querySelector({selector!r}).click()")

    def fill(self, **values):
        for name, value in values.items():
            self.js(f"document.querySelector('#{name.replace('_', '-')}').value = {value!r}")

    def picture(self, name):
        if PICTURES:
            self.js("new Promise(done => setTimeout(done, 600))")
            self.browser.screenshot(Path(PICTURES) / f"{name}.png")

    def files(self, *names):
        self.browser.wait(f"!document.querySelector('#door-dialog').open && JSON.stringify([...document.querySelectorAll('[data-index] .file-name')].map(node => node.textContent.trim())) === JSON.stringify({list(names)!r})")

    def test_from_the_first_invitation_to_a_second_person(self):
        wait = self.browser.wait
        self.browser.navigate(self.address)
        wait("document.querySelector('#door-dialog').open")
        self.picture("door")
        self.js("document.querySelector('#door-dialog').dispatchEvent(new Event('cancel', {cancelable: true}))")
        self.assertTrue(self.js("document.querySelector('#door-dialog').open"))

        self.browser.navigate("about:blank")
        self.browser.navigate(f"{self.address}#welcome={self.installation.application.accounts.invite(OWNER)}")
        wait("document.querySelector('#door-title').textContent === 'Welcome to Loci'")
        self.assertNotIn("welcome", self.js("location.href"))
        self.fill(door_name="Kim", door_password="short")
        self.click("#door-submit")
        wait("document.querySelector('#door-error').textContent.includes('twelve') || document.querySelector('#door-error').textContent.includes('12')")
        self.fill(door_password="a sentence only Kim knows")
        self.picture("welcome")
        self.click("#door-submit")
        self.files("Noor", "Work")
        link = "(link => link && link.pathname + ' ' + link.textContent)(document.querySelector('.primary-nav a'))"
        self.assertEqual(self.js(link), "/recipes/ Recipes <b>")
        self.picture("link")

        self.click("[data-action='settings']")
        wait("document.querySelectorAll('.device-row').length === 1")
        self.assertEqual(self.js("document.querySelector('#account-name').textContent"), "Kim")
        self.picture("account")
        self.click("#account-people")
        wait("document.querySelectorAll('.person-row').length === 1")
        self.click("#people-new")
        self.fill(person_name="Noor")
        self.click("#person-add-folder")
        wait("document.querySelectorAll('#picker-list .picker-row').length === 2")
        self.click("#picker-list .picker-row")
        wait("document.querySelector('#picker-trail').textContent.includes('Noor')")
        self.click("#picker-submit")
        wait("document.querySelectorAll('.scope-row').length === 1")
        self.click("#person-submit")
        wait("!document.querySelector('#person-link-box').hidden")
        self.picture("person")
        link = self.js("document.querySelector('#person-link').value")
        self.click("#person-form [value='cancel']")
        self.picture("people")

        self.browser.viewport(390, 844, True)
        self.browser.navigate("about:blank")
        self.browser.navigate(link)
        wait("document.querySelector('#door-title').textContent === 'Welcome, Noor'")
        self.picture("phone-welcome")
        self.fill(door_password="i love dragons and cake")
        self.click("#door-submit")
        self.files("Drawings", "dragon.md")
        self.assertIsNone(self.js("document.querySelector('.primary-nav a')"))
        self.assertTrue(self.js("document.querySelector('[data-page=shared]').hidden"))
        self.click("[data-action='settings']")
        self.assertTrue(self.js("document.querySelector('#people-section').hidden && document.querySelector('#index-actions').hidden"))
        self.picture("phone-account")

    def test_an_agent_from_its_key_to_its_lines_in_the_log(self):
        wait = self.browser.wait
        self.browser.navigate("about:blank")
        self.browser.navigate(f"{self.address}#welcome={self.installation.application.accounts.invite(OWNER)}")
        wait("document.querySelector('#door-title').textContent === 'Welcome to Loci'")
        self.fill(door_name="Kim", door_password="a sentence only Kim knows")
        self.click("#door-submit")
        self.files("Noor", "Work")
        self.click("[data-action='settings']")
        self.click("#account-people")
        wait("!document.querySelector('#people-note').hidden && document.querySelector('#agent-new').hidden")
        self.click("[data-close='people-dialog']")
        self.click("#open-log")
        wait("document.querySelector('#log-submit').textContent === 'Make the log'")
        self.picture("log-new")
        self.fill(log_password="nobody reads this but me")
        self.click("#log-submit")
        wait("document.querySelectorAll('.log-row').length === 2")
        self.click("[data-close='log-dialog']")

        self.click("#account-people")
        wait("!document.querySelector('#agent-new').hidden")
        self.click("#agent-new")
        self.fill(person_name="Robin")
        self.click("#person-add-folder")
        wait("document.querySelectorAll('#picker-list .picker-row').length === 2")
        self.click("#picker-list .picker-row")
        wait("document.querySelector('#picker-trail').textContent.includes('Noor')")
        self.click("#picker-submit")
        wait("document.querySelectorAll('.scope-row').length === 1")
        self.click("#person-submit")
        wait("!document.querySelector('#person-link-box').hidden")
        self.picture("agent-key")
        ask = lambda question, **body: self.installation.json("POST", f"/api/agent/v1/{question}", body, headers={"Authorization": f"Bearer {self.js(KEY)}", "X-Loci-Why": "just looking"})
        place = ask("places")[1]["places"][0]["place"]
        ask("list", place=place)
        ask("read", place=place, path="dragon.md")
        ask("read", place="test", path="Work")
        self.click("#person-form [value='cancel']")
        self.picture("people-agent")
        self.click("[data-close='people-dialog']")

        self.click("#open-log")
        self.fill(log_password="wrong")
        self.click("#log-submit")
        wait("document.querySelector('#log-error').textContent.includes('not the password')")
        self.fill(log_password="nobody reads this but me")
        self.click("#log-submit")
        wait("document.querySelector('.log-list').textContent.includes('Read Noor/dragon.md')")
        text = self.js("document.querySelector('#log-dialog').textContent")
        for expected in ("The log is whole", "Refused: Work", "outside the allowed folders", "Looked in Noor", "just looking", "Robin was added", "A wrong password"):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.picture("log")
        self.click("[data-close='log-dialog']")
        wait("document.querySelector('.log-list').textContent + document.querySelector('#log-password').value === ''")

    def test_the_language_goes_along_with_the_person(self):
        # This test is about the Dutch translation: a browser that prefers Dutch shows Dutch until the person chose
        # English, and then English on every device. The Dutch texts below are the interface it expects.
        self.browser = Browser(language="nl-NL")
        self.addCleanup(self.browser.close)
        wait = self.browser.wait
        self.browser.navigate("about:blank")
        self.browser.navigate(f"{self.address}#welcome={self.installation.application.accounts.invite(OWNER)}")
        wait("document.querySelector('#door-title').textContent === 'Welkom bij Loci'")
        self.fill(door_name="Kim", door_password="a sentence only Kim knows")
        self.click("#door-submit")
        self.files("Noor", "Work")
        self.click("[data-action='settings']")
        self.js("(() => { const choice = document.querySelector('#setting-language'); choice.value = 'en'; choice.dispatchEvent(new Event('change')); })()")
        wait("document.documentElement?.lang === 'en' && document.querySelector('#settings-title').textContent === 'Settings' && !document.querySelector('#file-area').hidden")
        self.assertNotRegex(self.js("document.body.innerText"), r"\\b(bestanden|Prullenbak|Nieuw)\\b")
        self.click("[data-action='settings']")
        self.picture("english-settings")
        self.click("#settings-form [value='default']")
        self.js("document.querySelector('[data-page=trash]').click()")
        wait("document.querySelector('#file-area, body').textContent && document.body.innerText.includes('The trash is empty')")
        self.picture("english-trash")
        # Another device that prefers Dutch, until the person is known.
        self.js("(() => { const keys = localStorage.getItem('loci-keys'); localStorage.clear(); if (keys) localStorage.setItem('loci-keys', keys); })()")  # the login of this page stays
        self.browser.navigate("about:blank")
        self.browser.navigate(self.address)
        wait("document.documentElement?.lang === 'en' && !document.querySelector('#file-area').hidden")
        self.js("fetch('/api/v1/rename', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Loci-Request': 'fetch', 'X-Loci-Key': JSON.parse(localStorage.getItem('loci-keys')).api}, body: JSON.stringify({root: 'test', path: 'Noor', name: 'Work'})}).then(r => r.json()).then(b => { window.answer = b.message; })")
        wait("window.answer === 'There is already something with this name.'")
        self.js("(() => { const keys = localStorage.getItem('loci-keys'); localStorage.clear(); if (keys) localStorage.setItem('loci-keys', keys); })()")  # the login of this page stays

    def test_a_session_that_ends_asks_again_and_goes_on(self):
        store = self.installation.application.store
        self.browser.navigate("about:blank")
        self.browser.navigate(f"{self.address}#welcome={self.installation.application.accounts.invite(OWNER)}")
        self.browser.wait("document.querySelector('#door-title').textContent === 'Welcome to Loci'")
        self.fill(door_name="Kim", door_password="a sentence only Kim knows")
        self.click("#door-submit")
        self.files("Noor", "Work")
        store.connection.execute("DELETE FROM sessions")
        self.js("location.hash = '#/test/Noor'")
        self.browser.wait("document.querySelector('#door-dialog').open")
        self.assertEqual(self.js("document.querySelector('#door-name').value"), "Kim")
        self.fill(door_password="a sentence only Kim knows")
        self.click("#door-submit")
        self.files("Drawings", "dragon.md")
        self.click("#account-logout")
        self.browser.wait("document.querySelector('#door-dialog').open")
        self.assertEqual(self.js("document.querySelectorAll('[data-index]').length"), 0)


if __name__ == "__main__":
    unittest.main()
