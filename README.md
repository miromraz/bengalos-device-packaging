# BengalOS device packaging

This inventory links the Samsung Galaxy A52 4G, Google Pixel 4a and Gemini PDA ports to their historical [openSUSE Build Service packages](https://build.opensuse.org/project/show/home:realni). The goal is to make the source behind each package easy to identify before rebuilding it.

**No installable release is endorsed here.** None of the three kernel packages below matches the corresponding [recorded running build](https://github.com/miromraz/mobile-linux#kernel-and-userspace). Do not flash these artifacts based on an OBS success badge.

[Galaxy A52 development profile · 27 December 2026](a52q/README.md) covers the newer BengalOS packages, the kernel changes and the December default with dm-verity on `/usr` and automatic fallback to September.

## Debian 13 ARM64 · 19 December 2026

All listed packages reported success on [Debian_13 / aarch64](https://api.opensuse.org/public/build/home:realni/_result?repository=Debian_13&arch=aarch64). The source revision and OBS source identifier matched the latest build history for each row. The build logs and binary listings identify the outputs. Git links point to the revisions recorded in `_scmsync.obsinfo`.

| Component | OBS source and revision | Package version | Comparison with device records |
| --- | --- | --- | --- |
| Galaxy A52 4G (a52q) | [linux-sm7125-mainline r20](https://api.opensuse.org/public/source/home:realni/linux-sm7125-mainline/_scmsync.obsinfo?rev=20) · [14fb539f](https://github.com/miromraz/linux/tree/14fb539f0cb3eaf1435582e22534156f13bc7e0d) | `7.3.0-rc5-sm7125-1` | Earlier base for [n10](https://github.com/miromraz/linux/tree/3fd252ea85cc9fdb126367d64ae740c40f4e0c78). The similarly named [linux-sm7125](https://api.opensuse.org/public/build/home:realni/Debian_13/aarch64/linux-sm7125) builds 6.14.7. |
| Pixel 4a (sunfish) | [linux-sm7150-v728combined r1](https://api.opensuse.org/public/source/home:realni/linux-sm7150-v728combined/_scmsync.obsinfo?rev=1) · [56319b1e](https://github.com/miromraz/linux/tree/56319b1e6c12cecd49de033852b0e0f15fccb1f3) | `7.2.8-sm7150-20261107.2+combined1` | Earlier audio and modem integration. The full `integ5h` source remains under review. |
| Gemini PDA | [linux-gemini-next42 r1](https://api.opensuse.org/public/source/home:realni/linux-gemini-next42/_scmsync.obsinfo?rev=1) · [a4424076](https://github.com/miromraz/linux/tree/a442407698d1e71a677ea596fa34a67a7904db26) | `7.1.3-mt6797-next42` | Predates [next75](https://github.com/miromraz/linux/tree/d8129aa8de8c43bf5c98d99f645a5bbb6df934ed). |
| Gemini U-Boot | [u-boot-gemini r2](https://api.opensuse.org/public/source/home:realni/u-boot-gemini?rev=2) | `2026.10+gemini.32c7ef6` | Older archive. Keep the [paired stage builds](https://github.com/miromraz/mobile-linux/tree/main/verification#gemini-pda) together. |
| BengalOS | [bengalos r2](https://api.opensuse.org/public/source/home:realni/bengalos?rev=2) | `0.0.3` | Includes base, Qualcomm hardware support and SM7150 integration packages. A complete device image requires additional work. |

## Check a package before rebuilding

Use the [read-only OBS inspection tool](https://github.com/miromraz/mobile-linux-tools) to check all five packages together.

These read-only requests show the current source, build history, artifacts and end of the build log. Substitute a package name from the table.

```sh
pkg=linux-sm7125-mainline
api=https://api.opensuse.org/public
build="$api/build/home:realni/Debian_13/aarch64/$pkg"
curl -fsSL "$api/source/home:realni/$pkg"
curl -fsSL "$build/_history"
curl -fsSL "$build"
curl -fsSL "$build/_log?start=-1500"
```

Compare the selected history entry's `srcmd5` with the source listing. If the source has moved, request the historical revision with `?rev=N`. For Git imports, use the recorded commit even when the branch has advanced.

For a new candidate, preserve the old package and pin the full source commit, packaging changes, kernel configuration, device tree and toolchain. Record the OBS build number, build log and SHA-256 digests of the final packages. Before recommending installation, verify the boot chain and recovery on the exact model and publish a dated feature test record. Keep private firmware and device calibration out of public build inputs.
