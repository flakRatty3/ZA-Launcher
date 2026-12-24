# Integrated Gym League

Pair this runtime with the Lumiose Online module built with `VMP_GYM` and the multiplayer relay. Rebuild the native launcher including `runtime/services/fs.c` and `runtime/ui/launcher.mm` with the publisher's Windows build environment. The Python update alone cannot add the runtime layer to an already compiled executable.

Set `"gym_league": true` in the experimental installation's `lumiose/config.json` for supported releases. Leave it out to disable. This does not modify the original image, user mod settings or saves. Launch through Lumiose Online. Direct game starts do not receive the enable flag.

On first use the launcher reads the user's original 2.0.2 files, applies the bundled delta and validates 76 outputs before publishing a versioned cache under `save/sdcard/lumiose/league/v1/romfs`. It checks the cache on later starts. To repair a damaged cache, close the launcher, move the v1 folder aside and reopen. Keep source images, reconstructed files and player data out of release artifacts.

The runtime validates the game index and individual files, mounts the layer before user mods and lets the existing RomFS code remove the corresponding packed references. It keeps a private copy of the trainer table in memory. The highest non-egg level of the launch party determines the nine ace levels with bonuses of 1, 2, 2, 3, 3, 4, 4, 5 and 7, clamped to 10 through 100. Teammates are one level lower. A missing party or unsupported index disables the layer.

For a new content version, run `python tools/lumiose/build_league_delta.py INSTALL EXTRACTED RESOURCE_ROOT` against a clean game and the matching authored resource tree. Refresh the package digest in `league_assets.py` and the native resource hashes and level offsets in `runtime/league_manifest.inc`. Use a new cache version for changed content. Check output with `python -m unittest test_league_assets test_entry test_model_catalog` from `tools/lumiose`.
