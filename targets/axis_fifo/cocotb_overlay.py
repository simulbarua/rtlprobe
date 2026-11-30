"""Append these registrations to the pinned upstream suite in the run directory."""

import os

import cocotb
import cocotb_test.simulator


DIRECTED_PARAMETERS = dict(
    DEPTH=16, DATA_WIDTH=16, KEEP_ENABLE=1, KEEP_WIDTH=2, LAST_ENABLE=1,
    ID_ENABLE=1, ID_WIDTH=8, DEST_ENABLE=1, DEST_WIDTH=8, USER_ENABLE=1, USER_WIDTH=1,
    RAM_PIPELINE=1, OUTPUT_FIFO_ENABLE=0, FRAME_FIFO=1, DROP_OVERSIZE_FRAME=1,
    DROP_BAD_FRAME=1, DROP_WHEN_FULL=0, MARK_WHEN_FULL=0, USER_BAD_FRAME_VALUE=1,
    USER_BAD_FRAME_MASK=1, PAUSE_ENABLE=1, FRAME_PAUSE=1,
)

if cocotb.SIM_NAME and os.environ.get("RTLPROBE_FIFO_DIRECTED") == "1":
    from cocotb_directed import rtlprobe_24_directed_checks


def test_rtlprobe_directed():
    source = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../rtl/axis_fifo.v"))
    cocotb_test.simulator.run(
        verilog_sources=[source],
        toplevel="axis_fifo",
        module=os.path.splitext(os.path.basename(__file__))[0],
        testcase="rtlprobe_24_directed_checks",
        python_search=[os.path.dirname(__file__)],
        parameters=DIRECTED_PARAMETERS,
        sim_build=os.path.join(os.path.dirname(__file__), "sim_build", "rtlprobe_directed"),
        extra_env={"RTLPROBE_FIFO_DIRECTED": "1"},
    )
