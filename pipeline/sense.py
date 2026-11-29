"""Which examples of an expression card use the expression in the card's sense.

  batches [size]   write build/sense_batches/batch_NNN.json for every expression note in
                   build/note_fields.json
  merge            fold build/sense_out/*.json into build/senses.json, {key: [bool, ...]}
  swap-batches     write build/swap_batches/ for every card whose main example does not fit
                   but a further one does: that example, to be translated by SWAP.md
  swap-merge       fold build/swap_out/*.json into build/sense_main.json,
                   {key: {"index": n, "example_es": ..., "example_en": ...}}, the further
                   example (by its index in the further examples) deck.py makes the main one

pool.py finds an expression by its words, which often also occur together without forming
it: "en funciones" is the expression (acting, interim) in "la jefa de turno en funciones",
but only "in functions" in "almacenar HTML en funciones". A language model judges each
example by SENSE.md; the first value is the card's main example, the rest its further
examples in order. units.py counts an expression in a video by the share of examples that
fit, and leaves out a card none of whose examples fit.
"""

import glob
import json
import os
import re
import sys

from config import BUILD
from translate import load

SENSES = BUILD / "senses.json"
MAIN = BUILD / "sense_main.json"
SWAP_BATCHES = BUILD / "swap_batches"
SWAP_OUT = BUILD / "swap_out"
BATCHES = BUILD / "sense_batches"
OUT = BUILD / "sense_out"


def plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<(?!/?b>)[^>]+>", " ", html)).strip()


def batches(size):
    notes = json.load(open(BUILD / "note_fields.json", encoding="utf-8"))
    done = load(SENSES, {})
    todo = [{"key": k, "expression": f["Word"], "meaning": plain(f["Meaning"]),
             "examples": [plain(f["Example"])] + [plain(m) for m in re.findall(r"<div>(.*?)<br>", f["MoreExamples"])]}
            for k, f in notes.items() if k.endswith("|EXPR") and k not in done]
    os.makedirs(BATCHES, exist_ok=True)
    for i in range(0, len(todo), size):
        json.dump(todo[i:i + size], open(BATCHES / f"batch_{i // size:03d}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{len(todo)} expression notes in {(len(todo) + size - 1) // size} batches")


def merge():
    done = load(SENSES, {})
    for out in sorted(glob.glob(str(OUT / "batch_*.json"))):
        for item in json.load(open(out, encoding="utf-8")):
            if isinstance(item.get("fits"), list) and all(isinstance(x, bool) for x in item["fits"]):
                done[item["key"]] = item["fits"]
    json.dump(done, open(SENSES, "w"), ensure_ascii=False)
    print(f"{len(done)} judged; main example off sense {sum(1 for v in done.values() if v and not v[0])}, "
          f"none fit {sum(1 for v in done.values() if not any(v))}, under half fit "
          f"{sum(1 for v in done.values() if v and sum(v) < len(v) / 2)}")


def swaps():
    """The cards whose main example does not fit while a further one does, with the first
    fitting further example, as deck.py lists the further examples."""
    senses = load(SENSES, {})
    further = load(BUILD / "more.json", {})
    notes = json.load(open(BUILD / "note_fields.json", encoding="utf-8"))
    out = {}
    for entry in json.load(open(BUILD / "vocab.json", encoding="utf-8")):
        key = f"{entry['lemma']}|{entry['pos']}"
        fits = senses.get(key)
        examples = further.get(key, entry["more"])
        if not fits or fits[0] or len(fits) != len(examples) + 1 or not any(fits[1:]):
            continue
        index = fits[1:].index(True)
        out[key] = {"index": index, "example_es": examples[index]["example_es"],
                    "expression": notes[key]["Word"], "meaning": plain(notes[key]["Meaning"])}
    return out


def swap_batches():
    todo = swaps()
    os.makedirs(SWAP_BATCHES, exist_ok=True)
    items = [{"key": k, "expression": v["expression"], "meaning": v["meaning"], "sentence": v["example_es"]}
             for k, v in todo.items()]
    for i in range(0, len(items), 60):
        json.dump(items[i:i + 60], open(SWAP_BATCHES / f"batch_{i // 60:03d}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{len(items)} cards get a fitting example as their main one")


def swap_merge():
    todo, done = swaps(), {}
    for out in sorted(glob.glob(str(SWAP_OUT / "batch_*.json"))):
        for item in json.load(open(out, encoding="utf-8")):
            if item.get("key") in todo and "<b>" in item.get("sentence_en", ""):
                t = todo[item["key"]]
                done[item["key"]] = {"index": t["index"], "example_es": t["example_es"], "example_en": item["sentence_en"]}
    json.dump(done, open(MAIN, "w"), ensure_ascii=False)
    print(f"{len(done)} of {len(todo)} new main examples translated")


if __name__ == "__main__":
    {"batches": lambda: batches(int(sys.argv[2]) if len(sys.argv) > 2 else 100), "merge": merge,
     "swap-batches": swap_batches, "swap-merge": swap_merge}[sys.argv[1]]()
