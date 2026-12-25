# BengalOS for Samsung Galaxy A52 4G

**SM-A525F · a52q · 25 December 2026** · [Hardware results](https://github.com/miromraz/samsung-galaxy-a52-linux/blob/master/FEATURES.md)

The phone runs BengalOS `0.26.0925.2`, Phosh, Linux `7.4.0-sm7125-a52q-review27` and libcamera a52q13. The December work here provides an image recipe and package checks. **There is no complete December image to install.** Keep review26 as the fallback on the development phone.

| Component | State on 25 December |
| --- | --- |
| [BengalOS recipes](https://salsa.debian.org/BengalOS-team/bengalos-recipes/-/tree/eda3d79ff05b0c571eb26bbfe5ab7f71d77bf13a) | The profile applied to the 24 December revision. mkosi v27.1 selected ARM64, Phosh, the A52 device tree, review27 and an ARM64 boot filename. |
| [BengalOS packages](https://salsa.debian.org/BengalOS-team/pkgs/bengalos/-/tree/dbbf25bc606eb3cebbedaa08926968d900d82a40) | Built twelve architecture-independent packages at version 0.0.7 on Debian forky. Installation and boot remain untested. |
| [Kernel package](kernel/package.sh) | Built a private ARM64 package from the review27 artifacts and two rebuilt sensor modules. The kernel, configuration, device tree and 817 other modules matched review27 byte for byte. |
| [Camera probe](kernel/probe.patch) | Retry the complete sensor ID read once on timeout. All five cameras registered on a hardware boot. Only simulated bus errors exercised the retry. |
| Call audio | Installed the ALSA profiles and voice helper as a system extension. One silent call-mode session selected the earpiece and closed cleanly. The modem reported no SIM. |
| Wi-Fi | Disabled the development service that rebooted the phone when the router disappeared. The replacement checks for an idle interface and repeated empty scans. Simulated failures passed. Live network loss remains untested. |
| Location | The September recipe lacked the installed filter for false fixes. The new profile carries the filter and limits the raw GPS socket to GeoClue and root. The access change is live on review27. An outdoor fix still needs verification. |

## Prepare a configuration

Use a fresh checkout and an empty output directory on a build host with the BengalOS build dependencies and [mkosi v27.1](https://github.com/systemd/mkosi/tree/v27.1). Run these commands from this directory. The scripts do not install anything on a phone.

```sh
git clone https://salsa.debian.org/BengalOS-team/bengalos-recipes.git recipes
git -C recipes checkout --detach eda3d79ff05b0c571eb26bbfe5ab7f71d77bf13a
./prepare.sh recipes
bash tests/test-wifi-recover.sh
python3 -B tests/test_fixgate.py
mkdir -p packages
packages=$(realpath packages)
cd recipes
./bengalos-builder.py ../build --version 0.26.1225.2
mkosi -C ../build --profile image-immutable,device-a52q,phosh --package-directory="$packages" --dependency= summary
```

The version above labels the local configuration. The summary checks settings only. The [builder change](preserve-links.patch) preserves symbolic links to files supplied by packages at image build time. The profile includes no debug login or fixed radio country.

For the private kernel input, run `kernel/package.sh ARTIFACT_DIRECTORY MODULE_DIRECTORY` from the package output directory using an absolute script path. It checks hashes, module names, build type, kernel compatibility and dependency resolution. The [probe test](kernel/test-probe.py) takes a kernel repository with the local branches `a52q-review27` (`48d4b75f8`) and `a52q-review27-probe` (`e2cef1d0c`). The full kernel tree for these builds is still under review.

A complete image also needs device firmware, matching board data and DSP services, compatible camera and PipeWire packages, signing material and a tested recovery path. Private inputs, device data and build products are excluded. The hardware results above cover individual extensions on the existing system. A new image still needs an independent boot trial.

## Linux patch review

- The [initial device tree](https://github.com/torvalds/linux/commit/e3738a846e67c27bb0ca0e0c5f0bff73e0a65d49), [grip sensor](https://github.com/torvalds/linux/commit/f3203edeeeb769f636fac890198e9538368e9723) and [label cleanup](https://github.com/torvalds/linux/commit/9f5f09bd5a8581bc46dca29fab48a2704277e8ec) overlap the development tree.
- The [thermistor change](https://github.com/torvalds/linux/commit/286c11fc35dcd121fed499cbab4ca5f0dbc9f35d) assigns THM3 to the connector. The [Samsung A52 battery description](https://github.com/LineageOS/android_kernel_samsung_sm7125/blob/927608463640a9867c95bc05d44cfab3f24e4fe1/arch/arm64/boot/dts/samsung/drivers/atoll-sec-a52q-battery-common.dtsi#L244) and local measurements support the battery assignment. Kept the local mapping pending a controlled comparison.
- The [remote processor v4 series](https://kernelthread.org/t/20261211-sm7125-samsung-remoteprocs-v4-0-6373edc3cf60%40gmail.com) overlaps local protection-domain mapping. The compute DSP root domain entry is missing in review27. Firmware names and masks also differ. Recovery after a DSP stall still needs a separate hardware trial.

The recipe overlay derives from the BengalOS contributors' [GPLv3 recipes](COPYING) and the A52 integration in the local recipes revision `f7b92c492923cd869a30c80d34e70f093e6d2ed5`. The kernel changes retain the licensing of the affected drivers. Integration, tests and documentation used AI assistance.
