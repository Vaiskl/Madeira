#!/usr/bin/env python3
"""tools/perf/profile_log.py (perf-m4): parses [perf] lines, drops the duplicate copy of
each line, leaves loading windows out, takes the last cumulative pso line, and
compares two sessions."""
import subprocess, sys, tempfile
from pathlib import Path

R = Path(__file__).resolve().parents[2]
TOOL = R / "tools/perf/profile_log.py"

def frame(t, presents, fps, gpu):
    return (f"[{t}] [perf] ml1108 5.0s: presents={presents} ({fps} fps) cbs=3000 gpu_busy=2000ms (50% of wall, sum 2000ms) "
            f"cpu_blocked_in_retire=400ms (8%) per-frame: gpu {gpu}ms wait 3.0ms")
def session(fps_list, gpu, ecl, waits):
    lines = []
    for i, f in enumerate(fps_list):
        t = f"20:00:{i:02d}.000"
        for _ in range(2):   # every line reaches the log twice
            lines.append(frame(t, int(f * 5), f, gpu))
            lines.append(f"[{t}] [perf] ml1119 caller thread per frame: ExecuteCommandLists {ecl} ms, Present 0.10 ms (frame 30 ms)")
            lines.append(f"[{t}] [perf] ml1116 encoders per frame: fence waits {waits}, fence updates {waits}, barriers 500 (fence-chain 1)")
    lines.append(frame("20:01:00.000", 10, 2.0, 5.0))   # a loading window: left out
    lines.append("[madeira-d3d12] pso time (periodic): 10 graphics pipelines 20 ms, 30 compute 40 ms; inside them shader conversion+cache 50 ms, 5 new Metal libraries 1 ms; 2 root signatures 1 ms; 3 lazy pipelines built at first draw 9 ms")
    lines.append("[madeira-d3d12] pso time (periodic): 99 graphics pipelines 200 ms, 300 compute 400 ms; inside them shader conversion+cache 500 ms, 50 new Metal libraries 10 ms; 20 root signatures 10 ms; 30 lazy pipelines built at first draw 90 ms")
    return "\n".join(lines) + "\n"

fails = 0
def check(cond, msg):
    global fails
    print(("ok   " if cond else "FAIL ") + msg); fails += 0 if cond else 1

with tempfile.TemporaryDirectory() as t:
    a = Path(t) / "a.txt"; b = Path(t) / "b.txt"
    a.write_text(session([28.0, 29.0, 30.0], 19.6, 6.0, 450))
    b.write_text(session([33.0, 34.0, 35.0], 15.0, 1.0, 120))
    out = subprocess.run([sys.executable, str(TOOL), str(a)], capture_output=True, text=True).stdout
    check("CPU/sync-bound" in out and "frame 34.5 ms, GPU 19.6 ms" in out, "verdict: 29 fps with 19.6 ms of GPU is CPU/sync-bound")
    check("(3 windows)" in out and " 2.00 " not in out.split("fps")[1].split("\n")[0], "duplicates dropped and the loading window left out")
    check(any(l.split()[:3] == ["lazy", "pipelines", "30.00"] for l in out.splitlines()), "cumulative pso counters: the last line")
    ab = subprocess.run([sys.executable, str(TOOL), str(a), str(b)], capture_output=True, text=True).stdout
    row = [l for l in ab.splitlines() if l.strip().startswith("fps")]
    check(row and row[0].split()[-1] == "+17%", f"A/B: fps 29 -> 34 is +17% ({row[0].split()[-1] if row else '?'})")
    row = [l for l in ab.splitlines() if "encoder fence waits/frame" in l]
    check(row and row[0].split()[-1] == "-73%", "A/B: encoder fence waits 450 -> 120 is -73%")
    empty = Path(t) / "e.txt"; empty.write_text("nothing here\n")
    out = subprocess.run([sys.executable, str(TOOL), str(empty)], capture_output=True, text=True)
    check(out.returncode == 0 and "no [perf] frame lines" in out.stdout, "a log without [perf] lines says so")
print("PASS" if not fails else "FAILED"); sys.exit(1 if fails else 0)
