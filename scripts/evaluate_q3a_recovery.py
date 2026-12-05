"""Prospective validation panel and canonical read-only recovery evaluation."""

import argparse
import csv
import json
import random
import time
from datetime import UTC, datetime
from pathlib import Path

import torch
from diagnose_q3a_fp64_inference import distribution_errors

from mim_llm.foundation.codec import FrozenTokenizer
from mim_llm.foundation.corpus import TokenDataset
from mim_llm.foundation.modeling import FoundationConfig, build_foundation
from mim_llm.foundation.plan import load_plan as load_foundation
from mim_llm.q3a.io import (
    read_json,
    read_rows,
    sha256,
    signature,
    source_sha256,
    write_json,
)
from mim_llm.q3a_recovery import load_plan, quotas
from mim_llm.q3a_subword import inference
from mim_llm.q3a_subword.language_eval import summarize_language
from mim_llm.q3a_subword.trained_paths import (
    check_paths,
    selected_inputs,
    weights_sha256,
)
from mim_llm.q3a_subword.writing_packet import FIELDS, reader_markdown


def prepare(foundation_path, data_dir, old_manifest, output):
    foundation = load_foundation(foundation_path)
    tokenizer = FrozenTokenizer(foundation["tokenizer"], foundation["tokenizer_spec"])
    old = read_json(old_manifest)
    excluded = {
        r["source_id"] for r in old["prompts"] if r["condition"] == "conditional"
    }
    data = TokenDataset(data_dir, "validation", "sft")
    metadata = read_rows(Path(data_dir) / "validation-sft.sources.jsonl")
    candidates = sorted(
        (r["source_id"], i)
        for i, r in enumerate(metadata)
        if r["variant"] == "conditional" and r["source_id"] not in excluded
    )
    selected, prompts = candidates[:16], []
    if len(selected) != 16 or len({s for s, _ in selected}) != 16:
        raise ValueError("Need sixteen distinct prospective development sources")
    for source, index in selected:
        row = data[index]
        start = next(i for i, x in enumerate(row["targets"]) if x != -100)
        prompt = tokenizer.decode(row["input_ids"][: start + 1])
        if (
            not prompt.endswith("\nContinuation:\n")
            or len(tokenizer.encode(prompt, bos=True)) + 128
            > foundation["config"]["context"]
        ):
            raise ValueError("Changed or overlength generation boundary")
        prompts.append(
            {
                "source_id": source,
                "condition": "conditional",
                "validation_sft_index": index,
                "prompt": prompt,
            }
        )
    prompts.append(
        {
            "source_id": None,
            "condition": "unconditional",
            "prompt": "Write a short story in three sentences.\nContinuation:\n",
        }
    )
    old_rule = read_json("configs/q3a/foundation_writing_rule.json")
    value = {
        "purpose": "fresh fixed development panel, not a test or independent confirmation",
        "foundation_plan_id": foundation["plan_id"],
        "old_panel_excluded_source_ids": sorted(excluded),
        "selection": "first16 sorted eligible conditional validation source IDs excluding old16; fixed before optimizer",
        "validation_source_metadata_sha256": sha256(
            Path(data_dir) / "validation-sft.sources.jsonl"
        ),
        "prompts": prompts,
        "decoding": foundation["config"]["decoding"],
        "unchanged_thresholds": {
            k: old_rule[k]
            for k in (
                "per_backbone_conditional_denominator",
                "per_backbone_minimum_joint_passes",
                "sample_joint_pass",
                "unconditional_sample_must_joint_pass_per_backbone",
                "unconditional_follows_prefix_includes_exact_three_sentence_request",
                "maximum_identical_conditional_output_group_per_backbone",
            )
        },
        "legacy_rule_sha256": sha256("configs/q3a/foundation_writing_rule.json"),
        "evaluation_source_sha256": source_sha256(__file__),
        "distribution_check_source_sha256": source_sha256(
            "scripts/diagnose_q3a_fp64_inference.py"
        ),
        "other_evaluation_sources": {
            name: source_sha256("src/mim_llm/q3a_subword/" + name)
            for name in ("trained_paths.py", "language_eval.py", "writing_packet.py")
        },
        "inference_source_sha256": source_sha256(inference.__file__),
        "human_labels": 0,
        "test_access": False,
    }
    value["recipe_id"] = signature(value)
    write_json(output, value)
    return {
        "recipe_id": value["recipe_id"],
        "sources": 16,
        "prompts_per_run": 17,
        "old_sources_overlap": 0,
    }


