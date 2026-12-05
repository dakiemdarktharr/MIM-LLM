"""Finite train-only mojibake repair; preserve original data and validation bytes."""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

import numpy as np

from mim_llm.foundation.codec import FrozenTokenizer
from mim_llm.foundation.corpus import TokenDataset, language_windows
from mim_llm.foundation.plan import load_plan
from mim_llm.q3a.io import (
    read_json,
    read_rows,
    sha256,
    signature,
    source_sha256,
    write_json,
)

# Exact known UTF-8 quote/dash sequences misdecoded as CP1252 or Latin-1.
# A dangling two-character prefix is intentionally not repaired by guessing.
REPAIRS = {
    "\u00e2\u20ac\u0153": "\u201c",
    "\u00e2\u20ac\u009d": "\u201d",
    "\u00e2\u20ac\u02dc": "\u2018",
    "\u00e2\u20ac\u2122": "\u2019",
    "\u00e2\u20ac\u201c": "\u2013",
    "\u00e2\u20ac\u201d": "\u2014",
    "\u00e2\u20ac\u00a6": "\u2026",
    "\u00e2\u0080\u009c": "\u201c",
    "\u00e2\u0080\u009d": "\u201d",
    "\u00e2\u0080\u0098": "\u2018",
    "\u00e2\u0080\u0099": "\u2019",
    "\u00e2\u0080\u0093": "\u2013",
    "\u00e2\u0080\u0094": "\u2014",
    "\u00e2\u0080\u00a6": "\u2026",
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    plan = load_plan(a.plan)
    source = Path(plan["data_dir"])
    manifest = read_json(source / "manifest.json")
    dest = Path(a.output)
    if dest.exists():
        raise FileExistsError(dest)
    dest.mkdir(parents=True)
    tokenizer = FrozenTokenizer(plan["tokenizer"], plan["tokenizer_spec"])
    counters, indices, handles = {k: Counter() for k in ("lm", "sft")}, {}, {}
    replacements = Counter()
    for task in ("lm", "sft"):
        indices[task] = []
        handles[task] = (
            (dest / f"train-{task}.ids.u16").open("xb"),
            (dest / f"train-{task}.sources.jsonl").open("x", encoding="utf-8"),
        )

    def repair(text, counts):
        old = text
        for broken, correct in REPAIRS.items():
            n = text.count(broken)
            if n:
                replacements[broken] += n
                text = text.replace(broken, correct)
        counts["texts_changed"] += text != old
        counts["texts_with_unresolved_e2_euro_fragment"] += "\u00e2\u20ac" in text
        return text

    def add(task, full, start, meta):
        length = len(full) - 1
        binary, sources = handles[task]
        offset = binary.tell() // 2
        binary.write(np.asarray(full, dtype="<u2").tobytes())
        if task == "lm":
            for begin, size in language_windows(full, plan["config"]["context"]):
                indices[task].append((offset + begin, size, 0))
                sources.write(json.dumps({**meta, "window_start": begin}) + "\n")
                counters[task]["targets"] += size
        else:
            if length > plan["config"]["context"]:
                raise ValueError("Repair unexpectedly exceeds the unchanged context")
            indices[task].append((offset, length, start))
            sources.write(json.dumps(meta) + "\n")
            counters[task]["targets"] += length - start

    lm = TokenDataset(source, "train", "lm")
    lm_meta = read_rows(source / "train-lm.sources.jsonl")
    text_digest = hashlib.sha256()
    current, base, end = None, 0, 0

    def finish_document(source_id, begin, stop):
        ids = lm.ids[begin:stop].astype(np.int64).tolist()
        text = tokenizer.decode(ids)
        if tokenizer.encode(text, bos=True, eos=True) != ids:
            raise ValueError("Original full-document token roundtrip failed")
        text = repair(text, counters["lm"])
        encoded = tokenizer.encode(text, bos=True, eos=True)
        text_digest.update(
            (json.dumps([source_id, text], ensure_ascii=False) + "\n").encode("utf-8")
        )
        add("lm", encoded, 0, {"source_id": source_id})
        counters["lm"]["sources"] += 1

    for meta, index in zip(lm_meta, lm.index, strict=True):
        offset, length, _ = map(int, index)
        if meta["source_id"] != current:
            if current is not None:
                finish_document(current, base, end)
            if meta["window_start"] != 0:
                raise ValueError("Source group does not start at its first window")
            current, base = meta["source_id"], offset
        if offset != base + meta["window_start"]:
            raise ValueError("Original LM source/window identity mismatch")
        end = offset + length + 1
    if current is not None:
        finish_document(current, base, end)
    sft = TokenDataset(source, "train", "sft")
    sft_meta = read_rows(source / "train-sft.sources.jsonl")
    for number, meta in enumerate(sft_meta):
        row = sft[number]
        start = next(i for i, token in enumerate(row["targets"]) if token != -100)
        prompt = tokenizer.decode(row["input_ids"][: start + 1])
        response = tokenizer.decode(row["targets"][start:])
        if tokenizer.response_example(prompt, response) != row:
            raise ValueError("Original SFT token roundtrip failed")
        prompt = repair(prompt, counters["sft"])
        response = repair(response, counters["sft"])
        encoded = tokenizer.response_example(prompt, response)
        new_start = next(
            i for i, token in enumerate(encoded["targets"]) if token != -100
        )
        add("sft", encoded["input_ids"] + [encoded["targets"][-1]], new_start, meta)
        counters["sft"][meta["variant"] + "_rows"] += 1
    for task, task_handles in handles.items():
        for handle in task_handles:
            handle.close()
        np.asarray(indices[task], dtype="<i8").reshape(-1, 3).tofile(
            dest / f"train-{task}.index.i64"
        )
    # Validation is copied byte-for-byte, not cleaned; no test file is opened.
    for name in manifest["files"]:
        if name.startswith("validation-"):
            shutil.copyfile(source / name, dest / name)
            if sha256(dest / name) != manifest["files"][name]["sha256"]:
                raise ValueError("Validation bytes changed")
    splits = {
        k: v for k, v in manifest["splits"].items() if k.startswith("validation-")
    }
    for task in ("lm", "sft"):
        splits["train-" + task] = {"rows": len(indices[task]), **counters[task]}
    if counters["lm"]["sources"] != manifest["splits"]["train-lm"]["sources"] or len(
        indices["sft"]
    ) != len(sft):
        raise ValueError("Training source/variant pool changed")
    value = {
        "schema_version": 1,
        "complete": True,
        "source_encoded_manifest_sha256": sha256(source / "manifest.json"),
        "source_corpus_sha256": plan["corpus_sha256"],
        "cleaned_train_text_digest_sha256": text_digest.hexdigest(),
        "tokenizer_spec": plan["tokenizer_spec"],
        "context": plan["config"]["context"],
        "splits": splits,
        "formats": manifest["formats"],
        "train_only_finite_repair_map": REPAIRS,
        "replacement_counts": dict(replacements),
        "validation_bytes_unchanged": True,
        "test_tokenized": False,
        "test_rows_loaded": False,
        "tokenizer_fitted": False,
        "optimizer_updates": 0,
        "source_sha256": source_sha256(__file__),
        "files": {
            p.name: {"bytes": p.stat().st_size, "sha256": sha256(p)}
            for p in sorted(dest.iterdir())
            if p.is_file()
        },
    }
    value["data_id"] = signature(value)
    write_json(dest / "manifest.json", value)
    print(
        json.dumps(
            {
                "data_id": value["data_id"],
                "train_counts": {k: dict(v) for k, v in counters.items()},
                "replacements": sum(replacements.values()),
                "validation_unchanged": True,
                "optimizer_updates": 0,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
