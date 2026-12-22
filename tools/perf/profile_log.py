#!/usr/bin/env python3
"""Rendering profile of a Madeira game session, from its log (perf-m4, docs/PERF.md).

    tools/perf/profile_log.py madeira-last-game-log.txt            # one session
    tools/perf/profile_log.py before.txt after.txt                 # A/B: medians and change

Reads the [perf] lines madeira-d3d12 writes every 5 s (perf-log = 1, the default)
and the periodic madeira-d3d12 counters. Each line reaches the log twice (stderr
and OutputDebugString); duplicates are dropped. Windows with fewer than 20
presents (loading screens, menus) are left out of the frame figures.

The verdict line compares GPU time per frame with the frame time: a frame much
longer than its GPU time is limited by the CPU side (the game's threads under
x86 emulation, Madeira's command translation, or waits), not by the GPU.
"""
import re, sys, statistics as st

STAMP = re.compile(r'^\[[0-9:.]+\] (\[[A-Z]+\] )?')
NUM = r'([\d.]+)'
METRICS = [
    # name, regex, [(column, label)], window filter on the [perf] frame line
    ('frame', r'\[perf\] ml\d+ [\d.]+s: presents=(\d+) \(([\d.]+) fps\) cbs=(\d+) gpu_busy=[\d.]+ms \(([\d.]+)% of wall.*cpu_blocked_in_retire=[\d.]+ms \(([\d.]+)%\) per-frame: gpu ([\d.]+)ms wait ([\d.]+)ms',
     ['presents', 'fps', 'command buffers', 'gpu busy %', 'cpu blocked in retire %', 'gpu ms/frame', 'wait ms/frame']),
    ('caller', r'caller thread per frame: ExecuteCommandLists ([\d.]+) ms, Present ([\d.]+) ms',
     ['ExecuteCommandLists ms/frame', 'Present ms/frame']),
    ('encode', r'encode split per frame: Metal encode calls ([\d.]+) ms \((\d+) calls.*encoder open\+end ([\d.]+) ms \((\d+) encoders\)',
     ['encode calls ms', 'encode calls', 'encoder open+end ms', 'encoders/frame']),
    ('encoders', r'encoders per frame: fence waits ([\d.]+), fence updates [\d.]+, barriers ([\d.]+)',
     ['encoder fence waits/frame', 'barriers/frame']),
    ('sync', r'sync per frame: ExecuteCommandLists ([\d.]+), Signal ([\d.]+), fence waits ([\d.]+) \(game blocked ([\d.]+) ms/frame.*GetCompletedValue polls ([\d.]+)',
     ['ExecuteCommandLists/frame', 'Signal/frame', 'game fence waits/frame', 'game blocked ms/frame', 'GetCompletedValue polls/frame']),
    ('traffic', r'gpu-traffic per frame: load ([\d.]+) MB, clear ([\d.]+) MB, not loaded ([\d.]+) MB, store ([\d.]+) MB, not stored ([\d.]+) MB; render passes ([\d.]+) \(clear-only ([\d.]+)\).*whole discards ([\d.]+), loads of what they left undefined ([\d.]+) MB',
     ['attachment load MB/frame', 'clear MB/frame', 'not loaded MB/frame', 'attachment store MB/frame', 'not stored MB/frame', 'render passes/frame', 'clear-only passes/frame', 'whole discards/frame', 'loads of discarded MB/frame']),
    ('carry', r'carried ([\d.]+) \(([\d.]+) MB\), possible with rp-carry ([\d.]+) \(([\d.]+) MB\)',
     ['passes carried/frame', 'carried MB/frame', 'rp-carry candidates/frame', 'rp-carry MB/frame']),
    ('pso', r'pso time \(periodic\): (\d+) graphics pipelines ([\d.]+) ms, (\d+) compute ([\d.]+) ms; inside them shader conversion\+cache ([\d.]+) ms.*?(\d+) lazy pipelines built at first draw ([\d.]+) ms',
     ['graphics pipelines (cumulative)', 'graphics pipeline ms', 'compute pipelines (cumulative)', 'compute pipeline ms', 'conversion+cache ms', 'lazy pipelines', 'lazy pipeline ms']),
]
COMPILED = [(n, re.compile(rx), cols) for n, rx, cols in METRICS]


def read(path):
    rows = {n: [] for n, _, _ in METRICS}
    seen = set()
    with open(path, 'rb') as f:
        for raw in f:
            body = STAMP.sub('', raw.decode('utf-8', 'replace').rstrip('\r\n'))
            if body in seen:
                continue
            seen.add(body)
            for name, rx, cols in COMPILED:
                m = rx.search(body)
                if m:
                    rows[name].append([float(x) for x in m.groups()])
                    break
    rows['frame'] = [r for r in rows['frame'] if r[0] >= 20]   # playing, not loading
    return rows


def summary(rows):
    out = {}
    for name, _, cols in METRICS:
        data = rows[name]
        if not data:
            continue
        for i, col in enumerate(cols):
            if name == 'pso':   # cumulative counters: the last line is the session total
                out[col] = (data[-1][i], data[-1][i], len(data))
                continue
            vals = sorted(r[i] for r in data)
            out[col] = (st.median(vals), vals[min(len(vals) - 1, int(len(vals) * 0.9))], len(vals))
    return out


def verdict(s):
    if 'fps' not in s or 'gpu ms/frame' not in s:
        return 'no [perf] frame lines (perf-log = 0, or no game frames)'
    frame = 1000.0 / s['fps'][0] if s['fps'][0] else 0
    gpu = s['gpu ms/frame'][0]
    kind = 'GPU-bound' if gpu > 0.85 * frame else 'CPU/sync-bound'
    return f'frame {frame:.1f} ms, GPU {gpu:.1f} ms -> {kind} (GPU idle {max(0, frame - gpu):.1f} ms a frame)'


def main(argv):
    if len(argv) not in (2, 3):
        print(__doc__.strip().split('\n\n')[1]); return 2
    a = summary(read(argv[1]))
    if len(argv) == 2:
        print(verdict(a))
        for col, (med, p90, n) in a.items():
            print(f'  {col:34s} {med:10.2f}   p90 {p90:10.2f}   ({n} windows)')
        return 0
    b = summary(read(argv[2]))
    print('before: ' + verdict(a)); print('after:  ' + verdict(b))
    print(f'  {"":34s} {"before":>10s} {"after":>10s} {"change":>8s}')
    for col in a:
        if col not in b:
            continue
        x, y = a[col][0], b[col][0]
        ch = f'{(y - x) / x * 100:+.0f}%' if x else '  n/a'
        print(f'  {col:34s} {x:10.2f} {y:10.2f} {ch:>8s}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
