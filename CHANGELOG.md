# Changelog

## 0.2.1 — 2026-12-30

Whoever has 0.2.0: please update. Its question before emptying the trash named 500 things at most, and then erased everything in it.

**New**
- `links` in the configuration: pages of your own that stand beside Loci on the same address, in the sidebar of the administrator.
- Choose everything in a folder with one tap, also on a phone: the double tick beside the title starts choosing, "All" takes the whole folder, including what has not come to the screen yet; once more lets go. A selection can hold 5,000 items (was 500).
- "Copy to…" copies one file or a whole selection to a folder you choose, also out of a read-only place.
- The menu has "Choose more" and "Details", a selection has its own full menu (More on a phone), and a right click on the empty space of a folder offers a new folder, upload, put down, choose everything and refresh.
- The gallery is to look at and to read: large pictures from their top, one below the other on a phone, so a screenshot can be read without opening it.
- The app for Android can open more than one Loci, with a tile for each; it could already, and now `android/README.md` says how. A build with two places on one host is refused, because they would share a login.
- Every key of the configuration, every variable, command and building option is explained; `tests/test_documented.py` fails when a new one is named nowhere.

**Fixed**
- On a phone the choice of heading in the editor was squeezed to its arrow, and on a small one the choice of order too; the button in an empty folder was as large as the picture above it.
- The menu of a file closes when you go to another folder with Back.
- "Try it" in the README works as it stands there; the first command could not find Loci.
- `packaging/install.sh` no longer asks a server for the tools that only a developer has, and the example unit leaves room for a socket and for `::1`.
- Pictures in the grid are as sharp as the card they fill, also of a tall screenshot; of those a strip of 144 pixels was blown up.
- A long screenshot opens as wide as the screen, sharp and to scroll through, instead of as a thread.
- The chosen colour theme is there from the first picture on; until the settings had come, a page began in the house colours.
- The app for Android (0.5) wears the theme of the Loci that opens on every screen on the way: Android's own first picture, the choice between places, the screen in between and its mark. Each place keeps its own look, by day and by night, and the screen in between goes over into your files once there is something to see.
- Words in the bars and the menu also fit on a small phone whose letters are wide.
- Without a connection, a long folder no longer asks for more sixty times a second, which could make a phone stand still.
- The screen decides how wide everything is, never a text in it: messages, windows, lists and bars stay on the screen with any name, on a phone, a tablet and a desk (`tests/test_layout.py` looks at all of them).
- Messages, uploads, what is in your hand and what is chosen stand in one column, so none lies over another. A message shows above an open window instead of behind it.
- With a finger, ticked means choosing and nothing else: the menu of a file no longer ticks it, and a tap beside a menu only closes the menu.
- On the way to another folder, what still stands on the screen can be looked at but not pressed; a new folder, an upload or a document no longer ends up where you were going. Work that ends later leaves what you chose elsewhere alone, and typing in the search box does not call you back.
- Putting back or erasing several things goes on when one of them cannot, and says how many did not. Stopping an upload stops its questions; what was skipped does not count as sent.
- A folder can only be picked as a destination when it has loaded; a quick press moved things to the one before it.
- The details panel can be scrolled to its end on a phone, the quality of a photo can be set there, and a star no longer covers a name.
- Scrolling through a long folder or answer no longer stops halfway when the end came into view while the last part was still loading.
- On a phone that recognises a long press sooner than Loci did, one file was ticked but choosing did not begin, and the next short tap opened a file. Now the phone's own long press counts as well.
- In the list on a phone the tick stands in the middle of the picture.
- Earlier versions: besides the last twenty, the first of every hour (two days back) and of every day (ninety days back) stays. Saving goes by itself while you write, so twenty versions could be the work of a few minutes, and how the text was before was gone.
- A document that was changed elsewhere meanwhile says so once; Loci no longer tries to save it twice a second. Without a connection it tries again every fifteen seconds.
- On a phone, a long way to a folder widened the whole page: the menu of a file and the bar below ended up under the edge of the screen. Nothing widens the page any more, down to a screen of 320 wide.
- A folder dropped on Loci lands where it was let go, also when you walk on while it is being looked through.
- Emptying the trash erases exactly the things you said yes to; when it holds something else by then, nothing goes and you are asked again.
- Putting something back where another file or folder lies now no longer changes what Loci reads of that other one.
- A key pressed while "choose everything" is still fetching a large folder acts on nothing, instead of on what was chosen before.
- The trash tells how much is really in it, and shows up to 5,000 things (was 500). "Empty the trash" asked about the 500 on the screen and erased everything; now it asks about everything.
- A right click in a folder with nothing in it opens the menu of the folder as well.
- Among the share links the keys and dragging no longer reach the file behind a link (rename, pick up, copy, star), also not with several chosen; a place that leaves no trace offers looking only, there too.
- Coming back to a folder or an answer with more than 500 things on the screen brings all of them back, and keeps what was chosen.
- Documents found by meaning are ordered by how well they fit the question less how well they fit any question, instead of by a height scaled by spread; the bar for showing a text is set by the best text, not by the best photo, with a spread floor per kind. Measured on a large archive: the right document in the first five from 52% to 75%, as seen on the screen MRR .518 to .564, a rare word .610 to .703; photos unchanged.
- A sure photo lower in its group no longer lifts an unsure best photo above a sure document; "More like this" answers instead of failing when the file's pieces are gone; a period with few photos no longer narrows how far photos reach.
- A search for one rare word that stands in a few documents puts those documents first, instead of a screen of photos above the one right document (unless the word is also the name of a folder or album that was found). Measured on a large archive: documents first for such a word from 51% to 100%, photos first for an album question almost unchanged.
- A new search text, and going back or forward to an earlier one, starts again on "Everything": a kind filter from before no longer makes the page say that nothing was found.
- `python3 -m loci measure` measures what the screen shows (words and meaning together), a rare word inside a document, and questions about nothing; it prints numbers only, stops when another model answers, and never stops on a strange name.
- The first search after a start is as quick as the next: search by meaning puts its index in memory as soon as Loci starts, and again after a folder was closed, instead of at the first question.
- Emptying the search box after a search with several kinds of results (photos, documents, folders) goes back to My files instead of showing "Cannot read properties of undefined".
- Pictures are fetched a few at a time, those on the screen first. On a slow connection the screen no longer holds more connections than Loci allows one sender, and a picture that was refused because Loci was busy is asked for again instead of staying an icon.

