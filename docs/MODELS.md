# Search by meaning, with a model of your own

With a model you find "the contract about the garden" in a file that says "agreement" and "landscaping", and a photo by what is on it. Loci does not come with a model and does not download one. You run a model yourself, tell Loci its address, and switch it on.

## What happens, and what does not

- Nothing is sent to a model until you switch it on in the settings. The settings first show which model it is, where it runs and which folders it would read.
- It reads what people write: documents, notes, PDF files and photos first, and saved web pages after that. Program code, styles and tables of data are found by their words only.
- It reads only what the search index may read: no excluded folders, and nothing from a root of which only the names are indexed.
- It turns each passage into a list of numbers. Loci keeps those, with the passages, in `search.db`, at two bytes a number. Switching off works at once: nothing new is sent, and an answer that was still on its way is thrown away. You choose whether the numbers are deleted too.
- One model at a time. After a change of model everything is read again, because the numbers of one model mean nothing to another.
- If a different model answers at the address you chose, it gets no files. Loci waits, searches by words only, and says so in the settings. If you meant to change it, switch it on again; if the old model comes back, Loci continues where it was.

## Name a model

```json
"models": [
  {"id": "gemma", "label": "EmbeddingGemma 2", "protocol": "loci", "address": "unix:/run/loci-model.sock"},
  {"id": "bge", "label": "bge-m3 in Ollama", "protocol": "openai", "address": "http://127.0.0.1:11434", "model": "bge-m3"}
]
```

`openai` is for any server with `/v1/embeddings`: Ollama, llama.cpp, vLLM. Those read text only. Some models expect fixed words before a question or a text; put those in `question_start` and `text_start`. A model on another machine needs `https`, even at home, so that nobody can read along. The one exception is a Tailscale address, because that network encrypts everything itself. If the model runs outside your own network, the settings say in plain words that your files would leave the house. If it asks for a key, put the key in a file that only Loci can read, and name that file in `key_file`.

## How well does it find?

```bash
python3 -m loci measure --config /etc/loci/config.json --keep before.json
python3 -m loci measure --config /etc/loci/config.json --compare before.json
```

Your own files are the test. People name a folder of photos after what is on them, so the name is the question and the photos in it are the right answer; the model is not told that it is the name. A name like "Phone" says nothing about a picture, so the result is not a grade: use it to compare two models, or the same one before and after a change. It works on a copy, changes nothing, and prints and keeps numbers only.

## What a model never gets

- What is in an excluded folder.
- A copy of such a file somewhere else. Loci finds copies itself, by comparing files of the same size, so this also works for a folder you close later.

The same photo in several places is one result, shown where it belongs and not where a mirror has a copy.

## The protocol `loci`

Two questions over HTTP, at an address or a Unix socket:

- `GET /about` gives `{"name": "...", "kinds": ["text", "image"]}`. The name has to change when the model does.
- `POST /vectors` with `{"kind": "question" | "text" | "image", "items": [...]}` gives `{"vectors": [[...], ...]}`, with `null` for what it cannot read. Every list has the same length and holds only finite numbers; anything else counts as no answer. Pictures are sent in base64.

`loci/model_service.py` is such a service for any model of sentence-transformers.

A copy of a file from a **closed** folder is kept from a model as well, wherever it lies. This does not work for folders under `secret` and places with `"indexed": false`: Loci promises never to look there, so it cannot know which files elsewhere are copies of theirs.
