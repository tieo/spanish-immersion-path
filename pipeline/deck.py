"""The Anki package: one sub-deck per video, in watching order.

Input (build/): vocab.json from words.py, translations.json from translate.py,
sentences.json and more.json from sentences.py, forms.json from forms.py, ipa.json, audio.json and media/ from ipa.py and audio.py;
data/videos.json for the video titles.
Output: build/deck.apkg, and build/note_fields.json with the content of every note by key,
which `python -m server.collection update-notes` writes into the learner's collection.

Note GUIDs derive from "lemma|POS", and the note type and deck ids are fixed (a deck's id
from its video id), so a rebuild updates notes in place on re-import and the learner keeps
their scheduling. Sub-deck names start with the watching position, zero-padded, so Anki
lists them in order. Each note is tagged with the position of every video the word is
heard in (v001, v002, ...), for a custom study session after watching a video.
"""

import hashlib
import json
import re

import genanki

from config import BUILD, DATA
from card_template import BACK, CSS, FRONT, TEMPLATE_NAME
from pronominal import mark
from sentences import BOLD, carry_bold, plain
from translate import headword, load

MODEL_ID = 1729384001
ROOT = "Spanish Immersion Path"
POS_NAMES = {
    "NOUN": "noun", "VERB": "verb", "AUX": "verb", "ADJ": "adjective", "ADV": "adverb",
    "ADP": "preposition", "PRON": "pronoun", "DET": "determiner", "CCONJ": "conjunction",
    "SCONJ": "conjunction", "EXPR": "expression",
}

MODEL = genanki.Model(
    MODEL_ID,
    "Spanish Immersion Word",
    fields=[
        {"name": "Key"},
        {"name": "Word"},
        {"name": "PartOfSpeech"},
        {"name": "Meaning"},
        {"name": "Example"},
        {"name": "ExampleEnglish"},
        {"name": "Source"},
        {"name": "MoreExamples"},
        {"name": "HeardAs"},
        {"name": "HeardIn"},
        {"name": "IPA"},
        {"name": "AudioSpain"},
        {"name": "AudioLatinAmerica"},
    ],
    templates=[{"name": TEMPLATE_NAME, "qfmt": FRONT, "afmt": BACK}],
    css=CSS,
)


def ipa_html(word, ipa):
    """Spain and Latin America, or one transcription where they sound the same."""
    head = re.sub(r"^(el/la|los/las|el|la|los|las) ", "", word)
    entry = ipa.get(head)
    if not entry:
        return ""
    if entry["es"] == entry["la"]:
        return f"/{entry['es']}/"
    return f"/{entry['es']}/ <small>Spain</small> · /{entry['la']}/ <small>Latin America</small>"


def deck_id(video):
    return 1_800_000_000 + int(hashlib.sha1(video.encode()).hexdigest()[:8], 16) % 100_000_000


def video_link(video, start, position, title):
    url = f"https://www.youtube.com/watch?v={video}&t={start}s"
    return f'<a href="{url}">#{position} {title}</a>'


