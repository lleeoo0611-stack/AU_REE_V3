"""Continue a pinned floating-point Tesseract English model on verified line images."""

import argparse
from contextlib import ExitStack
from decimal import Decimal
from importlib.metadata import version
from os import environ
from pathlib import Path
from random import Random
import re
from subprocess import run
from sys import executable, version as python_version
from tempfile import TemporaryDirectory
from time import perf_counter

from .ocr_model_benchmark import (
    DEFAULT_PROFILE, HASH, LineAssets, json_bytes, load_corpora, load_profile, model_path,
    sha_file, tool_fingerprint,
)
from .sources import ContentStore

TOOL_NAMES = ("tesseract", "combine_tessdata", "lstmtraining")


def _check_file(path, digest, title):
    if not path or not digest:
        raise FileNotFoundError(f"Exact offline {title} bytes or SHA pin unavailable")
    if not HASH.fullmatch(digest) or sha_file(path) != digest:
        raise ValueError(f"The {title} SHA-256 differs from the training plan")


def training_order(pairs, seed):
    """Use a seeded order of training lines without using either holdout in training."""
    ordered = sorted((p for p in pairs if p["partition"] == "train"),
                     key=lambda p: (p["source_sha256"], p["physical_page"], p["bbox"]))
    Random(seed).shuffle(ordered)
    return ordered


def _command(arguments, cwd):
    result = run(arguments, cwd=cwd, capture_output=True, timeout=3600)
    if result.returncode:
        raise RuntimeError(f"{arguments[0]} exited {result.returncode}: {result.stderr.decode(errors='replace')}")
    return result


def _write_sample(pair, assets, number, work, helper, training_config, model, dpi):
    image = work / f"line-{number:06d}.png"
    image.write_bytes(assets.read(pair["image_sha256"]))
    text = assets.read(pair["text_sha256"]).decode("utf-8").strip()
    if not text or len(text.splitlines()) != 1:
        raise ValueError("Training ground truth must be one nonempty literal line")
    label = image.with_suffix(".gt.txt")
    label.write_text(text + "\n", encoding="utf-8")
    output = _command([executable, helper, "-i", image, "-t", label], work)
    image.with_suffix(".box").write_bytes(output.stdout)
    stem = image.with_suffix("")
    _command(["tesseract", image, stem, "--tessdata-dir", model.parent, "-l", "eng",
              "--psm", "13", "--dpi", str(dpi), training_config], work)
    sample = stem.with_suffix(".lstmf")
    if not sample.stat().st_size:
        raise ValueError("Official tesstrain produced an empty example")
    return sample


def _run_training(work, assets, order, best, helper, training_config, profile):
    preparation_started = perf_counter()
    models = work / "models"
    models.mkdir()
    original = models / "eng.traineddata"
    original.write_bytes(best.read_bytes())
    if sha_file(original) != profile["models"]["stock_best"]["sha256"]:
        raise ValueError("Starting model changed while staging")
    start = work / "starting.lstm"
    _command(["combine_tessdata", "-e", original, start], work)
    samples = [_write_sample(pair, assets, index, work, helper, training_config, original, profile["dpi"])
               for index, pair in enumerate(order)]
    list_file = work / "train.list"
    list_file.write_text("".join(sample.name + "\n" for sample in samples), encoding="utf-8")
    training = profile["training"]
    training_started = perf_counter()
    logs = _command(["lstmtraining", "--continue_from", start.name, "--traineddata", original,
                     "--train_listfile", list_file.name, "--model_output", "eng",
                     "--sequential_training", "--max_iterations", str(training["iterations"]),
                     "--target_error_rate", "0", "--learning_rate", training["learning_rate"]], work)
    model = work / "tuned.traineddata"
    _command(["lstmtraining", "--stop_training", "--continue_from", "eng_checkpoint",
              "--traineddata", original, "--model_output", model.name], work)
    timing = {"lstmf_seconds": training_started - preparation_started,
              "training_seconds": perf_counter() - training_started}
    return model, samples, logs.stderr, timing


