# A52 sensor proxy for OBS · 27 December 2026 UTC

**Source recipe only.** No package build, upload, image change or handset
test. The [existing A52 integration](../README.md#sensor-discovery) supplied
the reference source hashes. Its service restart result covers that earlier
binary only.

## Which BengalOS is current?

| Evidence | Observed version | Meaning for the A52 |
| --- | --- | --- |
| [Installed A52](../README.md#december-default--27-december) | Default 0.26.1225.2, fallback 0.26.0925.2 on review27 | The phone renewed December after a normal startup and selected September after an unconfirmed one. Both use local extensions. |
| [Salsa recipes](https://salsa.debian.org/BengalOS-team/bengalos-recipes/-/commit/ae4df69b9933e105b9a57861303522320f7466d8) and [packages](https://salsa.debian.org/BengalOS-team/pkgs/bengalos/-/commit/577091b453c56d5959c3b2886b82d6b54246bcdf) | ae4df69b and 577091b4 on 27 December, package 0.0.7 | The December default uses eda3d79f and dbbf25bc. The [updated recipe](../README.md#prepare-a-configuration) passed configuration and simulated update checks. The new theme has no handset result. |
| [Official downloads](https://bengalos.phosh.mobi/#download) for [SDM670](https://bengalos.phosh.mobi/images/roaming/arm64/sdm670/), [SDM845](https://bengalos.phosh.mobi/images/roaming/arm64/sdm845/) and [QEMU](https://bengalos.phosh.mobi/images/roaming/x86-64/qemu/) | Latest listed full images 0.26.1226.1 | No advertised A52 image. Requests for the arm64/a52q and arm64/sm7125 indexes returned 403, which leaves their contents unknown. |
| [OBS source](https://api.opensuse.org/public/source/home:realni/bengalos) and [history](https://api.opensuse.org/public/build/home:realni/Debian_13/aarch64/bengalos/_history) | r2, srcmd5 `d73ad9842994ed8442f0aa4cfb0192a7`, build count 3 | [Log](https://api.opensuse.org/public/build/home:realni/Debian_13/aarch64/bengalos/_log?start=-1000) and [outputs](https://api.opensuse.org/public/build/home:realni/Debian_13/aarch64/bengalos) show 0.0.3 packages, no A52 image. Preserve this history. |

The [SDM670 manifest](https://bengalos.phosh.mobi/images/roaming/arm64/sdm670/BengalOS_0.26.1226.1.manifest)
and [SDM845 manifest](https://bengalos.phosh.mobi/images/roaming/arm64/sdm845/BengalOS_0.26.1226.1.manifest)
list bengalos-base 0.0.7+nb20261226.12480541. The installed December image lists 0.0.7.
All three list iio-sensor-proxy 3.9-1, libssc2 0.4.4-2.1 and hexagonrpcd
0.4.0-2. Matching packages do not establish device image compatibility.

## Repository requirement

The [project configuration](https://api.opensuse.org/public/source/home:realni/_meta)
enables Debian_13/aarch64. Its [Debian 13 base](https://api.opensuse.org/public/build/Debian:13/standard/aarch64/_repository)
lists proxy 3.7-3 and lacks libssc-dev. The disabled dtcheck target mixes
stable and testing. Leave both alone. Use a separate target with only
`Debian:Testing/standard` on aarch64 after approval.

The [Testing inventory](https://api.opensuse.org/public/build/Debian:Testing/standard/aarch64/_repository)
lists the [build dependencies](debian/control.in), including libssc-dev
and libssc2 0.4.4-2.1, plus hexagonrpcd and
[proxy 3.9-1](https://api.opensuse.org/public/build/Debian:Testing/standard/aarch64/_repository/iio-sensor-proxy.deb?view=fileinfo).
The solver, native build, Meson tests and generated library dependencies
still need checking. Testing moves. Verify the resulting dependencies
against each image, especially the earlier September libraries.

## Prepare offline

Use a clean public upstream mirror with the tag and both merge request
refs from the [existing fetch instructions](../README.md#sensor-discovery).
Run on the build host with Git, Bash, Perl, dpkg-dev, patch, tar and xz.
The fixture uses a disposable directory and a synthetic contact.

```sh
./prepare-source.sh "$upstream" --check
```

On 26 December the offline fixture applied both patches with dpkg-source,
checked the daemon and integration test SHA-256 values, parsed the package
name, version and contact, and unapplied both patches. A malformed digest
manifest failed. No source or binary package was built.

For a later source build, supply an approved public maintainer identity
and a new absolute output directory. Review the UNRELEASED entry first.

```sh
./prepare-source.sh "$upstream" "$out" "$public_contact"
cd "$out"
dpkg-source -b iio-sensor-proxy-a52q-3.9
```

Review only the resulting .dsc and the two tarballs it names as potential
OBS inputs. The script selects the upstream Git archive, two named diffs,
the [input driver fix](../sensors/input-proximity.patch) and explicit packaging files. Keep the device overlay, firmware, camera
material, keys, logs and local worktrees out of the source package.

On 27 December the offline check applied and removed all three patches.
The proxy, discovery test and input driver matched their expected hashes.
The [input driver fix](../sensors/input-proximity.patch) is local. The A52
uses a separately cross-built binary. There is still no OBS package.

## Provenance and activation

[3.9](https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/tree/0085ddf8ecb173a1c5fcf2344aa40e561125354f)
plus Jan-Michael Brummer's [!415](https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/merge_requests/415)
and Michael McAllister's [!418](https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/merge_requests/418)
are pinned in [prepare-source.sh](prepare-source.sh). Both proposals were
open. The [Debian copyright summary](https://metadata.ftp-master.debian.org/changelogs/main/i/iio-sensor-proxy/unstable_copyright)
says GPL-2, while upstream COPYING and daemon headers specify version 3
and Meson says GPLv3+. The [packaging notice](debian/copyright) follows
the file headers and retains separate test and manual terms. Review the
discrepancy before distribution. Packaging and notes used AI assistance.

The sole runtime payload is `/usr/libexec/iio-sensor-proxy-a52q`.
Debian owns the service, D-Bus policy and general SSC rule. For a future
image use the [profile staging logic](../sensors/stage.sh) to select the
new executable, retain the four-second delay and board matrix, and remove
the obsolete hotplug workaround. Choose one owner for the executable.
If installing the deb directly, adapt staging to skip the binary copy.
Avoid overlaying an older extension on the package. Verify the running
executable and first D-Bus reply on boot and wake before recommending it.
