"""Run the pinned upstream AXI FIFO matrix plus all 24 RTLProbe checks."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


ASSETS = Path(__file__).resolve().parent
UPSTREAM_CASES = 144


def run(upstream, rtl, output, *, directed_only=False):
    output.mkdir(parents=True, exist_ok=False)
    test_dir = output / "tb" / "axis_fifo"
    test_dir.mkdir(parents=True)
    rtl_path = output / "rtl" / "axis_fifo.v"
    rtl_path.parent.mkdir()
    shutil.copyfile(rtl, rtl_path)
    for name in ("cocotb_directed.py", "checker.py"):
        shutil.copyfile(ASSETS / name, test_dir / name)
    combined = test_dir / "test_axis_fifo.py"
    combined.write_bytes(upstream.read_bytes() + b"\n\n" + (ASSETS / "cocotb_overlay.py").read_bytes())
    report = output / "pytest.xml"
    command = [sys.executable, "-B", "-m", "pytest", "-q", "--junitxml", str(report), str(combined)]
    if directed_only:
        command.extend(("-k", "rtlprobe_directed"))
    env = {**os.environ, "SIM": "icarus", "PYTEST_ADDOPTS": "", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
           "PYTHONDONTWRITEBYTECODE": "1", "RANDOM_SEED": "6157"}
    for name in ("TESTCASE", "MODULE", "TOPLEVEL", "RTLPROBE_FIFO_DIRECTED", "COCOTB_TEST_FILTER"):
        env.pop(name, None)
    completed = subprocess.run(command, cwd=output, env=env, check=False)
    cases = ET.parse(report).findall(".//testcase") if report.is_file() else []
    tests = {
        case.attrib["name"]: next((node.tag for node in case if node.tag in ("error", "failure", "skipped")), "pass")
        for case in cases
    }
    expected = 1 if directed_only else UPSTREAM_CASES + 1
    summary = dict(
        schema_version="rtlprobe-axis-fifo-cocotb-suite-1",
        full_suite=not directed_only,
        expected_configurations=expected,
        completed_configurations=len(tests),
        tests=tests,
        successful=completed.returncode == 0 and len(tests) == expected and set(tests.values()) == {"pass"},
        source_hashes={path.name: sha256(path.read_bytes()).hexdigest()
                       for path in (upstream, rtl_path, combined, ASSETS / "cocotb_directed.py",
                                    ASSETS / "cocotb_overlay.py", ASSETS / "checker.py", Path(__file__))}
    )
    summary["source_hashes"]["upstream_test_axis_fifo.py"] = sha256(upstream.read_bytes()).hexdigest()
    (output / "suite.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return 0 if summary["successful"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-test", required=True, type=Path)
    parser.add_argument("--rtl", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--directed-only", action="store_true")
    args = parser.parse_args()
    return run(args.upstream_test.resolve(), args.rtl.resolve(), args.output.resolve(),
               directed_only=args.directed_only)


if __name__ == "__main__":
    sys.exit(main())