## 0.2.0 — 2026-12-16

Loci is now shared under the PolyForm Noncommercial License 1.0.0 (`LICENSE.md`): free to use, change and share for anything that is not commercial.

**New**
- A root can be `traceless`: there only while something is mounted on it, for the owner, to look at; Loci keeps nothing of it. See `SECURITY.md`.
- A seventh colour theme, Signature: a night out (neon folders, amber buttons, a pin that is also a heel) and the morning after, light and dark like the others.
- The screen notices when a place comes or goes (coming back to it, every half minute, or when a place is suddenly unknown) and goes home only if it was inside it.
- `tests/showcase.py`: pictures of every theme and of a search, on a made-up archive with a story in it (`tests/lore_world.py`).

**Changed**
- `python3 -m loci.proof … store` replaces the command `bewijs`.
- Everything that is not the interface itself (code, comments, tests and their made-up files, the documentation) is now in English; Dutch stays where a person reads or types it.

**Fixed**
- The button that confirms a destructive action is readable in every dark theme (its text was white on light red); the contrast test measures it now.
- The shade behind a dialog follows the theme instead of the green of the first one.
- A colour written by a newer version no longer stops the settings from opening.
- Copying or moving refuses a file that was replaced since it was chosen also on a disk that gives the freed number to the new file at once (overlay, tmpfs).
- Of several copies of the same photo, the one shown no longer depends on the order in which the disk lists its folders (it differed between Linux and Windows); equal fits keep their order.

### Before the first public release (2026-12-14)

The application is now called Loci. The configuration changed: `access` replaces `require_slot_proof` and `slot_proof_*`, the environment variables start with `LOCI_`, and `bestanden.db` becomes `loci.db` (rename it while Loci is stopped; settings and favourites are kept).

