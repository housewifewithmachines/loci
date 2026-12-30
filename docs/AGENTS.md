# Agents, with an honest log

An AI agent can work in Loci with a key of its own, in the folders you choose, until a date you choose. Everything it is shown and everything it changes is written down first. It cannot change that log, and it cannot read it.

## Set it up

1. `sudo apt install python3-cryptography`, and run `packaging/install-witness.sh`. That puts the keeper of the log, the witness, where only root can change it.
2. Copy `packaging/loci-witness.socket` and `packaging/loci-witness.service` to `/etc/systemd/system`, put the user of Loci in `SocketUser`, and run `sudo systemctl enable --now loci-witness.socket loci-witness.service`.
3. Add `"audit": {"socket": "/run/loci-witness.sock"}` to the configuration and restart Loci.
4. In Loci: Settings, the log of agents. Choose its password. **There is no way to recover it**: without it the log stays closed for everyone.
5. In Loci: Settings, people and agents, add an agent. Choose folders and an end date, and give the key to the agent.

## For the agent

`loci/agent.py` is one file without dependencies. Copy it to where the agent lives, put the key in a file that only the agent can read (`chmod 600`), and:

```sh
export LOCI_URL=https://files.example.net LOCI_KEY_FILE=~/.config/loci/key
python3 agent.py places
python3 agent.py search garden contract --why "looking for the end date"
python3 agent.py read PLACE:folder/contract.md --from 10 --lines 40
```

`python3 agent.py mcp` offers the same as an MCP server, for agents that speak MCP. You can also ask over HTTP, with `Authorization: Bearer <key>`, under `/api/agent/v1/`, always with POST and a JSON body, so that no file name ends up in an address:

| Question | In the body | Gives |
|---|---|---|
| `places` | | the folders, and whether it may change things |
| `list` | `place`, `path`, `offset`, `limit`, `hidden` | what is in a folder |
| `search` | `q`, `place`, `path`, `limit` | files, with the passage around the words |
| `read` | `place`, `path`, `from`, `lines` | lines of text, also from Word, OpenDocument and PDF, and the file's `sha256` |
| `file` | `place`, `path` | the file as it is |
| `write` | `place`, `path`, `text`, `expected` | a text file; for an existing one `expected` is the `sha256` that was read, and the earlier text stays as a version |
| `folder`, `trash` | `place`, `path` | nothing is ever removed for good |
| `rename` | `place`, `path`, `name` | |
| `move` | `place`, `path`, `to`, `to_place` | |

A header `X-Loci-Why` adds a reason to the log.

## What an agent never sees

Anything outside its folders. And inside them, what you keep out of search (`exclude`): you still see such a folder and only cannot search it; for an agent it does not exist.

## What is in the log

- Every question: who asked it, when, with which key, and the reason if one was given.
- What was given: the names in a list; every file **and passage** in a search result; which lines of which file, with the SHA-256 of the file and of the piece. So the log also holds what an agent saw only in passing, as a line in a result.
- Every change twice: before it happens, and how it ended. Every refusal.
- Every change you make to an agent, and every attempt to open the log, including one with a wrong password.

## Why you can believe it

- **First the log, then the answer.** A line is on the disk before the agent gets anything. If the log does not answer, the agent gets nothing.
- **Another program, another user.** Loci can only ask the witness to add a line, or to open the log for someone with the password. It has no way to ask for a line to be changed or removed.
- **Every line holds the hash of the line before.** If a line was changed, removed, added or swapped, you see it when you open the log.
- **Sealed at once.** Each line is sealed with a public key (X25519, ChaCha20-Poly1305). The private key is kept locked with your password (scrypt), so even someone with full rights on the machine cannot read it.

## What it cannot do

- Someone with full rights on the machine can stop the witness, throw the whole log away, or write a new one. No program on that same machine can prevent that, but you can make sure you notice: keep the last number and hash somewhere else. `python3 -m loci.witness --socket /run/loci-witness.sock head` prints them, and `… --folder /var/lib/loci-witness check --head NUMBER:HASH` tells you whether that line is still the same. Let another machine fetch them every day.
- Someone who has taken over Loci itself can catch the password at the moment you type it, or add lines that are not true. It cannot change a line that is already there.
- The log sees what goes through Loci. An agent that can open your files on the disk itself does not need Loci. Give it a user of its own without access to those folders.
