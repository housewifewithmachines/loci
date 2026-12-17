"""Many photos as an archive of a real person has them, made up in numbers, for the bench (tests/bench.py --heavy).

The drawn pictures of bench_world.py are flat scenes that fit nothing else: the best of them for a question about
anything stood at 1.0 to 1.4 heights. On the owner's archive (150,181 files, `measure`, round 3, per-kind spread floor) the best photo for a question about
anything stood at 4.49, a right photo for the name of its album at 4.22, and a right document at 4.89: real photos are
of everyday things (a child's party, the sea, a dog in the woods), and everyday questions fit them. These are tuning
targets, not independent validation: the archive is fitted to them.

So these photos are made in numbers, not in pixels: the model's own numbers for a sentence that says what is on the
photo (the albums' captions, or an everyday one for the telephone's own photos), moved to where the model puts
pictures (the middle of the bench's drawn pictures), with noise. How much of each (TOWARD, OWN, NOISE) was tuned to the three numbers above under the per-kind spread floor
(the live units; Herstelronde 2 restored them after the shared floor moved the heights). The bench is tuned, not
independent confirmation; measure on the bench gives a right photo 3.95 and a right document about 4.42-4.49 in these
units. Each file
is a small picture of one colour, which says which photo it is (`Made`): so it goes through the whole of Loci (index,
thumbnails, days from the name, pieces) like any photo, and only the model's answer for it is made here.

What this cannot show: what real photos are like beyond these three numbers (people, light, bursts of near-alike
photos), nor real albums' names. It is a stand-in for the proportions, not for photos."""

from __future__ import annotations

import io
import os
from pathlib import Path
import random

# User-language data below: album names and what is on the photos, Dutch and English, as in a real archive.

