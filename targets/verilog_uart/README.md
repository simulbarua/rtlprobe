# Verilog UART receiver checker

The candidate build pins [Verilog UART `1b867e5`](https://github.com/alexforencich/verilog-uart/tree/1b867e53af738e4a8bc7c839ca2f1c07f40382dc). Retain the upstream cocotb receiver test as a baseline. It checks queue emptiness after reading the transmitted length. The separate deterministic companion, `tb_uart_rx.v`, crosses the physical UART and AXI Stream boundary. It sends an eight-bit payload least significant bit first with one stop bit and compares the byte and valid signal against fixed expected values.

| Requirement | Checker evidence |
|---|---|
| Receive the expected byte and hold it during backpressure | `m_axis_tdata`, `m_axis_tvalid`, and `m_axis_tready` during receive, eight stalled samples, and transfer |
| Report and discard a frame with a bad stop bit | Rising `frame_error` for one clock and no output-valid assertion from the malformed frame |
| Signal overrun when another valid frame completes with a stalled byte pending | `overrun_error` for one clock while ready remains low |
| Reset returns the receiver to idle | `busy`, `m_axis_tvalid`, and both error outputs clear, then a new valid frame is received |

The pinned README and RTL disagree on which byte survives an overrun. The checker covers the overrun signal and avoids an assumption about which payload survives. Before freezing a target specification, verify event counts over their waveform intervals and align sampled data and control checkpoints against the same run. These checker assets have no qualified target manifest yet.
