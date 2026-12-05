"""Bounded Q3-A recovery: paired SFT-only versus target-balanced LM replay.

Lives outside the immutable foundation implementation. Existing failed parents,
thresholds and primary-test guards are never rewritten by this experiment.
"""

import math
import platform
import time
from datetime import UTC, datetime
from pathlib import Path

import torch

from .foundation.corpus import TokenDataset
from .foundation.modeling import FoundationConfig, build_foundation
from .foundation.objectives import make_batch, selected_ce
from .foundation.plan import load_plan as load_foundation
from .foundation.runner import append, optimizer_for, order, rate, reconcile_log, save
from .q3a.io import read_json, sha256, signature, source_sha256, write_json
from .training_gate import require_training_permission


def implementation_fingerprints():
    root = Path(__file__).resolve().parents[2]
    paths = ["src/mim_llm/q3a_recovery.py", "scripts/run_q3a_recovery.py"]
    return {name: source_sha256(root / name) for name in paths}


def validate_parent(value, foundation, kind):
    run = next(r for r in foundation["runs"] if r["kind"] == kind and r["seed"] == 0)
    budget = foundation["config"]["stages"][0]["targets"]
    if (
        value.get("identity", {}).get("plan_id") != foundation["plan_id"]
        or value["identity"].get("run") != run
        or value.get("complete") is not False
        or value["stats"]["stage"] != 0
        or value["stats"]["stage_targets"] != budget
        or value["stats"]["targets"] != budget
        or any(
            v.is_floating_point() and v.dtype != torch.float32
            for v in value["model"].values()
        )
    ):
        raise ValueError(
            "Require the exact saved FP32 LM boundary; never pick an arbitrary earlier checkpoint"
        )


def create_plan(foundation_path, data_dir, parents, config, output):
    foundation = load_foundation(foundation_path)
    manifest = read_json(Path(data_dir) / "manifest.json")
    if (
        not manifest["complete"]
        or manifest["test_tokenized"]
        or manifest["tokenizer_spec"] != foundation["tokenizer_spec"]
    ):
        raise ValueError("Recovery data/tokenizer mismatch")
    if (
        config["targets_per_arm"] % 2
        or config["targets_per_arm"] <= config["warmup_targets"]
    ):
        raise ValueError("Need a positive even target budget above warmup")
    if set(parents) != set(foundation["models"]):
        raise ValueError("Need a genuine common LM parent for each backbone")
    saved_parents = {}
    for kind, path in parents.items():
        value = torch.load(path, map_location="cpu", weights_only=True)
        validate_parent(value, foundation, kind)
        saved_parents[kind] = {"path": Path(path).as_posix(), "sha256": sha256(path)}
    plan = {
        "purpose": "single bounded engineering recovery pair, not the primary 24-run study",
        "foundation_plan": Path(foundation_path).as_posix(),
        "foundation_plan_sha256": sha256(foundation_path),
        "foundation_plan_id": foundation["plan_id"],
        "data_dir": Path(data_dir).as_posix(),
        "data_manifest_sha256": sha256(Path(data_dir) / "manifest.json"),
        "data_id": manifest.get("data_id"),
        "parents": saved_parents,
        "models": foundation["models"],
        "config": config,
        "runs": [
            {"id": f"recovery-{kind}-{arm}-s0", "kind": kind, "arm": arm, "seed": 0}
            for kind in foundation["models"]
            for arm in ("sft_only", "lm_replay")
        ],
        "implementation_fingerprints": implementation_fingerprints(),
        "test_locked": True,
        "primary_expansion_authorized": False,
    }
    plan["plan_id"] = signature(plan)
    write_json(output, plan)
    return plan


def load_plan(path):
    plan = read_json(path)
    if signature({k: v for k, v in plan.items() if k != "plan_id"}) != plan["plan_id"]:
        raise ValueError("Recovery plan changed")
    if implementation_fingerprints() != plan["implementation_fingerprints"]:
        raise ValueError("Recovery implementation changed")
    if sha256(plan["foundation_plan"]) != plan["foundation_plan_sha256"]:
        raise ValueError("Foundation plan file changed")
    foundation = load_foundation(plan["foundation_plan"])
    if (
        foundation["plan_id"] != plan["foundation_plan_id"]
        or foundation["models"] != plan["models"]
    ):
        raise ValueError("Foundation/model configuration changed")
    if sha256(Path(plan["data_dir"]) / "manifest.json") != plan["data_manifest_sha256"]:
        raise ValueError("Recovery data manifest changed")
    for parent in plan["parents"].values():
        if sha256(parent["path"]) != parent["sha256"]:
            raise ValueError("LM parent bytes changed")
    return plan, foundation