**New**
- Undo for moving, renaming, copying, uploading, making and throwing away.
- Choose several files on a phone with a long press. Pick files up, walk to another folder and put them down. Choose a destination by walking through the folders.
- Upload folders by dropping them, with progress, and choose between replacing, keeping both and skipping.
- Search in all places at once, by parts of words, without minding capitals or accents, inside PDF files, and by type and date. Results show the folder and the words around the match.
- A page that tells what reads your files, with buttons to rebuild or delete the index. Folders can be excluded from it.
- Thumbnails. Quick Look walks through a folder and shows documents as pages.
- Moving between storage places. Emptying the trash. Editing other text files such as CSV, JSON and YAML.

- People: a login of its own, invitations, a scope of folders for each person, and personal settings, favourites, recent files, links and undo. One person behind the login of a proxy still works.
- Agents: a key with an end date, a scope, a small interface for the command line, MCP and HTTP, and a sealed log of everything they saw and did.
- No names of files and no search words in any address.
- Folders that another program keeps can be marked as a mirror: look and copy, change nothing.
- Exported conversations with AI assistants are shown as conversations.
- A year or a month with a year in a question is a time (by the address of a file, or when it was changed), and still also text. Results can be narrowed to photos, documents or folders with one tap.
- Choose what search looks in: photos, documents, exported chats, web pages and code, folders. What is left out is one tap away.
- A photo is a picture of which is known when it was taken: by its address, its name or the camera. Photos come in the order of how well they fit, and a year or month in the question means the day they were taken. Other pictures (websites, scans, drawings) are a sort of their own.
- Results are not cut off: scroll through everything that was found, the best first, and after that through photos that fit less well.
- `python3 -m loci measure` says how well search by meaning finds your own photos and documents back, to compare models and changes.
- Where a question looks has a line of its own: everywhere, the folder one came from, or a collection such as the albums of Immich.
- Results stand in groups: folders, photos, documents and the rest, with what the question is about first.
- The sidebar scrolls, and everyone arranges it for themselves.
- A storage place can be called something else in Loci; its folder keeps its name.
- Tables in a Markdown file are shown as tables in Quick Look.
- Search by meaning, in documents and photos, with a model of your own choice and a switch.
- The owner chooses what Loci reads, folder by folder, in one tree or while browsing. What is closed is forgotten at once.
- "More like this": photos that look alike, documents about the same.
- For an agent, what is kept out of search does not exist at all.
- English and Dutch, chosen per person. The code and its messages are in English.
- Printing: Markdown, documents, sheets, code, logs and photos as a well-set PDF, with contents, links, emoji and tables that run over pages.
- Core, add-ons and intelligent parts are separate choices; `python3 -m loci features` shows them.

**Better**
- How far down photos are shown follows from the model itself, so another model needs no tuning.
- Days are read from the usual ways to name a folder: "2026-07-10 Beach", "2026/07/10", "[2026] 07-10".
- Before a model reads anything, folders whose name looks private are pointed out.
- A login ends thirty days after it was made, on every device.
- The process that opens pictures gets one picture at a time and can open no other file.
- A model can ask for a key, and one on another machine needs an encrypted connection.
- The trash is instant and stays readable without Loci.
- Favourites, versions and share links follow a file that is moved or renamed.
- A large upload no longer holds up other work.
- A Markdown file keeps every byte that was not edited; lists, tables, tasks and HTML no longer make it read-only.

- Share links are stored as a fingerprint, end when the file is thrown away, and their limit cannot be walked around.

**Added**
- `secret`: folders that do not exist in Loci, for anyone, and `"indexed": false`: a storage place the search index leaves alone.
- Installers for your own computer: a package for Ubuntu and Debian, a program for Windows with everything inside, and one for a Mac that nobody has tried yet.
- `python3 -m loci open`: on your own computer Loci asks three questions the first time, starts, and goes on to your name and password.
- An app for Android (`android/`), with a five-step plan to install it, and how to put Loci on the home screen of an iPad.
- An icon of its own, and a window for the Linux desktop (`desktop/`): Loci in the app menu instead of a tab in the browser.

