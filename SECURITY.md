# Security

## What is trusted

Nothing that comes from a browser, a file name, a document, an archive or the database. Without a login only the application itself (which holds nothing of anyone), `/health` and share links answer.

There are two ways to log in. With `"access": "own"` Loci does it, and the proxy only does HTTPS. Otherwise the proxy does it, and is trusted for one thing: that a request with the right proof header passed its login. Loci knows only the SHA-256 of that proof and checks it at every request.

## People and their places

- Nobody types a password for someone else. An invitation is a link that works once, for a week; with it a person chooses their own. It stands after the `#`, so no server or proxy writes it down.
- Passwords: at least twelve characters, kept with scrypt (N=2^17, r=8, 128 MB for one attempt). Two attempts are judged at the same time. After five wrong ones a name waits a minute. An unknown name takes as long and gives the same answer.
- A session is 256 random bits in a `__Host-` cookie (Secure, HttpOnly, SameSite=Strict). Sessions, invitations and share links are only kept as SHA-256. A session ends thirty days after logging in, when someone ends it, and when the password changes.
- A **scope** is a root or a folder in it, read-only or not. Someone sees their scopes and nothing else: lists, search, thumbnails, recent files, trash, undo and links all pass the same check in `fs.py`. Search does not tell what the folders above a scope are called. Rights are looked up at every request, so a change counts at once.
- A share link reaches no further than the person who made it can reach now.
- The folder of a scope cannot be renamed, moved or thrown away inside Loci, because another folder could take its name. Outside Loci nothing prevents that.
- The workspace of a storage place (`.loci`, with its uploads and trash) is used only when it is a real folder of the account Loci runs as, that nobody else may enter. One that someone else made first, or a link, is refused, and never swept.
- A name that a secret rule hides cannot be made by anyone; who has a place to write in can therefore try a name, and learn that it is hidden. What lies under it stays out of reach.
- An administrator sees everything, and can close a folder or erase the index; opening up what the owner closed, rebuilding the index and switching a model on are for the owner.
- Loci has 128 places for requests, and one sender holds at most 32 of them: its address, or behind a proxy (a socket, or a connection from this machine) the address the proxy adds last to X-Forwarded-For. Someone on the machine itself can write that header as well. Many senders together (or many addresses of one) can still keep it busy for as long as that lasts; when it faces more than your own devices, put a proxy with its own limits in front.
- One helper makes the thumbnails of everyone; a picture that breaks the decoder could see the thumbnails made after it in that helper's life. It cannot read files, make a new socket (not by socket(), socketpair() or io_uring), make a TCP connection or send a signal to another process (also not through a file that signals its owner); the same holds for pdftotext and the process that makes PDFs. This takes Landlock and seccomp on x86_64 or arm64; where either is missing, those helpers do not run at all.
- The window of Loci on Linux checks that it is Loci before every page; a request that a page already loaded sends after Loci stopped, and someone else took its port, is not checked again.
- An agent change that happened is answered also when the log could not write what it did; the line before it says what was going to happen.
- Over plain http on this computer (127.0.0.1) a browser gives the login cookie to every port of 127.0.0.1, also to a website that someone else on the machine runs there. So there a login is the cookie together with a key that the page keeps for itself (which a browser keeps per port): in a header for what the page asks, and in the address of what the browser fetches by itself. The cookie alone opens nothing. On Linux the port is held by systemd for as long as you are logged in (loci.socket), also while Loci restarts, so nobody else can take it then. Before you log in, someone else on the machine could take it first; `loci open` then refuses it, and the window of Loci on Linux checks first that it is Loci. Opened by hand in a browser at that moment, that program would get the cookie and the key both.
- A model reached over the OpenAI protocol has no name of its own to ask for. Loci checks that the service still has the model under its name, not who runs the service.
- On Linux (5.6 or later) every change inside a storage place goes through the folder it happens in, opened from the place by the kernel without following one link and without leaving it (`loci/beneath.py`): a folder swapped for a link after the check is refused, not followed. On Windows and a Mac, Loci checks every folder on the way and then writes by name; someone else on the machine who may write in that folder and swaps it at the right moment could make it write beside the place. A copy across disks writes the folders it makes itself by name inside the folder it opened.
- A flood of logins with ever new names can make the door say "busy" for a minute. A name that is held back after wrong passwords is never set free by it.
- Someone with one folder can learn from searching on a year which day a photo is from, also when that day is only in the name of a folder above theirs.
- A link with a limit on downloads counts a download once, and then allows the rest of it in pieces, up to twice the file: a film is watched back and forth. A limit of three can therefore give six copies to someone who sets out to do so.

## Files

- Only configured roots, by identifier. Paths are relative; `..`, absolute paths, control characters and links are refused at every step.
- A root is writable only when the configuration says so. The example unit repeats that limit in systemd.
- No operation replaces an existing file, except saving in the editor and an upload for which someone chose "replace". Both keep the earlier content as a version.

## The browser

