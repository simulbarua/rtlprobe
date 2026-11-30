"""Read named instruction verdicts from PicoRV32's pinned firmware suite."""

import re


# Order of the TEST invocations in the pinned firmware/start.S.
INSTRUCTIONS = (
    'lui', 'auipc', 'j', 'jal', 'jalr', 'beq', 'bne', 'blt', 'bge', 'bltu', 'bgeu',
    'lb', 'lh', 'lw', 'lbu', 'lhu', 'sb', 'sh', 'sw', 'addi', 'slti', 'xori',
    'ori', 'andi', 'slli', 'srli', 'srai', 'add', 'sub', 'sll', 'slt', 'xor',
    'srl', 'sra', 'or', 'and', 'mulh', 'mulhsu', 'mulhu', 'mul', 'div', 'divu',
    'rem', 'remu', 'simple',
)
VERDICT = re.compile(r'([a-z][a-z0-9_]*)\.\.(OK|ERROR)')
TRAP = re.compile(r'TRAP after [1-9][0-9]* clock cycles')
FINISH = re.compile(r'.+:\d+: \$finish called at \d+ \([^)]+\)')


def classify(stdout, stderr='', returncode=0, timed_out=False):
    invalid = dict(outcome='infrastructure_error', reason='incomplete_or_inconsistent_log',
                   checkpoints=[], signature=None)
    if timed_out:
        return dict(invalid, outcome='timeout_unclassified', reason='wall_clock_timeout')
    if stderr.strip() or returncode not in (0, 1):
        return dict(invalid, reason='simulator_error')

    events = []
    for line in map(str.strip, stdout.splitlines()):
        if VERDICT.fullmatch(line) or TRAP.fullmatch(line) or line in (
            'DONE', 'ALL TESTS PASSED.', 'ERROR!'
        ):
            events.append(line)
        elif '..OK' in line or '..ERROR' in line or re.match(r'(?i)(error|fatal|warning)\b', line):
            # Neither truncated firmware verdicts nor simulator diagnostics are evidence.
            return invalid
        elif '$finish' in line and not FINISH.fullmatch(line):
            return invalid

    checks = []
    for instruction in INSTRUCTIONS:
        match = VERDICT.fullmatch(events[len(checks)]) if len(events) > len(checks) else None
        if not match or match[1] != instruction:
            return invalid
        checkpoint = dict(id='rv32_' + instruction, outcome='pass')
        if match[2] == 'ERROR':
            tail = events[len(checks) + 1:]
            if len(tail) != 2 or not TRAP.fullmatch(tail[0]) or tail[1] != 'ERROR!':
                return invalid
            failure = dict(checkpoint, outcome='functional_fail', expected='OK', actual='ERROR')
            # Upstream traps on the first failed instruction. Keep the observed
            # verdict for review without inventing the remaining checkpoints.
            return dict(invalid, reason='firmware_reported_first_error',
                        checkpoints=[*checks, failure])
        checks.append(checkpoint)

    tail = events[len(checks):]
    if (returncode != 0 or len(tail) != 3 or tail[0] != 'DONE'
            or not TRAP.fullmatch(tail[1]) or tail[2] != 'ALL TESTS PASSED.'):
        return invalid
    checks.append(dict(id='firmware_complete', outcome='pass'))
    return dict(outcome='pass', reason='checker_completed', checkpoints=checks,
                signature=None, tests_completed=len(checks), comparisons_completed=len(checks))
