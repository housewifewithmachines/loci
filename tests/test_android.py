"""The app on a phone wears the themes of the page: what it has to know beforehand is compared with the stylesheet here."""
import re
import unittest
from pathlib import Path

LOCI = Path(__file__).parents[1]
SOURCE = LOCI / "android/app/src/main"


class SplashTests(unittest.TestCase):
    def test_every_theme_has_its_first_picture_in_its_own_colour(self):
        css = (LOCI / "loci/static/tokens.css").read_text()
        plain, night = re.search(r"^:root \{(.*?)\}", css, re.S | re.M)[1], re.search(r'^:root\[data-theme="dark"\] \{(.*?)\}', css, re.S | re.M)[1]
        rules = {("saffron", "light"): plain, ("saffron", "dark"): night}
        rules |= {(name, "light"): rule for name, rule in re.findall(r'^:root\[data-accent="(\w+)"\] \{(.*?)\}', css, re.S | re.M) if "--canvas" in rule}
        rules |= {(name, "dark"): rule for name, rule in re.findall(r'^:root\[data-theme="dark"\]\[data-accent="(\w+)"\] \{(.*?)\}', css, re.S | re.M) if "--canvas" in rule}
        wanted = {f"{name}_{light}": re.search(r"--canvas: (#\w{6})", rule)[1].upper() for (name, light), rule in rules.items()}
        names = set(re.findall(r"^  (\w+): \['#", (LOCI / "loci/static/settings.js").read_text(), re.M)) | set(re.findall(r"(\w+): \['#", (LOCI / "loci/static/settings.js").read_text()))
        self.assertEqual({key.split("_")[0] for key in wanted}, names)
        splash = (SOURCE / "res/values/splash.xml").read_text()
        self.assertEqual(dict(re.findall(r'<style name="Splash_(\w+)" parent="Splash">\s*<item name="android:windowSplashScreenBackground">(#\w{6})</item>', splash)), wanted)
        activity = (SOURCE / "java/org/loci/app/LociActivity.java").read_text()
        self.assertEqual(set(re.findall(r'Map\.entry\("(\w+)", R\.style\.Splash_\1\)', activity)), set(wanted))

    def test_no_screen_of_the_app_has_a_colour_of_its_own(self):
        activity = (SOURCE / "java/org/loci/app/LociActivity.java").read_text()
        self.assertEqual(activity.count("getColor(R.color."), 6)  # the house look, and nothing else
        self.assertEqual(re.findall(r"set(?:Text|HintText|Background)Color\(0x", activity), [])


if __name__ == "__main__":
    unittest.main()
