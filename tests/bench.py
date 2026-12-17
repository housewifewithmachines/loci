"""The bench for the order of search: a made-up archive with known answers (bench_world.py), read by a real model.

    python3 tests/bench.py --keep <folder> --model unix:<socket of model_service.py> [--control] [--heavy] [--json result.json]

The first run builds the archive in <folder> and has the model read it (a few minutes on a CPU); every number the model
gives is kept in <folder>/vectors.db, so later runs ask it nothing new and give the same numbers. It is not part of
bin/check: it needs the model. Without --control only the tuning part is measured; the control part is for the end.

What it measures is what a person sees: Finder.ranked, arranged on the screen the way the browser does, with the kind
that Application._leading puts first.

--heavy adds what a real archive has and the drawn pictures do not: thousands of photos of everyday things, made up in
numbers so that the best photo for any question, a right photo, and a right document stand as high as on the owner's
archive (bench_heavy.py), and thirty albums with a question each. Keep it in a folder of its own."""

from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy  # noqa: E402

import bench_heavy  # noqa: E402
import bench_world  # noqa: E402
from loci.app import Application  # noqa: E402
from loci.config import load_config  # noqa: E402
from loci.measure import averaged, marks, screen  # noqa: E402
from loci.meaning import Changed  # noqa: E402
from loci.models import Unavailable  # noqa: E402


class Kept:
    """A model service that remembers every answer, in whole numbers (float32), by what was asked; of one model only."""

    def __init__(self, service, path: Path):
        self.service, self.database = service, sqlite3.connect(path, check_same_thread=False)
        self.database.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)")
        self.database.execute("CREATE TABLE IF NOT EXISTS about (name TEXT, kinds TEXT)")
        self.asked = self.failed = 0  # what had to be asked of the model, and how often it gave no answer

    def __getattr__(self, name):
        return getattr(self.service, name)

    def about(self) -> dict:
        """What the service says it is; it has to be the model that made what is kept. Without the service the kept answers
        are still those of the model that is named."""
        row = self.database.execute("SELECT name, kinds FROM about").fetchone()
        try:
            found = self.service.about()
        except Unavailable:
            if row:
                return {"name": row[0], "kinds": json.loads(row[1])}
            raise
        if row and row[0] != found["name"]:
            # Changed and not SystemExit: this runs in the thread that reads, where an exit would only end that thread.
            raise Changed(f"the answers kept here are of {row[0]}, and {found['name']} answers now: use another --keep")
        if not row:
            with self.database:
                self.database.execute("INSERT INTO about VALUES (?, ?)", (found["name"], json.dumps(found["kinds"])))
        return found

    def vectors(self, kind: str, items: list, seconds: float = 300, *, size: int | None = None) -> list:
        keys = [hashlib.sha256(kind.encode() + b"\0" + (item if isinstance(item, bytes) else item.encode())).hexdigest() for item in items]
        known = {key: vector for key, vector in self.database.execute(f"SELECT key, vector FROM vectors WHERE key IN ({','.join('?' * len(keys))})", keys)}
        missing = [place for place, key in enumerate(keys) if key not in known]
        if missing:
            self.about()  # a new answer only from the model that gave the others
            self.asked += len(missing)
            try:
                made = self.service.vectors(kind, [items[place] for place in missing], max(seconds, 300), size=size)
            except Unavailable:
                self.failed += 1  # Meaning.search swallows this and gives nothing: measured() has to know
                raise
            self.failed += sum(vector is None for vector in made)
            with self.database:
                for place, vector in zip(missing, made):
                    if vector is not None:  # no answer is not kept: the next run asks again
                        blob = numpy.asarray(vector, dtype=numpy.float32).tobytes()
                        self.database.execute("INSERT OR REPLACE INTO vectors VALUES (?, ?)", (keys[place], blob))
                        known[keys[place]] = blob
        return [numpy.frombuffer(known[key], dtype=numpy.float32).tolist() if known.get(key) is not None else None for key in keys]


