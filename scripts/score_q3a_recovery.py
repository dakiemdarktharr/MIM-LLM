"""Bind the new 68-item development packet and apply unchanged writing criteria."""

import argparse
import json
from collections import Counter
from pathlib import Path

from mim_llm.q3a.io import (
    read_json,
    read_rows,
    sha256,
    signature,
    source_sha256,
    write_json,
)
from mim_llm.q3a_recovery import load_plan
from mim_llm.q3a_subword.writing_decision import (
    BINARY,
    RULE_SHA256,
    normalized,
    read_ratings,
)
from mim_llm.q3a_subword.writing_packet import reader_markdown


def decide(plan_path, recipe_path, directory, labels, rule):
    plan, _ = load_plan(plan_path)
    recipe, policy = read_json(recipe_path), read_json(rule)
    if (
        sha256(rule) != RULE_SHA256
        or recipe["legacy_rule_sha256"] != RULE_SHA256
        or sha256(recipe_path) != plan["config"]["writing_recipe_sha256"]
        or signature({k: v for k, v in recipe.items() if k != "recipe_id"})
        != recipe["recipe_id"]
    ):
        raise ValueError("Changed rule or prospective recipe")
    thresholds = recipe["unchanged_thresholds"]
    if any(policy[k] != v for k, v in thresholds.items()):
        raise ValueError("Recovery criteria differ from frozen legacy criteria")
    root = Path(directory)
    completed = read_json(root / "completed.json")
    samples = read_rows(root / "samples.jsonl")
    packet, keys = (
        read_rows(root / "packet.jsonl"),
        read_rows(root / "PRIVATE-key.jsonl"),
    )
    if (
        not completed["complete"]
        or completed["plan_id"] != plan["plan_id"]
        or completed["recipe_id"] != recipe["recipe_id"]
        or completed["samples_sha256"] != sha256(root / "samples.jsonl")
        or any(len(x) != 68 for x in (samples, packet, keys))
        or (root / "reader-packet.md").read_text(encoding="utf-8")
        != reader_markdown(packet)
    ):
        raise ValueError("Incomplete or changed original sample packet")
    originals = {(r["run_id"], r["condition"], r["source_id"]): r for r in samples}
    display = {r["item_id"]: r for r in packet}
    mappings = {r["item_id"]: r for r in keys}
    expected_prompts = {
        (r["condition"], r["source_id"]): r["prompt"] for r in recipe["prompts"]
    }
    expected = {(r["id"], *key) for r in plan["runs"] for key in expected_prompts}
    if (
        len(originals) != 68
        or set(originals) != expected
        or len(display) != 68
        or set(display) != set(mappings)
    ):
        raise ValueError("Missing, repeated or substituted source/run/item")
    seen = set()
    for item, mapping in mappings.items():
        identity = (mapping["run_id"], mapping["condition"], mapping["source_id"])
        if identity in seen or identity not in originals:
            raise ValueError("Repeated or substituted hidden mapping")
        seen.add(identity)
        original = originals[identity]
        if (
            {k: v for k, v in mapping.items() if k != "item_id"} != original
            or any(display[item][k] != original[k] for k in ("prompt", "continuation"))
            or original["prompt"]
            != expected_prompts[(original["condition"], original["source_id"])]
            or original["human_label"] is not None
            or original["checkpoint_sha256"]
            != completed["by_run"][identity[0]]["checkpoint_sha256"]
        ):
            raise ValueError("Displayed text, source, checkpoint or provenance changed")
    ratings = read_ratings(labels, mappings)
    all_rated = len(ratings) == 68

    def joint(row):
        wanted = thresholds["sample_joint_pass"]
        return (
            all(int(row[k]) == wanted[k] for k in BINARY)
            and int(row["fluency_1_to_5"]) >= wanted["minimum_fluency_1_to_5"]
        )

    results = {}
    for run in plan["runs"]:
        run_id = run["id"]
        conditional = [
            v
            for v in samples
            if v["run_id"] == run_id and v["condition"] == "conditional"
        ]
        rated = [
            ratings[item]
            for item, key in mappings.items()
            if item in ratings
            and key["run_id"] == run_id
            and key["condition"] == "conditional"
        ]
        uncond = [
            ratings[item]
            for item, key in mappings.items()
            if item in ratings
            and key["run_id"] == run_id
            and key["condition"] == "unconditional"
        ]
        assert (
            len(conditional) == thresholds["per_backbone_conditional_denominator"] == 16
        )
        largest = max(
            Counter(normalized(v["continuation"]) for v in conditional).values()
        )
        passes = sum(joint(row) for row in rated)
        unconditional_pass = joint(uncond[0]) if uncond else None
        passed = (
            passes >= thresholds["per_backbone_minimum_joint_passes"]
            and unconditional_pass is True
            and largest
            <= thresholds["maximum_identical_conditional_output_group_per_backbone"]
        )
        results[run_id] = {
            "conditional_denominator": 16,
            "conditional_rated": len(rated),
            "conditional_joint_passes": passes,
            "unconditional_joint_pass": unconditional_pass,
            "largest_normalized_identical_conditional_group": largest,
            "screen_passed": bool(passed) if all_rated else None,
        }
    return {
        "decision": "pending"
        if not all_rated
        else ("pass" if all(r["screen_passed"] for r in results.values()) else "fail"),
        "plan_id": plan["plan_id"],
        "recipe_id": recipe["recipe_id"],
        "required_samples": 68,
        "complete_metadata_records": len(ratings),
        "rule_sha256": RULE_SHA256,
        "labels_sha256": sha256(labels),
        "samples_sha256": sha256(root / "samples.jsonl"),
        "packet_sha256": sha256(root / "packet.jsonl"),
        "scoring_source_sha256": source_sha256(__file__),
        "thresholds_changed": False,
        "by_run": results,
        "main_study_expansion_authorized": False,
        "limitations": "One author-reader feasibility screen; no independent or inter-rater validation; label provenance must be reported honestly.",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "recipe", "directory", "labels", "rule", "output"):
        p.add_argument("--" + key, required=True)
    a = p.parse_args()
    result = decide(a.plan, a.recipe, a.directory, a.labels, a.rule)
    if Path(a.output).exists():
        raise FileExistsError(a.output)
    write_json(a.output, result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
