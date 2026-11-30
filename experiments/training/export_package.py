"""Publish one shared training package from verified, approved case views."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from evidence_format import (CONDITIONS, HEX, MAPPED_FIFO_SOURCES, SAMPLE, SCHEMA, STANDARD_SOURCE,
                             WAVE_VIEWS, check_aligned_trace, checker_input, check_manifest, digest,
                             identity, relative_path, require, waveform_kind)


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def read_view(binding, condition):
    path = Path(binding["path"]).absolute()
    require(path.name == "manifest.json" and not any(p.is_symlink() for p in (path, *path.parents)),
            "Expected the original sealed manifest")
    raw = path.read_bytes()
    require(digest(raw) == binding["sha256"], "Original view manifest digest changed")
    manifest = json.loads(raw)
    require(manifest["condition"] == condition, "View bound to the wrong condition")
    tree = list(path.parent.rglob("*"))
    require(not any(p.is_symlink() for p in tree), "Symbolic link in source view")
    require({p.relative_to(path.parent).as_posix() for p in tree if p.is_file()}
            == {"manifest.json", *manifest["files"]}, "Original view file set changed")
    files = {}
    for name, sha in manifest["files"].items():
        files[name] = (path.parent / relative_path(name)).read_bytes()
        require(digest(files[name]) == sha, "Original evidence digest changed: " + name)
    return manifest, files


def project_checker(checker, schema):
    if schema == STANDARD_SOURCE:
        require(checker["verdict"]["outcome"] == "functional_fail", "Expected a failing standard checker")
        text, widths = checker_input(checker)
        kind = "checker_log"
        sources = {**checker["testbench_source"], **checker["adapter_source"]}
    else:
        require(checker["protocol"] == schema and checker["outcome"] == "functional_fail",
                "Mapped FIFO checker does not describe a functional failure")
        widths = []
        sources = checker["source"]
        if "assertion" in checker:
            assertion = checker["assertion"]
            require(isinstance(assertion, list) and assertion and all(isinstance(s, str) for s in assertion),
                    "Expected recorded cocotb assertion lines")
            kind, text = "assertion", "\n".join(assertion)
        elif "expected_bytes_hex" in checker:
            kind = "payload_mismatch"
            text = f'Frame payload expected {checker["expected_bytes_hex"]}, observed {checker["observed_bytes_hex"]}'
        else:
            kind = "startup_diagnostic"
            text = f'Expected diagnostic: {checker["expected_diagnostic"]}\nObserved diagnostic: {checker["observed_diagnostic"]}'
    observation = {"schema_version": "rtlprobe-training-checker-1", "kind": kind,
                   "outcome": "functional_fail", "text": text, "compared_widths": sorted(widths),
                   "sources": sources}
    checker_input(observation)
    return encoded(observation)


def project_common(common, schema, source_hashes):
    if schema == STANDARD_SOURCE:
        cfg = common["configuration"]
        top, test, rtl = cfg["top"], cfg["test_id"], cfg["rtl"]
    else:
        require(common["protocol"] == schema and common["target"] == "axis_fifo",
                "Unexpected repository in mapped FIFO export")
        cfg = common
        top, test, rtl = "axis_fifo", common["test"], sorted(source_hashes)
    require(set(rtl) == set(source_hashes), "Common configuration disagrees with buggy sources")
    return encoded({"configuration": {"top": top, "test_id": test, "rtl": rtl,
                                      "parameters": cfg["parameters"], "seed": cfg.get("seed")},
                    "hierarchy": common["hierarchy"],
                    "sources": common["sources"] if schema == STANDARD_SOURCE else {}})


def project_aligned_trace(data, kind, schema):
    trace = json.loads(data)
    if kind == "startup" and trace.get("kind") == "initialization":
        require(trace["tick"] == 0, "Malformed initialization capture")
        trace.update(reset=None, windows=[])
    if kind == "timed" and schema in MAPPED_FIFO_SOURCES:
        reset = trace["reset"]
        if set(reset) == {"asserted_tick", "released_tick"}:
            trace["reset"] = {**reset, "status": "observed"}
    check_aligned_trace(trace, kind)
    return encoded(trace)


def project_view(manifest, source_files, binding):
    schema, condition = manifest["schema_version"], manifest["condition"]
    inventory = json.loads(source_files["candidates.json"])
    source_hashes, candidates = inventory["source_hashes"], inventory["candidates"]
    files = dict(source_files)
    if schema == STANDARD_SOURCE:
        require(manifest["ready"] is True and manifest["missing"] == []
                and manifest["source_hashes"] == source_hashes
                and manifest["buggy_snapshot_sha256"] == identity(source_hashes)
                and manifest["candidate_inventory_id"] == inventory["inventory_id"]
                and manifest["candidate_count"] == len(candidates), "Incomplete standard evidence")
        sample = manifest["neutral_id"]
    else:
        require(schema in MAPPED_FIFO_SOURCES
                and set(manifest) == {"schema_version", "condition", "sample_id", "files"},
                "Unsupported saved export format")
        sample = manifest["sample_id"]
        require(set(source_hashes) == {"rtl/axis_fifo.v"}, "Unexpected mapped FIFO source paths")
        for name in source_hashes:
            files["rtl/" + name] = files.pop(name)
    kind = waveform_kind(json.loads(files["raw/windows.json"])) if condition in WAVE_VIEWS else None
    if kind == "startup" and "raw/initialization.vcd" in files:
        require("raw/failure.vcd" not in files, "Ambiguous startup waveform files")
        files["raw/failure.vcd"] = files.pop("raw/initialization.vcd")
    if condition in {"C2", "C4"}:
        path = "waveform/trace.json"
        files[path] = project_aligned_trace(files[path], kind, schema)
    files["common.json"] = project_common(json.loads(files["common.json"]), schema, source_hashes)
    files["checker.json"] = project_checker(json.loads(files["checker.json"]), schema)
    projected = {
        "schema_version": SCHEMA, "neutral_id": sample, "condition": condition,
        "source_hashes": source_hashes, "buggy_snapshot_sha256": identity(source_hashes),
        "candidate_inventory_id": inventory["inventory_id"], "candidate_count": len(candidates),
        "evidence_binding_sha256": binding, "ready": True, "missing": [],
        "waveform_kind": kind, "files": {name: digest(data) for name, data in files.items()},
    }
    check_manifest(projected)
    return projected, files


def write_view(root, manifest, files):
    folder = root / "evidence" / manifest["neutral_id"] / manifest["condition"]
    folder.mkdir(parents=True, exist_ok=False)
    for name, data in {**files, "manifest.json": encoded(manifest)}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {"path": folder.relative_to(root).as_posix(),
            "manifest_sha256": digest((folder / "manifest.json").read_bytes())}


def add_case(root, case):
    views = case["views"]
    require(set(views) == set(CONDITIONS), "Expected all six bound source views")
    bindings = {condition: view["sha256"] for condition, view in views.items()}
    require(all(HEX.fullmatch(h) for h in (*bindings.values(), case["case_manifest_sha256"],
                                          case["export_receipt_sha256"])), "Missing source bindings")
    view_binding = identity(bindings)
    output = {}
    comparison = None
    for condition in CONDITIONS:
        original, payloads = read_view(views[condition], condition)
        manifest, files = project_view(original, payloads, view_binding)
        common = (original["schema_version"], original.get("evidence_binding_sha256"),
                  manifest["neutral_id"], manifest["source_hashes"],
                  *(original["files"][key] for key in ("common.json", "checker.json", "candidates.json")))
        require(comparison is None or comparison == common, "Saved views do not agree on common evidence")
        comparison = common
        output[condition] = write_view(root, manifest, files)
        if condition == "C4":
            model_view, inventory = manifest, json.loads(files["candidates.json"])
    sid = model_view["neutral_id"]
    require(SAMPLE.fullmatch(sid), "Expected a neutral sample identifier")
    location = case["location"]
    path, line = location["path"], location["line_1based"]
    require(type(line) is int and line > 0 and path in model_view["source_hashes"],
            "Invalid approved bug location")
    sha = model_view["source_hashes"][path]
    positive = sorted(c["candidate_id"] for c in inventory["candidates"]
                      if (c["path"], c["line"], c["source_sha256"]) == (path, line, sha))
    require(positive, "Approved location is absent from candidate inventory")
    sample = {"sample_id": sid, "candidate_count": model_view["candidate_count"],
              "candidate_inventory_id": model_view["candidate_inventory_id"],
              "waveform_kind": model_view["waveform_kind"], "conditions": output}
    label = {"sample_id": sid, "candidate_inventory_id": sample["candidate_inventory_id"],
             "locations": [{"path": path, "line_1based": line, "buggy_source_sha256": sha}],
             "positive_candidate_ids": positive, "mapping_status": "mapped"}
    group = {"sample_id": sid, "split": "development_only", "final_test_eligible": False,
             "lineage_group": case["lineage_group"], "design_group": case["design_group"],
             "related_site_group": identity([case["lineage_group"], case["design_group"], path, line])}
    private = {"sample_id": sid, "case_id": case["case_id"], "case_manifest_sha256": case["case_manifest_sha256"],
               "export_receipt_sha256": case["export_receipt_sha256"], "original_manifest_sha256": bindings}
    return sample, label, group, private


def export_package(cases, destination):
    """Validate the complete package with the same loader used by training."""
    from loader import validate_package

    destination = Path(destination).absolute()
    require(not destination.exists() and not destination.is_symlink()
            and not any((p / ".git").exists() or p.is_symlink() for p in destination.parents),
            "Training package must be a new path outside source repositories")
    require(cases and len({case["case_id"] for case in cases}) == len(cases), "Expected unique approved cases")
    for case in cases:
        for binding in case["views"].values():
            original = Path(binding["path"]).resolve().parent
            require(not destination.resolve().is_relative_to(original), "Package would modify a source view")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".training-export-", dir=destination.parent) as scratch:
        root = Path(scratch) / "package"
        root.mkdir(mode=0o700)
        rows = [add_case(root, case) for case in cases]
        for name, items in zip(("metadata/samples.jsonl", "supervision/labels.jsonl",
                                "supervision/groups.jsonl", "provenance/cases.jsonl"), zip(*rows)):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(json.dumps(row, sort_keys=True, allow_nan=False) + "\n" for row in items),
                            encoding="utf-8")
        (root / "integrity.json").write_bytes(encoded({
            "files": {path.relative_to(root).as_posix(): digest(path.read_bytes())
                      for path in root.rglob("*") if path.is_file()},
        }))
        result = validate_package(root)
        # Reserve the name to avoid replacing an existing package.
        destination.mkdir(mode=0o700)
        try:
            root.rename(destination)
        except OSError:
            destination.rmdir()
            raise
        return result
