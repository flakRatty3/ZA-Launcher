# Lumiose Online coordinated updates

## Working on the experimental branch

The branch starts at [v0.1.38.6](https://github.com/flakRatty3/ZA-Launcher/commit/e773694c7178b28444def35b20ca20518edc1d22). See [the test results](UPDATE_BENCHMARKS.md) for timings and remaining checks. Keep experimental tests on a disposable install with a test release feed.

1. [Fork ZA-Launcher](https://github.com/flakRatty3/ZA-Launcher/fork) and clone your fork. From its root, run the commands below. The fetch also works if the fork only copied the default branch.
2. Make your changes on the new topic branch and run the local regression tests. Use Python 3.12 with lz4, capstone and unicorn available.
3. Commit your changes, push with `git push -u origin my-update-change`, and open a pull request against `flakRatty3/ZA-Launcher` with **experimental/unified-update-build-cache** as the base. Include the test results, prepared-unit counts, and whether the test used a cold or warm cache.

```powershell
git fetch https://github.com/flakRatty3/ZA-Launcher.git refs/heads/experimental/unified-update-build-cache
git switch -c my-update-change FETCH_HEAD
python -B -m unittest discover -s tools/lumiose -p 'test_*.py'
```

Start with `tools/lumiose/release_cycle.py` for download and rollback behavior, `auto_launch.py` for activation, and `object_cache.py` and `build_patched_game.py` for recompilation. The release tests run locally without production credentials. Before rollout, verify that the release endpoint serves the signed manifest and objects. The live manifest returned HTTP 404 during development.

## What the player experiences

A supported release arrives in one launch. The launcher checks one signed release, downloads the changed files, verifies them, and automatically restarts its Python process at most once on the successful path. The selected mod goes through one preparation attempt, including both the snapshot pass and the final isolated startup. An unchanged active version skips preparation. The game can still require a one-time base library build if the native runtime changes its game library ID.

A Windows update that changes the support files requires a full ZIP. The packaged build 16 fallback covers existing base installs when the live release feed cannot be reached. It does not apply to native Windows Recomp installs, unknown bundles, equal or newer active versions, or cards with a separate unprocessed relay download.

## Two release formats

| Format | Contents | Intended use |
| --- | --- | --- |
| 1 | Signed Python launcher files, mod, applicable map files, optional Windows Recomp mod offer | Normal releases and the initial rollout to clients that predate format 2 |
| 2 | Format 1 plus an exact Windows runtime descriptor | Upgrade the Windows executable and import library with the mod on compatible clients |

The existing stable entry.py and boot.py stay in place. Old clients reject format 2. Ship a format 1 transition release or distribute a full ZIP with this code before using format 2. A client already midway through an older launcher update finishes using its original protocol. A different sequence during that older restart is refused.

### Publisher procedure

1. This branch already includes the launcher changes. Maintainers with the separate operations tree can apply [the publisher patch](windows-runtime-publisher.patch) there. Use `git apply --check` from the directory containing `tools/update` before applying it. The public mod checkout alone does not include the operations scripts.
2. Build or select the exact Windows base ZIP for the target runtime. Confirm it carries the expected native launcher version, both identical import libraries, and approved dependencies. A changed launcher_app.py version string cannot upgrade a binary. Keep the reference module unchanged.
3. Choose a new sequence, a nondecreasing launcher revision and the actual four-byte mod version. A changed mod needs a higher version for the production publisher. The player-facing version is independent of this integer. Use the same reviewed mod bytes for the relay, release object and bundled fallback. For future fallback builds, update PACKAGED in release_cycle.py and the existing package_release.py approval table after verifying the actual build and version.
4. Run the existing dry publisher with the launcher source, base ZIP, mod, ELF, pack, Eden base, previous release and throwaway test key. Add --include-windows-runtime only for format 2. The publisher reads the executable and import library from the final audited full ZIP. It writes their objects before signing. The flag must be identical in dry and production runs. The default remains format 1.
5. Verify the release using the public test key and --tree pointing to the patched launcher source. The extra verification step compares the runtime objects and support fingerprint to the full ZIP. The existing publisher gates for sequence, ZIP identity, client parsing and preparation still apply. Keep production signing material on the release host.
6. Use a private staging install to exercise the release. Confirm the log shows one preparation, the expected platform and version, zero hook address misses and a working renderer. Launch again and verify that the active version is reused. Check an upgrade from the prior supported revision and a new installation separately. Test a cancelled setup and a forced rollback on disposable installs.
7. After release approval, publish the immutable objects first. Make the manifest and detached signature visible together. Verify that the configured live URL serves the matching pair and that every object is reachable. Keep the prior release available for recovery. Coordinate the relay's minimum version with actual player availability. A missing HTTPS feed leaves players on their existing ZIP or relay update paths.

Example verification commands from the operations root, using a Python environment with the existing publisher dependencies

```powershell
python -m unittest discover -s tools/update -p test_publish_release.py
python tools/update/publish_release.py --help
python tools/update/verify_release.py RELEASE_DIRECTORY TEST_PUBLIC_KEY.json --tree LAUNCHER_SOURCE
```

### Format 2 contract

The top-level lumiose_release integer is 2. windows_runtime contains exactly support_sha256, lasrecomp.exe and build/lasrecomp.dll.a. Each binary descriptor has only size and sha256. The root lasrecomp.dll.a gets the same verified bytes as the build copy. The support hash covers the ordered file list in selfupdate.RUNTIME_SUPPORT. A support mismatch defers the entire coordinated release to the full ZIP route. A Windows runtime update uses additional local space to back up the installed game library and ID. The outer Lumiose Online.exe bootstrap, CPython, Zig, other dependencies and arbitrary paths cannot be delivered by these binary descriptors.

### What activates or rolls back

* launcher_app.main opts into selfupdate.run with coordinated=True under the existing boot lock. Callers using the older low-level interface must supply the activation integration before opting in.
* selfupdate verifies the detached signature over the exact manifest bytes, channel, sequence and file constraints. release_cycle stages only changed objects. The map marker is removed before modifications and written last. A base map is never paired with a native Windows Recomp offer.
* A journal covers changed launcher, runtime, mod and pack files. It also records the activation pointer, config, launcher metadata, library IDs and any affected previous base library. The backups exclude player saves. The staged manifest digest and signature pin the restart to one release even offline.
* On resume the launcher verifies the pinned release and installed payload again. Incorrect or missing bytes fail closed. A cancelled player setup stays pending. A failed coordinated preparation goes to the boot shim for rollback. The boot shim records a failed sequence for 24 hours. Fix a bad release with a higher sequence.
* auto_launch validates the selected download hash and four-byte version, verifies active file hashes and compatibility, then commits launcher-state.json and the card launcher.json before process creation. The rollback set stays available until the launcher reports a healthy start. Prepare-only is a test mode and leaves the pending state for inspection.
* A successful startup check does not prove all gameplay paths or server interactions. Keep a separate multiplayer and save/reload test before general release.

## How the build avoids redundant work

1. Hash the generated C source and find a matching verified LASOBJ1 receipt anywhere in the completed base cache. Adding a hook often renumbers hundreds of files while their content stays identical. Verify the object bytes again. Ignore interrupted or unrecognized base caches.
2. For changed units, use a separate local object cache with a key derived from compiler bytes, runtime headers, build flags, CPU selection and game library identity. The Windows mod uses separate bootstrap and final caches. Rebuild the entry sources and relink so the current ID and imports are used.
3. Compare complete input blocks before walking individual changed instructions. Keep the external branch, entry label, hash, marker uniqueness and coverage checks. Unknown changes force fresh translation. Reuse exact mod translations on private copies, then run the name, camera, raid and animation checks as applicable.
4. Let game translation overlap final mod generation and compilation. Start larger game units first with bounded parallelism. Link in stable source order. Keep verified completed objects across failed compiles and prune unused entries after a successful link.
5. Check the result in an isolated offline runtime. The downloader and cache never ship player-generated code, game files or saves.

### Diagnostics and local testing

The primary log is logs/lumiose-launch.log. An unfinished preparation keeps detailed stage logs under lumiose/update-work/prepare-* or initial-*. Inspect build_patched_game.py.log for base, patched and rebuilt counts. The generated-unit counts exclude entry objects. Remaining work can include profile discovery, base generation, linking, local file I/O and startup.

The optional caches are lumiose/object-cache, lumiose/module-source and lumiose/generation-cache. With the game and launcher closed, move only these directories aside to force fresh work. Keep lumiose/versions, update-state.json, launcher-update, saved data and the extracted game intact. auto_prepare.py accepts --cache-root for an isolated writable test cache. LUMIOSE_READONLY_GENERATION_CACHE is a separate verified input.

From the launcher repository root, use the supported Python environment with lz4, capstone and unicorn installed. Run the full suite on Windows and repeat the platform-specific tests on Linux.

```powershell
python -B -m unittest discover -s tools/lumiose -p 'test_*.py'
```

The local release tests use a loopback HTTP server and a throwaway signing fixture. They cover an offline restart, changed release, corrupt downloads, an interrupted journal, wrong version, stale card, incompatible support, native rollback and activation without a second preparation. Cache tests cover renumbered chunks, torn object pairs, header and CPU invalidation, private source copies and byte comparison boundaries.
