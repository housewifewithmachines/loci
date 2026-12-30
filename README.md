# Loci

**Files. Yours. Smart. Pretty. Fuck off.**

## Remember the thing. Not where you put it.

Loci is a low-key, self-hosted file manager that remembers what is inside your files, so you do not have to remember where you put them. Ordinary folders with ordinary files, on a desk and on a phone, found by name, by folder, by the text inside, and, if you switch it on, by what you mean.

> `holiday 2023, outside a bar, I'm missing one shoe`

With a model of your own, that is enough to find the photo. No date, no file name, no folder, no tags.

**The filesystem organizes information for computers. Loci retrieves it for humans.**

- Your files stay files, where they are. Remove Loci and your archive is exactly what it was.
- Your storage stays yours. No cloud account, no AI sidebar, no vendor living in your archive.
- Smart is optional, and local: off until you switch it on, and then on your own hardware.
- Quiet by design. Search looks like search, not like a chat.

<p>
  <img src="docs/screenshots/home.png" alt="Loci on a desk: folders and files with thumbnails" width="66%">
  <img src="docs/screenshots/phone.png" alt="Loci on a phone: a folder of photos" width="22%">
</p>

What it does today:

- **Look around.** Grid, list and gallery, with thumbnails; Quick Look for photos, PDF, text, Word, OpenDocument, audio and video; favourites and recent files.
- **Move things without fear.** Pick up files, walk to another folder, put them down. Every move, rename, upload and deletion can be undone. An existing name is never replaced without a question.
- **Find.** Every word you remember, in the name, the folder or the text, also inside PDF and office documents; capitals and accents do not matter. A result shows where it is and why it was found. `type:photo`, `before:2024` and `after:2022-06` narrow it down.
- **Write.** One editor for plain text, Markdown, Word and OpenDocument, with the last twenty versions of each file, and further back the first of every hour and every day. What you do not touch in a Markdown file stays the same to the byte.
- **Read old conversations.** An export from ChatGPT, Claude, Claude Code, DeepSeek, Grok or Mistral opens as the conversations it holds, with pictures, code and tables. Nothing is imported; the file stays what it is.
- **Print.** Any Markdown, document, sheet, code file or log becomes a PDF that is a pleasure to read, with contents, links and tables that run on, in your own colours.
- **Together.** Everyone their own login, their own settings, and only the folders you give them.
- **Agents.** An AI agent gets its own key, only the folders you choose, and a log of everything it saw that it can neither change nor read. See `docs/AGENTS.md`.
- **Look like yours.** Seven colour themes, each light and dark, one of them a night out (Signature). Try them on the made-up archive in `tests/showcase.py`.
- **Share** a file with a link that expires, with a password and a download limit if you like.

- **Find what you mean.** With a model of your own, Loci also finds files that say it in other words, and photos by what is on them. Off until you switch it on. See `docs/MODELS.md`.

The interface speaks English and Dutch; another language is one file (`loci/static/lang/`).

<p>
  <img src="docs/screenshots/search.png" alt="Searching for a word finds it in the name, the folder and the text" width="49%">
  <img src="docs/screenshots/editor-dark.png" alt="The editor, in the dark theme" width="49%">
</p>

## Download

Packages are on the [Releases](../../releases) page: `loci_<version>_all.deb` for Ubuntu and Debian, `Loci-<version>.exe` for Windows, and an untried build for the Mac. Or run it straight from this folder (see *Try it*).

## What you need

- Linux with Python 3.12 or newer, with SQLite 3.45 or newer. That is all for the core.
- What you like of the add-ons: thumbnails, search inside PDF, and beautiful PDF printing. Each is there when its packages are, and absent when not. `docs/FEATURES.md` says what each needs and why; `python3 -m loci features` says what is on now.
- A reverse proxy that handles HTTPS; `packaging/Caddyfile.example` is a complete example. On a Tailscale network `tailscale serve --bg --https=8443 unix:/run/loci/web.sock` is enough.

## Try it

```sh
mkdir -p /tmp/loci/files
PYTHONPATH=. python3 tests/demo_world.py /tmp/loci/files     # a made-up archive to play with (needs Pillow)
cat > /tmp/loci/config.json <<'JSON'
{"schema": 1, "data_dir": "/tmp/loci/state", "allowed_hosts": ["127.0.0.1"], "access": "open",
 "listen": {"host": "127.0.0.1", "port": 8340},
 "roots": [{"id": "demo", "label": "Demo", "path": "/tmp/loci/files", "writable": true, "index_content": true}]}
JSON
LOCI_ALLOW_INSECURE=yes python3 -m loci --config /tmp/loci/config.json
```

Run this from the project folder and open <http://127.0.0.1:8340>. Open access is for trying out on your own machine only: Loci refuses it unless that variable is set, and it only ever listens on loopback.

