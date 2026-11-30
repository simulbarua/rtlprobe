"""Shared training-view format for approved, saved localization evidence."""

import hashlib
import json
from pathlib import PurePosixPath
import re


SCHEMA = "rtlprobe-training-view-1"
STANDARD_SOURCE = "sanitized-localization-export-1"
MAPPED_FIFO_SOURCES = {
    "rtlprobe-axis-fifo-mapped-behavior-1",
    "rtlprobe-axis-fifo-mapped-overflow-1",
    "rtlprobe-axis-fifo-startup-1",
}
CONDITIONS = ("C0", "C1", "C2", "C3", "C4", "M")
WAVE_VIEWS = {"C2", "C4", "M"}
COMMON = {"candidates.json", "common.json", "checker.json"}
SPEC_FILES = {"specification/" + name for name in
              ("README.md", "sources.json", "schema.json", "requirements.jsonl")}
HEX = re.compile(r"[0-9a-f]{64}")
SAMPLE = re.compile(r"sample-[0-9a-f]{16}")
LAYOUT = {
    "C0": set(),
    "C1": {"structure/graph.json", "structure/alignment.json"},
    "C2": {"raw/windows.json", "waveform/trace.json"},
    "C3": SPEC_FILES,
    "C4": SPEC_FILES | {"structure/graph.json", "structure/alignment.json",
                        "raw/windows.json", "waveform/trace.json"},
    "M": SPEC_FILES | {"raw/graph.json", "raw/windows.json"},
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def identity(value):
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def relative_path(name):
    parts = PurePosixPath(name)
    require(parts.parts and not parts.is_absolute() and str(parts) == name
            and not {"..", ".git", "original", "golden", "restored", "labels",
                     "patches", "reviews", "curator"}.intersection(parts.parts)
            and not any(c in name for c in ("\\", "\0", ":")), "Unsafe evidence path")
    return name


def check_layout(condition, files, source_hashes, waveform_kind):
    """Validate which sealed artifacts each condition may expose."""
    require(condition in LAYOUT and source_hashes, "Unknown evidence condition or empty source map")
    for path, sha in source_hashes.items():
        require(files.get("rtl/" + relative_path(path)) == sha and HEX.fullmatch(sha),
                "Buggy source does not match the candidate inventory")
    required = COMMON | LAYOUT[condition] | {"rtl/" + path for path in source_hashes}
    extra = set(files) - required
    require(required <= files.keys(), "Condition is missing required evidence")
    sections = {path for path in extra if re.fullmatch(r"specification/sections/[^/]+\.md", path)}
    if SPEC_FILES <= required:
        require(sections, "Specification has no sections")
        extra -= sections
    if condition in WAVE_VIEWS:
        require(waveform_kind in {"timed", "startup"}, "Unknown waveform kind")
        require("raw/failure.vcd" in extra, "Missing raw failure waveform")
        extra.remove("raw/failure.vcd")
        if waveform_kind == "timed":
            extra = {path for path in extra if not re.fullmatch(r"raw/pass-[0-9]{3}\.vcd", path)}
    else:
        require(waveform_kind is None, "Waveform metadata outside waveform condition")
    require(not extra, "Unexpected condition files: " + ", ".join(sorted(extra)))


def check_manifest(manifest):
    require(set(manifest) == {"schema_version", "neutral_id", "condition", "files", "source_hashes",
                              "buggy_snapshot_sha256", "candidate_inventory_id", "candidate_count",
                              "evidence_binding_sha256", "ready", "missing", "waveform_kind"}
            and manifest["schema_version"] == SCHEMA and SAMPLE.fullmatch(manifest["neutral_id"])
            and manifest["ready"] is True and manifest["missing"] == []
            and HEX.fullmatch(manifest["evidence_binding_sha256"])
            and manifest["buggy_snapshot_sha256"] == identity(manifest["source_hashes"])
            and type(manifest["candidate_count"]) is int and manifest["candidate_count"] > 0,
            "Malformed shared training manifest")
    for name, sha in manifest["files"].items():
        relative_path(name)
        require(HEX.fullmatch(sha), "Malformed training file hash")
    check_layout(manifest["condition"], manifest["files"], manifest["source_hashes"], manifest["waveform_kind"])


def checker_input(checker):
    """Read the unchanged legacy checker or the normalized observation."""
    if checker.get("schema_version") == "rtlprobe-training-checker-1":
        require(set(checker) == {"schema_version", "kind", "outcome", "text", "compared_widths", "sources"}
                and checker["outcome"] == "functional_fail"
                and checker["kind"] in {"checker_log", "assertion", "payload_mismatch", "startup_diagnostic"}
                and isinstance(checker["text"], str) and checker["text"].strip()
                and isinstance(checker["sources"], dict)
                and all(relative_path(path) and isinstance(text, str) for path, text in checker["sources"].items())
                and isinstance(checker["compared_widths"], list)
                and all(type(w) is int and w > 0 for w in checker["compared_widths"]),
                "Malformed training checker observation")
        return checker["text"], set(checker["compared_widths"])
    return checker["plain_buggy_log"]["stdout"], {
        len(c["actual"]) * 4 for c in checker["verdict"].get("signature", [])
        if isinstance(c.get("actual"), str) and re.fullmatch(r"[0-9a-fA-F]+", c["actual"])
    }


def waveform_kind(metadata):
    if (metadata.get("kind") == "initialization"
            or metadata.get("failure_anchor", {}).get("kind") == "initialization_assertion"):
        return "startup"
    failures = [window for window in metadata["windows"] if window["kind"] == "reset_to_first_failure"]
    require(len(failures) == 1 and failures[0]["start_tick"] < failures[0]["end_tick"],
            "Expected an observed timed failure window")
    return "timed"


def check_aligned_trace(trace, kind):
    if kind == "startup":
        require(trace["reset"] is None, "Startup evidence cannot have an observed reset")
        require(all(item["window"]["start_tick"] == item["window"]["end_tick"] == 0
                    for item in trace["windows"]), "Startup evidence must stay at tick zero")
        return
    reset = trace["reset"]
    failures = [item for item in trace["windows"] if item["window"]["kind"] == "reset_to_first_failure"]
    require(reset["status"] == "observed" and len(failures) == 1,
            "Timed evidence requires an observed reset and failure window")
    window = failures[0]["window"]
    require(all(type(tick) is int for tick in (reset["asserted_tick"], reset["released_tick"],
                                              window["start_tick"], window["end_tick"]))
            and window["start_tick"] <= reset["asserted_tick"] < reset["released_tick"] <= window["end_tick"]
            and isinstance(failures[0]["history"]["signals"], list), "Malformed timed waveform index")