def _plan(profile, pairs, local):
    plan = profile["training"]
    best = model_path(profile, "stock_best", local.stock_best)
    if best is None:
        raise FileNotFoundError("Exact upstream tessdata_best English model unavailable offline")
    if not re.fullmatch(r"[a-f0-9]{40}", plan["tesstrain_revision"] or ""):
        raise ValueError("Pin the full official tesstrain revision")
    _check_file(local.tesstrain_helper, plan["tesstrain_line_box_sha256"], "official tesstrain line box helper")
    _check_file(local.training_config, plan["lstm_training_config_sha256"], "Tesseract lstm.train config")
    tools = {name: tool_fingerprint(name) for name in TOOL_NAMES}
    if {name: spec["binary_sha256"] for name, spec in tools.items()} != plan["tool_binary_sha256"]:
        raise ValueError("Training executable SHA pins differ from the local environment")
    if (type(plan["iterations"]) is not int or plan["iterations"] < 1
            or not 0 < Decimal(plan["learning_rate"]) < 1
            or type(plan["sample_order_seed"]) is not int):
        raise ValueError("Invalid training settings")
    order = training_order(pairs, plan["sample_order_seed"])
    if not order:
        raise ValueError("No independently verified training lines")
    return best, tools, order


def _arguments():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    cli.add_argument("--corpus", type=Path, action="append", required=True)
    cli.add_argument("--input-cas", type=Path, action="append", required=True)
    cli.add_argument("--output-cas", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--stock-best", type=Path)
    cli.add_argument("--tesstrain-helper", type=Path)
    cli.add_argument("--training-config", type=Path)
    cli.add_argument("--expected-model-sha256")
    cli.add_argument("--phase-timing", type=Path, help="Write wall-clock measurements outside the replay receipt")
    return cli.parse_args()


def main():
    args = _arguments()
    profile, profile_sha = load_profile(args.profile)
    pairs, inputs = load_corpora(args.corpus)
    results = ContentStore(args.output_cas)
    results.put(args.profile.read_bytes())
    for manifest in args.corpus:
        results.put(manifest.read_bytes())
    environ.update(OMP_THREAD_LIMIT="1", PYTHONHASHSEED="0")
    try:
        best, tools, order = _plan(profile, pairs, args)
    except FileNotFoundError as error:
        _write_receipt(args.out, results, {"schema": "ocr-lstm-training-receipt-v1", "status": "BLOCKED",
                                            "detail": str(error), "traineddata_sha256": None,
                                            "profile_sha256": profile_sha, "training_corpora": inputs})
        return
    helper, config = args.tesstrain_helper.resolve(), args.training_config.resolve()
    with ExitStack() as stack:
        work = Path(stack.enter_context(TemporaryDirectory(dir=args.output_cas)))
        assets = LineAssets(stack, args.input_cas)
        model, samples, training_log, timing = _run_training(work, assets, order, best, helper, config, profile)
        model_sha = results.put(model.read_bytes())
        if args.expected_model_sha256 and model_sha != args.expected_model_sha256:
            raise ValueError("Rebuilt traineddata differs from the expected model SHA-256")
        receipt = {"schema": "ocr-lstm-training-receipt-v1", "status": "PASS", "traineddata_sha256": model_sha,
                   "starting_model_sha256": results.put(best.read_bytes()), "profile_sha256": profile_sha,
                   "trainer_module_sha256": results.put(Path(__file__).read_bytes()), "training_corpora": inputs,
                   "training_samples": [{"image_sha256": pair["image_sha256"], "text_sha256": pair["text_sha256"],
                                         "lstmf_sha256": results.put(sample.read_bytes())}
                                        for pair, sample in zip(order, samples, strict=True)],
                   "official_tesstrain_helper_sha256": results.put(helper.read_bytes()),
                   "training_config_sha256": results.put(config.read_bytes()),
                   "training_log_sha256": results.put(training_log),
                   "settings": profile["training"], "tools": tools,
                   "helper_environment": {"python_version": python_version, "python_sha256": sha_file(executable),
                                          "pillow": version("Pillow")}}
    _write_receipt(args.out, results, receipt)
    if args.phase_timing:
        args.phase_timing.write_bytes(json_bytes(timing))


def _write_receipt(out, results, receipt):
    payload = json_bytes(receipt)
    digest = results.put(payload)
    out.write_bytes(payload)
    print(digest)


if __name__ == "__main__":
    main()