**Repaired**, after a security audit
- The first start gave any file of the person to who knew how to ask for it, and its key stood on a command line that everyone on the machine can read.
- The download limit of a share link held for whole downloads and not for parts; it now counts bytes, and a film can be wound back.
- One crafted Markdown file could hold up the whole server when made into a PDF, and one small Word document could take all its memory or end the index.
- An agent could read, write and move what is in a folder with "names only".
- The day in a photo is asked of the process that is shut off from the files, and that process does not run when it cannot be shut off.
- Moving two files of one name at once stopped halfway; now it is refused before anything moves.
- What someone may not see no longer has a say in how their own files are ranked, and the folder of a person keeps its name while it is being given to them.
- A share link counts what is sent and not what is asked for, text made to be slow or endless is refused or shown as it is, one document of any shape cannot end the search index, guessing at links leaves no trace in memory, what lies in the trash of a secret folder is secret too, and `loci open` makes sure that it is really Loci that answers.
- Moving and undoing are about the file that was chosen: when another one has its name by then, nothing happens. Earlier versions go into the trash with their file and out of it again, and are really gone when it is erased. One file can be secret or kept out of search as well, and what the configuration closes is out of the index before the first question.
- A workspace (`.loci`) is used only when it is Loci's own; the start-up sweep never follows a link; a hash never waits on a pipe; the shut-off helpers make no socketpair and send no signal through a file; a failed change to the held port leaves Loci running and says so.
- On Linux every change inside a storage place goes through the folder it happens in, opened by the kernel without following a link (openat2): a folder swapped for a link after the check is refused. On Linux desktops systemd holds the port of Loci (loci.socket), so a restart never leaves it free for someone else.
- The shut-off helpers make no socket through io_uring either, send no signal on any Linux, and pass nothing in another architecture's numbers; what is chosen about reading a folder is at its new place before a copy across disks is visible there.
- Host is read in one strict way for every question about it; a login made on this machine needs its key whatever Host a request names; behind a proxy on this machine every sender is counted apart; the shut-off helpers can make no connection and send no signal (seccomp next to Landlock); trash and restore across disks keep what was chosen about reading; comparing never opens a pipe.
- One sender holds at most 32 of the 128 places, so it cannot keep the door shut for others.
- A download carries the type of its name: a phone no longer saves a PDF as `.bin`. What could run in a page stays octet-stream.
- A DTD is refused by the parser itself, in any encoding; a move across disks that cannot remove all of the original keeps the whole copy and says so; an administrator can close and erase, and no longer open up or rebuild; a star goes only on what is there and may be seen; the log of agents keeps a path whole; pdftotext runs shut off like the helper for pictures; `loci open` does not restart a Loci that runs and is busy; the window checks every page of its own address.
- On this computer itself (http://127.0.0.1), a login is the cookie together with a key the page keeps: a website on another port of 127.0.0.1 gets the cookie from the browser, and with it alone opens nothing. A damaged search index is made again by the thread of the rounds, between two rounds.
- What was found at a path goes from the index when its file goes; a hidden name answers as a taken one; any Transfer-Encoding is refused; the settings of Loci are no place to choose; many lists in a Word document cost little; no chat line as large as an export is taken in; a kept PDF is given once, and only with the same places; a move across disks that cannot remove the original leaves no copy; a trash entry whose folder went before a power cut does not stop the start, and emptying the trash forgets only its own versions; the page that opens Loci never has the name of a page of someone's own; a copy of what was replaced since it was chosen is refused; a folder made again on the way back is as closed as it was; an upload has a deadline again.
- What was thrown away goes back to where its folder is now; facts of a folder closed meanwhile are not kept; guessing at links that do not exist fills nothing, and an empty part is not a download; a Word heading with a strange number or a damaged package is just unreadable, and ends no round of the index; one conversation is not taken in whole when it is as large as an export; an agent sends a few fields, and all of them are in the log; a service of the OpenAI protocol has to have the model; the name of the marker in the trash is no name for a file; what opens as a document can be saved; another model forgets the lists of results; the weight of a name counts only the name.
- A place inside another place is refused in the configuration; office documents with entities are not opened; the text of a PDF is read from disk and only its beginning is kept; the helper that makes thumbnails can no longer read the others; what reached the trash or a new name stays so when a step after it fails, and a new file that could not be written leaves nothing; a selection that stops on any error offers to take back the half; wrong logins under a chosen name never block a password change; names that are no UTF-8 can be opened and zipped; erasing the index or meaning forgets the lists of results.
- The first start in the window of Linux proves itself with its own key; what was chosen about reading a folder goes into the trash with it and goes when it is gone for good; a header that cannot be read ends the conversation, and a body that never comes holds no place; a flood of names never sets free a name that is held back; a part that does not exist is not counted as a download; saving many alike blocks is quick; a name that is no UTF-8 does not break its folder; a move that stops halfway offers to take back the half; the log keeps what an agent asked, not all it sent, and a key that opens nothing is written down without itself.
- The window of Linux checks that it is Loci before it sends the login; a year in a folder above someone's place is not theirs to learn; what the model made of a folder closed meanwhile is not kept, and every question to it asks first who it is; a chat export with an endless title or unclosed tags costs little, and reading one does not hold the others up; trashing a folder with something in it is refused as a whole; a star on what became secret shows not even its name; share links keep few passes and count guesses before judging them.
- Nothing leaves a closed or excluded folder by being moved or copied, and a folder with a secret name somewhere inside stays; an undo does nothing to a file it cannot recognise; a new password ends every session, also the one that changed it; a half request gets ten seconds and the door never waits; office packages and HTML are bounded by structure too; an agent gets the text of the bytes that were hashed; search by meaning that is switched off meanwhile answers nothing; emptying the trash on Windows leaves what a junction points to.
- An administrator can no longer act as the owner (invite, rename, the log of agents, switching on a model); a folder that is a storage place of its own stays where it is; `.LOCI` is the workspace on any disk; a file is opened as what was checked; what the index read while it was erased is not written; a damaged index is made again; a full folder looks only at what it shows; the old version of a large file is copied without holding everyone up; searched words stay out of the address bar; `loci open` always asks for its key.
- Nothing new can take a secret name and no secret file can be replaced; a folder above a secret one stays in its place; a move or rename that the database did not hear of is finished after a restart; a restore keeps its versions after a power cut; the editor gets the hash of what it was given; moving into a second disk inside a place works; the door refuses a flood instead of waiting for it; a byte now and then does not keep a connection; the process that prints is shut off from the files like the one that makes thumbnails.
- Requests whose end is uncertain are refused, a version that is too large is refused before it is read, names in a ZIP cannot climb out of it on Windows, every kind of web page is only a download, and a full disk no longer makes the log of agents look tampered with.

**Repaired**
- On a disk that does not tell capitals apart (exFAT, FAT, a share of Windows) a closed folder could be opened by writing its name differently.
- The buttons for a PDF work again, and the PDF is fetched from an address, so that it also works in an app on a phone.
- The list of share links tells until when each works and how often it was used, and its menu and Delete are about the link.
- Several files and folders at once can be downloaded, as one ZIP.
- In the trash the buttons to put back and to erase can be seen on a card, and the menu offers those two, also for several at once.
- The editor counts the words of a document with more than one line, and shows which style the cursor is in.
- Settings say "not set up" of what is installed but not in use.
- What was ticked can be unticked, by the tick or by a second click; an empty circle adds one more with the mouse.
- Plain text no longer shows a choice of styles that does nothing.
- A link with a password has a page of its own for it, instead of the grey window of the browser.
- What lies in a closed folder no longer comes up in Recent.
- Photos and texts are kept more precisely, so the best results are the ones the model meant. An index of before is brought up to date; nothing is read again.
- An older Loci no longer throws away the index of a newer one.
- Another model behind the same address got everything to read without a question. It gets nothing now, until the owner switches it on.
- A strange answer of a model could end the reading for good, or spoil every search after it.
- Saving, uploading and throwing away failed in 0.1.
- Plain text gained empty lines each time it was saved.
- PDF files in Quick Look, a second attempt after a name that was taken, wide tables in a PDF export.
- A selection stayed when walking back to another folder.

## 0.1.0 — 2026-12-13

First version: a file manager with grid, list and gallery, an editor for text, Markdown, DOCX and ODT, a photo editor, PDF export, share links and six colour themes.