# (album folder, what is on its photos: a few captions, the question for it in other words)
ALBUMS = [
    ("2019-07-20 Texel", ["strand met duinen en een vuurtoren", "kinderen spelen in de branding", "fietsen over de dijk bij de zee", "zeehonden op een zandbank"], "vakantie op een waddeneiland"),
    ("2021-02-13 Wintersport Oostenrijk", ["skiërs op een besneeuwde piste", "een skilift in de bergen", "chalet in de sneeuw", "warme chocolademelk in een berghut"], "skiën in de Alpen"),
    ("2022-06-18 Bruiloft Sanne en Joost", ["bruid en bruidegom bij het altaar", "gasten die dansen op een feest", "een bruidstaart met bloemen", "trouwringen aan de hand"], "het huwelijk van vrienden"),
    ("2020-12-25 Kerst bij oma", ["een versierde kerstboom met lichtjes", "familie aan een gedekte tafel", "cadeautjes onder de boom", "oma met een kleinkind op schoot"], "feestdagen in december met de familie"),
    ("2023-04-08 Dierentuin", ["een giraffe in het verblijf", "leeuwen in de zon", "kinderen kijken naar de olifanten", "pinguïns in het water"], "dagje uit naar de dieren"),
    ("2018-09-01 Verhuizing", ["verhuisdozen in een lege kamer", "een busje met meubels", "schilderen van een muur", "sleutels van het nieuwe huis"], "intrek in een andere woning"),
    ("2022-05-05 Moestuin", ["tomatenplanten in een kas", "een emmer vol aardappels", "zaaien in de volle grond", "courgettes aan de plant"], "groenten kweken in de tuin"),
    ("2017-08-14 Rome", ["het Colosseum in de zon", "een fontein op een plein", "pizza op een terras", "toeristen bij de Sint-Pieter"], "stedentrip naar Italië"),
    ("2024-03-23 Verjaardag Emma", ["een meisje blaast kaarsjes uit", "slingers en ballonnen in de kamer", "kinderen met feestmutsjes", "een cadeau openmaken"], "kinderfeestje van onze dochter"),
    ("2021-10-10 Herfstwandeling", ["paden vol gele bladeren in het bos", "paddenstoelen op een boomstam", "een hond rent door de bladeren", "mist tussen de bomen"], "wandelen tussen de bomen in oktober"),
    ("2016-07-02 Zeilen Friesland", ["een zeilboot op een meer", "mensen aan dek met zwemvesten", "een haven met masten", "zonsondergang boven het water vanaf de boot"], "varen met een boot op de Friese meren"),
    ("2023-11-25 Puppy Max", ["een jonge hond op een kleed", "puppy speelt met een bal", "hondje slaapt in een mand", "eerste wandeling aan de lijn"], "onze nieuwe hond toen hij klein was"),
    ("2020-04-30 Koningsdag", ["vrijmarkt op straat", "mensen in oranje kleding", "versierde straat met vlaggetjes", "kinderen verkopen speelgoed op een kleedje"], "oranjefeest in april"),
    ("2019-12-31 Oud en nieuw", ["vuurwerk boven de stad", "oliebollen op een schaal", "proosten met champagne", "sterretjes in de hand"], "jaarwisseling vieren"),
    ("2022-08-20 Camping Frankrijk", ["een tent op een camping", "koken op een gasbrander", "zwembad met kinderen", "stokbrood op een picknicktafel"], "kamperen in het zuiden"),
    ("2018-04-15 Keukenhof", ["velden met tulpen", "bollenvelden in kleuren", "een molen tussen de bloemen", "mensen fotograferen bloemen"], "bloemen kijken in de lente"),
    ("2023-06-10 Schoolreisje", ["een bus vol schoolkinderen", "kinderen in een pretpark", "juf met een groep kinderen", "picknick op het gras"], "uitje met de klas"),
    ("2021-07-24 Noorwegen", ["een fjord tussen steile bergen", "waterval langs de weg", "een rood houten huisje", "veerboot over het water"], "rondreis door Scandinavië"),
    ("2020-09-12 Verbouwing keuken", ["een oude keuken wordt gesloopt", "nieuwe kastjes worden geplaatst", "tegels zetten aan de wand", "de nieuwe keuken met een kookeiland"], "de keuken vernieuwen"),
    ("2024-02-03 Carnaval", ["verklede mensen op straat", "een praalwagen in een optocht", "een fanfare speelt muziek", "kinderen geschminkt als dieren"], "feest met verkleden in februari"),
    ("2019-05-18 Marathon", ["hardlopers aan de start", "een loper met een startnummer", "drinkpost langs het parcours", "een medaille na de finish"], "hardloopwedstrijd van 42 kilometer"),
    ("2022-01-22 Schaatsen", ["schaatsers op natuurijs", "een koek-en-zopie op het ijs", "kinderen met een slee", "bevroren sloot in de polder"], "op het ijs in de winter"),
    ("2017-10-28 Londen", ["een rode dubbeldekker bus", "de Big Ben bij de Theems", "een telefooncel in de straat", "wisseling van de wacht"], "weekend in Engeland"),
    ("2023-09-16 Diploma-uitreiking", ["student met een diploma in de hand", "afstudeerders met hoedjes", "ouders klappen in een zaal", "taart met gefeliciteerd"], "afstuderen van onze zoon"),
    ("2021-04-04 Pasen", ["beschilderde eieren in een mand", "paaseieren zoeken in de tuin", "een paasbrunch met broodjes", "een paashaas van chocolade"], "paasfeest met de kinderen"),
    ("2018-06-23 Fietstocht Limburg", ["fietsers op een heuvel", "een kasteel tussen weilanden", "vlaai op een terras", "fietsen langs de Maas"], "fietsvakantie in het zuiden van het land"),
    ("2024-07-13 Festival", ["publiek voor een podium", "een band speelt op het podium", "tenten op een festivalterrein", "lichtshow in het donker"], "muziek in de open lucht"),
    ("2020-06-06 Opa 80", ["opa met een taart met kaarsen", "familie op een groepsfoto", "toespraak aan tafel", "kleinkinderen geven een tekening"], "tachtigste verjaardag van grootvader"),
    ("2022-10-01 Paarden", ["een paard in de wei", "meisje op een pony", "manege met een rijbak", "paard wordt geborsteld"], "ponyrijden en de manege"),
    ("2016-12-10 Sinterklaas", ["Sinterklaas op een paard", "pepernoten en chocoladeletters", "schoen bij de open haard", "kinderen zingen voor de Sint"], "pakjesavond in december"),
]
# What the telephone's own photos are of: everyday things, the same in every archive.
EVERYDAY = [
    "een kat slaapt op de bank", "een hond in het park", "kinderen spelen in de tuin", "een bord met eten", "koffie op tafel",
    "de zee met golven", "een zonsondergang", "sneeuw in de straat", "een auto op de oprit", "een fiets tegen een muur",
    "mensen lachen aan tafel", "een selfie van twee mensen", "een verjaardagstaart", "bloemen in een vaas", "een boom in de wind",
    "een bonnetje van de winkel", "een whiteboard met aantekeningen", "een scherm met een foutmelding", "de achtertuin", "een regenachtige straat",
    "a child on a swing", "a cat on the windowsill", "dinner with friends", "a beach with people", "mountains in the distance",
    "a living room with a sofa", "a screenshot of a chat", "a train station platform", "groceries on the kitchen counter", "a baby sleeping",
    "a football match", "a playground", "a birthday party", "a dog on the beach", "a city street at night",
    "een broodje op een bord", "het uitzicht vanuit een raam", "een lege parkeerplaats", "de woonkamer met speelgoed", "een glas wijn",
    # People photograph papers and screens too: a bill, a letter, a timetable, a page of a manual.
    "foto van een factuur van de garage", "een brief van school op tafel", "a photo of a printed contract", "screenshot of train times on a phone",
    "een pagina uit de handleiding van de wasmachine", "a whiteboard with meeting notes", "een bord met openingstijden op de deur", "a map of the world on a wall",
    "een te koop bord voor een huis", "rozen in de tuin", "varens in de schaduw", "musicians on a stage at a concert", "a page of a history book",
    "een schermafbeelding van een foutmelding", "een tandartsstoel in de praktijk", "medicijnen op het aanrecht", "een voetbalwedstrijd op tv",
    "een kinderfeestje in de tuin", "vakantie aan zee", "een tent op het gras", "sneeuw op de bergtoppen", "een hond loopt in het bos",
]
TEN = 10  # photos in an album, per caption: forty in each
# How the numbers of a photo are made (`Made.vector`): from the middle of the drawn pictures, TOWARD times the way to what
# its caption says (an album's photo: OWN of its own caption, the rest an everyday one), plus NOISE times a random
# direction of length one. Tuned to the owner's numbers (see above) under the per-kind spread floor, with 3,000 of the
# telephone's own photos. Tuned, not independent: do not read its gains as proof of the units or the order.
TOWARD, OWN, NOISE = 1.3, 1.0, .6
LOOSE = 3000