def quotas(run, config):
    total = config["targets_per_arm"]
    return (
        {"sft": total}
        if run["arm"] == "sft_only"
        else {"sft": total // 2, "lm": total // 2}
    )


@torch.inference_mode()
def validation(model, datasets, config, device):
    model.eval()
    result = {}
    for task, data in datasets.items():
        total, count = 0.0, 0
        for offset in range(0, len(data), config["batch_size"]):
            batch = make_batch(
                [
                    data[i]
                    for i in range(
                        offset, min(offset + config["batch_size"], len(data))
                    )
                ],
                pad_id=config["pad_id"],
                context=config["context"],
                device=device,
            )
            loss, n = selected_ce(model, batch)
            total += float(loss) * n
            count += n
        result[task] = {
            "ce": total / count,
            "perplexity": math.exp(min(total / count, 80)),
            "targets": count,
        }
    return result


def execute(
    plan_path,
    run_id,
    root,
    *,
    seconds_limit,
    device="cuda",
    resume=False,
    max_updates=None,
):
    require_training_permission("model", run_id)
    plan, foundation = load_plan(plan_path)
    require_training_permission("model", run_id, plan_id=plan["plan_id"])
    if seconds_limit <= 0:
        raise ValueError("Positive soft execution cap required")
    run = next(r for r in plan["runs"] if r["id"] == run_id)
    config = plan["config"]
    limits = quotas(run, config)
    torch.set_num_threads(2)
    torch.manual_seed(run["seed"])
    if device.startswith("cuda"):
        if not torch.cuda.is_available():
            raise ValueError("Requested GPU unavailable")
        torch.cuda.manual_seed_all(run["seed"])
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        torch.cuda.reset_peak_memory_stats()
    parent = plan["parents"][run["kind"]]
    saved = torch.load(parent["path"], map_location="cpu", weights_only=True)
    validate_parent(saved, foundation, run["kind"])
    model = build_foundation(
        FoundationConfig(**plan["models"][run["kind"]]["config"]), seed=run["seed"]
    ).to(device)
    model.load_state_dict(saved["model"], strict=True)
    del saved
    if (
        sum(p.numel() for p in model.parameters())
        != plan["models"][run["kind"]]["actual_parameters"]
    ):
        raise ValueError("Parameter count mismatch")
    optimizer = optimizer_for(model, foundation["config"])
    folder = Path(root) / run_id
    folder.mkdir(parents=True, exist_ok=True)
    identity = {
        "plan_id": plan["plan_id"],
        "run": run,
        "parent_sha256": parent["sha256"],
        "data_manifest_sha256": plan["data_manifest_sha256"],
        "precision": "float32",
        "device_type": torch.device(device).type,
    }
    stats = {
        "targets": 0,
        "input_tokens": 0,
        "updates": 0,
        "train_seconds": 0.0,
        "validation_seconds": 0.0,
        "tasks": {
            task: {
                "targets": 0,
                "epoch": 0,
                "cursor": 0,
                "updates": 0,
                "input_tokens": 0,
            }
            for task in limits
        },
    }
    if resume:
        saved = torch.load(folder / "latest.pt", map_location="cpu", weights_only=True)
        if saved["identity"] != identity:
            raise ValueError("Recovery checkpoint identity mismatch")
        model.load_state_dict(saved["model"], strict=True)
        optimizer.load_state_dict(saved["optimizer"])
        torch.set_rng_state(saved["rng_cpu"])
        if device.startswith("cuda"):
            torch.cuda.set_rng_state_all(saved["rng_cuda"])
        stats = saved["stats"]
        for name in ("metrics.jsonl", "validation.jsonl"):
            reconcile_log(folder / name, stats["updates"])
    elif any(folder.iterdir()):
        raise FileExistsError(folder)

    def checkpoint(name="latest.pt"):
        save(
            folder / name,
            {
                "identity": identity,
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                "stats": stats,
                "rng_cpu": torch.get_rng_state(),
                "rng_cuda": torch.cuda.get_rng_state_all()
                if device.startswith("cuda")
                else None,
                "complete": stats["targets"] == config["targets_per_arm"],
            },
        )

    append(
        folder / "environment.jsonl",
        {
            "utc": datetime.now(UTC).isoformat(),
            "python": platform.python_version(),
            "torch": str(torch.__version__),
            "device": device,
            "gpu": torch.cuda.get_device_name() if device.startswith("cuda") else None,
            "resume": resume,
            "soft_seconds": seconds_limit,
        },
    )
    checkpoint()
    if stats["updates"] == 0 and not (folder / "initial.pt").exists():
        checkpoint("initial.pt")
    if max_updates == 0:
        return {
            "run": run_id,
            "complete": False,
            "stats": stats,
            "checkpoint_sha256": sha256(folder / "latest.pt"),
        }
    data = {task: TokenDataset(plan["data_dir"], "train", task) for task in limits}
    valid = {
        task: TokenDataset(plan["data_dir"], "validation", task)
        for task in ("lm", "sft")
    }
    start, first_update = time.perf_counter(), stats["updates"]
    schedule = {
        "targets": config["targets_per_arm"],
        "warmup_targets": config["warmup_targets"],
        "learning_rate": config["learning_rate"],
        "minimum_lr": config["minimum_lr"],
    }
    while stats["targets"] < config["targets_per_arm"]:
        if time.perf_counter() - start >= seconds_limit or (
            max_updates is not None and stats["updates"] - first_update >= max_updates
        ):
            break
        active = [
            task for task in limits if stats["tasks"][task]["targets"] < limits[task]
        ]
        task = min(
            active,
            key=lambda task: (
                stats["tasks"][task]["targets"] / limits[task],
                task != "sft",
            ),
        )
        progress = stats["tasks"][task]
        remaining = limits[task] - progress["targets"]
        rows, cursor, epoch, available = (
            [],
            progress["cursor"],
            progress["epoch"],
            remaining,
        )
        while len(rows) < config["batch_size"] and available > 0:
            row = data[task][
                order(len(data[task]), run["seed"], int(task == "sft"), epoch)[cursor]
            ]
            rows.append(row)
            available -= sum(x != -100 for x in row["targets"])
            cursor += 1
            if cursor == len(data[task]):
                cursor, epoch = 0, epoch + 1
        batch = make_batch(
            rows,
            pad_id=config["pad_id"],
            context=config["context"],
            device=device,
            remaining=remaining,
        )
        model.train()
        lr = rate(schedule, stats["targets"])
        for group in optimizer.param_groups:
            group["lr"] = lr
        if device.startswith("cuda"):
            torch.cuda.synchronize()
        before = time.perf_counter()
        optimizer.zero_grad(set_to_none=True)
        loss, count = selected_ce(model, batch)
        if not torch.isfinite(loss):
            raise FloatingPointError("Nonfinite recovery objective")
        loss.backward()
        norm = torch.nn.utils.clip_grad_norm_(
            model.parameters(), config["grad_clip"], error_if_nonfinite=True
        )
        optimizer.step()
        if device.startswith("cuda"):
            torch.cuda.synchronize()
        elapsed = time.perf_counter() - before
        tokens = int(batch["attention_mask"].sum())
        progress.update(
            targets=progress["targets"] + count,
            updates=progress["updates"] + 1,
            cursor=cursor,
            epoch=epoch,
            input_tokens=progress["input_tokens"] + tokens,
        )
        stats.update(
            targets=stats["targets"] + count,
            updates=stats["updates"] + 1,
            input_tokens=stats["input_tokens"] + tokens,
            train_seconds=stats["train_seconds"] + elapsed,
        )
        append(
            folder / "metrics.jsonl",
            {
                "utc": datetime.now(UTC).isoformat(),
                "update": stats["updates"],
                "task": task,
                "targets": stats["targets"],
                "task_targets": progress["targets"],
                "batch_targets": count,
                "input_tokens": tokens,
                "ce": float(loss.detach()),
                "learning_rate": lr,
                "grad_norm_before_clip": float(norm),
                "train_seconds": elapsed,
                "epoch": epoch,
                "cursor": cursor,
            },
        )
        if (
            stats["updates"] % config["validation_every_updates"] == 0
            or stats["targets"] == config["targets_per_arm"]
        ):
            before = time.perf_counter()
            values = validation(model, valid, config, device)
            seconds = time.perf_counter() - before
            stats["validation_seconds"] += seconds
            append(
                folder / "validation.jsonl",
                {
                    "utc": datetime.now(UTC).isoformat(),
                    "update": stats["updates"],
                    "targets": stats["targets"],
                    "seconds": seconds,
                    "metrics": values,
                    "precision": "float32",
                    "split": "validation",
                },
            )
        if stats["updates"] % config["checkpoint_every_updates"] == 0:
            checkpoint()
    checkpoint()
    complete = stats["targets"] == config["targets_per_arm"]
    if complete:
        checkpoint("final.pt")
    return {
        "run": run_id,
        "complete": complete,
        "stats": stats,
        "checkpoint_sha256": sha256(folder / "latest.pt"),
        "invocation_seconds": time.perf_counter() - start,
        "peak_allocated_bytes": torch.cuda.max_memory_allocated()
        if device.startswith("cuda")
        else None,
    }
