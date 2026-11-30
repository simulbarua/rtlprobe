"""Port of the 24 waveform-aligned checks to the AXI FIFO cocotb suite."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from checker import CHECKPOINTS


class DirectedFIFO:
    def __init__(self, dut):
        self.dut = dut
        self.observed = []

    async def step(self, cycles=1):
        for _ in range(cycles):
            await RisingEdge(self.dut.clk)
            await Timer(1, units="ns")

    async def reset(self):
        dut = self.dut
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        dut.s_axis_tvalid.value = 0
        dut.m_axis_tready.value = 0
        dut.pause_req.value = 0
        await self.step(2)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await self.step()

    async def send(self, data, *, keep=3, last=True, user=0):
        dut = self.dut
        await FallingEdge(dut.clk)
        dut.s_axis_tdata.value = data
        dut.s_axis_tkeep.value = keep
        dut.s_axis_tlast.value = int(last)
        dut.s_axis_tuser.value = user
        dut.s_axis_tid.value = 0x39
        dut.s_axis_tdest.value = 0xA6
        dut.s_axis_tvalid.value = 1
        for _ in range(20):
            await RisingEdge(dut.clk)
            if dut.s_axis_tready.value.binstr == "1":
                await Timer(1, units="ns")
                dut.s_axis_tvalid.value = 0
                return
        raise AssertionError("FIFO input handshake exceeded 20 cycles")

    async def read_one(self):
        await FallingEdge(self.dut.clk)
        self.dut.m_axis_tready.value = 1
        await self.step()
        self.dut.m_axis_tready.value = 0

    def sample(self, checkpoint):
        expected, reference = CHECKPOINTS[checkpoint]
        signal = reference.rsplit(".", 1)[-1]
        actual = getattr(self.dut, signal).value
        self.observed.append((checkpoint, expected, actual.binstr))

    def verify(self):
        assert [name for name, _, _ in self.observed] == list(CHECKPOINTS)
        mismatches = []
        for name, expected, bits in self.observed:
            actual = f"{int(bits, 2):08x}" if set(bits) <= {"0", "1"} else bits
            print(f"FIFO RESULT {name} expected={expected} actual={actual}", flush=True)
            if actual != expected:
                mismatches.append(f"{name}: expected {expected}, observed {actual}")
        assert not mismatches, "\n".join(mismatches)


@cocotb.test()
async def rtlprobe_24_directed_checks(dut):
    """Exercise the eight-beat, 16-bit frame FIFO and its public interface."""
    fixture = DirectedFIFO(dut)
    dut.clk.setimmediatevalue(0)
    dut.rst.setimmediatevalue(0)
    dut.s_axis_tvalid.setimmediatevalue(0)
    dut.m_axis_tready.setimmediatevalue(0)
    dut.pause_req.setimmediatevalue(0)
    cocotb.start_soon(Clock(dut.clk, 10, units="ns").start())
    await Timer(1, units="ns")

    await fixture.reset()
    await fixture.send(0x51A3, last=False, user=1)
    await fixture.step(4)
    fixture.sample("uncommitted_hidden")
    await fixture.send(0x0097, keep=1)
    fixture.sample("commit_pulse")
    await fixture.step(4)
    fixture.sample("stalled_valid")
    await fixture.step(3)
    for name in ("stalled_data", "first_not_last", "id_forwarded", "dest_forwarded", "user_forwarded"):
        fixture.sample(name)
    await fixture.read_one()
    for name in ("second_data", "partial_keep", "final_last"):
        fixture.sample(name)

    await fixture.reset()
    await fixture.send(0x1234, last=False)
    await fixture.send(0x5678, user=1)
    fixture.sample("bad_frame_pulse")
    await fixture.step(4)
    fixture.sample("bad_frame_hidden")
    for index in range(9):
        await fixture.send(0x7000 + index, last=index == 8)
    fixture.sample("oversize_pulse")
    await fixture.step(4)
    fixture.sample("oversize_hidden")
    await fixture.send(0x14D9)
    await fixture.step(4)
    fixture.sample("rollback_recovers")

    await fixture.reset()
    await fixture.send(0x3111, last=False)
    await fixture.send(0x3222)
    await fixture.send(0x4333)
    await fixture.step(4)
    await FallingEdge(dut.clk)
    dut.pause_req.value = 1
    await fixture.read_one()
    fixture.sample("pause_deferred")
    await fixture.read_one()
    fixture.sample("pause_at_boundary")
    await fixture.step()
    fixture.sample("pause_valid_suppressed")
    await FallingEdge(dut.clk)
    dut.pause_req.value = 0
    await fixture.step()
    fixture.sample("resume_valid")

    await fixture.reset()
    await fixture.step(4)
    fixture.sample("reset_discards_queued")
    await fixture.send(0x5678, last=False)
    await fixture.reset()
    fixture.sample("reset_discards_partial")
    await fixture.send(0x9812)
    await fixture.step(4)
    fixture.sample("reset_accepts_clean_frame")
    await fixture.read_one()
    for index in range(18):
        await fixture.send(0x81FF + index)
        await fixture.step(4)
        await fixture.read_one()
    await fixture.send(0x772C)
    await fixture.step(4)
    fixture.sample("wrap_preserves_data")
    fixture.verify()