class Made:
    """Which made-up photo a picture is: its colour. One colour per photo, in steps of eight, so a thumbnail (WEBP, JPEG)
    that moves a colour by a few still says the same number."""

    STEP = 8

    @classmethod
    def colour(cls, number: int) -> tuple[int, int, int]:
        return tuple(4 + cls.STEP * ((number // 32 ** place) % 32) for place in range(3))

    @classmethod
    def number(cls, picture: bytes) -> int | None:
        from PIL import Image

        try:
            seen = Image.open(io.BytesIO(picture)).convert("RGB").resize((4, 4)).getpixel((2, 2))
            corners = Image.open(io.BytesIO(picture)).convert("RGB").resize((4, 4)).getdata()
        except OSError:
            return None
        if any(abs(a - b) > 3 for pixel in corners for a, b in zip(pixel, seen)) or any(abs((value - 4) % cls.STEP - cls.STEP / 2) < 1 for value in seen):
            return None  # not of one colour (a drawn picture, a real photo), or between two steps
        return sum(round((value - 4) / cls.STEP) * 32 ** place for place, value in enumerate(seen))


def photos(loose: int) -> list[tuple[str, str]]:
    """(path, what is on it) of every made-up photo: the albums, and `loose` of the telephone's own."""
    found = []
    for folder, captions, _ in ALBUMS:
        day = folder[:10].replace("-", "")
        found += [(f"Heavy/{folder}/IMG_{day}_{1000 + number:04}.jpg", captions[number % len(captions)]) for number in range(TEN * len(captions))]
    draw_random = random.Random(5)
    for number in range(loose):
        day = f"20{16 + number % 9}{1 + number % 12:02}{1 + number % 28:02}"
        found.append((f"Heavy/Camera/IMG_{day}_{number:05}.jpg", draw_random.choice(EVERYDAY)))
    return found


def build(root: Path, loose: int = LOOSE) -> None:
    from PIL import Image

    for path, text in documents():
        if not (root / path).exists():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
            os.utime(root / path, (1_590_000_000,) * 2)
    for number, (path, _) in enumerate(photos(loose)):
        target = root / path
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        content = io.BytesIO()
        Image.new("RGB", (64, 48), Made.colour(number)).save(content, "JPEG", quality=95)
        target.write_bytes(content.getvalue())
        os.utime(target, (1_600_000_000 + number * 600,) * 2)


def documents() -> list[tuple[str, str]]:
    """Everyday texts that name what an album is of (a booking for Texel, a list for the wedding): in a real archive the
    words of an album's name stand in texts too, and those are found by their words. And documents whose name says what
    they are in words their text does not hold, beside a mail or a note that does hold them (TALKED): asked by its name,
    without the name, the document is found by its meaning only and the mail by its words."""
    return [(f"Heavy/Documenten/{name}", text) for name, text in MENTIONS] + [(f"Heavy/Post/{name}", text) for pair in TALKED for name, text in pair]


MENTIONS = [
    ("Boeking vakantiehuis.txt", "Bevestiging van uw boeking: vakantiehuis De Duinroos op Texel, 20 tot 27 juli. Aankomst na 15:00. Fietsen te huur bij de receptie. De boot vertrekt elk uur vanuit Den Helder."),
    ("Paklijst wintersport.md", "# Mee naar Oostenrijk\n\n- Skibroek en jas\n- Handschoenen, muts, skibril\n- Zonnebrand voor de piste\n- Skipas ophalen bij het verhuurbedrijf"),
    ("Speech getuige.txt", "Lieve Sanne en Joost, ik ken jullie allebei al sinds de middelbare school. Joost kwam altijd te laat, Sanne nooit. Vandaag was het andersom."),
    ("Menu kerstdiner.md", "# Kerst bij oma\n\nVoorgerecht: tomatensoep. Hoofdgerecht: rollade met rode kool en stoofpeertjes. Toetje: ijstaart. Oma wil om vijf uur eten."),
    ("Abonnement dierentuin.txt", "Uw jaarabonnement voor de dierentuin is verlengd tot april. Twee volwassenen en twee kinderen. Parkeren is inbegrepen."),
    ("Verhuizing checklist.md", "# Verhuizing\n\n- Adreswijziging bij de gemeente\n- Energie overzetten\n- Verhuisdozen ophalen\n- Sleutels oude huis inleveren"),
    ("Reisplan Rome.md", "# Rome\n\nDag 1: Colosseum en Forum. Dag 2: Vaticaan, vroeg reserveren. Dag 3: Trastevere en een kookcursus pasta."),
    ("Uitnodiging feestje Emma.txt", "Emma wordt 6! Kom je zaterdag van twee tot vijf? We gaan knutselen en er is taart. Graag even laten weten of je komt."),
    ("Huurcontract zeilboot.txt", "Huur van een zeilboot vanuit Sneek, Friesland, een week in juli. Borg 500 euro. Vaarbewijs niet nodig, zwemvesten aan boord."),
    ("Route Noorwegen.md", "# Noorwegen\n\nVan Bergen naar de Geirangerfjord, overnachten in hytter. Veerboten vooraf boeken. Tunnels zijn lang, tank op tijd."),
    ("Tickets Londen.txt", "Eurostar Amsterdam - Londen, vrijdag 08:16. Terug zondag 19:01. Hotel bij King's Cross, twee nachten."),
    ("Fietsroute Limburg.md", "# Limburg\n\nRondje Valkenburg, 62 kilometer, drie klimmetjes. Lunch in Epen. Terug langs de Geul."),
    ("Verlanglijst Sinterklaas.md", "# Lijstje voor Sinterklaas\n\n- Lego\n- Een boek over dinosaurussen\n- Chocoladeletter M"),
    ("Schema marathon.md", "# Marathon\n\nZestien weken schema. Lange duurloop op zondag tot 32 kilometer. Gels proberen tijdens de training, niet pas op de dag zelf."),
    ("Kaartjes festival.txt", "Uw kaarten voor het festival: drie dagen, inclusief camping. Polsbandje ophalen bij de ingang. Geen glas mee naar binnen."),
    ("Keuken offerte.txt", "Offerte nieuwe keuken met kookeiland, inductie en vaatwasser. Montage in september. Totaal 18.400 euro inclusief plaatsing."),
    ("Groepsapp familie.txt", "Wie neemt wat mee voor de verjaardag van Emma? Tante Ria bakt een taart, opa en oma komen om drie uur. Kerst vieren we dit jaar bij oma."),
    ("Jaaroverzicht uitjes.md", "# Uitjes\n\nMaart: dierentuin. April: Keukenhof en Koningsdag in de stad. Juni: schoolreisje naar het pretpark. December: Sinterklaas en oud en nieuw thuis."),
    ("Inschrijving hardloopwedstrijd.txt", "Bevestiging inschrijving marathon Rotterdam. Startvak C, startnummer per post. Neem je chip mee."),
    ("Carnaval kostuum.md", "# Carnaval\n\nDit jaar als piraten. Hoed, ooglapje, gestreept shirt. Optocht begint zondag om 13:11."),
    ("Manege rooster.txt", "Paardrijles op zaterdag om tien uur. Pony Bles is geblesseerd, Emma rijdt deze maand op Storm. Rijlaarzen niet vergeten."),
    ("Puppycursus.txt", "Puppycursus voor Max start op dinsdag, acht lessen. Neem snoepjes en een lange lijn mee. Inenting moet in het boekje staan."),
    ("Schaatsclub.txt", "De ijsbaan is open: schaatsen op woensdagmiddag voor de jeugd. Bij natuurijs gaat de tocht door de polder."),
    ("Diploma uitnodiging.txt", "Graag nodigen wij u uit voor de diploma-uitreiking van de opleiding op vrijdag 15 september in de aula."),
    ("Paasbrunch.md", "# Pasen\n\nBrunch om elf uur. Eieren verven met de kinderen op zaterdag. Paashaas van de bakker ophalen."),
    ("Verjaardag opa.txt", "Opa wordt 80! Feest in het dorpshuis, zaterdag vanaf twee uur. Iedereen neemt een foto of herinnering mee voor het boek."),
    ("Zeiltocht verslag.md", "# Zeilen\n\nDag drie: harde wind op het Sneekermeer, rif gestoken. Overnacht in de haven van Grou. Friesland op zijn mooist."),
    ("Herfstvakantie plannen.txt", "Herfstwandeling in de Veluwe met de hond, daarna pannenkoeken. In de herfstvakantie misschien naar Londen."),
]


class Synthetic:
    """A model service that answers for the made-up photos itself (`Made`), and asks the model for everything else."""

    def __init__(self, service, loose: int = LOOSE):
        self.service, self.made = service, photos(loose)
        self.known = None  # the middle of the drawn pictures, the middle of the captions, and each caption's numbers

    def __getattr__(self, name):
        return getattr(self.service, name)

    def vectors(self, kind: str, items: list, seconds: float = 300, *, size: int | None = None) -> list:
        numbers = [Made.number(item) if kind == "image" else None for item in items]
        numbers = [number if number is not None and number < len(self.made) else None for number in numbers]
        others = [item for item, number in zip(items, numbers) if number is None]
        asked = iter(self.service.vectors(kind, others, seconds, size=size) if others else [])
        return [next(asked) if number is None else self.vector(number, seconds) for number in numbers]

    def vector(self, number: int, seconds: float) -> list:
        import numpy

        if self.known is None:
            import bench_world

            drawn = []
            for label in sorted({label for _, label, _, _ in bench_world.SCENES} | {label for label, _, _ in bench_world.IMAGES}):
                content = io.BytesIO()
                bench_world.draw(label, 0).save(content, "PNG")
                drawn.append(content.getvalue())
            captions = sorted({caption for _, some, _ in ALBUMS for caption in some} | set(EVERYDAY))
            unit = lambda found: (found := numpy.asarray(found, dtype=numpy.float64)) / numpy.linalg.norm(found, axis=1, keepdims=True)  # noqa: E731
            pictures = unit(self.service.vectors("image", drawn, seconds))
            said = unit([vector for start in range(0, len(captions), 16) for vector in self.service.vectors("text", captions[start:start + 16], seconds)])
            self.known = pictures.mean(axis=0), said.mean(axis=0), dict(zip(captions, said))
        middle, usual, said = self.known
        path, caption = self.made[number]
        draw_random = random.Random(number)
        toward = said[caption] - usual
        if not path.startswith("Heavy/Camera/"):
            toward = OWN * toward + (1 - OWN) * (said[draw_random.choice(EVERYDAY)] - usual)
        noise = numpy.random.default_rng(number).standard_normal(len(middle))
        found = middle + TOWARD * toward + NOISE * noise / numpy.sqrt(len(middle))
        return (found / numpy.linalg.norm(found)).tolist()


def questions(control) -> list:
    """For each album, what it is of in other words: the photos in it are the right answers, and photos lead."""
    import bench_world

    return [bench_world.Question(asked, "album", {path for path, _ in photos(0) if path.startswith(f"Heavy/{folder}/")}, "photos", control(folder))
            for folder, _, asked in ALBUMS]

# (the document, whose text lacks a word of its name; a text that holds all of them, about it)
TALKED = [
    (("Offerte dakkapel.txt", "Wij bieden u aan: het plaatsen van een dakkapel van 3 meter breed op de achterzijde, inclusief kunststof kozijnen en afwerking. Prijs 9.850 euro, geldig dertig dagen."),
     ("Mail aannemer.txt", "Hoi, de offerte voor de dakkapel komt volgende week, zei Gerrit. Hij moest nog meten.")),
    (("Polis inboedel.txt", "Verzekerd bedrag 65.000 euro voor de spullen in uw woning, ook bij diefstal en waterschade. Eigen risico 100 euro. Premie per maand 11,40."),
     ("Notitie verzekeringen.md", "Polis inboedel opzoeken, die moet naar de tussenpersoon. Ook de opstalpolis checken.")),
    (("Jaaropgave pensioen.txt", "Overzicht van het opgebouwde ouderdomsvermogen per 31 december. Werkgeversbijdrage en eigen bijdrage samen 6.240 euro. Verwachte uitkering vanaf 68 jaar."),
     ("Belasting checklist.md", "# Nodig voor de aangifte\n\n- Jaaropgave salaris\n- Jaaropgave pensioen van mama\n- WOZ-beschikking")),
    (("Huurcontract garagebox.txt", "Ondergetekenden komen overeen dat box 14 aan de Kerkstraat wordt verhuurd voor 85 euro per maand, met een opzegtermijn van een maand."),
     ("Mail buurman.txt", "Het huurcontract voor de garagebox loopt in maart af, wil je hem nog verlengen?")),
    (("Garantiebewijs wasmachine.txt", "Op dit apparaat zit vijf jaar fabrieksgarantie op onderdelen en arbeidsloon. Bewaar de aankoopbon. Serienummer WM-58812."),
     ("Lijstje reparaties.md", "Wasmachine lekt weer. Garantiebewijs zoeken, volgens mij zit er nog garantie op.")),
    (("Notulen ouderavond.txt", "Aanwezig: twaalf ouders en de juf. Besproken: het schoolreisje, de luizencontrole en de nieuwe pauzeregels. Volgende keer in maart."),
     ("Groepsapp klas.txt", "Wie maakt de notulen van de ouderavond? Ik kan deze keer niet.")),
    (("Factuur loodgieter.txt", "Voor werkzaamheden aan de cv-ketel en het vervangen van een lekkende kraan brengen wij u 245 euro in rekening. Te voldoen binnen 14 dagen."),
     ("Uitgaven huis.md", "# Uitgaven\n\nFactuur loodgieter nog betalen. Schilder komt in mei.")),
    (("Recept lasagne.md", "Laagjes pastavellen, bolognesesaus en bechamel. Kaas erover en veertig minuten in de oven op 190 graden."),
     ("Weekmenu.md", "Maandag: recept lasagne van Sandra. Dinsdag: soep. Woensdag: pannenkoeken.")),
    (("Handleiding thermostaat.txt", "Druk twee seconden op de knop om het programma te kiezen. Met de draaiknop stelt u de temperatuur in. Vervang de batterijen elk jaar."),
     ("Vragen huurder.txt", "Waar is de handleiding van de thermostaat? Hij staat steeds op 15 graden.")),
    (("Rooster voetbal.txt", "Zaterdag 9:00 uit tegen VV Noord, verzamelen 8:00 bij het clubhuis. Rijders: familie De Vries en Bakker."),
     ("Mail trainer.txt", "Het rooster voetbal voor de tweede helft van het seizoen komt na de winterstop.")),
]
