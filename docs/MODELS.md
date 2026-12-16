# Search by meaning, with a model of your own

With a model you find "the contract about the garden" in a file that says "agreement" and "landscaping", and a photo by what is on it. Loci brings no model and downloads none. You run one, name its address, and switch it on.

## What happens, and what does not

- Nothing is sent to a model until you switch it on in the settings. There you see first which model it is, where it runs and which folders it would read.
- It reads what people write: documents, notes, PDF files and photos, and saved web pages last. Program code, styles and tables of data are found by their words only.
- It reads only what the search index may read: no excluded folders, and nothing of a root of which only names are kept.
- What it makes are numbers and the passages they belong to. They stand in `search.db`, in two bytes for each number. Switching off stops at once: nothing new is sent, and of a question that was on its way at that moment the answer is thrown away; you choose whether what was made is deleted too.
- Only one model at a time. Another one means that everything is read again, because numbers of two models cannot be compared.
- When another model answers at the address than the one you chose, it gets no files. Loci waits, searches by words, and the settings say so. Is it right, switch it on again; does the old one come back, Loci goes on where it was.

## Name a model

```json
"models": [
  {"id": "gemma", "label": "EmbeddingGemma 2", "protocol": "loci", "address": "unix:/run/loci-model.sock"},
  {"id": "bge", "label": "bge-m3 in Ollama", "protocol": "openai", "address": "http://127.0.0.1:11434", "model": "bge-m3"}
]
```

`openai` is the address of any server with `/v1/embeddings`: Ollama, llama.cpp, vLLM. Those read text only. Some models want words before a question or a text; put them in `question_start` and `text_start`. A model on another machine needs `https`, also in your own house, so that nobody reads along on the way; only a Tailscale address may do without, because that network encrypts everything itself. Is it outside your own network, then the settings say in plain words that your files would leave the house. Does it ask for a key, put that in a file only Loci can read, and name it in `key_file`.

## How well does it find?

```bash
python3 -m loci measure --config /etc/loci/config.json --keep before.json
python3 -m loci measure --config /etc/loci/config.json --compare before.json
```

Your own files are the test. People name a folder of photos after what is on them, so the name is the question and the photos in it are the right answer; the model does not get to see that it is the name. Names like "Phone" say nothing about a picture, so the numbers are no mark: use them to compare two models, or before and after a change. It works on a copy, changes nothing, and prints and keeps numbers only.

## What a model never gets

- What is in an excluded folder.
- A copy of such a file somewhere else. Loci compares files of the same size itself, so this also holds for what you close tomorrow.

The same photo in several places is one result, shown where it belongs and not where a mirror has a copy.

## The protocol `loci`

Two questions over HTTP, at an address or a Unix socket:

- `GET /about` gives `{"name": "...", "kinds": ["text", "image"]}`. The name has to change when the model does.
- `POST /vectors` with `{"kind": "question" | "text" | "image", "items": [...]}` gives `{"vectors": [[...], ...]}`, with `null` for what it cannot read. Every list has the same length, and holds only ordinary numbers; any other answer counts as no answer. Pictures are sent in base64.

`loci/model_service.py` is such a service for any model of sentence-transformers.

A copy of a file from a **closed** folder is kept from a model as well, wherever it lies. That does not go for folders under `secret` and places with `"indexed": false`: Loci promises not to look there at all, so it cannot know which files elsewhere are copies of them.