## An app of its own

- **Phone or tablet:** an app for Android, or "Add to home screen" in the browser, also on an iPad. Both in [android/README.md](android/README.md).
- **Linux desktop:** `desktop/loci-window` is Loci in a window of its own, with an icon in the app menu. It needs `gir1.2-webkit2-4.1`, remembers that you are logged in, and keeps nothing else on disk.

## Install on your own computer

Ubuntu 24.04 or later, or Debian 13: open `loci_<version>_all.deb` with a double click, or `sudo apt install ./loci_<version>_all.deb`. Then choose Loci in the app menu. It asks which folders it may see, whether it may change things there and whether it may read what is in them, starts together with your computer from then on, and goes on to your name and password. Only this computer can reach it.

A newer package goes over the old one; `systemctl --user restart loci` starts it. `sudo apt remove loci` takes Loci away and leaves your files alone. What Loci itself remembered is in `~/.config/loci` and `~/.local/share/loci`, and the trash in `.loci` in your folders: throw those away yourself when you want to.

`packaging/deb.sh <folder>` makes the package.

**Windows 10 or 11 (64-bit):** open `Loci-<version>.exe`. Everything it needs is inside, also Python; it is for you alone, asks for no administrator, and is removed in Settings like any other program. Windows may warn that it does not know the maker, because the file is not signed: "More info", then "Run anyway". Two things are not there on Windows yet: making PDFs, and the way in for agents. What Loci remembers is in `%LOCALAPPDATA%\Loci`. `packaging/windows/build.sh <folder>` makes the installer, on Linux.

**Mac (macOS 13 or later), not tried yet:** nobody who makes Loci has a Mac, so this one is built and has never been run. Open `Loci-<version>-mac-arm64.tar.gz` (or `x86_64` for an Intel Mac) and drag Loci to Applications. It is not signed, so macOS refuses it the first time: go to System Settings, Privacy & Security, and choose "Open Anyway". `packaging/mac/build.sh <folder> [arm64|x86_64]` makes it, on Linux. If you try it, an issue with what you found is very welcome.

## Install on a server

1. Create a user `loci`, and give it access to the folders you want to manage.
2. Copy `config.example.json` to `/etc/loci/config.json` and adjust it (see below).
3. Copy `packaging/loci.service`, name your writable folders in `ReadWritePaths`, and enable it.
4. Copy `packaging/instance.example`, fill it in, and run `packaging/install.sh <that file>`.
5. Run `python3 -m loci invite --config /etc/loci/config.json` as the user `loci`, and open the link it prints. You choose your name and password there, and add other people in the settings.

Lost your own password? Step 5 again.

The same command installs an update. Every version has its own folder, the running service has to answer with the new version, and if it does not the previous one is put back. `install.sh <file> <commit>` goes to any other version. When an update changes the database, Loci first keeps a copy beside it (`loci-schema-<number>.db`); to go back to before that update, stop Loci and put that copy back as `loci.db`.

## Configure

| Key | Meaning |
|---|---|
| `schema` | The version of this file: `1`. |
| `data_dir` | Loci's own state. Never inside a root. |
| `listen` | Where Loci answers: `{"host": "127.0.0.1", "port": 8340}`, only ever on this machine itself, or `{"socket": "/run/loci/web.sock"}` for a proxy in front of it. `socket_mode` says who may use that socket (`"0660"`: its user and group; never everyone). |
| `allowed_hosts` | The host names a browser may use. |
| `access` | `"own"`: Loci has the login, with several people. Or leave the login to your proxy, for one person: `{"header": "X-Proxy-Proof", "sha256_file": "/etc/loci/proof.sha256"}`. See below. |
| `models` | Optional: models for search by meaning. None is used until you switch it on. See `docs/MODELS.md`. |
| `audit` | Optional: the socket of the log of agents. See `docs/AGENTS.md`. |
| `roots` | The folders you manage: an `id`, a `label`, a `path`, whether it is `writable`, and whether the search index may read the text (`index_content`) or only the names. |
| `roots[].exclude` | Folders the index never enters. A folder that does not exist stops the start, because a typing error would otherwise mean that it is read after all. |
| `cache_dir` | Optional: another place for the search index and thumbnails, which need no back-up because they can be made again. |
| `roots[].secret` | Folders that do not exist in Loci, for anyone: not shown, opened, searched, zipped or copied along, and not even looked for. `"**/Keys"` is that name wherever it lies. Capitals do not count. |
| `roots[].indexed` | `false`: the search index does not look here at all, not even at names. |
| `roots[].mirror` | Folders that another program keeps, such as a photo library. They can be looked at and copied from; nothing in them changes, whoever asks. |
| `roots[].traceless` | `true`: a place that is there only while something is mounted on it (an encrypted folder you open now and then), for the owner alone, to look at and download. Loci keeps nothing of it: no thumbnails, no index, no recent files, stars, share links or choices, and browsers are told to keep nothing. Send Loci `SIGUSR1` before unmounting and it lets go within a second. |
| `roots[].collections` | Places to search in with one tap, as a name and a folder: `{"Albums": "Photos/Albums"}`. |
| `links` | Optional: pages of your own that stand beside Loci on the same address, in the sidebar of the administrator: `[{"label": "Recipes", "path": "/recipes/"}]`. Your proxy has to serve them. Loci shows the line and does nothing else: with `"access": "own"` it does not guard such a page, so the page or your proxy has to check who is asking. The other way around, a page on this address can do in Loci whatever the person who opens it can, so only put there what you trust as much as Loci itself. |
| `limits` | `upload_bytes`, `document_bytes` (editor), `json_bytes`, `search_results` (of one page). |
| `start_key` | Only on your own computer, made by Loci itself: with it `loci open` recognises the Loci it started, and not another program on the same port. Leave it as it is. |

