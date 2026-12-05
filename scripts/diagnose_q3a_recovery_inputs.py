"""Train-only mask/shift/tokenizer audit before a bounded recovery experiment."""

import argparse
import random
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from mim_llm.foundation.codec import FrozenTokenizer
from mim_llm.foundation.corpus import TokenDataset
from mim_llm.foundation.objectives import make_batch
from mim_llm.foundation.plan import load_plan
from mim_llm.q3a.io import read_rows, sha256, source_sha256, write_json


def audit(plan_path):
    plan = load_plan(plan_path)
    tokenizer = FrozenTokenizer(plan["tokenizer"], plan["tokenizer_spec"])
    probes = ["I see it!", "\u201cI see it!\u201d", "Lan đưa chìa cho Mai."]
    if not all(
        tokenizer.decode(tokenizer.encode(s, bos=True, eos=True)) == s for s in probes
    ):
        raise ValueError("Frozen tokenizer fails unchanged-text roundtrip")
    rng = random.Random(20261205)
    samples = {}
    for task in ("lm", "sft"):
        data = TokenDataset(plan["data_dir"], "train", task)
        selected = sorted(rng.sample(range(len(data)), min(128, len(data))))
        counts = Counter()
        for index in selected:
            row = data[index]
            start = next(i for i, token in enumerate(row["targets"]) if token != -100)
            for i, target in enumerate(row["targets"][:-1]):
                if target != -100 and target != row["input_ids"][i + 1]:
                    raise ValueError("Wrong next-token shift")
            if task == "sft" and row["targets"][-1] != tokenizer.eos_id:
                raise ValueError("SFT response does not supervise EOS")
            response = tokenizer.decode([x for x in row["targets"] if x != -100])
            counts["sampled_rows"] += 1
            counts["sampled_targets"] += sum(x != -100 for x in row["targets"])
            counts["masked_prefix_positions"] += start
            counts["response_mojibake_like_pattern"] += "\u00e2\u20ac" in response
            counts["response_replacement_character"] += "\ufffd" in response
            if task == "sft":
                prefix = tokenizer.decode(row["input_ids"][: start + 1])
                rebuilt = tokenizer.response_example(prefix, response)
                if rebuilt != row:
                    raise ValueError(
                        "Decoded SFT prefix/response does not reproduce exact encoded training row"
                    )
            for cap in (1, 4, 31):
                batch = make_batch(
                    [row, row],
                    pad_id=tokenizer.pad_id,
                    context=plan["config"]["context"],
                    remaining=cap,
                )
                expected = min(cap, 2 * sum(x != -100 for x in row["targets"]))
                if int((batch["targets"] != -100).sum()) != expected:
                    raise ValueError("Exact final-target budget mismatch")
                if (batch["targets"][~batch["attention_mask"]] != -100).any():
                    raise ValueError("Padding contributes targets")
                if not batch["attention_mask"][:, 0].all():
                    raise ValueError("Shared EOS/PAD/BOS identity masked a real BOS")
        samples[task] = {"indices": selected, **counts}
    variants = Counter(
        row["variant"]
        for row in read_rows(Path(plan["data_dir"]) / "train-sft.sources.jsonl")
    )
    return {
        "utc": datetime.now(UTC).isoformat(),
        "plan_id": plan["plan_id"],
        "purpose": "train-only structural input audit, not language quality or causal diagnosis",
        "source_plan_sha256": sha256(plan_path),
        "tokenizer_sha256": plan["tokenizer_spec"]["sha256"],
        "sample_seed": 20261205,
        "samples": samples,
        "SFT_variant_rows": dict(variants),
        "tokenizer_roundtrip_probes_passed": len(probes),
        "mask_shift_EOS_exact_budget_checks_passed": True,
        "new_tokenizer_fit": False,
        "optimizer_updates": 0,
        "foundation_validation_files_integrity_hashed": True,
        "validation_test_rows_decoded_or_scored": False,
        "script_sha256": source_sha256(__file__),
        "limitations": [
            "128 sampled rows per train objective do not establish complete language-data quality.",
            "Pattern counts are byte/text diagnostics, not human labels or proof of the cause of writing failure.",
        ],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", required=True)
    p.add_argument("--output", required=True)
    a = p.parse_args()
    if Path(a.output).exists():
        raise FileExistsError(a.output)
    report = audit(a.plan)
    write_json(a.output, report)
    print(
        {
            "checked_train_rows": {
                k: r["sampled_rows"] for k, r in report["samples"].items()
            },
            "SFT_variants": report["SFT_variant_rows"],
            "mask_shift_EOS_passed": True,
            "optimizer_updates": 0,
        }
    )


if __name__ == "__main__":
    main()
