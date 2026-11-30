"""Strict, ordered checks for the deterministic UART receiver companion."""

import re


EXPECTED = {
    'reset_idle': 0,
    'received_valid': 1,
    'received_byte': 0xa6,
    **{f'stall_sample_{cycle}': 0x1a6 for cycle in range(8)},
    'transfer_consumed': 0,
    'frame_error_pulse_count': 1,
    'bad_frame_discarded': 0,
    'next_frame': 0x13c,
    'overrun_before_second_frame': 0,
    'overrun_pulse_count': 1,
    'reset_clears_pending': 0,
    'frame_after_reset': 0x15b,
}
RESULT = re.compile(r'UART RESULT ([a-z0-9_]+) expected=([0-9a-f]{8}) actual=([0-9a-fxXzZ]{8})')
FINISH = re.compile(r'.+:\d+: \$finish called at \d+ \([^)]+\)')


def classify(stdout, stderr='', returncode=0, timed_out=False):
    invalid = dict(outcome='infrastructure_error', reason='incomplete_or_inconsistent_log',
                   checkpoints=[], signature=None)
    if timed_out:
        return dict(invalid, outcome='timeout_unclassified', reason='wall_clock_timeout')
    if returncode or stderr.strip():
        return dict(invalid, reason='simulator_error')

    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    if lines and FINISH.fullmatch(lines[-1]):
        lines.pop()
    if lines and lines[0].startswith('VCD info: dumpfile '):
        lines.pop(0)
    if len(lines) != len(EXPECTED) + 2 or lines[0] != 'UART START v1':
        return invalid

    checks = []
    for line, (name, value) in zip(lines[1:-1], EXPECTED.items()):
        match = RESULT.fullmatch(line)
        expected = f'{value:08x}'
        if not match or match[1] != name or match[2] != expected:
            return invalid
        actual = match[3].lower()
        checkpoint = dict(id=name, outcome='pass')
        if actual != expected:
            checkpoint.update(outcome='functional_fail', expected=expected, actual=actual)
        checks.append(checkpoint)

    failed = [check for check in checks if check['outcome'] == 'functional_fail']
    if lines[-1] != f'UART END checked={len(checks)} mismatches={len(failed)}':
        return invalid
    return dict(outcome='functional_fail' if failed else 'pass', reason='checker_completed',
                checkpoints=checks, signature=failed or None, tests_completed=len(checks),
                comparisons_completed=len(checks))