def main():
    vocab = json.load(open(BUILD / "vocab.json", encoding="utf-8"))
    trans = json.load(open(BUILD / "translations.json", encoding="utf-8"))
    sentences = load(BUILD / "sentences.json", {})
    further = load(BUILD / "more.json", {})
    pronominal = load(BUILD / "pronominal.json", {})
    bolded = load(BOLD, {})
    # A verb's four fixed forms (forms.py) follow its part of speech on the back.
    verb_forms = load(BUILD / "forms.json", {})
    senses = load(BUILD / "senses.json", {})
    sense_main = load(BUILD / "sense_main.json", {})
    ipa = json.load(open(BUILD / "ipa.json", encoding="utf-8"))
    audio = json.load(open(BUILD / "audio.json", encoding="utf-8"))
    # Every video ever listed: notes keep linking videos the order has since dropped.
    titles = {v["id"]: v["title"] for v in json.load(open(DATA / "videos.json"))}
    known = set(json.load(open(BUILD / "stats.json", encoding="utf-8"))["known_cut_words"])

    decks, media, notes, fields = {}, set(), 0, {}
    dropped, merged, missing, stale = [], [], [], []
    headwords = set()
    # Who gets a card when several lemmas share a headword: a note the learner's collection
    # already has (build/collection_keys.json), so a new lemma from an earlier video neither
    # duplicates it nor orphans its schedule, then words before expressions, so an expression
    # never takes over a word's card.
    existing = set(load(BUILD / "collection_keys.json", []))
    for entry in sorted(vocab, key=lambda e: (f"{e['lemma']}|{e['pos']}" not in existing, e["pos"] == "EXPR",
                                              e["watch_position"])):
        key = f"{entry['lemma']}|{entry['pos']}"
        tr = trans.get(key)
        if tr is None:
            missing.append(key)
            continue
        if tr.get("example_es") != entry["example_es"]:
            stale.append(key)
        head = headword(tr)
        if head is None:
            dropped.append(key)
            continue
        word = tr.get("word") or entry["lemma"]
        # Lemmas with attached pronouns (escribirlo, darte) come out of the tagger as
        # separate lemmas but share the corrected headword: the first one in watching
        # order gets the card. Headwords among the known core words stay out.
        if key not in existing and (head in known or head in headwords):
            merged.append(key)
            continue
        headwords.add(head)
        video, pos = entry["video"], entry["watch_position"]
        if video not in decks:
            decks[video] = genanki.Deck(deck_id(video), f"{ROOT}::{pos:03d} · {titles[video]}")
        # The further examples cut at sentence ends where sentences.py has done so.
        further_examples = further.get(key, entry["more"])
        # An expression's further examples where its words do not form it are left out
        # (sense.py judged them in this order).
        fits = senses.get(key)
        swap = sense_main.get(key)
        if fits and len(fits) == len(further_examples) + 1:
            # A main example that does not use the expression gives way to the first that does.
            main = further_examples[swap["index"]] if swap else None
            further_examples = [m for i, (m, ok) in enumerate(zip(further_examples, fits[1:]))
                                if ok and not (swap and i == swap["index"])]
        else:
            swap = None
        more = "".join(
            f"<div>{m['example_es']}<br>"
            f"{video_link(m['video'], m['start'], m['watch_position'], titles[m['video']])}</div>"
            for m in further_examples
        )
        n_more = len(further_examples)
        sounds = audio.get(word, {})
        # The whole sentence where the captions left the example without sentence bounds.
        example, example_en, start = entry["example_es"], tr.get("example_en", ""), entry["start"]
        source, source_pos = video, pos
        sentence = sentences.get(key)
        if swap:
            example, example_en, start = main["example_es"], swap["example_en"], main["start"]
            source, source_pos = main["video"], main["watch_position"]
        elif sentence and sentence["example_es"] == entry["example_es"]:
            example, example_en, start = sentence["sentence_es"], sentence["sentence_en"], sentence["start"]
            # A sentence taken from another video where the card's own one was no speech.
            source = sentence.get("video", video)
            source_pos = sentence.get("watch_position", pos)
            fix = bolded.get(key)
            if "<b>" not in example_en and fix and fix["sentence_en_plain"] == plain(example_en):
                example_en = fix["sentence_en"]
        # The English marks what the card teaches, as the Spanish does.
        example_en = carry_bold(example_en, tr.get("example_en"))
        # A verb its example uses pronominally shows that form and its sense first.
        meaning = tr["meaning"]
        pron = pronominal.get(key)
        if pron and pron["pronominal"] and pron["example"] == example:
            example = mark(example, pron["pronoun"])
            meaning = (f'<div class="pron"><span>{pron["form"]}</span> {pron["gloss"]}</div>'
                       f'<div class="plain">{tr["meaning"]}</div>')
        note = genanki.Note(
            model=MODEL,
            fields=[
                key, word,
                POS_NAMES.get(entry["pos"], entry["pos"].lower()) + verb_forms.get(key, ""),
                meaning, example, example_en,
                video_link(source, start, source_pos, titles[source]),
                more,
                ", ".join(f for f in entry["forms"] if f != head),
                f"Heard again in {n_more} more video" + ("s" if n_more != 1 else "") if n_more else "",
                ipa_html(word, ipa),
                f"[sound:{sounds['es']}]" if "es" in sounds else "",
                f"[sound:{sounds['la']}]" if "la" in sounds else "",
            ],
            guid=genanki.guid_for(key),
            tags=[f"v{p:03d}" for p in entry["all_positions"]] + [POS_NAMES.get(entry["pos"], "other")],
        )
        decks[video].add_note(note)
        fields[key] = dict(zip((f["name"] for f in MODEL.fields), note.fields))
        media.update(sounds.values())
        notes += 1
    package = genanki.Package(list(decks.values()))
    package.media_files = sorted(str(BUILD / "media" / m) for m in media)
    package.write_to_file(BUILD / "deck.apkg")
    json.dump(fields, open(BUILD / "note_fields.json", "w"), ensure_ascii=False)
    sizes = sorted(len(d.notes) for d in decks.values())
    print(f"notes {notes} in {len(decks)} videos (per video min {sizes[0]}, "
          f"median {sizes[len(sizes) // 2]}, max {sizes[-1]}); audio files {len(media)}")
    print(f"dropped {len(dropped)}, merged {len(merged)}, untranslated {len(missing)}, "
          f"translated from an older example {len(stale)}")
    # Cards per video for the progress page; a video the pool has read whose words all
    # have cards from earlier videos has none.
    per_video = dict.fromkeys(load(BUILD / "pool_videos.json", []), 0)
    for video, d in decks.items():
        per_video[video] = len(d.notes)
    json.dump(per_video, open(BUILD / "cards_per_video.json", "w"), indent=1)


if __name__ == "__main__":
    main()