The environment can say a few things too. None of it is needed for a normal installation.

| Variable | Meaning |
|---|---|
| `LOCI_CONFIG` | The configuration file, when `--config` is not given. |
| `LOCI_BIND`, `LOCI_PORT` | Replace `host` and `port` in `listen` for one start. The host has to be this machine itself (`127.0.0.1`, `::1` or `localhost`), as in `listen`. With a `socket` in `listen` they do nothing. |
| `LOCI_ALLOW_INSECURE` | `yes` allows `"access": "open"`, without a login. For trying out only. |
| `LOCI_DEBUG` | `yes` writes the whole error in the log instead of only its name. That can hold names of files, also of a `traceless` place, so turn it off again. |
| `LOCI_ADDRESS` | From `loci open` to the window it starts; not for you. |
| `LOCI_DOWNLOADS` | Where the scripts that build the packages for Windows and the Mac keep what they fetch. |
| `LOCI_PASSWORD_HASH`, `LOCI_PROOF` | Two values of your own in `packaging/Caddyfile.example`; read by the proxy, not by Loci. |

Loci on your own computer runs in the background from the moment you log in. To end it:

- Windows: `"%LOCALAPPDATA%\Programs\Loci\python\python.exe" -P -m loci stop` (`loci stop` is also what the installer does before an update)
- Mac: `launchctl bootout gui/$(id -u)/org.loci.Loci`
- Linux: `systemctl --user stop loci.socket loci`

### When your proxy already has a login

The proxy adds a secret header to every request that passed its login; Loci knows only the SHA-256 and reads that file at every request, so it can be replaced while Loci runs. Choose a long random proof, put it in the proxy, and store its hash:

```sh
printf %s "$PROOF" | sha256sum | cut -c1-64 | python3 -m loci.proof --file /etc/loci/proof.sha256 store
```

Everything then belongs to one person, the owner. Switching to `"own"` later keeps their settings and favourites.

## Your data

Your files stay where they are. Loci adds one hidden folder to a writable root, `.loci`, for uploads that are not finished and for the trash. A trashed file keeps its name there, next to a small text file that says where it came from, so it can be found without Loci too.

| In `data_dir` | What | If it is lost |
|---|---|---|
| `loci.db`, `objects/` | settings, favourites, share links, recent files, undo, earlier versions | those are lost; your files are not. **Back this up.** |
| `search.db` | names and text of indexed files. As private as the files themselves. | built again |
| `thumbnails/` | small pictures, at most 2 GB | made again |

To back up while Loci runs: `sqlite3 loci.db ".backup copy.db"` and a copy of `objects/`. To restore: stop Loci, put both back, start.

## Check

```sh
bin/check
```

Style, the whole test suite on made-up files, and a real browser, under a memory ceiling. It needs `ruff`, `node`, the add-ons and a headless Chromium (Playwright's, or `LOCI_BROWSER`). A missing tool makes it fail instead of skipping something. `python3 tests/screens.py <folder>` takes a picture of every screen.

## More

`docs/ARCHITECTURE.md` how it is put together · `docs/FEATURES.md` the add-ons · `docs/MODELS.md` search by meaning · `docs/AGENTS.md` AI agents · `SECURITY.md` what it protects and what not · `CHANGELOG.md` · `THIRD-PARTY.md`.

## Support

Loci is shared as it is, made for our own home and kept up because we use it every day. Issues and pull requests are welcome and read; there is no promise of an answer, a fix or a date. Found a security problem? See `SECURITY.md`.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md): use it, change it and share it freely, for anything that is not commercial. Using Loci, as it is or changed, to make money needs a separate licence: open an issue and ask.
