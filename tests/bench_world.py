"""A made-up archive with questions whose right answers are known, for measuring the order of search (tests/bench.py).

Documents in Dutch and English on many subjects, files that only look alike, everyday noise, and drawn pictures. Every
right answer gets four questions: its name, a word from inside it, only the meaning in other words, and the other language.
Nobody ever wrote or said any of this.

The questions are split by answer: a third of the answers (and all their questions) is kept for the control at the end."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path
import random
import re
import sys

# User-language data below: the files and questions are Dutch and English on purpose, as in a real archive.

# (folder, name, text, a word from inside, the meaning in other words, the other language)
TARGETS = [
    ("Administratie/Huis", "Hypotheekofferte Lindenlaan.txt", "Offerte van Bank Zuid voor de woning aan de Lindenlaan 14. Rente 3,8 procent, twintig jaar vast, annuïteit. Bruto maandlasten ongeveer 1.240 euro. Het taxatierapport moet vóór 1 maart binnen zijn, anders vervalt het aanbod.",
     "taxatierapport", "wat gaan we per maand kwijt zijn aan de lening voor ons huis", "mortgage offer interest rate"),
    ("Administratie/Belasting", "Aangifte inkomstenbelasting 2025.md", "# Aangifte 2025\n\nHypotheekrente afgetrokken, giften aan de kerk opgegeven. Teruggave volgens de voorlopige berekening 812 euro. De Belastingdienst wil de jaaropgave van de pensioenuitkering nog zien.",
     "jaaropgave", "geld terugkrijgen van de fiscus over vorig jaar", "income tax return refund"),
    ("Administratie/Verzekering", "Schadeformulier fiets.txt", "Op 3 oktober is mijn elektrische fiets gestolen bij het station, ondanks het ringslot. Aangifte gedaan bij de politie, nummer 2025-118. Aankoopbon bijgevoegd: 2.150 euro. Graag vergoeding volgens de polis.",
     "ringslot", "mijn e-bike is weggenomen en ik wil het geld terug van de verzekeraar", "stolen bicycle insurance claim"),
    ("Administratie", "Energiecontract Groenstroom.txt", "Contract voor stroom en gas, drie jaar vast. Leveringstarief elektriciteit 0,27 per kWh, gas 1,18 per kuub. Terugleververgoeding voor de zonnepanelen 0,09. Opzegtermijn één maand.",
     "terugleververgoeding", "wat betalen we voor elektriciteit en verwarming", "energy contract solar panels"),
    ("Gezondheid", "Uitslag bloedonderzoek.txt", "Huisarts belde: het ijzergehalte (ferritine) is te laag, 9 microgram per liter. Advies: drie maanden ijzertabletten, met sinaasappelsap innemen, niet met koffie. Over twaalf weken opnieuw prikken.",
     "ferritine", "de dokter zegt dat ik bloedarmoede heb en pillen moet slikken", "blood test results iron deficiency"),
    ("Gezondheid", "Fysiotherapie knie oefeningen.md", "# Oefeningen\n\n- Kniebuigingen tegen de muur, 3 x 12\n- Traplopen op één been\n- Fietsen zonder weerstand, tien minuten\n\nNa de meniscusoperatie langzaam opbouwen. Bij zwelling koelen.",
     "meniscusoperatie", "revalidatie van mijn been na een ingreep", "knee physiotherapy exercises"),
    ("Recepten", "Erwtensoep van opa.md", "# Erwtensoep\n\nSpliterwten een nacht weken. Met een stuk krabbetjes, knolselderij, prei en wortel drie uur zachtjes laten trekken. Rookworst pas het laatste kwartier erbij. De lepel moet rechtop blijven staan.",
     "knolselderij", "dikke winterse groentepot met worst", "pea soup recipe"),
    ("Recepten", "Appeltaart.md", "# Appeltaart\n\nZanddeeg met boter, suiker en een ei. Goudrenetten in partjes, rozijnen geweld in rum, veel kaneel. Roosterdeeg erover en vijftig minuten op 175 graden.",
     "goudrenetten", "zoet gebak met fruit uit de oven", "apple pie recipe"),
    ("Recepten", "Pannenkoeken.md", "# Pannenkoeken\n\n500 gram bloem, een liter melk, drie eieren, snufje zout. Beslag een half uur laten rusten. Dun bakken in een hete pan met boter. Lekker met stroop of spek.",
     "beslag", "platte dingen bakken in een koekenpan voor de kinderen", "pancakes recipe"),
    ("Reizen", "Paklijst kamperen Ardennen.md", "# Paklijst\n\n- Tent en haringen\n- Slaapzakken en matjes\n- Gasbrander en pannetjes\n- Muggenspray\n- Regenjassen\n\nCamping aan de Ourthe, drie nachten.",
     "haringen", "wat moet er mee als we in het bos gaan overnachten", "camping packing list"),
    ("Reizen", "Treinreis naar Wenen.txt", "Nachttrein vanuit Amsterdam, vertrek 19:30, aankomst Wenen 09:45. Couchette met zes bedden gereserveerd. In Wenen naar het Belvedere en het Naschmarkt, terug via München.",
     "couchette", "slapend per spoor naar Oostenrijk", "night train to Vienna"),
    ("Werk", "Functioneringsgesprek Ingrid.md", "# Gesprek met Ingrid\n\nSterk in plannen en overzicht. Wil graag de cursus projectleiding volgen. Werkdruk is hoog in het voorjaar; afspraak om een stagiair aan te nemen. Volgend gesprek in september.",
     "stagiair", "jaarlijkse beoordeling van een medewerker", "employee performance review"),
    ("Werk", "Notulen verhuizing kantoor.md", "# Notulen\n\nHet kantoor gaat in mei naar de Havenstraat. Verhuisbedrijf ingehuurd, IT koppelt de netwerkkasten los op vrijdag. Iedereen pakt zijn eigen bureau in, dozen staan in de kantine.",
     "netwerkkasten", "afspraken over het overgaan naar een nieuw bedrijfspand", "office relocation meeting minutes"),
    ("School", "Spreekbeurt over bijen.md", "# Bijen\n\nEen bijenvolk heeft één koningin en duizenden werksters. De werksters dansen om te vertellen waar de bloemen zijn. Zonder bestuivers geen appels en geen aardbeien.",
     "werksters", "presentatie in de klas over insecten die honing maken", "school talk about bees"),
    ("School", "Rapport groep 7.txt", "Rekenen gaat goed, breuken nog oefenen. Begrijpend lezen boven het gemiddelde. Gedrag: behulpzaam, soms druk tijdens de instructie. Advies voor de eindtoets volgt in groep 8.",
     "breuken", "cijfers en opmerkingen van de juf over ons kind", "primary school report card"),
    ("Hobby", "Moestuin zaaikalender.md", "# Zaaikalender\n\nMaart: tuinbonen en peultjes buiten. April: wortels, radijs, sla. Mei: courgette en pompoen na de ijsheiligen. Tomaten pas eind mei in de kas.",
     "ijsheiligen", "wanneer stop ik welke groente in de grond", "vegetable garden sowing calendar"),
    ("Hobby", "Breipatroon trui.txt", "Patroon voor een raglantrui in maat 38. Naalden 4,5 mm, zes bollen merinowol. Boord in twee recht twee averecht, daarna tricotsteek. Mouwen in de rondte breien.",
     "averecht", "zelf een warme wollen trui maken met naalden", "knitting pattern sweater"),
    ("Hobby", "Aquarium onderhoud.txt", "Elke week twintig procent water verversen. Nitriet meten met de teststrips, moet nul zijn. Filter niet onder de kraan spoelen, dan sterven de bacteriën. De guppen krijgen twee keer per dag een snufje voer.",
     "nitriet", "zorgen voor de vissen in de bak", "aquarium maintenance fish tank"),
    ("Familie", "Uitnodiging bruiloft Sanne en Joost.txt", "Sanne en Joost gaan trouwen! Ceremonie op 21 juni om 14:00 in de Oude Kerk, daarna feest in de boerderij aan de dijk. Dresscode: zomers. Graag reageren vóór 1 mei.",
     "dresscode", "kaartje voor het huwelijk van vrienden", "wedding invitation"),
    ("Familie", "Testament notaris.txt", "Afspraak bij notaris Van Dalen over het testament. De kinderen erven gelijk, het huis blijft voor de langstlevende. Executeur: broer Peter. Kosten 650 euro inclusief akte.",
     "langstlevende", "wie krijgt wat als wij er niet meer zijn", "last will and testament"),
    ("Auto", "APK keuring Volkswagen.txt", "APK goedgekeurd met adviespunten: remschijven achter bijna op, ruitenwisser vervangen. Kilometerstand 148.230. Volgende keuring over een jaar. Rekening 89 euro.",
     "remschijven", "de jaarlijkse controle van de wagen bij de garage", "car inspection report"),
    ("Huis", "Verbouwing badkamer offerte.txt", "Offerte voor de badkamer: oude tegels eruit, inloopdouche met glazen wand, zwevend toilet, vloerverwarming. Tegelzetter begint in week 14. Totaal 14.600 euro inclusief btw.",
     "inloopdouche", "kosten om de wasruimte helemaal te vernieuwen", "bathroom renovation quote"),
    ("Huis", "Schoonmaakrooster.md", "# Rooster\n\nMaandag: stofzuigen boven. Woensdag: keuken en koelkast. Vrijdag: badkamer en wc. Zaterdag: ramen om de week. Wie overslaat doet de volgende keer de afwas.",
     "stofzuigen", "wie poetst wanneer in huis", "cleaning schedule chores"),
    ("Kerk", "Preek Pinksteren.txt", "Over de geest die als wind en vuur komt. De leerlingen spraken in talen die iedereen verstond. Wat betekent het om elkaar werkelijk te verstaan, in een tijd waarin iedereen langs elkaar heen praat?",
     "leerlingen", "toespraak in de dienst over elkaar begrijpen", "Pentecost sermon"),
    ("Work", "Quarterly sales report Q3.md", "# Q3\n\nRevenue grew 12 percent to 4.1 million, driven by the northern region. Churn fell to 3 percent. Marketing spend stayed flat. Forecast for Q4 is cautious because of the supply delays.",
     "churn", "how much money the company made this autumn", "kwartaalcijfers verkoop"),
    ("Work", "Onboarding checklist new developers.md", "# Onboarding\n\n1. Laptop and badge from facilities\n2. Access to the repository and the build server\n3. Pair with a buddy for the first week\n4. Read the architecture notes\n5. Ship one small fix before Friday",
     "buddy", "first days for a programmer who just joined the team", "inwerken nieuwe programmeurs"),
    ("Work", "Incident postmortem database outage.md", "# Postmortem\n\nOn 4 March the primary database ran out of disk space at 02:10. Replication stopped and the site was down for 47 minutes. Root cause: logs were never rotated. Action: alerts at 80 percent, rotate daily.",
     "replication", "why the website went down that night and what we learned", "storing database analyse"),
    ("Work", "Job offer letter.txt", "We are pleased to offer you the position of senior analyst. Starting salary 68,000 per year, 25 days of leave, pension scheme and a laptop. Please sign and return before the end of the month.",
     "pension", "they want to hire me and this is what they pay", "aanbod nieuwe baan salaris"),
    ("Health", "Running training plan half marathon.md", "# Twelve weeks\n\nThree easy runs and one long run each week. Long run grows from 8 to 18 kilometres. Intervals on Thursday: 6 x 800 metres. Taper in the last ten days.",
     "intervals", "getting ready to jog twenty-one kilometres", "trainingsschema halve marathon"),
    ("Health", "Allergy notes.txt", "Severe allergy to peanuts and cashews. Carry two epinephrine pens at all times. Mild reaction to cats. Hay fever from birch pollen in April; antihistamine in the morning.",
     "epinephrine", "what I must never eat and what to do when I react", "allergie pinda's"),
    ("Recipes", "Sourdough bread.md", "# Sourdough\n\nFeed the starter the night before. 500 g flour, 350 g water, 100 g starter, 10 g salt. Stretch and fold four times, proof overnight in the fridge, bake in a dutch oven at 250 degrees.",
     "starter", "making a loaf with wild yeast", "zuurdesembrood bakken"),
    ("Recipes", "Thai green curry.md", "# Green curry\n\nFry the paste in coconut cream until fragrant. Add chicken, aubergine and bamboo shoots. Season with fish sauce and palm sugar, finish with basil and lime leaves.",
     "aubergine", "spicy Asian dish with coconut milk", "groene curry recept"),
    ("Travel", "Iceland itinerary.md", "# Iceland, ten days\n\nReykjavik, then the Golden Circle: Thingvellir, Geysir, Gullfoss. Along the south coast to the glacier lagoon. Book the hot spring in advance. Rent a four by four for the gravel roads.",
     "Gullfoss", "road trip plan through a cold volcanic island", "reisschema IJsland"),
    ("Travel", "Passport renewal.txt", "Passport expires in May. Appointment at the town hall on 12 February, bring the old passport and a recent photo. Fee 84 euro. Ready after five working days; collect in person.",
     "expires", "new travel document before it runs out", "paspoort verlengen"),
    ("Travel", "Flight booking Lisbon.txt", "Booking reference QX7R2P. Amsterdam to Lisbon on 3 April, 07:15, seat 14C, one cabin bag. Return 8 April at 18:40. Hotel in Alfama, breakfast included.",
     "Alfama", "plane tickets for the trip to Portugal", "vliegtickets Lissabon"),
    ("Home", "Boiler manual notes.md", "# Boiler\n\nPressure should be between 1.5 and 2 bar. If it drops, refill via the filling loop under the boiler. Error code F28 means no ignition: check the gas tap. Service every year in October.",
     "ignition", "what to do when the central heating stops working", "cv-ketel handleiding storing"),
    ("Home", "Moving house checklist.md", "# Moving\n\n- Notify the municipality of the new address\n- Transfer internet and energy\n- Book the van for Saturday\n- Label boxes per room\n- Leave the keys with the landlord",
     "landlord", "everything to arrange before going to the new place", "verhuizing checklist"),
    ("Garden", "Pruning roses.md", "# Roses\n\nPrune in March when the forsythia blooms. Cut just above an outward bud, at an angle. Remove dead and crossing stems. Climbing roses only lightly; feed with manure afterwards.",
     "forsythia", "cutting back the flowers with thorns in spring", "rozen snoeien"),
    ("Garden", "Pond with frogs.md", "# The pond\n\nDug in April, 80 cm deep in the middle, with a shallow edge so hedgehogs can get out. Water lilies and marsh marigold planted. In June the first frogs and dragonflies arrived.",
     "hedgehogs", "making a small water feature for wildlife in the yard", "vijver aanleggen kikkers"),
    ("Finance", "Household budget 2026.md", "# Budget\n\nNet income 4,300 a month. Rent 1,150, groceries 600, insurance 280, savings 500, childcare 420. Small buffer for the car. Cancel two streaming subscriptions.",
     "childcare", "how we spend our monthly money", "huishoudbudget"),
    ("Finance", "Pension statement.txt", "Annual pension statement. Accrued so far: 18,400 per year from age 68. Partner pension included. Contributions this year 6,200, of which the employer paid two thirds.",
     "accrued", "how much I will get when I stop working", "pensioenoverzicht"),
    ("Hobby", "Guitar practice log.md", "# Practice\n\nMonday: barre chords, F still buzzes. Wednesday: fingerpicking pattern for the folk song, metronome at 80. Saturday: played along with the record, changed strings.",
     "metronome", "learning to play the six string instrument", "gitaar oefenen"),
    ("Hobby", "Birdwatching notes.md", "# Birds\n\nEarly morning at the marsh: a grey heron, two spoonbills, a kingfisher flashing past. Heard but not seen: a bittern booming in the reeds. Binoculars fogged up in the cold.",
     "spoonbills", "which feathered animals I spotted at the wetland", "vogels kijken"),
    ("Family", "Letter to grandmother.txt", "Dear Granny, thank you for the scarf you knitted, it is lovely and warm. School is fine; I joined the swimming club. We will visit at Easter and Mum will bring your favourite cake.",
     "scarf", "a note of thanks to my grandma", "brief aan oma"),
    ("Pets", "Puppy vaccination schedule.md", "# Vaccinations\n\nAt 6 weeks: parvo and distemper. At 9 weeks: second round plus leptospirosis. At 12 weeks: rabies, needed for travel abroad. Deworm every month until six months old.",
     "distemper", "jabs the young dog needs from the vet", "inenting puppy"),
    ("Study", "Thesis outline.md", "# Outline\n\n1. Introduction: why cities flood more often\n2. Literature on green roofs and water squares\n3. Method: rainfall data and three case studies\n4. Results\n5. Discussion and advice for the municipality",
     "rainfall", "structure of my graduation research on urban water", "scriptie opzet"),
    ("Study", "Lecture notes photosynthesis.md", "# Photosynthesis\n\nLight reactions in the thylakoid membrane make ATP and NADPH. The Calvin cycle in the stroma fixes carbon dioxide into sugar. Chlorophyll absorbs red and blue, reflects green.",
     "thylakoid", "how plants turn sunlight into food", "fotosynthese college"),
]

# Files that look like an answer and are not: the same subject, other content.
ALIKE = [
    ("Administratie/Huis", "Huurcontract studentenkamer.txt", "Huurcontract voor de kamer van Mila in Utrecht. Kale huur 520 euro, servicekosten 60. Borg twee maanden. Opzegtermijn een maand."),
    ("Administratie/Belasting", "Aangifte 2023.md", "# Aangifte 2023\n\nZelf ingevuld, niets bijzonders. Bijbetalen 112 euro."),
    ("Administratie/Verzekering", "Polis inboedel.txt", "Inboedelverzekering, eigen risico 250 euro. Dekking brand, storm en inbraak. Kostbaarheden tot 6.000 euro."),
    ("Recepten", "Tomatensoep.md", "# Tomatensoep\n\nTomaten, ui, knoflook, bouillon. Pureren en balletjes erin."),
    ("Recepten", "Boterkoek.md", "# Boterkoek\n\nBloem, roomboter, basterdsuiker, ei. Plat in de vorm en goudbruin bakken."),
    ("Reizen", "Hotels Rome.txt", "Hotel bij de Spaanse Trappen, vier nachten. Ontbijt niet inbegrepen. Vaticaan op dinsdag."),
    ("Gezondheid", "Tandarts afspraak.txt", "Halfjaarlijkse controle bij de tandarts op 9 januari, 10:15. Gaatje links boven."),
    ("Werk", "Notulen teamoverleg januari.md", "# Teamoverleg\n\nVakantieplanning, nieuwe koffiemachine, de kerstborrel was te laat afgelopen."),
    ("School", "Spreekbeurt over haaien.md", "# Haaien\n\nHaaien bestaan al 400 miljoen jaar. Ze hebben geen botten maar kraakbeen."),
    ("Hobby", "Haakpatroon sjaal.txt", "Haakpatroon voor een sjaal met stokjes, haaknaald 5 mm, drie bollen katoen."),
    ("Work", "Quarterly sales report Q2.md", "# Q2\n\nRevenue flat at 3.7 million. New hires in support. Office plants watered."),
    ("Work", "Incident note printer.md", "# Printer\n\nThe third floor printer jams on thick paper. Facilities ordered a new tray."),
    ("Recipes", "Banana bread.md", "# Banana bread\n\nThree ripe bananas, flour, eggs, baking soda. Bake for an hour."),
    ("Travel", "Norway cabin.md", "# Cabin\n\nA wooden cabin near Bergen for a week in July. Bring rain gear and fishing rods."),
    ("Home", "Washing machine warranty.txt", "Washing machine bought 2024, two years warranty, receipt in the blue folder."),
    ("Garden", "Lawn care.md", "# Lawn\n\nMow weekly from April, fertilise in May and September, scarify in spring."),
    ("Finance", "Savings goals.md", "# Savings\n\nEmergency fund first, then the holiday, then a new bike."),
    ("Hobby", "Piano lessons.md", "# Piano\n\nScales in C and G major, a little Bach minuet, lessons on Tuesday."),
    ("Pets", "Cat food notes.md", "# Cat\n\nWet food in the morning, dry food at night, no milk."),
    ("Study", "Lecture notes cell division.md", "# Mitosis\n\nProphase, metaphase, anaphase, telophase. Chromosomes line up in the middle."),
]

# Everyday noise: notes that are about everything and nothing.
NOISE_NL = ["Vandaag lang vergaderd, weinig besloten.", "Boodschappen: melk, brood, kaas en koffie.", "Het regende de hele dag, de kinderen speelden binnen.",
            "Morgen de vuilnisbak aan de straat zetten.", "Bellen met de gemeente over de parkeervergunning.", "De buren hebben een nieuwe schutting.",
            "Wasmachine draait, daarna de was ophangen.", "Om drie uur een afspraak, niet vergeten.", "Thee gezet en de krant gelezen.",
            "De trein had twintig minuten vertraging.", "Lijstje voor het weekend: opruimen, zolder, fietsband.", "Wachtwoord van de router staat op de achterkant.",
            "Verjaardagskaart sturen naar tante Els.", "Kapper verzet naar donderdag.", "Zolder opgeruimd, drie dozen naar de kringloop."]
NOISE_EN = ["Long meeting today, nothing decided.", "Groceries: milk, bread, cheese and coffee.", "It rained all day, the kids played inside.",
            "Remember to put the bins out tomorrow.", "Call the council about the parking permit.", "The neighbours put up a new fence.",
            "Laundry is running, hang it up after.", "Appointment at three, do not forget.", "Made tea and read the paper.",
            "The train was twenty minutes late.", "Weekend list: tidy up, attic, bike tyre.", "Router password is on the back.",
            "Send a birthday card to aunt Margot.", "Haircut moved to Thursday.", "Cleared the attic, three boxes to the charity shop."]

# (folder, label, how many, the name in other words, the other language). The folder is a photo album with a day.
SCENES = [
    ("2025-06-14 Zonsondergang Texel", "sunset", "zon die ondergaat boven het water", "sunset over the sea"),
    ("2024-08-12 Sterrennacht", "night", "maan en sterren in het donker", "night sky with moon and stars"),
    ("2025-04-20 Boom in de wei", "tree", "eenzame eik op een groen grasveld", "a single tree in a green field"),
    ("2024-12-28 Sneeuwpop", "snowman", "winterse dag met een figuur van witte ballen", "snowman in the garden"),
    ("2025-03-02 Verjaardagstaart", "cake", "gebak met brandende kaarsjes", "birthday cake with candles"),
    ("2024-11-09 Schaaktoernooi", "chess", "zwart wit geblokt speelbord", "chess board"),
    ("2025-09-01 Ons nieuwe huis", "house", "woning met een rood dak en een voordeur", "our new house"),
    ("2025-04-27 Koningsdag vlag", "flag", "rood wit blauw gestreepte driekleur", "Dutch flag"),
    ("2024-07-07 Feest ballonnen", "balloons", "gekleurde luchtballetjes aan touwtjes", "party balloons"),
    ("2025-01-15 Verkeerslicht", "traffic", "stoplicht dat op rood staat", "traffic light"),
]
# A code or a number the model cannot place, inside a text it did read: (path, the code).
CODES = [("Travel/Flight booking Lisbon.txt", "QX7R2P"), ("Home/Boiler manual notes.md", "F28")]
# Files the model never reads (tables): found by their words only. (folder, name, text, a word from inside)
UNREAD = [
    ("Finance", "transactions 2025.csv", "date,description,amount\n2025-03-01,Albert Heijn,-54.20\n2025-03-02,Salaris,2450.00\n2025-03-04,Vattenfall,-112.00\n2025-03-09,Zorgverzekeraar,-138.50\n", "Vattenfall"),
    ("Hobby", "zaden voorraad.csv", "soort;aantal;houdbaar tot\nsnijbiet;2;2026\npastinaak;1;2025\nkapucijners;3;2027\n", "pastinaak"),
    ("Werk", "rooster december.tsv", "naam\tmaandag\tdinsdag\nIngrid\tvroege dienst\tvrij\nKarim\tlate dienst\tnachtdienst\n", "nachtdienst"),
]
# Pictures without a day (a scan, a download): their own kind on the screen. (label, file stem, question in other words, other language)
IMAGES = [("bars", "staafdiagram omzet per maand", "bar chart"), ("pie", "taartdiagram verdeling", "pie chart"), ("sign", "uithangbord van de bakker", "bakery sign")]
# A question with a time: the photos of then are meant.
PERIODS = [("zonsondergang juni 2025", "sunset"), ("sneeuw 2024", "snowman"), ("ballonnen 2024", "balloons"), ("huis 2025", "house")]
# One word about something, in other words than the file, its name or its folder: (the name of the file or the label of
# the picture, the word, what has to lead). The most common question there is; FAINT_WORD holds for it.
ONE_WORD = [
    ("Uitslag bloedonderzoek.txt", "bloedarmoede", "documents"), ("Schadeformulier fiets.txt", "diefstal", "documents"),
    ("Erwtensoep van opa.md", "snert", "documents"), ("Appeltaart.md", "gebak", "documents"), ("Pannenkoeken.md", "flensjes", "documents"),
    ("Treinreis naar Wenen.txt", "Oostenrijk", "documents"), ("Spreekbeurt over bijen.md", "honing", "documents"),
    ("Breipatroon trui.txt", "sweater", "documents"), ("Aquarium onderhoud.txt", "vissen", "documents"), ("Moestuin zaaikalender.md", "groenten", "documents"),
    ("Pond with frogs.md", "amphibians", "documents"), ("Guitar practice log.md", "strumming", "documents"), ("Birdwatching notes.md", "ornithology", "documents"),
    ("Puppy vaccination schedule.md", "veterinarian", "documents"), ("Lecture notes photosynthesis.md", "botany", "documents"),
    ("Household budget 2026.md", "expenses", "documents"), ("Pension statement.txt", "retirement", "documents"),
    ("sunset", "sunset", "photos"), ("night", "moon", "photos"), ("tree", "oak", "photos"), ("snowman", "snowman", "photos"), ("cake", "birthday", "photos"),
    ("chess", "chess", "photos"), ("house", "home", "photos"), ("flag", "flag", "photos"), ("balloons", "party", "photos"), ("traffic", "stoplicht", "photos"),
    ("bars", "grafiek", "images"), ("pie", "taartdiagram", "images"), ("sign", "bakery", "images"),
]

# Long texts (minutes, a field diary, a manual): many pieces of everyday sentences on any subject, so a file's best piece
# is the best of many. One paragraph in each is what a question is about. (folder, name, language, the paragraph, the question)
LONG = [
    ("Vereniging", "Notulen ledenvergadering 2024.md", "nl",
     "De kascommissie heeft de boeken van de penningmeester gecontroleerd. Alle bonnen waren aanwezig, het saldo klopt tot op de cent, en de commissie stelt voor het bestuur decharge te verlenen.",
     "controle van de financiën van de club"),
    ("Vereniging", "Jaarverslag dorpshuis.md", "nl",
     "In september is de oude cv-ketel in de grote zaal vervangen door een warmtepomp. De installateur heeft ook de radiatoren doorgespoeld; de stookkosten moeten volgend jaar een derde lager zijn.",
     "nieuwe verwarming in het gebouw"),
    ("Travel", "Field diary Scotland.md", "en",
     "On the fourth day we climbed the spiral stairs of the lighthouse at the end of the peninsula. The keeper showed us the huge lens that turns all night and warns ships off the rocks.",
     "visiting the tower that guides boats at night"),
    ("Home", "House manual everything.md", "en",
     "The water softener in the garage needs a bag of salt pellets every two months. If the water tastes salty, run the regeneration cycle by hand and check the brine tank for a salt bridge.",
     "keeping the machine that makes hard water soft working"),
    ("Vereniging", "Logboek camping 2019-2024.md", "nl",
     "Op de laatste avond van het seizoen ging de stroom op het hele terrein uit. Met zaklampen hebben we de kampeerders naar het toiletgebouw gebracht, en de elektricien vond een doorgebrande zekering in de verdeelkast.",
     "stroomstoring op het kampeerterrein"),
]
# About how many pieces of 1,200 characters each long text has; the last as many as Loci makes of one file (MOST_PIECES).
LONG_PIECES = {"Logboek camping 2019-2024.md": 300}
SLOTS = {
    "nl": (["De buurman", "Mijn zus", "Het bestuur", "Oma", "De monteur", "Een collega", "De juf", "Iedereen", "De voorzitter", "Onze zoon"],
           ["praatte lang over", "vergat", "regelde", "las iets over", "maakte een foto van", "klaagde over", "zocht", "betaalde voor", "dacht na over", "lachte om"],
           ["de parkeerplaats", "het weer", "de nieuwe fietsenstalling", "de rekening van de bakker", "een oude film", "de vakantie in Frankrijk", "de lekkende dakgoot",
            "het voetbal", "de verjaardag van tante", "de prijs van benzine", "de bibliotheek", "het concert in de kerk", "de groenteboer", "de verbouwing", "een kapotte lamp"],
           ["op dinsdag", "na het eten", "in de pauze", "vorige week", "met veel plezier", "zonder succes", "tot laat in de avond", "bij de koffie"]),
    "en": (["The neighbour", "My sister", "The committee", "Grandpa", "The plumber", "A colleague", "The teacher", "Everyone", "The chairman", "Our son"],
           ["talked at length about", "forgot", "arranged", "read something about", "took a photo of", "complained about", "looked for", "paid for", "thought about", "laughed at"],
           ["the car park", "the weather", "the new bike shed", "the baker's bill", "an old film", "the holiday in France", "the leaking gutter", "the football",
            "auntie's birthday", "the price of petrol", "the library", "the concert in the church", "the greengrocer", "the renovation", "a broken lamp"],
           ["on Tuesday", "after dinner", "during the break", "last week", "with great pleasure", "without success", "until late at night", "over coffee"]),
}


def long_text(name: str, language: str, paragraph: str) -> str:
    """Many everyday paragraphs, the same every time, with the one that matters somewhere in the middle."""
    who, did, what, when = SLOTS[language]
    draw_random, paragraphs = random.Random(name), []
    while sum(map(len, paragraphs)) < LONG_PIECES.get(name, 40) * 1000:
        paragraphs.append(" ".join(f"{draw_random.choice(who)} {draw_random.choice(did)} {draw_random.choice(what)} {draw_random.choice(when)}." for _ in range(draw_random.randint(4, 8))))
    paragraphs.insert(len(paragraphs) // 2, paragraph)
    return f"# {Path(name).stem}\n\n" + "\n\n".join(paragraphs)


# Nothing in the archive is about these.
NOTHING = ["kwantumfysica tentamen", "recept voor sushi", "quarterly tax filing in Germany", "paardrijles op zaterdag", "volcano eruption on Hawaii",
           "skateboard tricks", "Romeinse keizers", "jazz saxophone solo",
           # One word each: then FAINT_WORD holds, not FAINT.
           "kwantumfysica", "sushi", "vulkaanuitbarsting", "skateboard", "gladiatoren", "saxofoon", "astronomie", "origami",
           "paragliding", "harp", "sumoworstelen", "bowling", "yoga", "olifant", "tsunami", "kickboksen"]


MONTHS = {"januari": 1, "juni": 6, "december": 12}


@dataclass
class Question:
    text: str
    sort: str  # name, word, meaning, language, one_word, long, period, nothing; code and unread: a word the model cannot place, or in a file it never reads
    right: set  # paths of the right answers
    leading: str | None  # what has to stand first on the screen: photos, documents or images
    control: bool


def _control(key: str) -> bool:
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % 3 == 0


def _name_words(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|\d+", " ", Path(name).stem)).strip()


def questions() -> list[Question]:
    found = []
    for folder, name, text, word, meaning, other in TARGETS:
        path, control = f"{folder}/{name}", _control(name)
        assert word.split()[0].lower() in text.lower(), name
        for sort, asked in (("name", _name_words(name)), ("word", word.split()[0]), ("meaning", meaning), ("language", other)):
            found.append(Question(asked, sort, {path}, "documents", control))
    for path, code in CODES:
        found.append(Question(code, "code", {path}, "documents", _control(Path(path).name)))
    for folder, name, _, word in UNREAD:
        found.append(Question(word, "unread", {f"{folder}/{name}"}, "documents", _control(name)))
    for folder, label, meaning, other in SCENES:
        # The album itself is as right as a photo in it when its name is asked: opening it is what was wanted. A folder is
        # never found by its meaning (it has no numbers), so for the other questions only the photos count.
        photos, control = {path for path, kind in pictures() if kind == label}, _control(label)
        for sort, asked, right in (("name", re.sub(r"^[\d-]+ ", "", folder), {f"Foto's/{folder}", *photos}), ("meaning", meaning, photos), ("language", other, photos)):
            found.append(Question(asked, sort, right, "photos", control))
    for label, meaning, other in IMAGES:
        right, control = {path for path, kind in pictures() if kind == label}, _control(label)
        found += [Question(meaning, "meaning", right, "images", control), Question(other, "language", right, "images", control)]
    for asked, label in PERIODS:
        # Only the photos taken then (the day is in the name, as a telephone writes it). Not the album, whose name holds the
        # word and the time: folders stand first on the screen, so with it every period question had MRR 1 (round 4).
        words = asked.split()
        month = MONTHS.get(words[-2]) if len(words) > 2 else None
        then = f"{words[-1]}{month:02}" if month else words[-1]
        right = {path for path, kind in pictures() if kind == label and Path(path).name[4:4 + len(then)] == then}
        found.append(Question(asked, "period", right, "photos", _control(label)))
    files = {name: (folder, text) for folder, name, text, *_ in TARGETS}
    for answer, word, leading in ONE_WORD:
        if leading == "documents":
            folder, text = files[answer]
            assert word.lower() not in f"{folder}/{answer} {text}".lower(), word  # else it is found by its letters
            right = {f"{folder}/{answer}"}
        else:
            right = {path for path, kind in pictures() if kind == answer}
            assert all(word.lower() not in path.lower() for path in right), word
        found.append(Question(word, "one_word", right, leading, _control(answer)))
    for folder, name, _, _, asked in LONG:
        found.append(Question(asked, "long", {f"{folder}/{name}"}, "documents", _control(name)))
    found += [Question(asked, "nothing", set(), None, _control(asked)) for asked in NOTHING]
    return found


def pictures() -> list[tuple[str, str]]:
    """(path, what is on it): five in the album of each scene, one more among the telephone's own, and the pictures without a day."""
    found = []
    for number, (folder, label, _, _) in enumerate(SCENES):
        found += [(f"Foto's/{folder}/IMG_{folder[:10].replace('-', '')}_{12 + variant:02}{number:02}00.jpg", label) for variant in range(5)]
        found.append((f"Foto's/Camera/IMG_2025{1 + number % 9:02}{10 + number:02}_0930{number:02}.jpg", label))
    for number, (label, _, _) in enumerate(IMAGES):
        found += [(f"Downloads/scan_{number * 10 + variant:04}.png", label) for variant in range(3)]
    return found


