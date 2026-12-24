# Verification results

## Measured on this Windows PC

The tests used a Ryzen 9 5950X, 32 GB RAM, the packaged Python 3.12 and Zig toolchain, local 2.0.2 game files and the reviewed 1.5.9 build 16 mod. Capture used an isolated save directory with networking disabled. This is a development benchmark on one machine.

| Test | Total elapsed | Generated game units reused | Generated game units compiled |
| --- | ---: | ---: | ---: |
| Initial preparation, fresh game translation, existing base objects | 350.72 s | 1,327 | 117 |
| Repeat preparation with cached game translation and objects | 55.06 s | 1,444 | 0 |
| Repeat with both mod source caches populated | 44.92 s | 1,444 | 0 |
| Game-library compile and link only, within initial pass | 63.5 s | 1,327 | 117 |
| Game-library compile and link only, within last repeat | 2.5 s | 1,444 | 0 |

The last repeat took about 87% less time than the initial pass. These timings compare progressively warmer caches during development. They do not measure the old launcher against the new one under identical conditions. The initial pass used the corrected object lookup before the later scheduling and source-cache refinements. The base library was already built in this timing series. On a clean machine, a changed base library ID or a new hook layout adds work.

The original name-based lookup found 248 matching units in a separate 1,444-unit local input. Source hashing located 1,326 before applying the Windows animation guard. After the guard, 1,325 could be linked from the base cache and 119 had to be built. The old full build was not timed. The linker still rebuilds the small entry objects, and the launcher still validates the result.

## Combined Windows release test

* Verified the v0.1.38.6 Windows ZIP against its published SHA-256 of b2968ce6390fcf4389794a5a127dbfa03450f1e33e7f7e707e9ccfe0a3f3725c. Used its actual executable, import library and packaged build 16 mod. The previous executable required a different game-library ID. In a scratch install, the runtime started rebuilding automatically and produced the expected new DLL and ID. The test harness stopped the first setup process during cleanup. A separate headless setup check then passed and produced the completion marker.
* Used the publisher's runtime object builder, a synthetic prior build 15 state, a test pack and a loopback release site with a test signature. Staged a new executable, the launcher changes, map and mod. Stopped the server before resuming. Verified offline restart and launched the updated Python layer in prepare-only mode.
* The new runtime used the freshly built base library. The game-library stage reused 1,328 objects, built 116 and linked in 67.0 seconds. The updated launcher prepared the mod once, passed offline startup, wrote the expected release and revision, then ran its checks again without a second preparation. Both launcher calls together took 159.6 seconds, excluding downloads and the prior base build. The harness directed game and compiler inputs to local test paths.
* Forced rollback restored the old executable and mod activation pointer. A separate automated test checked rollback of the game library. This was a staged test using separate setup and activation steps. A public GitHub upgrade, a full production signing run and a live multiplayer session were outside the test.

## Regression coverage

| Suite | Passed | Skipped | Failed |
| --- | ---: | ---: | ---: |
| Launcher | 241 | 4 | 0 |
| Publisher | 38 | 0 | 0 |

Two launcher skips were Linux-only. Two required symlink permissions unavailable on this Windows account. Tests cover dropped or corrupted objects, stale versions, a queued relay download, changed release data after restart, version mismatch, native package compatibility, journal recovery, rollback, warm builds and corrupted cache entries. The launcher patch was applied to a temporary index at the recorded base and reproduced the staged tree. The publisher patch passed an application check against the original operations files.

An isolated title-screen smoke check verifies version, hooks and rendering. It cannot rule out later gameplay crashes, driver-specific problems or multiplayer regressions. Exercise those paths with a staging server before rollout.
