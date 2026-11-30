`timescale 1ns / 1ps

module tb_uart_rx;
    localparam integer BIT_CYCLES = 32;

    reg clk = 0;
    reg rst = 1;
    reg rxd = 1;
    reg ready = 0;
    wire [7:0] data;
    wire valid, busy, frame_error, overrun_error;
    integer checked = 0;
    integer mismatches = 0;
    integer frame_pulses = 0;
    integer overrun_pulses = 0;
    reg receiving_bad_frame = 0;
    reg bad_frame_visible = 0;
    reg [1023:0] vcd_path;

    uart_rx #(.DATA_WIDTH(8)) dut (
        .clk(clk), .rst(rst), .rxd(rxd), .prescale(16'd4),
        .m_axis_tdata(data), .m_axis_tvalid(valid), .m_axis_tready(ready),
        .busy(busy), .frame_error(frame_error), .overrun_error(overrun_error)
    );

    always #5 clk = ~clk;

    always @(posedge clk) begin
        #1;
        if (rst) begin
            frame_pulses = 0;
            overrun_pulses = 0;
        end else begin
            if (frame_error !== 1'b0)
                frame_pulses = frame_pulses + {31'b0, frame_error};
            if (overrun_error !== 1'b0)
                overrun_pulses = overrun_pulses + {31'b0, overrun_error};
            if (receiving_bad_frame)
                bad_frame_visible = bad_frame_visible | valid;
        end
    end

    task automatic wait_cycles(input integer count);
        repeat (count) @(negedge clk);
    endtask

    task automatic send_frame(input [7:0] payload, input stop);
        @(negedge clk);
        rxd = 0;
        wait_cycles(BIT_CYCLES);
        for (integer i = 0; i < 8; i = i + 1) begin
            rxd = payload[i];
            wait_cycles(BIT_CYCLES);
        end
        rxd = stop;
        wait_cycles(BIT_CYCLES);
        rxd = 1;
        wait_cycles(2 * BIT_CYCLES);
    endtask

    task automatic check(input string name, input [31:0] expected, input [31:0] actual);
        $display("UART RESULT %s expected=%08h actual=%08h", name, expected, actual);
        checked = checked + 1;
        if (actual !== expected)
            mismatches = mismatches + 1;
    endtask

    initial begin
        if ($value$plusargs("vcd=%s", vcd_path)) begin
            $dumpfile(vcd_path);
            $dumpvars(0, tb_uart_rx);
        end
        $display("UART START v1");
        wait_cycles(3);
        rst = 0;
        wait_cycles(3);
        check("reset_idle", 0, {30'b0, busy, valid});

        send_frame(8'ha6, 1);
        check("received_valid", 1, {31'b0, valid});
        check("received_byte", 'ha6, {24'b0, data});
        for (integer cycle = 0; cycle < 8; cycle = cycle + 1) begin
            wait_cycles(1);
            check($sformatf("stall_sample_%0d", cycle), 'h1a6, {23'b0, valid, data});
        end
        ready = 1;
        wait_cycles(1);
        check("transfer_consumed", 0, {31'b0, valid});
        ready = 0;

        receiving_bad_frame = 1;
        send_frame(8'h69, 0);
        receiving_bad_frame = 0;
        check("frame_error_pulse_count", 1, frame_pulses);
        check("bad_frame_discarded", 0, {31'b0, bad_frame_visible});
        send_frame(8'h3c, 1);
        check("next_frame", 'h13c, {23'b0, valid, data});
        check("overrun_before_second_frame", 0, overrun_pulses);
        send_frame(8'h81, 1);
        check("overrun_pulse_count", 1, overrun_pulses);

        rst = 1;
        wait_cycles(2);
        rst = 0;
        wait_cycles(2);
        check("reset_clears_pending", 0, {28'b0, busy, valid, frame_error, overrun_error});
        send_frame(8'h5b, 1);
        check("frame_after_reset", 'h15b, {23'b0, valid, data});
        $display("UART END checked=%0d mismatches=%0d", checked, mismatches);
        $finish;
    end
endmodule
