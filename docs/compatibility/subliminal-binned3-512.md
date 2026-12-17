# Subliminal (UE 5.8.4): 512 MB Binned3 pool experiment

**Status, 17 December 2026: blocked on evidence. Not tested on a device. No IPA built.**
A guarded, opt-in loader for an in-memory patch is prepared, with host tests.
Its build table is **empty**: Subliminal's executable has not been examined, so
no Subliminal instruction, offset or byte is known. Nothing is pushed.

## Fixed points (do not change)

| Item | Value |
|---|---|
| Repository | https://github.com/Vaiskl/Madeira |
| Working baseline | `codex/pr-build-baseline` @ `3e57110b5c79850f6ccbaefb1ec12c3ee96dceba` (Build #6, Dreamcore on iPad Air M4 / iPadOS 27.3) |
| Experimental branch | `codex/subliminal-ue58-experiment`, remote head still `3e57110…` on 17 Dec 2026 (checked with `git ls-remote`) |
| Baseline CI run | https://github.com/Vaiskl/Madeira/actions/runs/50006776582 |

## The problem

`Subliminal-Win64-Shipping.exe` (Steam 2300840, UE 5.8.4) asks for a reservation of
`0xc00000000` bytes (48 GB) with `MEM_TOP_DOWN|MEM_RESERVE` and `PAGE_NOACCESS`.
The request fails with `STATUS_NO_MEMORY` (`c0000017`). After FEX maps its permanent
band at `0x7c00000000–0x8000000000` (16 GB), the largest free gap is 32 GB.

UE5's `FMallocBinned3` reserves 48 pools × 1 GB. Epic's build option
`USE_512MB_MAX_MEMORY_PER_BLOCK_SIZE` gives 48 × 512 MB = 24 GB, which fits.
The game was built without that option, so the layout has to be changed in its code.

## What the other UE 5.8 title showed (willfaust/Madeira#667)

These facts are from another game. **None of its offsets or counts apply here.**

- If only the reservation is shrunk, the game still commits at base + 44 GB, which is outside
  the shorter reservation (`c0000019`).
- In that build the stride is `1 << bsr(0x7fffffff)` (1 GB). The total is `lea r,[x+x*2]; shl r,4`,
  which is 48 × stride.
- The working fix changed every `mov r, 0x7fffffff` that feeds the stride computation to
  `0x3fffffff`, in arena init, alloc, commit, pointer → pool and free (12 sites in that build).
  If the two free-path sites are missed, the game asserts "Attempt to free an unrecognized
  small block".
- **Correction to the earlier handoff.** The author's final `shl r,3 → shl r,4` edits undo their
  own earlier `4 → 3` experiment. The unmodified executable already has `shl r,4`.
  Compared with the original file, the net change appears to be the constants alone: the total
  follows the stride automatically. The issue text does not state this outright, so it is an
  inference. It must be checked for Subliminal. Do not plan any `shl` change until the
  disassembly shows one is needed.

## Validation of the kit's probe (v1)

The two included tests pass (`python3 -m unittest`, 2 OK). On crafted inputs, v1 has these defects:

| # | Input | v1 result | Why it matters |
|---|---|---|---|
| 1 | `mov r12d,0x7fffffff`, 140 bytes of nop padding, `bsr rax,r12` | no BSR flagged | #667 warns that padding separates the free-path constants from their BSR. Those sites would be missed. |
| 2 | `cmp ecx,0x7fffffff`, then an unrelated `bsr edx,eax` | BSR flagged | It matches `0F BD` anywhere and ignores the register, so false positives result. |
| 3 | `C7 F8 imm32` | "possible mov r/m32" | Only ModRM `C0–C7` is `mov reg,imm32`. |
| 4 | `lea rdx,[rax+rax*2]; shl rdx,4` (unmodified shape) | 0 shift candidates | It scans for `shl r,3`, which is the author's own patched state, not the original. |

v1 also has no build identity (TimeDateStamp, SizeOfImage), no function bounds, no relocation
information and no anchor to Binned3 code. Its output is unbounded: it lists every `shl r,3`
in the executable with context. The kit's own fixture (`mov r12d,…; bsr eax,eax`) is not a
real stride site, because the BSR does not read r12.

## Probe v2 (in the kit, not in this repository)

`subliminal_allocator_probe_v2.py` uses only the Python standard library and is read-only. It reports:

- build identity and the full section table;
- whether the image has a `.bind` section. A SteamStub DRM wrapper encrypts `.text` on disk, so
  on-disk scans find nothing, and a load-time patch would see ciphertext and be refused by the hash guard;
- anchors: `MallocBinned3` strings and every RIP-relative LEA that references them, with the
  containing `.pdata` function;
- stride candidates: `mov reg,0x7fffffff` followed, inside the same function and within 256 bytes,
  by a BSR or LZCNT whose **source** is that register (padding allowed);
- total candidates: `lea r,[x+x*2]` followed by `shl r,imm`;
- hints of folded constants (`0x40000000`, `0x3fffffff`, `0xC00000000`, `shr/shl r64,30`) in the
  functions of interest, so a build where the compiler folded `FloorLog2` is noticed;
- relocations inside each function of interest;
- a bounded hex dump of each function of interest (1 MiB total cap), for disassembly elsewhere.

Tests: 11 pass. The tests cover v1's four cases, decoys, a `movabs` low dword, a BSR in the
next function, the dump cap, a PE without `.pdata`, and `.bind` detection.
On 150 MB of synthetic `.text` it runs in 1.8 s, against 4.6 s for v1.

## Where a runtime patch goes in Madeira

`map_image_into_view` (`build/ntdll-unix/virtual_ios.c`), right after `ios_fft_arena_patch`
(ml1299). By that point:

- relocations have been applied;
- the image protections are not yet set;
- the eager JIT-pool copy has not been made;
- code pages are private copy-on-write, so the file on disk is never written.

ml1299 (Final Fantasy Tactics' 64 GB arena) and the Social Club helper patch (`[sc-rph]`) already
use this point and pattern: identity check, exact or SHA-256 verified bytes, then writes into the view.

Other facts checked:

- **FEX code caching:** `EnableCodeCachingWIP` defaults to false, cache loading is a `TODO` in
  `ImageTracker.cpp`, and nothing in Madeira enables it. FEX translates the patched bytes.
- **`MADEIRA_X64_IMAGE_NOCOPY`:** the emulator runs the view itself, which is patched before it runs.
- **Reserve size:** `ios_oversize_reserve` (ml1298) applies only at 64 GB and above (`IOS_OVERSIZE_MIN`).
  A 24 GB reserve takes the normal path, as it did for #667 (`granted=24576 MB ok=1`).
- **CI caches:** neither `virtual_ios.c` nor `ConfigCatalog.generated.swift` appears in any
  `hashFiles` cache key in `.github/workflows/build.yml`. Changing them rebuilds no dependency cache.

## The prepared change (local branch, not pushed)

`[binned3-512]` in `virtual_ios.c`, read through the madeira.cfg key **`ue-binned3-512`**
(default 0; set it only in Subliminal's own game config). The patch is applied only when all of these hold:

1. the switch is on (read once per process; when it is off nothing else runs);
2. the file name, `TimeDateStamp`, `SizeOfImage` and code-section RVA, VirtualSize and
   SizeOfRawData match an entry of `ios_b3_builds`;
3. every listed range has the expected SHA-256, every site lies inside a range, the sites do not
   overlap, and each site holds its exact original bytes;
4. the image has no JIT-pool copy yet;
5. every page that holds a site can be made writable. All pages are made writable before any byte
   is written, so the patch is written completely or not at all.

Each refusal is logged as `[binned3-512] … not patched, <reason> (rva …)`. Success logs the site
count and the expected reserve (`0x600000000` instead of `0xc00000000`).
The change does not alter `NtAllocateVirtualMemory`, and it never touches the FEX band or
anything outside the image view.

`tests/host/check-binned3-512.py`:

- **Static checks:** one call site, after ml1299 and before the protections and the pool copy;
  default off; no allocation, mapping or file I/O in the patch code; the catalog entry exists.
- **Table lint:** this also applies to future entries. Lower-case `.exe`, identity complete, sites
  inside ranges with no overlap, only the trailing immediate changes, the reserve exactly halves
  and is at most 32 GB, no duplicate identity.
- **Compiled harness** of the production functions against a synthetic two-page image. The "off"
  and "on" modes run in separate processes. The harness checks Dreamcore and another executable,
  a DLL, the wrong stamp, size, section geometry or machine, a hash mismatch, a site that already
  differs, an existing or unmapped pool copy, a page that cannot be made writable, an exact
  success, and a refused second patch.
- **Mutation check:** writing inside the mprotect loop, removing the pool-copy check and skipping
  the hash compare are each caught.

All 290 host tests were run on the baseline and on the change (Linux container). The 289 existing
tests give the same pass/fail result on both; 54 of them fail on both because they need
macOS, Xcode or Swift. The new test passes.

## Exactly what is needed next

**From the owner (one of these):**

1. *Preferred:* the `Subliminal-Win64-Shipping.exe` file itself, from the installed copy. In a
   Steam layout it is typically under `…\steamapps\common\<game folder>\<Project>\Binaries\Win64\`.
   Share it privately in a chat. Do not commit it.
2. *Or:* the v2 report:
   `py -3 subliminal_allocator_probe_v2.py "<path>\Subliminal-Win64-Shipping.exe" --out subliminal_allocator_report_v2.json`.
   Share the JSON privately. If it prints the `.bind` warning, say so. The executable will then be
   needed after decryption, which is a separate step and is not covered here.

**For the engineer:**

1. Disassemble every reported function (for example with capstone or IDA). Identify each Binned3
   consumer of the stride: arena init (reserve size), per-pool base, alloc, commit and decommit,
   pointer → pool (`PoolIndexFromPtr`), free, realloc and `GetAllocationSize`, and any trim or
   validation path. Prove for each site that the constant reaches the stride and nothing else.
   Check whether the total is derived (no `shl` change) or folded.
2. Confirm that nothing else keeps a 1 GB assumption, such as an object field written once and
   read elsewhere, or `shr r,30`.
3. Fill one `ios_b3_builds` entry: identity from the PE header; verified ranges chosen to contain
   **no base relocations** (the v2 report lists them per function). Madeira maps images away from
   their preferred base, so a relocated byte differs on every load. Hash each range from the file
   (equal to the loaded bytes when relocation-free), and give each site its full instruction bytes
   before and after.
   Run `python3 tests/host/check-binned3-512.py`.
4. Push to `codex/subliminal-ue58-experiment` only. Run **one** manual `workflow_dispatch` on that
   branch. Record the SHA, run URL, artifact name and expiry.
5. On the device:
   - **Subliminal** (`ue-binned3-512 = 1` in its game config only): expect a `[binned3-512] … sites
     written` line, then a successful `0x600000000` reserve. No commit may fall outside it. Record
     the next blocking error, if any.
   - **Dreamcore** (key unset): startup must match Build #6.
   - Keep Build #6 installed or restorable.

**Risks still open:**

- each size class gets only 512 MB of address space, so a size class that grows past that fails;
- a Steam update changes `TimeDateStamp`, and the patch then turns itself off and logs why;
- shipping builds may ignore `-binnedmalloc2`; it is worth one cheap try, but do not rely on it.
