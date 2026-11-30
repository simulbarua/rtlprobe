"""Regressions for saved startup and mapped waveform evidence."""

import json
import unittest

from evidence_format import check_aligned_trace, waveform_kind
from export_package import encoded, project_aligned_trace


class SharedExportTests(unittest.TestCase):
    def test_mapped_reset_has_the_same_fields_as_the_standard_reader(self):
        aligned = {
            "reset": {"asserted_tick": 2, "released_tick": 4},
            "windows": [{"window": {"kind": "reset_to_first_failure", "start_tick": 2, "end_tick": 8},
                         "history": {"signals": []}}],
        }
        projected = json.loads(project_aligned_trace(
            encoded(aligned), "timed", "rtlprobe-axis-fifo-mapped-overflow-1"))
        self.assertEqual(projected["reset"], {**aligned["reset"], "status": "observed"})
        self.assertEqual(projected["windows"], aligned["windows"])

    def test_behavioral_export_can_carry_a_tick_zero_assertion(self):
        metadata = {"failure_anchor": {"kind": "initialization_assertion"},
                    "windows": [{"kind": "initialization_assertion", "start_tick": 0, "end_tick": 0,
                                 "path": "raw/failure.vcd"}]}
        self.assertEqual(waveform_kind(metadata), "startup")
        with self.assertRaisesRegex(ValueError, "tick zero"):
            check_aligned_trace({"reset": None, "windows": [{"window": {"start_tick": 0, "end_tick": 1}}]},
                                "startup")

    def test_legacy_startup_preserves_the_elaborated_parameters(self):
        captured = {"kind": "initialization", "tick": 0, "parameters": {"DEPTH": 16}}
        projected = json.loads(project_aligned_trace(
            encoded(captured), "startup", "rtlprobe-axis-fifo-startup-1"))
        self.assertEqual(projected, {**captured, "reset": None, "windows": []})
