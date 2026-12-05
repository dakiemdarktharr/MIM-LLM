"""One bounded recovery driver; persistent checkpoints and a three-slot ledger."""

import argparse
import json
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import torch
from run_q3a_colab import sync_run_files, verified_copy

from mim_llm.q3a.io import read_json, sha256, write_json
from mim_llm.q3a_recovery import execute, load_plan


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", required=True)
    p.add_argument("--drive", required=True)
    p.add_argument("--wall-seconds", type=int, default=1100)
    p.add_argument("--ui-cu-before", type=float, required=True)
    p.add_argument("--ui-cu-rate", type=float, required=True)
    p.add_argument("--allocated-unix", type=float, required=True)
    a = p.parse_args()
    plan, _ = load_plan(a.plan)
    caps = plan["config"]["resource_cap"]
    if not torch.cuda.is_available() or torch.cuda.get_device_name() not in {
        "Tesla T4",
        "NVIDIA L4",
    }:
        raise RuntimeError("This bounded plan requires an authorized T4 or L4")
    drive = Path(a.drive).resolve()
    mount = Path("/content/drive/MyDrive").resolve()
    if not mount.is_dir() or not drive.is_relative_to(mount):
        raise ValueError("Reuse and verify the authorized project Drive mount")
    if not 1 <= a.wall_seconds <= caps["seconds_per_invocation"]:
        raise ValueError("Driver cap exceeds declared bounds")
    if (
        a.ui_cu_before < caps["minimum_available_cu"]
        or not 0 < a.ui_cu_rate <= caps["maximum_observed_cu_per_hour"]
    ):
        raise ValueError("Observed Colab resources outside declared caps")
    drive.mkdir(parents=True, exist_ok=True)
    local = Path("artifacts/q3a-recovery-20261205/runs")
    local.mkdir(parents=True, exist_ok=True)
    ledger_path = drive / "recovery-budget.json"
    ledger = (
        read_json(ledger_path)
        if ledger_path.exists()
        else {
            "plan_id": plan["plan_id"],
            "anchor_CU": a.ui_cu_before,
            "created_unix": a.allocated_unix,
            "invocations": [],
        }
    )
    if (
        ledger["plan_id"] != plan["plan_id"]
        or len(ledger["invocations"]) >= caps["maximum_invocations"]
    ):
        raise ValueError("Wrong or exhausted recovery ledger")
    if (
        ledger["anchor_CU"] - a.ui_cu_before >= caps["maximum_observed_balance_drop"]
        or time.time() - ledger["created_unix"] >= caps["maximum_session_wall_seconds"]
    ):
        raise RuntimeError("Recovery CU or whole-session cap exhausted")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    invocation = {
        "stamp": stamp,
        "ui_CU_before": a.ui_cu_before,
        "ui_CU_rate": a.ui_cu_rate,
        "soft_seconds": a.wall_seconds,
        "complete": False,
    }
    ledger["invocations"].append(invocation)
    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    log_path = drive / "sessions" / (stamp + "-recovery-driver.jsonl")
    log_path.parent.mkdir(exist_ok=True)

    def event(**values):
        value = {"utc": datetime.now(UTC).isoformat(), **values}
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(value, allow_nan=False) + "\n")
        print(json.dumps(value), flush=True)

    start = time.perf_counter()
    verified_copy(a.plan, drive / "inputs/plan.json")
    verified_copy("configs/training_permission.json", drive / "inputs/permission.json")
    results = {}
    try:
        for run in plan["runs"]:
            folder = local / run["id"]
            remote = drive / "runs" / run["id"]
            if not (folder / "latest.pt").exists() and (remote / "latest.pt").exists():
                folder.mkdir(parents=True, exist_ok=True)
                for path in remote.iterdir():
                    if (
                        path.is_file()
                        and path.suffix in {".pt", ".json", ".jsonl"}
                        and path.name != "previous.pt"
                    ):
                        verified_copy(path, folder / path.name)
            if not (folder / "latest.pt").exists():
                execute(
                    a.plan,
                    run["id"],
                    local,
                    seconds_limit=1,
                    max_updates=0,
                    device="cuda",
                )
                initialized = torch.load(
                    folder / "latest.pt", map_location="cpu", weights_only=True
                )
                parent = torch.load(
                    plan["parents"][run["kind"]]["path"],
                    map_location="cpu",
                    weights_only=True,
                )
                if initialized["stats"]["targets"] != 0 or any(
                    not torch.equal(tensor, parent["model"][name])
                    for name, tensor in initialized["model"].items()
                ):
                    raise RuntimeError(
                        "Initial fork differs from declared shared LM parent"
                    )
                del initialized, parent
                hashes = sync_run_files(folder, remote)
                if "initial.pt" not in hashes or "latest.pt" not in hashes:
                    raise RuntimeError("Initial Drive checkpoint not verified")
                event(
                    type="initial_checkpoint_verified_before_optimizer",
                    run=run["id"],
                    sha256=hashes,
                    initial_weights_equal_declared_parent=True,
                )
        while True:
            remaining = min(
                a.wall_seconds - (time.perf_counter() - start),
                caps["maximum_session_wall_seconds"]
                - (time.time() - ledger["created_unix"]),
            )
            if remaining < 90:
                break
            unfinished = []
            for run in plan["runs"]:
                saved = torch.load(
                    local / run["id"] / "latest.pt",
                    map_location="cpu",
                    weights_only=True,
                )
                if not saved["complete"]:
                    unfinished.append((saved["stats"]["targets"], run))
                del saved
            if not unfinished:
                break
            _, run = min(unfinished, key=lambda item: item[0])
            seconds = min(120, remaining - 60)
            event(type="chunk_start", run=run["id"], soft_seconds=seconds)
            result = execute(
                a.plan,
                run["id"],
                local,
                seconds_limit=seconds,
                resume=True,
                device="cuda",
            )
            results[run["id"]] = result
            hashes = sync_run_files(local / run["id"], drive / "runs" / run["id"])
            event(type="chunk_complete_Drive_verified", **result, Drive_sha256=hashes)
        invocation["complete"] = True
    finally:
        invocation["elapsed_seconds"] = time.perf_counter() - start
        ledger_path.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
        # Export everything committed, including initial/final/previous checkpoint evidence.
        members = {}
        for path in sorted(local.rglob("*")):
            if path.is_file() and path.suffix in {".pt", ".json", ".jsonl"}:
                members["runs/" + path.relative_to(local).as_posix()] = path
        members["plan.json"] = Path(a.plan)
        members["permission.json"] = Path("configs/training_permission.json")
        manifest = {
            name: {"bytes": path.stat().st_size, "sha256": sha256(path)}
            for name, path in members.items()
        }
        archive = local.parent / (stamp + "-recovery.zip")
        with zipfile.ZipFile(
            archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1
        ) as handle:
            for name, path in members.items():
                handle.write(path, name)
            handle.writestr("EXPORT-MANIFEST.json", json.dumps(manifest, indent=2))
        exports = drive / "exports"
        exports.mkdir(exist_ok=True)
        digest = verified_copy(archive, exports / archive.name)
        pieces = []
        with archive.open("rb") as handle:
            number = 0
            while data := handle.read(100 * 1024 * 1024):
                piece = archive.with_name(archive.name + f".part{number:03d}")
                piece.write_bytes(data)
                verified_copy(piece, exports / piece.name)
                pieces.append(
                    {"name": piece.name, "bytes": len(data), "sha256": sha256(piece)}
                )
                number += 1
        parts = {
            "archive": archive.name,
            "archive_bytes": archive.stat().st_size,
            "archive_sha256": digest,
            "pieces": pieces,
        }
        parts_path = exports / (archive.name + ".parts.json")
        write_json(parts_path, parts)
        event(type="export_verified", **parts)
    event(
        type="driver_end",
        driver_elapsed_seconds=time.perf_counter() - start,
        current_results=results,
    )


if __name__ == "__main__":
    main()