def numerical_proof(model, foundation):
    cases = []
    before = weights_sha256(model)
    with inference.canonical_backend(), torch.inference_mode():
        for split, indices, batch in selected_inputs(foundation, "cpu"):
            if batch["input_ids"].shape[1] < 641:
                continue
            ids, mask = batch["input_ids"], batch["attention_mask"]
            paths = check_paths(model, ids, mask, atol=1e-10, rtol=1e-10)
            model.eval()
            reference = model(ids, mask)[0]
            model.train()
            actual = model.head(model.training_features(ids, mask))
            policies = {
                "training_features": distribution_errors(actual, reference, mask)
            }
            del actual
            model.eval()
            cached = model(ids, mask, return_state=True)[0]
            policies["cached_full"] = distribution_errors(cached, reference, mask)
            del cached
            state, parts = None, []
            for offset in range(ids.shape[1]):
                logits, _, state = model(
                    ids[:, offset : offset + 1],
                    mask[:, offset : offset + 1],
                    state=state,
                    return_state=True,
                )
                parts.append(logits)
            policies["token_step"] = distribution_errors(
                torch.cat(parts, 1), reference, mask
            )
            del parts, state, reference
            maximum = max(c["max_abs_error"] for c in paths["checks"].values())
            passed = (
                paths["passed"]
                and maximum <= 1e-10
                and all(
                    v["argmax_mismatches"] == 0 and v["max_decode_policy_L1"] <= 1e-4
                    for v in policies.values()
                )
            )
            cases.append(
                {
                    "split": split,
                    "indices": indices,
                    "time": ids.shape[1],
                    "paths": paths,
                    "production_policy": policies,
                    "passed": passed,
                }
            )
    unchanged = before == weights_sha256(model)
    return {
        "cases": cases,
        "backend": inference.BACKEND,
        "unchanged_weights": unchanged,
        "passed": bool(cases) and unchanged and all(c["passed"] for c in cases),
    }


