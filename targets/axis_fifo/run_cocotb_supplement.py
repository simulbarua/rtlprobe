"""Qualify additional FIFO checks and record their results separately."""

import argparse
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import cocotb_test.simulator

from cocotb_overlay import DIRECTED_PARAMETERS


ASSETS = Path(__file__).resolve().parent
FILES = ("cocotb_supplemental.py", "run_cocotb_supplement.py", "cocotb_overlay.py",
         "cocotb_directed.py", "checker.py")
TESTS = {
    "depth_with_keep": DIRECTED_PARAMETERS,
    "depth_without_keep": {**DIRECTED_PARAMETERS, "KEEP_ENABLE": 0},
    "default_keep_at_eight_bits": {name: value for name, value in
                                   {**DIRECTED_PARAMETERS, "DATA_WIDTH": 8, "KEEP_WIDTH": 1}.items()
                                   if name != "KEEP_ENABLE"},
    "output_fifo_at_pipeline_boundary": {**DIRECTED_PARAMETERS, "RAM_PIPELINE": 2, "OUTPUT_FIFO_ENABLE": 1},
}
CONFIGURATION_TESTS = {
    "valid_frame_mode": (dict(FRAME_FIFO=1), None),
    "valid_mark_mode": (dict(MARK_WHEN_FULL=1), None),
    "valid_stream_mode_without_last": (dict(LAST_ENABLE=0), None),
    "frame_mode_requires_last": (dict(FRAME_FIFO=1, LAST_ENABLE=0),
                                "FRAME_FIFO set requires LAST_ENABLE set"),
    "drop_oversize_requires_frame_mode": (dict(DROP_OVERSIZE_FRAME=1),
                                         "DROP_OVERSIZE_FRAME set requires FRAME_FIFO set"),
    "drop_bad_requires_oversize": (dict(FRAME_FIFO=1, DROP_BAD_FRAME=1, DROP_OVERSIZE_FRAME=0),
                                   "DROP_BAD_FRAME set requires FRAME_FIFO and DROP_OVERSIZE_FRAME set"),
    "drop_full_requires_oversize": (dict(FRAME_FIFO=1, DROP_WHEN_FULL=1, DROP_OVERSIZE_FRAME=0),
                                    "DROP_WHEN_FULL set requires FRAME_FIFO and DROP_OVERSIZE_FRAME set"),
    "invalid_bad_frame_mask": (dict(MARK_WHEN_FULL=1, USER_BAD_FRAME_MASK=0),
                               "Invalid USER_BAD_FRAME_MASK value"),
    "mark_mode_excludes_frame_mode": (dict(FRAME_FIFO=1, MARK_WHEN_FULL=1),
                                      "MARK_WHEN_FULL is not compatible with FRAME_FIFO"),
    "mark_mode_requires_last": (dict(MARK_WHEN_FULL=1, LAST_ENABLE=0),
                                "MARK_WHEN_FULL set requires LAST_ENABLE set"),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_behavior(rtl, output, name, parameters):
    directory = output / name
    cocotb_test.simulator.run(
        simulator="icarus", verilog_sources=[str(rtl)], toplevel="axis_fifo",
        module="cocotb_supplemental", testcase=name, parameters=parameters,
        python_search=[str(ASSETS)], sim_build=str(directory),
        extra_env={"RANDOM_SEED": "6157", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    report, = directory.glob("*_results.xml")
    cases = ET.parse(report).findall(".//testcase")
    if (len(cases) != 1 or cases[0].get("name") != name
            or any(node.tag in {"failure", "error", "skipped"} for node in cases[0])):
        raise ValueError(f"Unexpected cocotb result for {name}")
    return report


def run_configuration(rtl, output, name, parameters, expected, compiler, simulator):
    directory = output / name
    directory.mkdir()
    executable = directory / "axis_fifo.vvp"
    flags = [f"-Paxis_fifo.{key}={value}" for key, value in parameters.items()]
    subprocess.run([str(compiler), "-g2012", "-s", "axis_fifo", "-o", str(executable), *flags, str(rtl)],
                   check=True, capture_output=True, timeout=90)
    runtime = subprocess.run([str(simulator), str(executable)], check=False, text=True,
                             capture_output=True, timeout=90)
    report = directory / "vvp.log"
    report.write_text(runtime.stdout + runtime.stderr)
    errors = [line for line in report.read_text().splitlines() if line.startswith("ERROR:")]
    if ((expected is None and (errors or runtime.returncode))
            or (expected is not None and (len(errors) != 1 or expected not in errors[0]))):
        raise ValueError(f"Unexpected startup result for {name}: {errors}")
    return report


def run(rtl, output):
    tools = {name: Path(shutil.which(name)).resolve(strict=True) for name in ("iverilog", "vvp")}
    output.mkdir(parents=True, exist_ok=False)
    source_sha = sha(rtl)
    results = {}
    for name, parameters in TESTS.items():
        report = run_behavior(rtl, output, name, parameters)
        results[name] = dict(status="pass", parameters=parameters,
                             report=str(report.relative_to(output)), sha256=sha(report))
    for name, (parameters, message) in CONFIGURATION_TESTS.items():
        report = run_configuration(rtl, output, name, parameters, message, tools["iverilog"], tools["vvp"])
        results[name] = dict(status="pass", parameters=parameters, expected_diagnostic=message,
                             report=str(report.relative_to(output)), sha256=sha(report))
    if sha(rtl) != source_sha:
        raise ValueError("FIFO source changed during supplemental qualification")
    receipt = dict(
        schema_version="rtlprobe-axis-fifo-supplemental-pass-1", rtl_sha256=source_sha,
        assets={name: sha(ASSETS / name) for name in FILES},
        tools={name: sha(path) for name, path in tools.items()},
        python_sha256=sha(Path(sys.executable).resolve()), seed=6157,
        packages={name: version(name) for name in ("cocotb", "cocotb-test", "find_libpython")},
        tests=results,
    )
    (output / "supplemental-pass.json").write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    for variable in ("TESTCASE", "MODULE", "TOPLEVEL", "RTLPROBE_FIFO_DIRECTED", "COCOTB_TEST_FILTER"):
        os.environ.pop(variable, None)
    run(args.rtl.resolve(strict=True), args.output.resolve())
