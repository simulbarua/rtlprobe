"""Additional FIFO checks that leave the original 145 configurations intact."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer

from cocotb_directed import DirectedFIFO


async def reset_fifo(dut):
    for signal in (dut.clk, dut.rst, dut.s_axis_tvalid, dut.m_axis_tready, dut.pause_req):
        signal.setimmediatevalue(0)
    cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
    await Timer(1, units="ns")
    fixture = DirectedFIFO(dut)
    await fixture.reset()
    return fixture


def depths(dut):
    return int(dut.status_depth.value), int(dut.status_depth_commit.value)


async def check_frame_depth(dut, words_per_beat):
    fifo = await reset_fifo(dut)
    assert depths(dut) == (0, 0)
    for beat in range(1, 5):
        await fifo.send(0x10 + beat, keep=(1 << len(dut.s_axis_tkeep)) - 1, last=False)
        await fifo.step()
        assert depths(dut) == (beat * words_per_beat, 0)
        assert int(dut.m_axis_tvalid.value) == 0

    await fifo.send(0x15, keep=1)
    # Status is registered. At the first edge after commit it reports the
    # committed write pointer before the read pipeline advances.
    await fifo.step()
    assert depths(dut) == (5 * words_per_beat, 5 * words_per_beat)
    for _ in range(15):
        await fifo.read_one()
    assert depths(dut) == (0, 0)
    assert int(dut.m_axis_tvalid.value) == 0


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def depth_with_keep(dut):
    await check_frame_depth(dut, words_per_beat=2)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def depth_without_keep(dut):
    # Keeping a two-bit tkeep port with propagation disabled distinguishes a
    # disabled enable flag from having just one byte lane.
    assert int(dut.KEEP_WIDTH.value) == 2
    assert int(dut.ADDR_WIDTH.value) == 4
    await check_frame_depth(dut, words_per_beat=1)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def default_keep_at_eight_bits(dut):
    assert int(dut.DATA_WIDTH.value) == 8
    assert int(dut.KEEP_ENABLE.value) == 0
    fifo = await reset_fifo(dut)
    await fifo.send(0x76, keep=0)
    await fifo.step(4)
    assert int(dut.m_axis_tvalid.value) == 1
    assert int(dut.m_axis_tdata.value) == 0x76
    assert int(dut.m_axis_tkeep.value) == 1


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def output_fifo_at_pipeline_boundary(dut):
    assert int(dut.RAM_PIPELINE.value) == 2
    assert int(dut.OUTPUT_FIFO_ADDR_WIDTH.value) == 4
    fifo = await reset_fifo(dut)
    await fifo.send(0x29B1)
    await fifo.step(10)
    assert int(dut.m_axis_tvalid.value) == 1
    assert int(dut.m_axis_tdata.value) == 0x29B1
    assert int(dut.m_axis_tlast.value) == 1