def draw(label: str, variant: int):
    """A picture of the scene, made by hand: shapes and colours, a little different every time. Not a photograph."""
    from PIL import Image, ImageDraw, ImageFilter

    draw_random = random.Random(f"{label}{variant}")
    width, height = 640, 480
    shift = lambda value, spread=25: max(0, min(255, value + draw_random.randint(-spread, spread)))  # noqa: E731
    colour = lambda *rgb: tuple(shift(value) for value in rgb)  # noqa: E731
    image = Image.new("RGB", (width, height), colour(135, 190, 235))
    pen = ImageDraw.Draw(image)
    x, y = draw_random.randint(-60, 60), draw_random.randint(-30, 30)
    if label == "sunset":
        for row in range(height // 2 + y):
            pen.line([(0, row), (width, row)], fill=(250, max(0, 200 - row // 2), max(0, 120 - row // 2)))
        pen.ellipse([250 + x, 180 + y, 390 + x, 320 + y], fill=colour(255, 220, 80))
        pen.rectangle([0, height // 2 + y, width, height], fill=colour(30, 70, 130))
    elif label == "night":
        pen.rectangle([0, 0, width, height], fill=colour(10, 15, 40, ))
        for _ in range(120):
            sx, sy = draw_random.randint(0, width), draw_random.randint(0, height)
            pen.ellipse([sx, sy, sx + 3, sy + 3], fill=(255, 255, 230))
        pen.ellipse([440 + x, 60 + y, 540 + x, 160 + y], fill=(245, 245, 220))
    elif label == "tree":
        pen.rectangle([0, 300 + y, width, height], fill=colour(70, 160, 60))
        pen.rectangle([300 + x, 200 + y, 340 + x, 330 + y], fill=colour(100, 65, 30))
        pen.ellipse([220 + x, 70 + y, 420 + x, 250 + y], fill=colour(40, 120, 40))
    elif label == "snowman":
        image.paste(colour(200, 205, 215), [0, 0, width, height])
        pen.rectangle([0, 330 + y, width, height], fill=(245, 248, 252))
        for top, size in ((250, 120), (170, 90), (110, 65)):
            pen.ellipse([320 + x - size // 2, top + y, 320 + x + size // 2, top + y + size], fill=(250, 250, 255), outline=(180, 180, 190))
        pen.polygon([(320 + x, 140 + y), (360 + x, 148 + y), (320 + x, 155 + y)], fill=(240, 120, 20))
    elif label == "cake":
        image.paste(colour(240, 225, 200), [0, 0, width, height])
        pen.rectangle([180 + x, 240 + y, 460 + x, 380 + y], fill=colour(250, 180, 200))
        pen.rectangle([180 + x, 230 + y, 460 + x, 250 + y], fill=(255, 250, 250))
        for candle in range(5):
            cx = 210 + x + candle * 55
            pen.rectangle([cx, 170 + y, cx + 10, 232 + y], fill=colour(80, 140, 230))
            pen.ellipse([cx - 3, 150 + y, cx + 13, 172 + y], fill=(255, 200, 40))
    elif label == "chess":
        size = 50 + variant * 2
        for row in range(10):
            for column in range(14):
                pen.rectangle([column * size + x, row * size + y, column * size + size + x, row * size + size + y], fill=(20, 20, 20) if (row + column) % 2 else (235, 235, 225))
    elif label == "house":
        pen.rectangle([0, 360 + y, width, height], fill=colour(90, 160, 70))
        pen.rectangle([200 + x, 220 + y, 440 + x, 380 + y], fill=colour(220, 200, 160))
        pen.polygon([(180 + x, 225 + y), (320 + x, 110 + y), (460 + x, 225 + y)], fill=colour(180, 40, 30))
        pen.rectangle([300 + x, 300 + y, 345 + x, 380 + y], fill=colour(80, 50, 30))
        pen.rectangle([225 + x, 250 + y, 275 + x, 290 + y], fill=(200, 230, 250))
    elif label == "flag":
        pen.rectangle([0, 0, width, height], fill=colour(150, 200, 240))
        pen.rectangle([100 + x, 60 + y, 108 + x, 470], fill=(120, 120, 120))
        for stripe, fill in enumerate(((174, 28, 40), (255, 255, 255), (33, 70, 139))):
            pen.rectangle([108 + x, 60 + y + stripe * 60, 500 + x, 120 + y + stripe * 60], fill=fill)
    elif label == "balloons":
        image.paste(colour(250, 245, 235), [0, 0, width, height])
        for balloon in range(6):
            bx, by = 80 + balloon * 90 + x, 80 + (balloon % 2) * 60 + y
            pen.line([(bx + 30, by + 80), (bx + 30 + draw_random.randint(-20, 20), 470)], fill=(90, 90, 90), width=2)
            pen.ellipse([bx, by, bx + 60, by + 80], fill=colour(*draw_random.choice([(230, 40, 40), (40, 90, 230), (250, 200, 30), (60, 180, 80), (200, 60, 200)])))
    elif label == "traffic":
        pen.rectangle([0, 0, width, height], fill=colour(160, 170, 180))
        pen.rectangle([300 + x, 260 + y, 320 + x, 480], fill=(70, 70, 70))
        pen.rectangle([270 + x, 60 + y, 350 + x, 270 + y], fill=(30, 30, 30))
        for place, fill in enumerate(((240, 30, 30), (90, 70, 20), (20, 70, 30))):
            pen.ellipse([285 + x, 72 + y + place * 65, 335 + x, 122 + y + place * 65], fill=fill)
    elif label == "bars":
        image.paste((255, 255, 255), [0, 0, width, height])
        pen.line([(60, 420), (600, 420)], fill=(0, 0, 0), width=2)
        pen.line([(60, 40), (60, 420)], fill=(0, 0, 0), width=2)
        for bar in range(8):
            top = draw_random.randint(80, 380)
            pen.rectangle([80 + bar * 64, top, 125 + bar * 64, 418], fill=(50, 100, 180))
    elif label == "pie":
        image.paste((255, 255, 255), [0, 0, width, height])
        start = 0
        for slice_, fill in enumerate(((220, 80, 60), (60, 140, 220), (240, 190, 50), (90, 180, 100))):
            end = start + (draw_random.randint(50, 120) if slice_ < 3 else 360 - start)
            pen.pieslice([170 + x, 90 + y, 470 + x, 390 + y], start, end, fill=fill, outline=(255, 255, 255))
            start = end
    elif label == "sign":
        from PIL import ImageFont

        image.paste(colour(120, 110, 100), [0, 0, width, height])
        pen.rectangle([90 + x, 150 + y, 550 + x, 300 + y], fill=(250, 240, 210), outline=(80, 50, 20), width=8)
        font = ImageFont.load_default(size=72)
        pen.text((130 + x, 185 + y), "BAKKERIJ", fill=(110, 60, 20), font=font)
    if label not in ("bars", "pie", "chess"):
        image = image.filter(ImageFilter.GaussianBlur(1.2))
    noisy = image.load()
    for _ in range(3000):
        px, py = draw_random.randrange(width), draw_random.randrange(height)
        noisy[px, py] = tuple(shift(value, 30) for value in noisy[px, py])
    return image


def build(root: Path) -> None:
    """Writes what is missing. A file that is already there keeps its time, so a kept archive is not read again; a new
    one gets the time it would have had in an archive built at once."""
    written = []

    def write(path, text):
        if not (root / path).exists():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
            written.append(root / path)

    for folder, name, text, *_ in TARGETS:
        write(f"{folder}/{name}", text)
    for folder, name, text in ALIKE:
        write(f"{folder}/{name}", text)
    for folder, name, text, _ in UNREAD:
        write(f"{folder}/{name}", text)
    for folder, name, language, paragraph, _ in LONG:
        write(f"{folder}/{name}", long_text(name, language, paragraph))
    noise = random.Random(3)
    for number in range(160):
        dutch = number % 2 == 0
        lines = noise.sample(NOISE_NL if dutch else NOISE_EN, noise.randint(3, 7))
        name = (f"Dagboek/{2023 + number % 3}-{1 + number % 12:02}-{1 + number % 28:02}.txt" if dutch else f"Notes/note {number:03}.md")
        write(name, "\n\n".join(lines))
    variants: dict[str, int] = {}
    for path, label in pictures():
        variants[label] = variants.get(label, -1) + 1
        if (root / path).exists():
            continue
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        content = io.BytesIO()
        picture = draw(label, variants[label])
        picture.save(content, "JPEG" if path.endswith(".jpg") else "PNG", quality=88)
        (root / path).write_bytes(content.getvalue())
        written.append(root / path)
    for place, path in enumerate(sorted(root.rglob("*"))):
        if path in written or path.is_dir():
            os.utime(path, (1_700_000_000 + place * 3600,) * 2)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: bench_world.py <empty folder>")
    build(Path(sys.argv[1]))