def prepared(keep: Path, model: str, heavy: bool = False) -> Application:
    files, data = keep / "files", keep / "data"
    files.mkdir(parents=True, exist_ok=True)
    bench_world.build(files)  # what is missing: a kept archive grows with the bench
    if heavy:
        bench_heavy.build(files)
    config = keep / "config.json"
    config.write_text(json.dumps({
        "schema": 1, "data_dir": str(data), "allowed_hosts": ["127.0.0.1"], "access": "open", "listen": {"host": "127.0.0.1", "port": 0},
        "models": [{"id": "model", "label": "Model", "protocol": "loci", "address": model}],
        "roots": [{"id": "bench", "label": "Bench", "path": str(files), "writable": False, "index_content": True}]}))
    os.environ["LOCI_ALLOW_INSECURE"] = "yes"
    loaded = load_config(config)
    # Kept before Loci starts: its reading thread may ask the model at once, and every answer has to be in vectors.db.
    # The made-up photos outside what is kept: they are made anew from the kept captions, so a change in bench_heavy.py shows.
    made = bench_heavy.Synthetic if heavy else (lambda service: service)
    application = Application(replace(loaded, models={name: made(Kept(service, keep / "vectors.db")) for name, service in loaded.models.items()}))
    meaning = application.meaning
    index = application.index
    index.request()
    deadline = time.monotonic() + 600
    while not all(report["finished"] for report in index.reports.values()):
        if time.monotonic() > deadline:
            raise SystemExit("the index did not finish")
        time.sleep(.1)
    if not meaning.active:
        meaning.switch_on("model")
    deadline = time.monotonic() + 3600
    meaning.wake.set()
    while meaning.state not in ("ready", "changed") and time.monotonic() < deadline:
        time.sleep(.05)
    if meaning.state != "ready":
        raise SystemExit(f"search by meaning is {meaning.state}")
    return application


def measured(application: Application, chosen: list) -> dict:
    """The numbers for these questions; none at all (SystemExit) when the model did not answer for one of them: the
    search would have gone on with words only, and its numbers would look like a result."""
    kept = [service for service in application.meaning.services.values() for service in (service, getattr(service, "service", None)) if isinstance(service, Kept)]
    failed = sum(service.failed for service in kept)
    owner = application.desk(application.accounts.owner())
    places = [(scope, scope.folder) for scope in owner.scopes]
    by_sort, leading, quiet, seconds = {}, [], [], []
    for question in chosen:
        started = time.perf_counter()
        rows = application.finder.ranked(question.text, places=places, show_hidden=False)
        first = application._leading(rows, application.index.parsed(question.text))
        seconds.append(time.perf_counter() - started)
        if question.sort == "nothing":  # every kind that FAINT lets through counts: texts, and pictures without a day
            quiet.append((" " in question.text, not any(row["by"] == "meaning" and row["sort"] != "photos" for row in rows)))
            continue
        shown = screen(rows, first)
        by_sort.setdefault(question.sort, []).append(marks([row["path"] in question.right for row in shown], len(question.right)))
        if question.leading:
            leading.append(first == question.leading)
    if sum(service.failed for service in kept) > failed or application.meaning.state in ("changed", "unavailable"):
        raise SystemExit(f"the model did not answer while the questions were asked (search by meaning is {application.meaning.state}): no numbers")
    result = {sort: {**averaged(found), "questions": len(found)} for sort, found in sorted(by_sort.items())}
    result["all"] = {**averaged([item for found in by_sort.values() for item in found]), "questions": sum(map(len, by_sort.values()))}
    result["leading_right"] = round(sum(leading) / len(leading), 3) if leading else None
    for key, words in (("no_document_by_meaning_when_nothing_fits", True), ("the_same_for_one_word", False)):  # FAINT and FAINT_WORD
        some = [still for several, still in quiet if several == words]
        result[key] = round(sum(some) / len(some), 3) if some else None
    result["seconds_median"] = round(float(numpy.median(seconds)), 3)
    return result


def printed(name: str, result: dict) -> None:
    print(f"== {name}")
    print(f"  {'sort':<10}{'n':>4}{'MRR':>8}{'nDCG@10':>9}{'Rcap@5':>8}{'Rcap@12':>9}")
    for sort, found in result.items():
        if isinstance(found, dict):
            print(f"  {sort:<10}{found['questions']:>4}{found['mrr']:>8.3f}{found['ndcg10']:>9.3f}{found['rcap5']:>8.3f}{found['rcap12']:>9.3f}")
    print(f"  leading right {result['leading_right']}, quiet when nothing fits {result['no_document_by_meaning_when_nothing_fits']} (one word {result['the_same_for_one_word']}), seconds {result['seconds_median']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--keep", type=Path, required=True)
    parser.add_argument("--model", required=True, help="the address of the model, as in the configuration")
    parser.add_argument("--control", action="store_true", help="also the control part")
    parser.add_argument("--heavy", action="store_true", help="with thousands of made-up photos (bench_heavy.py)")
    parser.add_argument("--json", type=Path)
    chosen = parser.parse_args()
    application = prepared(chosen.keep.resolve(), chosen.model, chosen.heavy)
    try:
        questions = bench_world.questions() + (bench_heavy.questions(bench_world._control) if chosen.heavy else [])
        results = {"tune": measured(application, [question for question in questions if not question.control])}
        if chosen.control:
            results["control"] = measured(application, [question for question in questions if question.control])
    finally:
        application.close()
    for name, result in results.items():
        printed(name, result)
    if chosen.json:
        chosen.json.write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
