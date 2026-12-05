"""Authorized synthetic optimizer/resume checks; not scientific training results."""
# ruff: noqa: F811 -- pytest resolves the imported static-tokenizer fixture.

import json

import pytest
import torch
from test_foundation import codec, corpus_fixture  # noqa: F401

from mim_llm import training_gate
from mim_llm.foundation.corpus import encode_corpus
from mim_llm.foundation.plan import make_plan
from mim_llm.foundation.runner import execute as execute_foundation
from mim_llm.q3a.io import read_rows
from mim_llm.q3a_recovery import create_plan, execute, quotas


@pytest.mark.training
@pytest.mark.parametrize(
    "kind,arm",
    [
        ("mingru", "sft_only"),
        ("mingru", "lm_replay"),
        ("transformer", "sft_only"),
        ("transformer", "lm_replay"),
    ],
    ids=[
        "mingru-sft_only",
        "mingru-lm_replay",
        "transformer-sft_only",
        "transformer-lm_replay",
    ],
)
def test_target_balance_and_exact_resume(codec, tmp_path, monkeypatch, kind, arm):
    torch.set_num_threads(2)
    raw = tmp_path / "corpus.jsonl"
    text = "Lan had a key. Mai kept it safe. The door was red. Huy went back home. They all felt happy."
    corpus_fixture(
        raw,
        [
            {"source_id": split, "split": split, "text": text}
            for split in ("train", "validation", "test")
        ],
    )
    encoded = tmp_path / "encoded"
    encode_corpus(raw, encoded, codec, context=256)
    config = {
        "context": 256,
        "pad_id": codec.pad_id,
        "batch_size": 1,
        "grad_clip": 1.0,
        "weight_decay": 0.1,
        "checkpoint_every_updates": 1,
        "stages": [
            {
                "name": name,
                "targets": n,
                "warmup_targets": 1,
                "learning_rate": 0.01,
                "minimum_lr": 0.001,
            }
            for name, n in (("lm", 130), ("sft", 50))
        ],
        "models": {
            kind: {
                "vocab_size": codec.vocab_size,
                "embedding_width": 8,
                "width": 10 if kind == "mingru" else 8,
                "layers": 2,
                "heads": 2,
            }
        },
    }
    foundation_path = tmp_path / "foundation.json"
    foundation = make_plan(config, encoded, codec.path, foundation_path)
    foundation_run = f"foundation-{kind}-s0"
    permission = tmp_path / "synthetic-test-only-permission.json"
    policy = {
        "model_training_authorized": True,
        "authorized_plan_ids": [foundation["plan_id"]],
        "authorized_run_ids": [foundation_run],
    }
    permission.write_text(json.dumps(policy))
    monkeypatch.setattr(training_gate, "POLICY", permission)
    execute_foundation(
        foundation_path,
        foundation_run,
        tmp_path / "parents",
        seconds_limit=60,
        device="cpu",
    )
    parent = tmp_path / "parents" / foundation_run / "lm-final.pt"
    recovery_config = {
        "context": 256,
        "pad_id": codec.pad_id,
        "batch_size": 1,
        "grad_clip": 1.0,
        "targets_per_arm": 160,
        "warmup_targets": 1,
        "learning_rate": 0.01,
        "minimum_lr": 0.001,
        "validation_every_updates": 2,
        "checkpoint_every_updates": 1,
    }
    plan_path = tmp_path / "recovery-plan.json"
    plan = create_plan(
        foundation_path, encoded, {kind: parent}, recovery_config, plan_path
    )
    run_id = f"recovery-{kind}-{arm}-s0"
    policy["authorized_plan_ids"].append(plan["plan_id"])
    policy["authorized_run_ids"] += [run["id"] for run in plan["runs"]]
    permission.write_text(json.dumps(policy))
    execute(
        plan_path,
        run_id,
        tmp_path / "full",
        seconds_limit=60,
        max_updates=0,
        device="cpu",
    )
    zero = torch.load(tmp_path / "full" / run_id / "latest.pt", weights_only=True)
    original = torch.load(parent, weights_only=True)
    for name, tensor in zero["model"].items():
        torch.testing.assert_close(tensor, original["model"][name], atol=0, rtol=0)
    assert zero["stats"]["targets"] == zero["stats"]["updates"] == 0
    full = execute(
        plan_path,
        run_id,
        tmp_path / "full",
        seconds_limit=60,
        resume=True,
        device="cpu",
    )
    execute(
        plan_path,
        run_id,
        tmp_path / "split",
        seconds_limit=60,
        max_updates=1,
        device="cpu",
    )
    resumed = execute(
        plan_path,
        run_id,
        tmp_path / "split",
        seconds_limit=60,
        resume=True,
        device="cpu",
    )
    assert full["complete"] and resumed["complete"]
    assert full["stats"]["targets"] == resumed["stats"]["targets"] == 160
    expected = quotas({"arm": arm}, recovery_config)
    assert {
        task: info["targets"] for task, info in full["stats"]["tasks"].items()
    } == expected
    assert full["stats"]["tasks"] == resumed["stats"]["tasks"]
    left = torch.load(tmp_path / "full" / run_id / "final.pt", weights_only=True)
    right = torch.load(tmp_path / "split" / run_id / "final.pt", weights_only=True)
    for name, tensor in left["model"].items():
        torch.testing.assert_close(tensor, right["model"][name], atol=0, rtol=0)
    for key in ("targets", "updates", "input_tokens"):
        assert left["stats"][key] == right["stats"][key]
    rows = read_rows(tmp_path / "split" / run_id / "metrics.jsonl")
    assert sum(row["batch_targets"] for row in rows) == 160
    for task, n in expected.items():
        assert sum(row["batch_targets"] for row in rows if row["task"] == task) == n
    saved_permission = permission.read_text()
    policy["authorized_plan_ids"] = []
    permission.write_text(json.dumps(policy))
    with pytest.raises(training_gate.TrainingNotAuthorized):
        execute(plan_path, run_id, tmp_path / "denied", seconds_limit=1, device="cpu")
    assert not (tmp_path / "denied").exists()
    permission.write_text(saved_permission)