- A strict content security policy without inline script or style. User content never becomes HTML.
- HTML, SVG, XML and scripts are only offered as a download. Other content is shown in a sandbox; a PDF is shown by the browser's own viewer, from the same origin, without a sandbox, because that viewer does not run in one.
- Every change needs a header that another site cannot send, and an `Origin` equal to the host.
- The service worker keeps the application for offline use, never files, names or answers.
- A page of your own under `links` stands on the same address as Loci. Loci does not guard it, and it can ask of Loci whatever the person who opens it may ask. Put nothing there that you do not trust as much as Loci.

## Documents and images

Office files are read as bounded ZIP and XML packages; nothing external is fetched. Images are decoded in a separate process with a memory ceiling; so are pictures in a document that is printed. It gets one opened picture at a time and can open no file itself, nor write anywhere but among the thumbnails (Landlock, Linux 5.13 or later; under systemd the unit has to allow `@sandbox`). There is also a separate process for PDF text, with a ceiling on memory and time. Thumbnails carry no metadata.

## Agents

An agent has a key of 256 random bits, kept as a hash, with an end date of at most a year. It opens only the way in for agents, and no cookie or proxy opens that one. Everything passes the log first. `docs/AGENTS.md` says what that log can prove and what not.

## Models

Nothing goes to a model until the owner switches it on, after seeing where it runs. It gets only what the index may read; pictures go as small copies without their metadata. A model on another machine needs https (or a Tailscale address), and one outside the own network is named as such. The key of a model stands in a file of its own, and is in no answer or log. `docs/MODELS.md`.

## Share links

A link holds 256 random bits and can expire, be revoked and have a download limit. Only its SHA-256 is stored, so someone who reads the database cannot use the links in it. Throwing the shared file away ends its links; another file that later gets the same name is not shared. Optional passwords are stored with PBKDF2-HMAC-SHA256 (600,000 rounds). Ten wrong passwords close a link for fifteen minutes. Whoever has the link and its password has the file.

## What an attacker or a curious person could still learn

- No address names a file or a word that was searched for: questions travel in the body, and pictures and downloads have a sealed reference. So the log of a proxy tells when and how much, not what. The part after `#` in the address bar does hold the folder, and not what was searched for or which file; it stays in the history of that browser.
- Five wrong attempts a minute keep someone with a known name from logging in on a new device. Devices that are logged in stay so.
- After an update that changed the database, `loci-schema-<number>.db` holds the earlier one, with what it held then. Throw it away once you are content with the new version.
- `search.db` and `objects/` contain text from your files. Protect `data_dir` as you protect the files.

## Not covered

A second login step, virus scanning, and exposure to the internet without a proxy with a login.

Where Landlock is missing on Linux, no thumbnails are made and no photo is asked for its day; the log says so once.

## On Windows

- Windows reads many spellings as the same file (`private`, `PRIVAT~1`, `name.`), gives names to devices and to hidden streams (`CON`, `note.txt:x`), and has links that look like ordinary folders (junctions). Loci opens a file only by the name it really has, refuses the rest, and follows no junction, also not in a ZIP, a copy or the index. `tests/test_windows.py` walks each of those roads on Windows itself.
- The process that opens strange pictures has a ceiling on memory and time there and can start no other process, but it is **not** shut off from the files of the person, as it is on Linux (Landlock).
- Who may read Loci's own data is decided by the folder of the person in Windows. The installer is not signed.
- The key of the first start goes to the browser on its command line there. Windows shows the command line of a program only to the person who runs it and to an administrator, who can reach everything anyway; on Linux and a Mac, where everyone can see it, it goes another way.

## Disks that do not tell capitals apart

exFAT and FAT, a share of Windows and most disks of a Mac open `private` as well when the folder is called `Private`. A rule about a folder (closed, kept out of search, kept by another program, someone's place) holds there too: Loci opens a file only by the name the folder itself gives. `bin/check-folded` makes such a disk and tries.

On a Mac the processes that open strange pictures, read the text of a PDF, make a PDF and read a chat export are limited in time, and neither in memory nor in which files they can reach (macOS has no working memory ceiling for one process).

## On your own computer

With the address `127.0.0.1` there is no https, and the login cookie is an ordinary one (`loci-here`). Browsers do not tell ports apart, so a local website on another port receives it as well; that is why there it opens nothing without the key the page keeps (see above). Everywhere else the cookie is `__Host-loci`, and goes only over https.

## A place that leaves no trace

A root with `"traceless": true` is shown only while something is mounted on its folder, only to the owner, and only to look at: a folder, a document, a preview or a download. Anything else is refused before it starts (star, share link, copy, choice about reading, a ZIP, a PDF, a thumbnail), and nothing of it is indexed, read by a model or noted as recent. Its files are sent with `Cache-Control: no-store`. On `SIGUSR1` Loci lets go of it: a download that is being sent stops, and the place is gone until a new mount lies there. What it does not do: a file you download is on your device, and while it is open, anyone who is root on the server can read it too. Loci looks every second whether something else lies there: an unmount and a new mount within that second, with the number the kernel gives out again, is taken for the same mount (send `SIGUSR1` before unmounting, and it does not matter). The first time a place is traceless, every address Loci ever made becomes worthless and logins on the machine itself start again.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private reporting instead: *Security*, then *Report a vulnerability*, on this repository. Say what you did, what happened and which version (`/health` shows it). There is no bounty and no promised date, but a real problem is taken seriously and fixed first.