def evaluate(plan_path, recipe_path, checkpoint_root, output):
    plan, foundation = load_plan(plan_path)
    recipe = read_json(recipe_path)
    if (
        signature({k: v for k, v in recipe.items() if k != "recipe_id"})
        != recipe["recipe_id"]
        or sha256(recipe_path) != plan["config"]["writing_recipe_sha256"]
    ):
        raise ValueError("Writing panel changed after declaration")
    if (
        recipe["evaluation_source_sha256"] != source_sha256(__file__)
        or recipe["inference_source_sha256"] != source_sha256(inference.__file__)
        or recipe["distribution_check_source_sha256"]
        != source_sha256("scripts/diagnose_q3a_fp64_inference.py")
        or any(
            source_sha256("src/mim_llm/q3a_subword/" + name) != digest
            for name, digest in recipe["other_evaluation_sources"].items()
        )
    ):
        raise ValueError("Evaluation source changed")
    out = Path(output)
    if out.exists():
        raise FileExistsError(out)
    out.mkdir(parents=True)
    tokenizer = FrozenTokenizer(foundation["tokenizer"], foundation["tokenizer_spec"])
    datasets = {
        task: TokenDataset(plan["data_dir"], "validation", task)
        for task in ("lm", "sft")
    }
    source_rows = {
        task: read_rows(Path(plan["data_dir"]) / f"validation-{task}.sources.jsonl")
        for task in datasets
    }
    results, samples = {}, []
    with (out / "samples.jsonl").open("x", encoding="utf-8", newline="\n") as handle:
        for run in plan["runs"]:
            path = Path(checkpoint_root) / run["id"] / "final.pt"
            digest = sha256(path)
            saved = torch.load(path, map_location="cpu", weights_only=True)
            if (
                not saved["complete"]
                or saved["identity"]["plan_id"] != plan["plan_id"]
                or saved["identity"]["run"] != run
                or saved["stats"]["targets"] != plan["config"]["targets_per_arm"]
                or {k: v["targets"] for k, v in saved["stats"]["tasks"].items()}
                != quotas(run, plan["config"])
            ):
                raise ValueError(
                    "Recovery checkpoint not complete under exact declared target quotas"
                )
            model = (
                build_foundation(
                    FoundationConfig(**plan["models"][run["kind"]]["config"]),
                    seed=run["seed"],
                )
                .double()
                .cpu()
            )
            model.load_state_dict(saved["model"], strict=True)
            del saved
            started = time.perf_counter()
            proof = numerical_proof(model, foundation)
            write_json(out / (run["id"] + "-numerical.json"), proof)
            if not proof["passed"]:
                raise RuntimeError(
                    "Numerical failure; preserve proof and stop evaluation"
                )
            language = {}
            with inference.canonical_backend(), torch.inference_mode():
                for task, data in datasets.items():
                    language[task] = summarize_language(
                        model,
                        (
                            (source_rows[task][i]["source_id"], data[i])
                            for i in range(len(data))
                        ),
                        pad_id=tokenizer.pad_id,
                        context=plan["config"]["context"],
                        batch_size=4,
                        device="cpu",
                        draws=2000,
                    )
                write_json(out / (run["id"] + "-language.json"), language)
                for number, prompt in enumerate(recipe["prompts"]):
                    sample = inference.generate(
                        model,
                        tokenizer,
                        prompt["prompt"],
                        **recipe["decoding"],
                        device="cpu",
                    )
                    row = {
                        **prompt,
                        **sample,
                        "run": run,
                        "run_id": run["id"],
                        "checkpoint_sha256": digest,
                        "plan_id": plan["plan_id"],
                        "recipe_id": recipe["recipe_id"],
                        "actual_parameters": sum(p.numel() for p in model.parameters()),
                        "human_label": None,
                    }
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
                    handle.flush()
                    samples.append(row)
                    print(
                        json.dumps(
                            {
                                "run": run["id"],
                                "generated_prompt": number + 1,
                                "of": 17,
                                "tokens": len(sample["token_ids"]),
                            }
                        ),
                        flush=True,
                    )
            if sha256(path) != digest:
                raise ValueError("Checkpoint bytes changed during read-only evaluation")
            results[run["id"]] = {
                "checkpoint_sha256": digest,
                "numerical_passed": True,
                "actual_parameters": sum(p.numel() for p in model.parameters()),
                "language": {
                    task: {k: v for k, v in result.items() if k != "per_source"}
                    for task, result in language.items()
                },
                "evaluation_seconds": time.perf_counter() - started,
                "human_writing_pass": None,
            }
            del model
            print(
                json.dumps(
                    {
                        "finished_run": run["id"],
                        "LM_validation_PPL": results[run["id"]]["language"]["lm"][
                            "perplexity"
                        ],
                    }
                ),
                flush=True,
            )
    if len(samples) != 68:
        raise ValueError("Incomplete four-run fixed writing panel")
    shuffled = list(samples)
    random.Random(20261205).shuffle(shuffled)
    packet, keys, labels = [], [], []
    for number, sample in enumerate(shuffled):
        item = f"item-{number:04d}"
        packet.append(
            {
                "item_id": item,
                "prompt": sample["prompt"],
                "continuation": sample["continuation"],
            }
        )
        keys.append({"item_id": item, **sample})
        labels.append({field: item if field == "item_id" else "" for field in FIELDS})
    for name, rows in (("packet.jsonl", packet), ("PRIVATE-key.jsonl", keys)):
        with (out / name).open("x", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    (out / "reader-packet.md").write_text(reader_markdown(packet), encoding="utf-8")
    with (out / "reader-author.csv").open(
        "x", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(labels)
    result = {
        "utc": datetime.now(UTC).isoformat(),
        "complete": True,
        "plan_id": plan["plan_id"],
        "recipe_id": recipe["recipe_id"],
        "samples": 68,
        "by_run": results,
        "samples_sha256": sha256(out / "samples.jsonl"),
        "human_labels": 0,
        "primary_test_access": False,
        "optimizer_updates": 0,
        "main_study_expansion_authorized": False,
        "thresholds_changed": False,
    }
    write_json(out / "completed.json", result)
    return {"samples": 68, "human_labels": 0, "by_run": results}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    for name in ("foundation", "data", "old-manifest", "output"):
        prep.add_argument("--" + name, required=True)
    run = commands.add_parser("evaluate")
    for name in ("plan", "recipe", "checkpoint-root", "output"):
        run.add_argument("--" + name, required=True)
    a = p.parse_args()
    value = (
        prepare(a.foundation, a.data, a.old_manifest, a.output)
        if a.command == "prepare"
        else evaluate(a.plan, a.recipe, a.checkpoint_root, a.output)
    )
    print(json.dumps(value, indent=2), flush=True)


if __name__ == "__main__":
    main()
