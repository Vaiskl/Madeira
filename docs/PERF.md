# Performance project for the iPad Air M4 (branch `codex/perf-m4`)

Goal: higher FPS, steadier frame pacing and less memory on the iPad Air M4
(iPad16,8, M4, about 120 GB/s of memory bandwidth), without changing what the game looks like.

Rules for this branch:

- Measure first. Every change starts from a profile of a real session and ends
  with a before/after comparison of the same scene on the device.
- One switch per change, off by default until the device numbers say it is safe.
  The game page's **Quick fixes › Performance (experimental)** turns each on for
  one game.
- The working Subliminal setup and every compatibility fix on
  `codex/pr-build-steam-rng-fix` stay as they are. This branch is that branch
  plus the work below.
- No IPA for a change that has not been measured against something.

## How to measure

1. Play the same scene for about two minutes with the FPS overlay on.
2. Tap **Get Help from Claude** on the game's page and keep
   `madeira-last-game-log.txt`.
3. Turn one switch on and repeat.
4. `tools/perf/profile_log.py before.txt after.txt` prints the medians of both
   sessions and the change. One session: `tools/perf/profile_log.py log.txt`.

The tool reads the `[perf]` lines madeira-d3d12 writes every 5 s (`perf-log = 1`,
the default). Windows with fewer than 20 presents (menus, loading) are left out.
`tests/host/check-perf-profile.py` covers it.

## Baseline: Subliminal, build #21, 944x656 High (21 Dec 2026, 19:48 session)

Median over 59 five-second windows while playing.

| What | Median | p90 |
|---|---|---|
| FPS | 28.9 | 59.5 |
| Frame time | 34.6 ms | |
| GPU time per frame | 19.6 ms | 29.8 ms |
| GPU busy | 56 % of wall time | 67 % |
| Madeira's command translation on the game's render thread (`ExecuteCommandLists`) | 6.0 ms/frame | 14.4 ms |
| Metal encoders per frame | 450 | 608 |
| Full GPU drains between encoders (`fence-chain = 1`) | 450/frame | 607 |
| ResourceBarrier calls per frame | 508 | 698 |
| Encoder open + end CPU time | 2.0 ms/frame | 3.8 ms |
| Game threads blocked on fences (summed over threads) | 57.6 ms/frame | 96 ms |
| Render-pass attachment loads / stores | 365 / 384 MB per frame | 540 / 559 MB |
| DiscardResource calls (ignored, `rp-discard = 0`) | ~120 whole discards/frame | |
| Pipelines built at first draw on the render thread (session) | 375, 6.3 s in total | |

**Verdict: CPU/sync-bound.** The GPU is idle about 15 ms of every 35 ms frame.
GPU-only savings show up mainly in GPU-heavy scenes; the bigger lever is the
time the game's render thread spends inside Madeira and waiting on fences.

### Bottlenecks, ranked

1. **Render-thread time in Madeira.** 6 ms of every frame (14 ms at p90) is
   replay and Metal encoding on the game's own submission thread. With the GPU
   half idle, this is on the critical path.
2. **A full GPU drain at every encoder boundary.** `fence-chain = 1` makes each
   of ~450 encoders a frame wait for the whole previous one. Red Dead
   Redemption 2's measurements on this code: no fences halved GPU time (but
   broke rendering); `fence-chain = 6` keeps only the waits D3D12 requires.
3. **Shader compiles on the render thread.** 375 pipelines built at their
   first draw, 6.3 s over the session, each a visible stutter. `pso-async = 1`
   moves them to a worker (already in Quick fixes as "Build shaders in the
   background").
4. **Fence waits.** The game's threads spend a lot of time waiting for
   fences, and the fence advances only after the batch's command buffers are
   retired on the same worker.
5. **Attachment bandwidth.** ~750 MB a frame through tile memory. Most of it
   is passes that continue onto existing content, which is inherent; the
   avoidable part found so far is small (5 MB of loads after discards, 19 MB
   that `rp-carry` could keep in tile memory).

## Increment 1: switches for levers that already exist

madeira-d3d12 already has these, off by default and used only in a few built-in
lists (RDR2: `fence-chain = 6`; Horizon Forbidden West: `rp-carry`; Ratchet &
Clank: `fence-early`). Increment 1 makes each one a separate switch on the game
page, so it can be measured alone in Unreal games.

| Switch (Quick fixes › Performance) | Line | What it changes | Estimate for Subliminal | Risk |
|---|---|---|---|---|
| Submit graphics work on a worker thread | `async-submit = 1` | ExecuteCommandLists/Signal/Wait replayed by a per-queue worker | Takes ~6 ms/frame off the render thread: **+5–15 % FPS** if that thread is the limit, ~0 if the game thread is | Ordering bugs would show as hangs or flicker |
| Overlap render passes (safe sync) | `fence-chain = 5` | Full chain, but a render pass waits at its fragment stage when no compute ran in between | **0–5 %**, GPU-heavy scenes only | Low |
| Sync only at barriers | `fence-chain = 6` | Waits only after barriers, at list starts and for shared attachments; compute stays open across barriers (fewer encoders, less CPU) | GPU time **−15–35 %**; FPS **+0–15 %** (more in GPU-bound scenes); also cuts encoder CPU time | Flicker or corruption if a game relies on an unstated order |
| Signal finished frames sooner | `fence-early = 1` | A fence advances when the GPU finishes; retiring moves to a second thread | Less fence-wait time: **+2–8 %**, steadier pacing | Low |
| Skip memory traffic for discarded targets | `rp-discard = 1` | No load after, no store before a whole DiscardResource | **<2 %** | Garbage if a game reads what it discarded |
| Keep render passes open between command lists | `rp-carry = 1` | One pass across lists that draw to the same targets | **<2 %** (~19 MB/frame) | Low |
| Quieter logs | `quiet-log = 1` | No OutputDebugString copy, no census frames | **1–3 %** | Logs lose detail |

All figures are estimates worked out from the baseline counters above, not
measurements; only a device run with the switch on can confirm them. They do
not simply add up: once the render thread stops being the limit, the next one
(the game thread under x86 emulation, or the GPU) sets the frame rate. A
plausible result of async-submit + fence-chain 6 + fence-early + pso-async
together is **29 → 33–36 FPS** in the scenes of the baseline session, with
fewer stutters. "Render at 75% resolution" (Quick fixes › Unreal Engine: speed)
is separate: it cuts GPU time by ~40 % and pays off only where the GPU is
the limit.

## Next increments (source changes, after increment 1 is measured)

1. Where the 6 ms of `ExecuteCommandLists` goes: per-command-kind timing in the
   replay (a diagnostic first, then the hot spot).
2. Fewer encoders in `fence-chain = 1`: a compute encoder can stay open across
   a barrier that only orders UAV access (Metal's serial dispatch already
   orders it), cutting encoder CPU time and drains without mode 6's risk.
3. `pso-async` as the default for Unreal Engine games, if the pop-in it causes
   is acceptable.
4. Store side of attachment traffic: ~84 MB a frame stored and never used by
   the rest of the list.
