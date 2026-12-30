# How Loci is put together

One Python process, the standard library, two SQLite files, and a browser client without a build step.

```
browser ── proxy (HTTPS)        ── web.py ── app.py ─┬─ operations.py ─┬─ fs.py ── workspace.py ── atomic.py ── your files
                                                     │                 └─ store.py ── loci.db, objects/
                                                     ├─ index.py ── query.py, extract.py ── search.db
                                                     ├─ thumbnails.py ── thumbnailer.py (a process of its own)
                                                     ├─ typeset.py ── manuscript.py ── press.py (a process of its own)
                                                     └─ sharing.py
```

| Module | Is responsible for |
|---|---|
| `web.py` | HTTP: limits, ranges, caching, security headers, connections. Knows no routes. |
| `app.py` | Who may do what, and which action belongs to which address. |
| `operations.py` | Everything that changes user data: saving with versions, moving, the trash, undo, recovery after a crash. |
| `accounts.py`, `scopes.py` | People, sessions and invitations, and the places each person can reach. `app.py` makes a desk for every request: who it is, with a `fs.py` and `operations.py` that know only their scopes. Metadata is kept under the address in the storage; `Scope.place` and `Filesystem.find` translate between the two. |
| `static/i18n.js`, `static/lang/` | The language. The code holds the English text: `t('Close')`, or `t` with a template. The server sends its messages in English, with the values kept separate, and the browser translates them. `tests/test_language.py` fails when a text has no translation. |
| `chats.py`, `static/chat.js` | Exported conversations. One small reader per maker, in a process of its own; nothing is stored. |
| `meaning.py`, `models.py` | Search by meaning: what is sent to the model, and how the numbers it returns are compared. `Finder` joins it with search by words. `model_service.py` runs apart, with the model. |
| `reading.py`, `static/reading.js` | What may be read: a level for each folder, inherited until another choice deeper down. The index, the model and agents all ask it. |
| `references.py` | Addresses without names: questions are asked with POST under `/ask/`, media has a sealed reference. |
| `agents.py`, `audit.py` | The way in for agents: each question is logged before it is answered. `agent.py` is their side of it, and runs anywhere. |
| `witness.py`, `ledger.py` | The keeper of that log: a program of its own with a user of its own. Loci knows only its socket. |
| `fs.py` | Paths below a root. No path leaves it, no link is followed, nothing internal is shown. |
| `workspace.py`, `atomic.py` | Moves that never replace anything, the `.loci` folder, copies between disks. |
| `store.py` | Metadata, with numbered migrations. |
| `index.py`, `query.py`, `extract.py` | The search index: what changed, what was typed, which text is in a file. |
| `model.py` | One tree of blocks for every document; `markdown.py`, `text_documents.py`, `docx.py`, `odt.py` read and write it. |
| `features.py` | What is core and what is added, and what each part needs. The only place where that is written down. |
| `typeset.py`, `manuscript.py`, `press.py`, `figures.py` | Printing: the process, the reader of each kind of file, the paper, and the pictures beside a Markdown file. The page stands on a grid of lines of 14.5 points; `press.py` says how it is designed. |

## Choices that carry weight

**The kernel guards names.** A move uses `renameat2` with `RENAME_NOREPLACE`. Checking first and renaming afterwards could lose a file when two things happen at once.

**The trash is on the same disk.** Throwing away and restoring are renames, instant for any size. Between disks a move is a copy, compared byte by byte, and only then is the original removed.

**Slow work holds no lock.** An upload or a large copy goes to the workspace first; the one lock is taken only to give it its name.

**A Markdown block remembers its source.** On saving, only changed blocks are written. What the editor has no form for is a `raw` block: shown as source, edited as source, never lost.

**Word and OpenDocument open read-only when they hold something Loci does not know.** Their formats have no place to keep an unknown part safely, unlike Markdown.

**The index is disposable.** It opens files for reading, writes only its own database, and is rebuilt when that database is missing, out of date or damaged. An exclusion names a path, so an excluded folder cannot be renamed or moved from within Loci: that would quietly bring it into the index.

**Images and paper are handled elsewhere.** Decoding a picture and setting a page take large C libraries. They run in processes of their own with a ceiling on memory and time, which may crash.

**A changed file has another thumbnail address**, so the browser may keep every thumbnail for good.

## The client

Modules in `static/`, one per thing on the screen; `app.js` knows where you are, `api.js` is the only one that knows addresses. User content reaches the page as text nodes, never as HTML. Colours are variables in `tokens.css`; a theme changes only those.
