# BengalOS for Samsung Galaxy A52 4G

**SM-A525F · a52q · 27 December 2026** · [Hardware results](https://github.com/miromraz/samsung-galaxy-a52-linux/blob/master/FEATURES.md)

The A52 starts BengalOS `0.26.1225.2` with Phosh. Since 29 December the kernel is `7.4.0-sm7125-a52q-review33`, with newer camera and video drivers added since. Older sections below name the build they were tested on. On 27 December this private ARM64 build became the default, then with review27 and libcamera a52q13wb3. The phone automatically fell back to September (`0.26.0925.2` on review27) after an unconfirmed start. The menu retains review26 as a separate kernel option.

| Component | State on 27 December |
| --- | --- |
| [BengalOS recipes](https://salsa.debian.org/BengalOS-team/bengalos-recipes/-/commit/f24cc3297f19ce405df13bddaa7b7bca3d3c0137) | The installed image uses the 24 December revision. On 1 January a complete image was built from the 31 December revision with the [updated profile](#prepare-a-configuration). It passed the [image check](#check-a-private-image) and started in QEMU. The phone has not run it. |
| [BengalOS packages](https://salsa.debian.org/BengalOS-team/pkgs/bengalos/-/commit/4c9b80c20a5c02c3d7e0f4cb3e0fcbf441a91148) | The installed image includes the base, Phosh and Qualcomm support packages at 0.0.7. The January image uses the same packages built from the 31 December revision. |
| [Kernel package](kernel/package.sh) | Builds a private ARM64 package from the review34 artifacts. Kernel, device tree and all 825 modules come from one source tree. The phone runs this build since 1 January. Its third edition, from the same night, fixes two display faults (finished pictures were refused about twice a minute, and the picture counter jumped) and keeps the watchdog on during a restart: a phone that hangs there starts again after two minutes. |
| [Depth exposure](kernel/gain.patch) | On 27 December the September system booted with GC5035 driver `008ead9e5`. It accepted the requested 53.26× gain. Exposure mismatches fell from 52 in 55 decisions to zero in 307. The test covered the depth stream only. |
| [Camera probe](kernel/probe.patch) | Retry the complete sensor ID read once on timeout. All five cameras registered on a hardware boot. Only simulated bus errors exercised the retry. |
| [Camera bus startup](kernel/cci-start.patch) | On December review27 the main camera timed out while the controller was already awake. With the new driver all five sensors used the extra reset before their first read and registered on three boots. Intermittent failures remain possible. |
| Sensor discovery | With the updated service, the first query found the accelerometer, light sensor, compass and proximity input. The first query at boot passed on September. December reported the same four capabilities. A wake test restarted the service and found all four again. |
| Call audio | [GNOME Calls and audio changes](#call-audio) installed. A simulated incoming call switched the real amplifiers and microphone gain. The phone restored the previous mic even when another client selected the voice profile first. In a second simulated call, both screens showed Mute on and all 302 transmit gain readings were zero before unmute. Ending one of two simulated calls kept the other in voice mode. On an isolated lock screen, Hang up reached the selected caller. No SIM or live speech test. |
| Wi-Fi | Disabled the development service that rebooted the phone when the router disappeared. The replacement checks for an idle interface and repeated empty scans. Simulated failures passed. Live network loss remains untested. |
| [Location](#satellite-positioning) | The updated September extension on review27 delivered an indoor GPS fix in 48.8 s. The raw socket is restricted to root and GeoClue. GNOME Maps displayed the current position in an isolated session after reboot. Desktop Location is off. Normal permissions and outdoor accuracy remain open. |

## Call audio

On 27 December, BengalOS 0.26.1225.2 on review27 reported speakerphone on while the lower amplifier remained muted. The [callaudiod patch](calls/speaker.patch) uses the [A52 amplifier controls](calls/a52-speaker.h) because speaker and earpiece are separate profiles. The first build (`e0587e45`) switched both amplifiers on and back to the earpiece while keeping the earpiece profile. It checks the active voice path and refuses to switch with headphones plugged in. The next build (`6f87d9fc`) cleared stale D-Bus speaker status in a simulated hang-up with HiFi restored first.

The unmuted mic initially delivered digital silence. The [voice profile](device-a52q/mkosi.extra/usr/share/alsa/ucm2/Samsung/a52q/VoiceCall.conf) now opens the voice path after the mic is configured. Local capture worked, went silent on mute and resumed. The phone loaded the voice profile from its system extension at boot. Headset changes, speech at the other end and echo cancellation still need hardware tests. The patched daemon is a separate user-session installation on the test phone. Building the profile alone does not install it.

To build the daemon, use [Debian’s callaudiod 0.1.99 source](https://deb.debian.org/debian/pool/main/c/callaudiod/callaudiod_0.1.99.orig.tar.bz2) with SHA-256 `3938d8f7c03eef659120ad2549e9790d184ae586a744461d2b819127f5b8c2cc`. From the extracted source tree with `calls` pointing to this repository’s `a52q/calls` directory, run the following on an ARM64 builder with the upstream build dependencies.

```sh
cp "$calls/a52-speaker.h" src/
patch -p1 --fuzz=0 < "$calls/speaker.patch"
patch -p1 --fuzz=0 < "$calls/restore-profile.patch"
patch -p1 --fuzz=0 < "$calls/transitions.patch"
patch -p1 --fuzz=0 < "$calls/external-profile.patch"
patch -p1 --fuzz=0 < "$calls/source-mute.patch"
patch -p1 --fuzz=0 < "$calls/reconnect.patch"
patch -p1 --fuzz=0 < "$calls/resume-route.patch"
patch -p1 --fuzz=0 < "$calls/process-route.patch"
patch -p1 --fuzz=0 < "$calls/ready.patch"
meson setup build --prefix=/usr -Dbuildtype=release
ninja -C build -j1 src/callaudiod
cc -Wall -Werror -O2 "$calls/test-speaker.c" -lasound -o build/test-speaker
build/test-speaker
```

The [test](calls/test-speaker.c) simulates amplifier controls and injected faults. The ARM64 control test passed under QEMU. The patch targets the A52 only. AI assistance was used for implementation and verification.

### Sound server restarts

On 27 December an [isolated test](calls/test-loss.c) on the A52 interrupted three requests before PulseAudio could reply. With the earlier code, the mode request failed promptly but the mute and speaker requests got no reply. Both device numbers remained cached. The [connection fix](calls/reconnect.patch) cancels pending requests, reports unknown state, and looks up the devices again. With `850e64f8`, all three requests returned failure on disconnect, card removal or removal of both endpoints. A private instance of the daemon reconnected to an empty PipeWire server.

On the regular December desktop, restarting `pipewire-pulse` with the voice microphone muted kept transmit gain at zero in 586 readings. After hang-up the service selected the wrong desktop microphone. The [route fix](calls/resume-route.patch) keeps the previous profile name for the same card if voice mode is still active, then checks availability before choosing it. Both speakerphone and earpiece use the same PulseAudio port on this phone. The service now checks the amplifier settings as well.

After reboot into BengalOS 0.26.1225.2 on review27 with `1de67c08`, the same service process recognized speakerphone and the muted microphone after the restart. All 607 transmit gain readings were zero while muted. Unmute worked and hang-up restored the original Mic2 profile. Only the PulseAudio compatibility service restarted. No SIM, remote caller or continuous audio recording.

The [ARM64 fixture](calls/test-transitions.c) covers device renumbering, replacement, an unavailable profile and a return to desktop audio. Use `bash test-transitions.sh recovery` in the [cross-build layout](calls/test-transitions.sh). The [loss injector](calls/test-loss.sh) uses a private, empty server with synthetic device IDs. Keep it away from desktop sockets.

### Answering and hanging up during an audio outage

Apply [interrupted mode changes](calls/interrupted.patch) after `owner.patch` in the GTK 4 copy of libcall-ui used by GNOME Calls. Phosh only observes these switches.

On 27 December, when a private audio service exited before applying each switch, Calls `d0e1ed3a` left desktop audio active after answer and voice audio active after hang-up. Calls `5ef625e0` read the replacement’s mode and completed each missing change once. The dialler cancels pending recovery when the last call ends or a new call starts. It allows up to six checks for a replacement still discovering its sound card.

In further private sessions on the A52, a lost reply after a successful switch caused no duplicate write. A quick hang-up cancelled recovery of a pending answer. A delayed sound card became usable and an explicit refusal caused no retry.

With the real `0e60b1e1` daemon and a dummy call, answer recovered but hang-up left voice mode active. On a private bus without any audio server, that daemon reported desktop mode and a muted microphone at startup. The [startup fix](calls/ready.patch) reports all three settings as unknown until device discovery.

After reboot with callaudiod `fe2c2238`, a relay stopped the real service just before forwarding the dummy call’s hang-up switch. The dialler read unknown, then voice mode. It requested desktop mode once, closed both voice paths and restored Mic2 without manual intervention. The relay simulated a missing D-Bus reply. No SIM or remote speech test.

### When the call audio service exits

On 27 December, both screens kept Mute and Speaker pressed after a simulated service exited. Even after its replacement reported an open microphone and speakerphone off, the buttons stayed pressed. Apply the [service owner patch](calls/owner.patch) in both copies of libcall-ui after their respective Resume patches. The controls clear and become unavailable during the outage. Each screen reads the replacement’s state and ignores late replies from the previous process.

On the regular desktop, replacing callaudiod `1de67c08` during a muted speakerphone session left the microphone muted but selected Mic1 on hang-up instead of the original Mic2. The [route change](calls/process-route.patch) keeps the previous media profile in a private file in the user’s runtime directory during voice mode. The service checks that the profile is available on the A52 card before selecting it. Run `bash test-transitions.sh process` in the same cross-build layout to check the file permissions, replacement process and fallback behavior.

On the A52 after reboot, Calls `d0e1ed3a` and Phosh `5539eaef` requested activation on a private bus during a simulated call. All four buttons cleared and became unavailable during the gap. After the replacement appeared, both screens followed changes from the other.

In a separate test on the regular desktop, the test program requested activation of the replacement `0e60b1e1` process. Both amplifiers kept their speakerphone settings. Transmit gain was zero in all 985 readings while muted. Unmute worked and hang-up restored Mic2. No live call, remote audio or physical touch test.

### Repeated audio requests

On 27 December the [ARM64 test](calls/test-transitions.c) reproduced four faults with simulated PulseAudio replies. The service tried to unmute an idle microphone, accepted a refused switch, left a caller waiting after a lookup error and issued two writes for overlapping requests. The [updated service](calls/transitions.patch) reads the active profile before cleanup and processes requests in order. The same test passed under QEMU, including failed writes, cancellation and headset fallback.

On the phone, service `65215917` answered paired requests to enter and leave voice mode. Mic2, the speaker, volume and mute settings returned automatically. Two more hang-up requests left the muted desktop mic muted. These six requests used the real session bus without placing a call. Failure injection and counting profile writes were confined to the simulator.

A second test found that `65215917` requested an unmute before it knew whether the switch back to desktop audio had succeeded. If the switch failed, the voice path could still be open. Build `b369ea91` left mute alone during hang-up and read the new input’s initial mute state. The simulator confirmed that rejected and failed switches issued no unmute request.

After a muted hang-up, the next voice session showed **Mute** on. A closer check on 27 December found that the old voice profile briefly inherited the desktop microphone gain. Four nonzero readings spanned 14.56 ms after both voice streams were prepared.

The updated profile sets transmit gain to zero before connecting the microphone. Two dummy calls used the installed audio service and the actual microphone controls. Calls and Phosh ran on an isolated display. All 302 readings taken with the voice streams prepared on the second call showed zero gain before explicit unmute. Unmuting from Phosh restored gain to 84. Both hang-ups restored desktop audio. Sampling gaps reached 30.55 ms. This cannot exclude shorter changes or establish what a remote caller hears.

The [virtual ALSA card test](tests/test-voice-ucm.py) also found that the headset microphone setup ran after voice startup. The profile now inserts it before startup. Run `python3 tests/test-voice-ucm.py` with alsa-utils and alsa-ucm-conf installed. The test substitutes marker commands for mixer writes and the voice helper. A physical headset remains untested.

### When another app changes audio

WirePlumber can select the voice profile before the dialler asks for it. On 27 December, selecting that profile from a separate client on the phone left the service reporting desktop mode. On hang-up Mic1 replaced the original Mic2. The [profile change](calls/external-profile.patch) tracks the last available desktop route and checks the active profile. Build `9394cd7b` restored Mic2 and also respected a different mic chosen before the dialler finished hanging up. The test used the real sound server and simulated the timing of a modem event.

That build could still report **Mute** on while the microphone was live. A second client unmuted the source and restored transmit gain to 84, but the service kept reporting mute. The [source change](calls/source-mute.patch) tracks microphone updates and sends explicit requests even when its cached state already matches. In a dummy call with `cb9113de`, both Calls and Phosh followed external changes. Their own buttons also switched the gain between 0 and 84. Hang-up restored desktop audio. No SIM or remote speech test.

To run the [cross-build check](calls/test-transitions.sh), put both test files beside the extracted `source/` and configured Meson `rel/` directories. Generate the D-Bus headers by building the daemon. With ARM64 pkg-config paths and QEMU configured as in the script, run `bash test-transitions.sh baseline` after the first two patches, `bash test-transitions.sh prior` after the third, `bash test-transitions.sh external` after the fourth and `bash test-transitions.sh` after the fifth. The fourth reproduces false mute success when the cached value is stale or the server refuses dispatch. The final test also checks a reply for a replaced source.

### GNOME Calls

On 27 December, builds of the original GTK 4 and GTK 3 call screens kept the Mute and Speaker buttons pressed after a simulated refusal. The [UI patch](calls/call-ui.patch) waits for confirmation and ignores replies for replaced calls. Both controls now have accessible names. The [widget fixture](calls/test-call-ui.c) uses the upstream dummy call and provides its own audio callbacks.

The first patched build of GNOME Calls was `71ccdb39` from the [installed source revision](https://gitlab.gnome.org/GNOME/calls/-/commit/469920879396600f45dfa4b2390a8c9443b16d77). Apply the UI patch with `patch -p1 --fuzz=0` from the root of its [pinned libcall-ui](https://gitlab.gnome.org/World/Phosh/libcall-ui/-/commit/3a2044f8e7c45387954ed35d22c6b6309e6751d6) before building Calls. The original plugins remain on disk. The latest Calls launcher selects the patched `mm` plugin described below. A user service override selects the patched executable on the matching December installation. The app and daemon changes are separate from the image recipe.

In a private desktop session on that phone the dummy provider received a simulated incoming call. With simulated replies, both controls stayed off after refusal and switched on after acceptance. With requests relayed to audio service `6f87d9fc`, Mute reduced microphone gain to the minimum. Speaker enabled both amplifiers and switching back restored the earpiece. The first hang-up selected Mic1 instead of the previous Mic2. In a separate dummy call without button changes, the [profile fix](calls/restore-profile.patch) in callaudiod `b82bad16` restored the original devices, gains and mute settings on hang-up. The earlier [profile test](calls/test-profile.c) applies before the third patch and covers the fallback when the saved profile becomes unavailable.

### Lock-screen calls

On an isolated display on the A52, Phosh `7cef4633` answered and ended a dummy call through the accessibility interface. Muting in Calls left the lock screen showing a live mic. Switching on Speaker in Phosh left Calls showing it off. Both programs also requested the same audio profile at the start and end of the call.

The phone first started Phosh `0b3647fc` and Calls `6633f4a8`. Both followed the audio service’s state changes in the simulation. Each change could be reversed on the other screen. Calls selected voice mode once and restored the normal mode once. The test used simulated audio replies. Touch, ringing, real callers and interaction with the live lock screen remain untested.

For these builds, apply each patch with `patch -p1 --fuzz=0` inside the corresponding libcall-ui source directory, in the order shown.

| Consumer | Source and patches |
| --- | --- |
| GNOME Calls 51.1 | Use the revision and libcall-ui pin above. Apply [call controls](calls/call-ui.patch), [state updates](calls/peer-state.patch), [GTK 4 cleanup](calls/gtk4-dispose.patch) and [shared voice mode](calls/overlap.patch). At the root of GNOME Calls apply [answer timing](calls/selector.patch), [caller labels](calls/selector-name.patch) and [call removal](calls/end.patch) in order. |
| [Phosh 0.59.0](https://gitlab.gnome.org/World/Phosh/phosh/-/commit/8aea91172d696e8310cf1f7accd8abad396dff9a) | Use its libcall-ui v0.1.5. Apply [call controls](calls/call-ui.patch), [accessible names](calls/phosh-actions.patch), [profile ownership](calls/phosh-mode.patch) and [state updates](calls/peer-state.patch). Only use this combination with Calls managing audio profiles. |

On 27 December the A52 started Phosh `3987065d` with Calls `6633f4a8`. Apply [call proximity](calls/phosh-proximity.patch) and [feedback shutdown](calls/phosh-feedback.patch) at the root of the Phosh tree. The first patch fixes a sensor request that survived a quick hangup. The second keeps the feedback library available until notifications have been cleared.

On the phone’s isolated display, a simulated call ended before the sensor replied. The new shell released the request immediately. During another call it requested the sensor again when the service restarted, including a restart while a reply was pending. Three simulated near readings produced three screen covers. The shell exited without the earlier feedback assertion. A call on the live lock screen and physical ear detection still need testing.

Phosh [`6a079e8f`](https://github.com/miromraz/bengalos-device-packaging/commit/e32dcdd2449eab417cb1b2487da61803eff39e17) started on 27 December with Calls `37dd44cf`. Apply [lock-screen call handling](calls/phosh-calls.patch) after the two Phosh patches above. In the previous shell, opening the first of two call notifications and pressing **Hang up** sent the request to the second caller. With the new shell it went to the first. The test used a virtual pointer and an accessibility action in a private Phoc session with simulated callers. It did not place a call.

On 27 December the A52 booted Calls `f19559cc`, the ModemManager plugin `7f801e7d` and Phosh `14e1f22c`. Apply [modem number updates](calls/mm-id.patch), [contact refresh](calls/ui.patch) and [call history](calls/history.patch) to Calls after `end.patch`. Build the `mm` provider along with the dialler. Apply [number changes](calls/cui-id.patch) last inside **both** libcall-ui trees. The [contact test](calls/test-ui.sh) takes two Calls source directories, one after `end.patch` and one after `ui.patch`. It compiles the relevant methods against GLib with a simulated contact cache.

The previous modem plugin mistook a property notification for a phone number. The old call screen stayed on Unknown and the saved record stayed blank. On the A52, the updated dialler followed two simulated number changes and cleared the history entry’s number on withdrawal. After reboot, seven changes from the simulated modem left a single ended call with no number. In a separate trial before installation, the lock screen showed Unknown, the first number, the second number and then Unknown again. The contact name stayed empty. Both trials used isolated displays and synthetic identities. There was no SIM or carrier test.

**Call waiting on 27 December.** Calls `f19559cc` with the previous plugin requested that a simulated modem turn off call waiting. It then hung up the second call without anyone pressing a button. [Calls `1daa0354` with plugin `b2d04993`](https://github.com/miromraz/bengalos-device-packaging/commit/46497d28c5c4470e543900c4129c2211a712c271) left the setting alone. The A52 booted both with Phosh `91828d88`. All tests used simulated callers on private displays.

Apply [waiting calls](calls/waiting.patch) after the caller ID changes, and [the Phosh capability check](calls/phosh-resume.patch) after the lock-screen changes. Apply [GTK 4 Resume](calls/cui-resume4.patch) in the dialler’s libcall-ui and [GTK 3 Resume](calls/cui-resume3.patch) in Phosh’s libcall-ui after `cui-id.patch`. Run `bash calls/test-waiting.sh /path/to/patched/Calls` with GIO development files for the [64 state pairs](calls/test-waiting.c).

[ModemManager’s HoldAndAccept](https://www.freedesktop.org/software/ModemManager/api/latest/gdbus-org.freedesktop.ModemManager1.Modem.Voice.html) chooses a waiting caller before a held one. The command takes no caller ID. The dialler checks the selected call against the modem’s list before switching and refuses ambiguous requests. A network change after the check can still affect which call the modem selects. In the private session the first switch failed on purpose. The second press of Answer succeeded, and a duplicate request during the switch produced no extra modem command. Phosh sent one request to resume the held caller in a separate session. The single outgoing call limit remains. Carrier switching, touch and speech need a real SIM test.

**Resuming after hang-up.** Calls `1daa0354` left the voice profile selected but lost the first caller’s controls when the second caller hung up. [GTK 4.24.1 clears the visible child](https://github.com/GNOME/gtk/blob/4.24.1/gtk/gtkstack.c#L1796-L1797) when it removes that page. Apply [the call window fix](calls/survivor.patch) after `waiting.patch`. Calls `ce5a812e` selects a live page immediately when the foreground call ends. After reboot, two simulated callers shared the same number. Answer connected the second call and put the first on hold. After the second call ended, Resume brought back the first. The dialler requested desktop audio only after the last hang-up.

In a separate test, Phosh `3987065d` opened a call the dialler had asked it to defer. It also released the simulated proximity sensor when a waiting caller hung up even though another call remained connected. The first candidate kept the alert hidden and the sensor claimed through the handover. After reboot, the installed shell respected the visibility change, showed a call answered during the delay, returned to the held caller and released proximity on service loss. A replacement service could reuse a call path without supplying visibility hints.

On the build host, run `bash calls/test-phosh-calls.sh /path/to/phosh /path/to/meson-build` after building the patched source. This [GLib test](calls/test-phosh-calls.c) uses the generated D-Bus proxy and simulated call changes. It checks which call Phosh selects, when a deferred alert becomes visible and how earlier versions of Calls without visibility hints behave.

The [nightly build job](https://salsa.debian.org/BengalOS-team/bengalos-debs/-/jobs/10912494) recorded the clone time but could not describe the Phosh commit. The selected revision was the latest on main at that time. All 109 embedded resources, 127 exported symbols and 39 shared library names matched the installed shell. The phone retains the original shell for fallback.

On 27 December, Calls `78f6149b` (51.1-4699208+a52q3) started alongside Phosh `3987065d` on review27. With two simulated calls active, the earlier dialler requested desktop audio when the first call ended. The installed update kept the real voice path open and the microphone muted at that point. Hanging up the last call closed the voice path and restored desktop audio. The reverse order and declining a second call used simulated audio replies. Carrier call waiting still needs testing.

The new dialler counts calls that need voice audio. Incoming calls start using it on answer. A held call keeps it. The ARM simulation checked the state label, an answer within the 100 ms alert delay and cancellation during that delay. These cases still need a modem test.

For the [offline checks](calls/test-overlap.sh), use two copies of the same Calls source with the first three GTK 4 patches applied. Apply `overlap.patch` and `selector.patch` to the second copy only. To include interruption checks, use the fully patched dialler as the second copy. From `a52q/calls`, run `bash test-overlap.sh /path/to/first /path/to/second` with GCC and GLib development files. The test extracts the affected functions. It uses real GLib notifications and timers with simulated labels and audio replies.

On 27 December, [Calls `37dd44cf`](https://github.com/miromraz/bengalos-device-packaging/commit/b2369048c5baa1df505fccc842f9d57537bcc4ef) (51.1-4699208+a52q4) started with the same Phosh and audio service on review27. In the two-call test, **Show calls** exposed a row with the dummy number and another with **Unknown**. Previously the button had no accessible name. The older dialler sent two missed-call alerts after two local declines. The candidate sent none. After installation, activating **Hang up** on an incoming dummy call also produced no missed-call alert. These tests used an isolated display, simulated sound service and a private notification receiver. No carrier call or touch input was involved.

For the [label](calls/test-selector.sh) and [removal](calls/test-end.sh) checks, start both trees at the earlier `selector.patch` revision. Apply `selector-name.patch` and `end.patch` only to the second. Pass the trees in the same order to each script. With GLib and GIO development files, these checks simulate a provider dropping a call before its final state change, a delayed alert, a late update and a duplicate removal. They also check object release, elapsed time and genuine missed calls. Those checks used the original modem plugin.

## Satellite positioning

The [bridge](device-a52q/mkosi.extra/usr/lib/bengalos-a52q/loc-follow.py) sends positions to GeoClue only when the modem reports a valid fix. After 30 seconds without NMEA it stops the session at the next 10-second check. The next connection starts a fresh session. Applications need Location enabled in Settings.

On 27 December the A52 started using a five-second grace period after the last reader disconnects. The previous bridge waited about two minutes. A quick reconnect kept the existing GPS session alive. After the last reader closed, the modem acknowledged shutdown and the service exited in 5.18 seconds. A new connection returned GPS data in 1.55 seconds. This measures stream startup. A position fix can take longer. The effect on battery life is unknown.

The [assistance timer](device-a52q/mkosi.extra/usr/lib/systemd/system/a52q-gnss-assist.timer) runs two minutes after boot and then every 12 hours, independently of app requests. The [helper](device-a52q/mkosi.extra/usr/lib/bengalos-a52q/gnss-assist.py) downloads satellite orbits when the cache needs a refresh. It uses synchronized system time or checks for agreement between two network time servers. At a positioning request it also gives the modem a coarse starting point from the configured time zone. That hint stays on the phone.

The 26 December recipe includes both helpers and the timer for future builds. The December image `0.26.1225.2` predates this change. The 48.8 s measurement came from the running September system with its updated extension.

On 27 December the bridge began checking each sentence in a batch individually. It rejects missing or invalid fix times and out-of-range coordinates in the fix sentence. The test phone booted review27 with this filter. In an isolated application session, the first indoor fix took 8.5 s with assistance retained. GeoClue delivered ten updates, none before a fix. The session used a temporary Location preference and left the desktop setting off.

Run `bash tests/test-gnss.sh` from this directory on a Linux build host with Python 3 and systemd. The [test](tests/test-gnss.sh) checks the declared packages, synthetic fixes, assistance messages and systemd configuration. It applies the socket and timer presets under a temporary root. Both pinned recipe revisions passed offline. With the profile’s Python GI, QMI and QRTR bindings installed, run `python3 -B tests/test_gnss_idle.py` for [twelve socket tests](tests/test_gnss_idle.py) using a real GLib loop and a simulated modem.

### Location in Phosh

On 27 December the A52 started two GeoClue agents at login. Phosh reported Location off, but GeoClue’s demo agent advertised exact accuracy and Clocks was an active client. The GPS receiver stayed idle. With all position sources disabled in a separate test, GeoClue 2.8.2 accepted a client after the demo agent started even though the simulated desktop setting was off.

The A52 Phosh profile [disables automatic startup of the demo agent](device-a52q/mkosi.extra/etc/xdg/autostart/geoclue-demo-agent.desktop). Phosh handles the Location switch. The mask applies to all desktop sessions on this profile. Use it only with a desktop that supplies its own agent. The December test phone uses an extension for this change. After reboot, Clocks was running, GeoClue refused a new request because Location was off, and there were no active location clients. The setting stayed off. The change passed both recipe checks, but a fresh image has yet to boot with it.

### GNOME Maps

On the phone, enable **Location** in Settings before asking Maps for your position. The September system test on 27 December used a separate desktop with temporary permission and no network access. The installed Maps 51.2 received eleven GPS updates on review27 after reboot. The first indoor fix took 62.7 seconds. Three checks found the marker in view at the latest position. No update arrived before a valid fix. On the December system, a follow-up offline session received eleven updates and showed eight matching marker positions.

In a separate December test, the installed Phosh shell controlled Location in a private desktop session on the phone. Maps received eleven updates from the GPS receiver. Nine showed the marker at the latest position. Turning Location off hid the marker while Maps stayed open. GeoClue closed its connection to the GPS feed and refused a new request. At the time of this test, the bridge still used the two-minute idle timer. Delivery with Location turned on in the regular desktop, outdoor accuracy and tracking while walking remain untested.

With simulated movement, the position could change in GeoClue while the Maps marker stayed behind. The GNOME Maps process held a reference to its finished initialization task. The [client fix](maps/gclue-init.patch) clears the weak pointer when initialization finishes so later fixes notify the app. A moving test on Debian forky reproduced 17 duplicate completion warnings with the original library and none with the fix. The phone had two warnings before the change and none after. The replacement is private to the Maps process. Other apps still use the system library.

The device profile now requests the distribution’s `gnome-maps` package. All three supported mkosi configurations selected it. The September system uses an extension and the December image predates the package change. Avoid overlaying the old Maps packages on a newer image. The library fix is a separate step for the tested Maps 51.2 and GeoClue 2.8.2 combination.

To reproduce the ARM64 client on a Debian cross-build host, use the [pristine Debian source tarball](https://deb.debian.org/debian/pool/main/g/geoclue-2.0/geoclue-2.0_2.8.2.orig.tar.bz2), Meson, Ninja, GLib development tools and ARM64 headers, pkg-config and a cross compiler. The [preparation script](maps/prepare-client.sh) checks the source archive and patched file. Run from this directory.

```sh
maps/prepare-client.sh geoclue-2.0_2.8.2.orig.tar.bz2 client-src
maps/build-client.sh client-src client-build --cross-file maps/arm64.ini
aarch64-linux-gnu-strip --strip-unneeded -o libgeoclue-2.so.0 client-build/libgeoclue/libgeoclue-2.so.0.0.0
```

The test image uses the resulting file only under `/usr/lib/aarch64-linux-gnu/gnome-maps/`. Keep the distribution’s system copy intact. The patch applies to Red Hat’s LGPL-2.1-or-later client code by Zeeshan Ali (Khattak). AI assistance was used to develop and test the change.

<a id="full-resolution-jpeg-photos"></a>

## JPEG photos

On the test phone, close other camera apps and open **A52 Photo**. Hold the phone upright. The viewfinder runs whenever the app is in front, as in Samsung’s, and stops when it is not. The screen stays on meanwhile. After two minutes without a touch or a photo the app closes, also as on Samsung. For a single shot, choose a mode and tap **Take photo**. The viewfinder keeps running. Keep still until it moves again. In the 64 MP and 32 MP modes it stands still for about two seconds in good light. In less light the photo is a normal one, made larger, and the app says so. Samsung's camera does the same. Tap the small picture beside the button to open the saved JPEG in Loupe, or look in **Pictures → A52 Photo**. The round button on the other side changes between the front and the back camera. Only the front preview is mirrored.

Two quick presses of the power key open the app, as on stock. [a52-camera-key](camera-key/a52-camera-key) does that, a small user service that reads only this key. Its udev rule goes to `/etc/udev/rules.d`, the unit to `~/.config/systemd/user`. On a locked phone the camera opens above the lock screen, without unlocking it. It then shows only what was taken since, and nothing that would open another app or a question: no QR codes, no Video, no Reset. A touch on the small picture shows the photos one after another, a swipe changes between them. The close button or the power key ends it. This needs [gtk4-layer-shell](https://github.com/wmww/gtk4-layer-shell) 1.3 (`gir1.2-gtk4layershell-1.0` in Debian), or its library and typelib in `~/.local/lib/a52-layer`.

| Mode | When to use it |
| --- | --- |
| Main Photo · 16 MP | The default. The rear camera chooses one, three or five frames according to the light. HDR stays off. |
| Front Photo · 8 MP | The selfie camera, one frame. |
| Main · 64 MP | Full resolution on the rear camera, for good light. |
| Front · 32 MP | Full resolution on the selfie camera, for good light. |
| Ultra-wide · 12 MP | Fit more of the scene into one frame. |
| Macro · 5 MP | Try a close-up about 4 cm away in good light. |
| Main Night · 16 MP | Hold still for a longer exposure sequence. Night combines twelve frames, or six if memory is low. In good light the camera combines six frames as HDR. |
| Main HDR · 16 MP | For still subjects in good light. The December extension enables this option. Allow several seconds for six frames. If the merge fails, try Main Photo. |
| Main Portrait · 16 MP | Stay 1 to 1.5 m from the subject. The depth camera helps blur what is behind it. Touch the preview to choose what stays sharp and set **Blur** from 0 to 7. |
| Front Portrait · 8 MP | A selfie with a blurred background, which the preview shows live. Hold the phone upright and look at the camera. Set **Blur** from 0 to 7. The two keys above choose the narrow or the wide angle, and a wide photo has 12 MP. |
| Main Pro · 16 MP | Set shutter speed, ISO, focus and white balance by hand, each on its own, or leave them on **Auto**. Edges in focus turn green while your finger is on the focus slider. Adjust five tone settings during preview. |
| Main Panorama | Tap **Start sweep**. Turn slowly in one direction: left, right, up or down. A strip over the viewfinder shows the panorama so far, and a frame shows where the next picture goes. It turns yellow when the phone leaves the way. Tap **Finish**, or go on until it stops at 330°. Touch **0.5×** for the ultra-wide camera, which stops at 320°. |

Main and Front look for faces in the automatic modes if the private Samsung face service is running. As in Samsung’s app, faces then count for exposure, white balance and focus. On 29 December a test picture of a face reached the photo in Photo, Night, HDR, Portrait and Front, and metering raised the gain from 18.8 to 20.2. A real face has not been photographed yet. The preview draws no frames around faces. A52 Video does the same in normal recordings. With the test face, clips from all four cameras at up to 4K kept every picture, and so did 55 seconds of 1080p on Main. Slow motion, 1080p60 and the stabilized modes record without face search.

Touch the picture in Photo, Night or HDR, on any camera, and a slider with a sun comes up below the ring. It makes the photo darker or brighter, from −2 to +2 EV in steps of 0.1, and hides three seconds after its last use. The next touch starts from 0 again, as on stock. **Main Pro** has the same range under **Brightness** while **Shutter** or **ISO** is on **Auto**. The preview keeps running while you change it. The camera meters the scene again at capture. An explicit EV request records the signed compensation in EXIF. The automatic path leaves out the manual ISO tag.

On 27 December, the [exposure test](tests/test-photo-ev.py) on December review27 compared −1 and +1 EV in each mode using automated controls on a private display. Both previews and both pairs of 4624 × 3468 JPEGs responded in the expected direction. All four files decoded and carried the requested compensation. The [helper tests](tests/test-photo-pro.py) covered all nine settings offline. Exact calibration and the remaining seven settings on the phone are unverified.

**Main Portrait** runs the depth camera beside the main one. The [helper](photos/portrait.py) picks the depth picture closest to the photo and hands both to a private blur program in `~/.local/lib/a52-portrait`. That program needs a library from the phone’s own Samsung firmware and a calibration of the phone’s two lenses. Neither is included here, and without them the app leaves the mode out. If the depth camera or the blur fails, the app saves the normal photo and says so. The preview shows no blur. The largest face stays sharp, or whatever is in the middle if there is none. Touching the preview overrides both. On 29 December the [window test](tests/test-photo-window.py) on December review33 saved two blurred 4624 × 3468 JPEGs in 3.0 and 4.3 s while the preview kept running. In a separate picture of a room a near object stayed sharp and the room behind it was blurred. A person in daylight and a comparison with Samsung’s app remain open. The [offline test](tests/test-portrait.py) covers the fallback.

**Front Portrait** needs no depth camera. A private program in `~/.local/lib/a52-portrait-front` finds the faces and the person with Samsung’s own library and network, then blurs the rest. It uses files from the phone’s own Samsung firmware, which are not included here. Without them the app leaves the mode out. If there is no face in the picture or the program fails, the app saves the normal photo and says so. The preview shows the blur and follows the slider, one picture late. If that part fails, the preview goes on without blur. On 29 December the phone blurred a test portrait in 2.1 s and saved it as an upright 3264 × 2448 JPEG. The result matched the reference run exactly. In the [window test](tests/test-photo-window.py) nobody was in view, and the app saved the normal photo with that note while the preview kept running. With the test portrait in place of the camera picture, the live blur took 31 ms for each preview picture, and one is due every 83 ms. A real face, a phone held sideways and a comparison with Samsung’s app remain open.

In **Main Pro**, **Shutter** goes from 1/6000 to 10 s and **ISO** from 50 to 3200, in Samsung’s steps. Set only one of them, and Samsung’s metering chooses the other. **Metering in Pro** in the options menu says what the automatic part goes by, as in Samsung’s app: the whole picture with more weight on the middle (**Centre**, the default), the whole picture evenly (**Matrix**) or only the middle (**Spot**). The choice works while the preview runs, is remembered, and is written into the photo. On 1 January the same scene came out 0.94 EV darker with **Matrix** than with **Spot**. It needs the camera library and the exposure service of 1 January. For exposures longer than 0.1 s the preview keeps to 0.1 s and raises its gain instead. Only the photo itself takes the full time. **White balance** goes from 2300 to 10000 K in steps of 100, with the colour gains that Samsung’s library gives for this phone. They come from the private `white-balance.json`. Changing shutter, ISO or white balance restarts the preview, **Brightness** does not. **Focus** is a slider from 0 to 10 dioptres (one divided by metres) that moves the lens while the preview runs on, or automatic. As in Samsung’s app, [edges that are sharp](photos/filters.py) turn green while the finger is on it; photos never have them. So far a drawn picture has shown the green edges, not a real scene. **Reset** returns everything to automatic. Focus distances are estimates. The [helper](photos/pro.py) checks exposure, gain, manual lens commands and selected white balance gains before saving. A photo with ISO set by hand records it in the JPEG. All this needs the camera library, the exposure service and the sensor driver of 31 December.

On 31 December the [window test](tests/test-photo-window.py) (`hands`) took nine photos in one session in a dim room: all automatic, only 1/90 s, only ISO 800, 1/50 s with ISO 400 and 5500 K, only 0.5 s, only 1/10 s, and 1, 2 and 10 s at ISO 50. Every file had what was set, and the viewfinder came back by itself. When Samsung’s metering runs out of time in the dark, its gain may end up to 11 % above the chosen ISO. A time set without an ISO is 0.13 % longer than chosen, because the metering counts with a slightly different clock.

For live adjustments in **Main Pro**, choose **Contrast**, **Highlights**, **Shadows**, **Saturation** or **Tint** below the exposure controls. Move the slider from −10 to +10. Zero leaves that setting neutral. The app keeps the other values when you change sliders. Negative tint adds green and positive tint adds magenta. The preview stays open. It needs `libyuv.so.0` from Debian’s `libyuv0`. The command also accepts `--contrast`, `--highlights`, `--shadows`, `--saturation` and `--tint` with `--mode pro`.

On 27 December, the [installed tone test](tests/test-photo-tone-ui.py) on December review27 changed all five controls in two previews. With saturation at −10, tint of −8 and +8 gave the expected chroma values in two decoded 16 MP JPEGs. Both previews shifted in the same direction. The [offline tests](tests/test-photo-tone.py) check each level separately. The curves are specific to this app. A matched Android comparison and physical touch remain open.

The installer copies the helper. The app only offers Pro with a valid private `pro.json` beside it in `~/.local/lib/a52-photo-ui`. The conversion between ISO and gain and the focus endpoints are specific to the installed driver. The optional [white balance presets](recording/white_balance.py) use the existing private A52 Video profile. Neither profile is included here.

On 27 December the [installed app test](tests/test-photo-pro-ui.py) on December review27 changed the preview from 1/1000 to 1/100 s and saved a 4624 × 3468 JPEG at ISO 400. The reported exposure was 9.997 ms. The last focus write matched the 1 m setting and the processing gains matched the 6500 K preset. A separate command used 1/40 s, ISO 800 and the closest focus setting. Both JPEGs decoded. This checks settings and file output. Sharpness, color accuracy, touch and longer exposures remain open. [Offline tests](tests/test-photo-pro.py) cover mismatched settings and EXIF.

The focus slider counted evenly in dioptres between the two calibrated lens positions. Its far end then left a distant ceiling softer than autofocus did. An optional `lens` entry in `pro.json` now holds the lens position for each distance in centimetres, from 10 up, as Samsung's focus library uses it. Infinity is its last row, the hyperfocal distance. On 1 January 2027 the slider's far end moved the lens to 251 on the phone, next to the 256 that autofocus chose for the ceiling. Before it stopped at 301. The same run moved all five tone controls with simulated touches on the real screen. The saved JPEG had the tint that was set, and Reset brought the next one back.

Panorama uses the engine of Samsung's own camera app, with that app's rules. [panorama.py](photos/panorama.py) hands it the camera's 3840 × 2160 pictures and draws the strip. Exposure and white balance stay as they are when the sweep starts. The engine finds the direction by itself. It stops when the phone turns back or sees too little detail, and keeps what it has from two pictures on. After 20 seconds without a new picture nothing is saved, as on Samsung. It runs in a closed box without network or devices, in `~/.local/lib/a52-panorama/root`. Its files come from Samsung's app and are not included here. The [rules test](tests/test-stitcher.py) uses a stand-in for the engine. The [window test](tests/test-stitcher-window.py) runs the real window, camera and engine on the phone and gives the engine a film of a drawn room. A sweep by hand is still open.

Without that engine the app joins the pictures itself, sideways only. It then needs at least two matching views and stops after 12 views or 30 seconds. To include this in a fresh installation, build the [stitcher](photos/panorama.c) on an ARM64 builder or cross-compile it with an ARM64 compiler. Place the resulting file beside [panorama.py](photos/panorama.py) before running the installer. From this directory on the builder, run

```sh
aarch64-linux-gnu-gcc -std=c11 -O3 -fPIC -shared -Wl,-z,now,-z,relro -fstack-protector-strong -Wall -Wextra -Werror photos/panorama.c -lm -o photos/libpanorama.so
```

The [stitcher](photos/panorama.c) projects overlapping views onto a cylinder. The 1448-pixel focal length is an estimate. Hold the phone level and aim for detail in good light. The app discards a sweep if you switch away during capture. The [geometry test](tests/test-panorama.py) uses a generated scene. On 27 December the [GTK test](tests/test-pano-ui.py) on the A52 joined five generated views into a 2572 × 1708 JPEG with the first build. With the revised preview and actual camera, a stationary scene produced a single view and no file. A handheld sweep, visible seams and exposure changes still need assessment.

The [launcher](photos/a52_photo.py) needs the installed command below. It uses GTK 4, PyGObject, GStreamer with the libcamera plugin and the [preview helper](recording/gst_run.py). With those in place, run [install-photo-ui.sh](photos/install-photo-ui.sh) as the desktop user. It validates the desktop entry and refuses to replace an existing installation. On 27 December the [GTK test](tests/test-photo-ui.py) switched from Main to Front and saved a 6528 × 4896 JPEG in temporary storage on the phone. The headless session simulated focus. In a separate test, Photo stopped its preview when another window took focus. Touch, physical app switching, screen locking and the normal Pictures folder remain untested.

Since 30 December the viewfinder shows the camera's own 1440 × 1080 pictures, 30 per second. [camera_view.py](photos/camera_view.py) lends them to the window from the camera process and [finder.py](photos/finder.py) turns them upright on the graphics chip. The Portrait modes keep the smaller preview. The 64 MP and 32 MP modes have the large one without zoom. There a touch on Main also counts for the photo. Zoom with two fingers or the buttons up to 10×. The menu in the title bar has the picture shape (3:4, 9:16, 1:1 or Full), a timer of 2, 5 or 10 seconds and grid lines. It keeps your choice. The sizes are the ones Samsung lists for this phone. Portrait and Panorama ignore the shape. Front starts with the narrow angle at 8 MP, **1×** is the wide one at 12 MP, as on Samsung. **0.5×** is Ultra-wide. The photo is cut out of the full picture and enlarged to the same size. Touch a point to focus and meter there, touch it again to end that. As in Samsung’s app it also ends by itself, after three seconds at the earliest: when the scene under the touch changes, which Samsung’s own exposure library decides, or with the next photo. In a steady scene it stays. A touch and its end set **Brightness** back to 0 EV, except in Pro. On 1 January a touch held through 4.5 s of steady light and went 0.15 s after the phone’s lamp came on. This needs the camera library and the exposure service of 1 January; without them a touch stays until the next photo, zoom or touch. A **long press** on Main locks the place, as in Samsung’s app: once the exposure has settled, usually after about 0.6 s, focus, exposure and white balance stay until the next touch, through photos and changes of light. So does a touch of the padlock above the yellow square, and a second one ends it. **Brightness** still works. A zoom lets go of focus and white balance only. In Portrait the sharp place is locked with it, and the padlock gives that back to the camera. Food and the other cameras have no lock, and the flash does not fire with one. On 1 January three photos with a lock differed by 0.000 EV when the phone’s lamp changed and by 1.00 EV at −1 EV, with the same white balance; without it the lamp made 0.4 to 0.9 EV. In **Main Pro** a long press locks what is not set by hand, and with focus and exposure both automatic it shows two marks, as in Samsung’s app: the square for the focus and a circle with a sun for the exposure. Pull the circle to another place, and the exposure follows that while the focus stays. Then the square can be moved too. Where they meet they are one again. In the [window test](tests/test-photo-window.py) (`apart`) the circle on a place 1.5 EV lighter made the photo 0.8 EV darker. This needs the camera library of 1 January. In the [window test](tests/test-photo-window.py) (`zoom`), preview and JPEG showed the middle of the 1× picture on Main at 2× and 4× and on Ultra-wide at 2×. Zoom needs `session/libgstlibcamera.so` from the photo library with the fix that keeps settings made while streaming. Photos that need no cutting or enlarging are compressed by the phone's own JPEG encoder through [jpeg_encoder.py](photos/jpeg_encoder.py). It takes 85 ms instead of 240 ms for 16 MP. Without that kernel driver GStreamer does it. The effect of a touch still needs a test in good light.

Pull the shutter button down and hold it for a burst of up to 30 photos. The same menu has Samsung's twelve colour filters with a strength from 0 to 10, in the Photo modes of every camera. [filters.py](photos/filters.py) applies them on the graphics chip to the viewfinder and to the photo. The colour tables are Samsung's `.sel` files from `/system/cameradata/preloadfilters/Sel` of the stock firmware and not part of this repository. Copy them to `/var/lib/a52q-camera/filters`, named like `vivid_warm.sel`. Without them the menu has no filters. On 30 December viewfinder and JPEG had the same colours in room light. A filter adds 0.1 s to a 16 MP photo and a burst takes 7 instead of 8 to 10 photos a second.

The volume keys are the shutter in both apps. In A52 Photo a key held down does the same as the button pulled down. **Volume keys** in its menu can make them zoom instead, .1× a step, or leave them to the sound of the phone. A52 Video follows that choice. All of this is as in Samsung’s camera.

**+** beside the filters makes one from a picture you choose, like “My filters” on the stock camera. It takes the colours of the picture, is called “Filter 1”, “Filter 2” and so on, and A52 Video offers it too. The bin deletes it. Pictures need at least 300 pixels on the short side. [my_filter.py](photos/my_filter.py) gives the picture to Samsung’s own library, which works on the processor in the same kind of closed box as beauty, in `~/.local/lib/a52-my-filter/root`. Its files come from the phone’s own Samsung firmware and are not included here. Without them the two buttons are hidden. On 31 December a filter was ready 2.4 s after the choice on the phone, and the viewfinder and the photo had its colours. Two things differ from Samsung’s app: the whole picture counts instead of a cut-out you can move, and filters have no names of your own.

The menu also has Samsung’s four beauty settings from 0 to 8: smoothness, skin tone, jawline and eyes. Front and the back cameras keep their own. As in Samsung’s app in Europe, selfies start with smoothness 2, the back cameras with none, and Front corrects a too red skin tone even at 0. Set smoothness to 0 for the plainest selfie. [beauty.py](photos/beauty.py) hands the viewfinder and the finished photo to Samsung’s own engine, which finds the faces itself and leaves everything else alone. It runs in a closed box without network or devices, in `~/.local/lib/a52-beauty/root`. Its files come from the phone’s own Samsung firmware and are not included here. Without them the menu has no beauty settings, and if the engine fails, the picture stays as it is. Beauty is on in Photo, Night, HDR and Portrait on Front and in Photo, HDR and Main Portrait on the back. As in Samsung’s app, 64 MP photos and bursts go without. On 31 December the [window test](tests/test-photo-window.py) put a painted portrait in place of the camera’s picture. Front and Main kept 30 viewfinder pictures per second at 10 ms each, and beauty added 0.3 to 0.5 s to a photo. The Portrait preview does not show beauty yet, only the photo. A real face and a comparison with Samsung’s app remain open.

In Photo on the back cameras the app looks for a QR code twice a second, as Samsung’s does. A bar over the viewfinder then shows the address or text for 10 seconds, with **Open** for web addresses and **Copy** for everything. For a Wi-Fi code it shows the name and copies the password. Nothing opens by itself, and the bar shows the real host of an address. Switch it off with **QR codes** in the same menu. [qr.py](photos/qr.py) uses the zbar library that comes with GStreamer’s plugins. On the phone it finds a code within half a second and the viewfinder stays at 30 pictures a second.

About once a second it also looks for a document. A yellow outline marks the page and a **Scan** button appears. That takes a photo and shows it with its four corners. Drag them if needed. **Save scan** cuts the page out, straightens it and keeps only that picture, as Samsung's app does. **Documents** in the menu switches the search off. [scan.py](photos/scan.py) asks Samsung's own libraries, in the same kind of closed box as beauty, in `~/.local/lib/a52-docscan/root`. Their files come from the phone's own Samsung firmware and are not included here. Without them there is no scanner. On 31 December the [window test](tests/test-photo-window.py) (`page`) put a drawn page in place of the camera's picture. The outline appeared 0.8 s after the start with corners off by 0.4 %, straightening and saving took 1.6 s and the viewfinder stayed at 30 pictures a second. With the scene detector below it only searches where there is text, as Samsung's app does. **Auto** takes the photo by itself once a large page has stayed still for two seconds. **Extract text** in the same window reads the page with Samsung's own text reader and lights its words on the page, as Samsung's app does. Touch a word or drag over several to choose them, pinch for a closer look, then **Copy**. This needs the reader of 1 January or later. A drawn page with 31 lines of English took 17 s, while the viewfinder kept running. The reader knows fifteen languages and scripts. Czech is not among them, so its accents come out wrong. Real paper still has to be tried.

**Voice control** is off at first, as on stock. When it is on, saying Smile, Cheese, Capture or Shoot works like a tap on the shutter button, in English only. [voice.py](photos/voice.py) opens the microphone while the viewfinder runs and gives the sound to Samsung's own detector in a closed box without network, in `~/.local/lib/a52-voice/root`. If the [sound processing](#a52-video) of clips is installed, it comes first, as on stock, and words may be half as loud. Nothing is recorded. Its files are not included here, and without them the choice is not shown. On 31 December the [window test](tests/test-photo-window.py) (`voice`) took a photo with Main and one with Front about 0.7 s after the word, and the microphone was closed once the choice was off. With ten synthetic voices the detector heard 37 of 40 words and never mistook another phrase for one. A person has not tried it yet.

**Scene optimizer** recognises what is in the viewfinder, such as food, flowers, a cat or the sky, and finishes the photo for that, as Samsung's app does. It works in Photo on Main and Ultra-wide while no filter and no beauty is on, and is on at first. The same step finishes every HDR photo of the back cameras. [scene.py](photos/scene.py) asks Samsung's own libraries, again in a closed box, in `~/.local/lib/a52-scene/root`. Their files are not included here either. Without them photos are saved as before. On 31 December the [window test](tests/test-photo-window.py) (`scene`) put a picture of a cup in place of the camera's. It was recognised 1.4 s after the choice, the step took 0.8 s for a 16 MP photo and 1.1 s in HDR, and the viewfinder stayed at 30 pictures a second. As in Samsung’s app, a flower gets 0.4 EV less light, unless it is so dark that the app suggests Night. The test (`flower`) measured 0.43 EV between a photo with and one without the optimizer. With parfocal the white balance follows some scenes too, by 1 to 3 % in red or blue, as in Samsung’s app. The factors come from `~/.local/lib/a52-scene/colours.json`, which is not included here, `{"4": [1.1, 0.9]}` with the detector’s number, red and blue. Real scenes still have to be compared.

**Shot suggestions** in the menu looks for a better picture in what Main or Ultra-wide shows and leads there, as Samsung's app does. It is off at first. A ring stands in the middle, and a white disc shows where to point the phone. With the disc in the ring and the phone straight, a yellow line goes across the picture and the photo is yours to take. Nothing is taken by itself. It rests while the zoom moves, a countdown runs or a document or code is in view, and from 20x on. The level line makes way for it. [suggest.py](photos/suggest.py) asks the libraries that Samsung's app uses, again in the closed box in `~/.local/lib/a52-scene/root`, and the switch is only there if they are. Their files are not included here. On 1 January the [window test](tests/test-photo-window.py) (`tips`) put a part of a larger landscape in place of the camera's picture and moved it the way the disc pointed: the first answer came after 2.9 s, the disc was in the ring 0.4 s later, and the viewfinder stayed at 30 pictures a second. Following it by hand still has to be tried. Faces do not count yet.

**Use Macro mode** and **Use Night mode** appear over the viewfinder when the subject is too close for Main or the scene is very dark. A touch changes to that mode. Samsung's app does the same, and the camera library follows its rules. Night is offered in three viewfinders and then only again after it has been used. In a dark room the button for Night appeared and changed the mode. Macro has only been checked against recorded focus values, not with a near object.

**Flash** in the same menu has Off, Auto and On for Main Photo, Main 64 MP and Main Pro. Pro only offers it while shutter and ISO are automatic. Focus and white balance may be set by hand. After the press the lamp shines for a moment while Samsung’s libraries set exposure, focus and white balance for it, then the flash lights one picture. A flash photo is a single picture, not a merged one. On Front the whole screen turns white and bright for a second. **Front Night** in a very dark room lights the screen by itself, white at half strength and without raising its brightness, as on stock. **Auto** does so from the light level at which Samsung's settings for that camera ask for a flash. On 31 December in a dark room the mean brightness of a Main photo went from 5 to 135 of 255, without dark bands, and of a selfie from 6 to between 16 and 22. A flash photo on Main was saved 2.7 to 5.8 s after the press. The `flash` and `selfie` runs of the [window test](tests/test-photo-window.py) repeat this. A comparison with Samsung’s app and a person in the picture remain open.

**Format** in the same menu offers **HEIF** in place of JPEG for Photo, as Samsung's *High efficiency pictures* does. It is off at first. [heif.py](photos/heif.py) cuts the picture into squares of 512 pixels, the phone's video encoder compresses them, and the file keeps the camera data. On the phone that took 0.7 s for 16 MP. A test picture came out at 1.1 MB where our JPEG needs 2.2 MB, with the same error (52.7 and 53.2 dB). If the encoder fails, the photo is saved as JPEG. HDR and Night photos stay JPEG.

**Grid lines** come with a level, as in Samsung's app. A line in the middle stays with the horizon and turns yellow when the phone is straight within 2 degrees, upright or on its side. When the phone looks straight down, a disc shows which way it leans. Front has only the disc. [level.py](photos/level.py) reads the tilt sensor through `ssccli` and only while the lines are on. The line was checked on the phone held upright. The disc has only been checked with made-up values. **A52 Video** follows the same choice and shows both while recording, except in Gyro, Super Steady, Hyperlapse, slow motion and at 60 pictures a second. A 12-second 1080p clip with them kept 30 pictures a second.

**Smaller things from Samsung's app**, since 1 January:

- The countdown shows large numbers in the picture, which turn with the phone.
- On Macro, **Flash** On lights the lamp for as long as the mode is open. There is no Auto there.
- Front Portrait has the white screen as its flash.
- A clip from the held shutter button has the chosen filter.
- A clip from the held shutter button is lit by the lamp when **Flash** is On. Push up to lock it, and a **Lamp** key appears.
- Portrait takes the shape chosen in the menu, on both sides.
- Front and the back cameras each keep their own shape, timer, flash and filter, and their own 32 or 64 MP, also over other modes.
- A QR code with a phone number, a message, an e-mail, a place, a contact, an event or a Wi-Fi network gets a button that hands it to the app for it, if there is one. Codes with * and # are only shown, as they can divert calls. The arrow beside it shows the whole text and what else there is: for a contact adding it, a call, a message and an e-mail, for plain text a web search. **From a picture** in the menu reads a code from a saved picture.
- On a keyboard or a remote shutter, Enter takes the photo, plus and minus zoom. A52 Video does the same.
- A long press on the app's icon offers a selfie, a portrait or a video at once.
- **Reset settings** in the menu puts everything back after a question. Deleting a filter asks too, and a filter of your own can get a name.
- **Main Pro** keeps its values until **Reset**. An exposure of a second or longer counts down. A touch on the name of a control says what it does.
- Portrait says what is wrong: too close or too far, too dark, or no face. **Ready** in yellow means that the background will be blurred. The blur program of 1 January or later is needed for that.
- The list of filters shows what the camera sees with each of them.
- Three tips come up once or a few times: the palm for a selfie, keeping the selfie angle, and the burst.
- **Portrait**, **Photo**, **Video** and **More** stand in a row above the shutter button. Touch one, or swipe sideways on the picture. **Video** opens A52 Video, **More** opens the list with the other modes and then shows the one in use. **Change order** in the menu lets you drag the modes: those above **More** stand in the row, and **Video** always does. The filters have such a list too, and A52 Video follows it.
- The keys and the small picture turn with the phone.
- **About** in the menu shows the version and the licence.
- **Panorama** works with the ultra-wide camera too, up to 320 degrees: touch **0.5×**.
- For a filter from a picture you choose the part that gives its colours.
- Flash, timer and picture shape stand at the top. Each touch goes on to the next setting; the menu still has them all. The camera list shows only the picture size while it is closed.
- Pull the zoom keys sideways with one finger, or rest on them, and they become a scale that zooms smoothly. It holds for a moment at each key and goes after five seconds. A52 Video has it too.
- The watermark has the model name, the date and the time each by itself, with three forms of the date and two of the time. The menu shows how it will look.
- Drop the floating shutter on the fixed one to put it away. Push up from the fixed one to get it back.
- With 15% of battery or less, or a battery at −5 °C or colder, there is no flash and no lamp, and the app says why. Their current could switch the phone off.
- With less than 500 MB free the app takes no photo and says so. When fewer than 300 photos fit, it tells how many are left.
- The small picture beside the button is the newest photo or clip of both apps, also right after the start.

**Show palm** in the menu lets you take a selfie without touching the phone: hold an open palm up to Front, and the photo follows two seconds later. Since 1 January that works in Front Portrait too. In A52 Video a palm starts a Front recording the same way, and the same switch applies. The app does not look for palms while it records. The search runs in the same closed box as the scene detector, with Samsung’s own files, which are not included here. On 31 December a drawn picture of a palm took the photo after 3.7 s, and [a clip](tests/test-video-palm.py) started 4.4 s after it came into view. A real hand still has to be tried.

**Front** starts with the narrow angle. When it sees two or more faces for a moment, it changes to the wide one by itself, once each time the camera opens. The camera library gives the sign by Samsung's rule. **Wide group selfie** in the menu turns this off. In the test a stand-in for the face detector reported two faces. Front went wide, and after a change back by hand it stayed narrow. Real people still have to be tried.

**Main Food** keeps a circle sharp and blurs what is around it, as Samsung's Food mode does. Touch the food to move the circle there, drag it, or drag its edge to change the size. **Colour** goes from cold to warm, **Blur** turns the effect off. Size, blur and the nine colour steps are Samsung's. After a touch, once the camera has focused, Samsung’s own food detector sizes the circle for the dish. It runs in the same closed box as the scene detector, without its files the circle keeps its size. On 31 December the [window test](tests/test-photo-window.py) (`dish`) put a drawn dish in front of the camera: 1.3 s after the touch the circle was where the library puts it for that picture on another computer. Samsung changes the white balance before the colour matrix, ours does so afterwards with a typical matrix, so strong colours can differ. Zoom works as in Photo, from the buttons or with two fingers, the window test repeats a photo with and without the blur at 2x. On 30 December the phone saved Food photos with the detail around the circle down to a sixth and the detail inside kept.

On 27 December the [lens switching test](tests/test-photo-lenses.py) used the installed app on December review27. One run switched from Macro to Ultra-wide. A separate run switched from Ultra-wide to Macro. The app saved one JPEG per lens in temporary storage. Ultra-wide decoded at 4000 × 3000 and Macro at 2576 × 1932. Both used the lens-specific Samsung metering service. The test used automated controls on a private display.

A separate Ultra-wide test on the same build exposed a fallback. The app saved a 12 MP JPEG even though the camera software had skipped the lens processing settings. With the updated private runtime and [capture command](https://github.com/miromraz/bengalos-device-packaging/commit/677634b906efe0197b78a267978c1624160d4c30), the phone completed multi-pass processing and saved a 4000 × 3000 JPEG. The command now rejects that fallback on Ultra-wide and Macro. Older runtimes can therefore report an error on Ultra-wide. Color, edge geometry and close-up sharpness need a comparison with Android.

On 27 December the test phone received camera library `b59a65ac`. It keeps each photo’s settings in a separate directory. On December review27, Main and Ultra-wide settings prepared at the same time matched those from separate runs. Macro saved a 2576 × 1932 JPEG with multi-pass processing. The phone removed the settings directory after the shot. This test used the terminal command with temporary storage.

For terminal capture choose a new name each time.

```sh
~/.local/bin/a52-photo main.jpg
~/.local/bin/a52-photo --camera front front.jpg
~/.local/bin/a52-photo --camera wide ultrawide.jpg
~/.local/bin/a52-photo --camera macro macro.jpg
~/.local/bin/a52-photo --mode photo photo.jpg
~/.local/bin/a52-photo --mode photo --ev -0.5 darker.jpg
~/.local/bin/a52-photo --mode pro --ev 1 brighter.jpg
~/.local/bin/a52-photo --mode night night.jpg
~/.local/bin/a52-photo --mode hdr hdr.jpg
~/.local/bin/a52-photo --camera front --mode night selfie.jpg
~/.local/bin/a52-photo --camera wide --mode hdr window.jpg
~/.local/bin/a52-photo --mode pro --shutter 100 --iso 400 --focus 1 --kelvin 6500 pro.jpg
```

On 27 December 2026 the Main and Front full-resolution files decoded after a normal review27 boot. Main saved 9248 × 6936 pixels and Front saved 6528 × 4896. For Main and Front, the [command](photos/a52-photo) meters at preview size before switching to the full sensor mode. The full-resolution modes use one frame. Flash stays off in every mode. The command records exposure time and portrait orientation. Use `--landscape` to leave the sensor orientation unchanged. It will refuse to replace a file.

On the September system Main Photo combined five frames from the command line. After a normal reboot the GTK Night shutter combined twelve frames. Both saved 4624 × 3468 JPEGs at 250.33 ms per frame. Shadows were still nearly black. This test used temporary storage and simulated window focus.

On the December system, the [HDR shutter](photos/a52_photo.py) saved a 4624 × 3468 JPEG from six frames with a 20.023 ms reference exposure. The test used the installed GTK app on a headless display with simulated window focus. Only HDR requests three frames of delay for sensor settings. The command checks the capture order and completed merge. It refuses to save an ordinary fallback as HDR. Image quality against Android remains open.

Since 30 December Night and HDR also work on Front and Ultra-wide, and HDR on Macro, as Samsung's app offers them. Night merges twelve frames. HDR merges three or five normal frames and adds one or two of other brightness, on Front a single dark one. The [window test](tests/test-photo-window.py) (`other-hdr`) saved all five with the viewfinder running. In a dim room HDR cut the clipped area from 0.57 to 0.19% on Ultra-wide and from 0.68 to 0.32% on Macro. Against the normal merged photo Night had 16 to 33% less noise on Ultra-wide and 38 to 71% less on Front, depending on the size of the detail. There is no matching photo from Samsung's app yet. This needs the camera library and the merge helper of the same day. An older library refuses these modes.

The private December helper is selected by a service drop-in named `50-a52q-hdr.conf` under `/usr/lib/systemd/system/a52q-mf@.service.d/`. The app shows HDR only when that file exists. The public package does not include this helper or its vendor libraries.

The command requires the updated review27 image processor driver, private camera files and the matching library in `~/.local/lib/a52-photo-8bd7283`. The library lives in the shared home. The kernel loads the updated driver separately. The Photo, Night and HDR modes also need the separate still metering socket and merge service. They reject failed merges before saving. The public script needs Python 3, libcamera’s `cam`, FFmpeg and a destination that supports hard links. [Synthetic tests](tests/test-photo.py) cover orientation, exposure and incomplete or conflicting files. The usual camera app still has no full-resolution mode.

## Full-resolution raw photos

On the tested September system, close other camera apps and run one of these commands in a terminal. Choose a new filename each time.

```sh
~/.local/bin/a52-dng main.dng
~/.local/bin/a52-dng --camera front front.dng
```

On 27 December, review27 with the metered command saved a 9248 × 6936 main DNG and a 6528 × 4896 front DNG. Allow about 81 MB and 41 MB respectively. The [command](photos/a52-dng) is installed separately for the phone user. It needs Python 3, the A52 sensor profiles, a filesystem with hard links and a DNG-enabled libcamera `cam`.

The test phone has a separate camera library in `~/.local/lib/a52-dng-09669f8`. Only this command uses it. The camera meters the scene at preview resolution, then switches to the full sensor size. The command checks each raw row and compares the shutter time in the file with the camera metadata before saving. Close other camera apps if capture fails.

The public script alone uses the system’s simple pipeline without metering. Use `--unmetered` to select this mode on the test phone. It fills in a missing black level from the local sensor profile. [Synthetic tests](tests/test-dng.py) cover both paths, invalid shutter times, incomplete frames and filename collisions.

Both modes produce raw files for development in a photo editor. Focus, brightness and color still need a scene comparison. Use A52 Photo for full-resolution JPEGs.

## A52 Video

Open **A52 Video** from the app grid, choose **Main**, **Front**, **Ultra-wide** or **Macro** and tap **Open camera**. Switch cameras before recording. Switching away from Main selects 1080p and hides the main camera’s white balance controls. Main, Ultra-wide and Front offer 4K, Front since 30 December. The front sensor has only 3264 columns. As in Samsung’s app, the image processing engine enlarges them, so this needs the matching private camera library and its tuning file. A 45-second front clip with a photo kept all 1,359 pictures. The front preview is mirrored. The saved video is unmirrored, unless **Mirror selfies** is on in the menu of A52 Photo: as in Samsung’s app one setting covers photos and videos. The video encoder does the mirroring, which needs its kernel driver of 31 December or later.

**Sound** is stereo from the two microphones, at 256 kbit/s as on stock. [microphone.py](recording/microphone.py) gives it to Samsung's own sound processing in a closed box without network, in `~/.local/lib/a52-sound/root`, which makes quiet voices up to 27 dB louder and holds loud sounds down. Quick take in A52 Photo, Gyro and Super Steady use the same. Its files are not included here. Without them clips keep the plain sound of the microphones, about 25 dB quieter for voices. The test `python3 a52q/tests/test-microphone.py` needs GStreamer but no phone.

Hold the phone upright. The live preview starts with the microphone off. **Record** restarts the camera, which takes a few seconds. The microphone comes on for ordinary and Gyro video. Hyperlapse stays silent. **Stop and save** writes an MP4 to Videos. A recording goes on until then, or until the storage is nearly full. Gyro video, Super Steady and Hyperlapse still end after one minute, because their recorder holds no more. Super Steady is off again at the next start unless **Keep** next to it is ticked, like Samsung's "Settings to keep". Wait for the saved filename before leaving the app. Tap **Play last clip** to watch the saved MP4 in Livi.

Since 30 December the viewfinder shows the pictures that are recorded, 30 per second. [camera_view.py](photos/camera_view.py) hands them to the window without a copy, one at a time, because the encoder needs the others. Zoom with two fingers or the buttons up to 10×, also while recording. **0.5×** changes to Ultra-wide and is only there before a recording. A photo taken during the clip has the zoom of that moment. Gyro, Hyperlapse and slow motion have no zoom. Touch a point to focus and meter there, touch it again to end that. In the [window test](tests/test-live-ui.py) (`--zoom`), preview, photo and clip showed the middle of the 1× picture. Sixteen 4K clips of 45 seconds, with a photo every 1.9 seconds, kept every picture. The effect of a touch still needs a test in good light. This needs a kernel in which the graphics driver frees shared buffers outside its own jobs. Without that, the app can freeze during 4K. It also needs a camera library that hands over each finished picture at once.

The [27 December recorder update](https://github.com/miromraz/bengalos-device-packaging/commit/a26611520f0d1858848f715ffeca54fc4c72b152) keeps shadow and highlight detail in new MP4s and photos taken during recording. Earlier exports turned the four darkest steps of a [test chart](tests/test-video-range.py) black and the four lightest white. With the update, all 12 steps survived 1080p hardware decoding on review27. The JPEG fix passed on the phone during development. A separate 4K check used a software encoder and synthetic audio on the build host. Existing files are unchanged. The chart cannot establish how accurately the camera captures a scene.

Both [review buttons](recording/media_review.py) use GioUnix and remember the last successful save until you close the app. They leave the default file associations alone. On 27 December, the [viewer test](tests/test-camera-review.py) simulated saves on the December review27 phone. Loupe displayed a test JPEG and Livi showed red, then green, in a silent MP4. Livi used the Venus decoder for a separate 1080p sample and applied its portrait rotation. The test used a private display. Touch and opening a real capture from the normal folders remain untested.

On 25 December, review27 launched the desktop entry in a headless Phoc session. GTK controls displayed preview frames and saved short H.264 and AAC clips on the handset. Closing the window saved 1080p. Hiding the updated window saved 4K. The tests used an isolated display and temporary storage. The first test of switching apps never activated the second window.

On 27 December, before the startup fix, switching from A52 Video to A52 Photo saved a 1080p clip automatically. All 112 H.264 frames and 174 stereo AAC frames decoded. The microphone returned to idle. After the save, Photo opened a preview and released the camera when another window took focus. The [switching test](tests/test-camera-focus.py) used separate processes and a virtual keyboard on a private display. Touch, physical orientation, the normal Videos folder and locking the screen during recording still need checks.

The [startup fix](https://github.com/miromraz/bengalos-device-packaging/commit/5aa58847df11adee6011e7ef6d6f497a28de78d0) is installed in both camera apps. A stop requested while the camera was opening could previously start the pipeline anyway. The [host checks](tests/test-camera-stop.py) reproduced this with synthetic video. In a separate phone test, delaying startup allowed another window to take focus. Video and Photo both cancelled before streaming began. No clip was created. The test did not try opening a second camera stream while Video was saving.

On 25 December UTC the [updated app](https://github.com/miromraz/bengalos-device-packaging/commit/00c51d25622827846f590cd589710578173ba679) switched from Main to each new camera, opened the selected preview and saved a 1080p clip with the same sensor. The first Front attempt failed format negotiation with the simple pipeline. The app now requests the hardware path for these cameras within its own process. On review27 with a52q13wb3 all three MP4s decoded with two-channel AAC. Physical orientation, framing and color still need a lit scene.

| Camera | Frames | Frames per second | Audio packets | Difference between track ends |
| --- | ---: | ---: | ---: | ---: |
| Front | 98 | 30.23 | 151 | 10 ms |
| Ultra-wide | 96 | 30.24 | 148 | 10 ms |
| Macro | 97 | 30.24 | 150 | 4 ms |

For fast motion choose **Main** and then **1080p60** or **Slow 8×** in the resolution menu. 1080p60 has stereo sound. Slow 8× captures 720p at 240 fps and plays it at 30 fps without sound. The app shows these entries only if the kernel and libcamera support them. From the command line use `a52-record --fps 60 --seconds 5 clip.mp4` or `--fps 240`.

On 29 December both modes saved five-second clips on the December test phone with `7.4.0-sm7125-a52q-review32`. All 300 and 1,200 pictures decoded. The encoder can cost a few pictures while it starts at 240 fps, so the app records 90 extra ones and cuts them off. The room was dark. Picture quality and lip sync are unchecked.

On a phone with a matching private sensor profile, **White balance** offers Auto and five approximate temperatures from 2300 K to 6500 K. Changing the setting restarts preview. Choose it before recording. The app keeps the same gains through the clip. The main camera accepted all five pairs on 25 December. The 6500 K preset carried through a 1080p recording. The a52q13wb3 extension corrected a two-frame error on the live September system. A separate 45-frame capture matched every requested change in image color and metadata. The extension loaded again on 27 December after reboot. Daylight color accuracy remains unverified.

The [profile loader](recording/white_balance.py) checks the sensor and tuning file digest. With no matching profile the app uses Auto. The temporary camera configuration applies only to this app. The repository excludes device calibration. [Profile tests](tests/test-white-balance.py) use synthetic values.

The [frame timing test](tests/wb-sequence.py) compares requested white balance with the ISP acknowledgements, metadata and measured image color. It needs the installed A52 Video helpers, a matching five-point profile, the instrumented camera stack, a free rear camera and a private runtime directory in RAM. The test removes the frames after measuring them. Run it as the camera user under the phone lock when the pipeline changes. Use `--dense` for single-frame changes or `--uneven` for variable intervals.

The [desktop installer](recording/install-video.sh) runs as the logged-in user. It adds a separate GTK 4 app. It leaves Snapshot and the command-line installation alone. It refuses to overwrite a previous installation. The app needs Python GObject bindings for GTK 4 and the media stack below.

```sh
./recording/install-video.sh
```

[GTK checks](tests/test-video.py) use a synthetic preview and simulated save by default. Use `--simulate-lens front`, `wide` or `macro` for lens switching. The explicit device options such as `--installed-lens front` start the real camera and microphone and remove the temporary recording after checking it. Run them only in a private test session.

### Experimental gyro video

On the December test phone, choose **Main** and then **Gyro** in the resolution menu. This selects 1080p and automatic white balance. Before recording, the ordinary viewfinder shows the scene. When you tap **Record**, the preview switches to the processed video with an eight-frame delay. **Stop and save** captures eight more frames for processing. The microphone stays on while recording finishes.

From the command line, use `a52-record --stabilize --seconds 5 clip.mp4`. The option needs a separate private helper installed for the current user. The public installer ships only the [controller](recording/gyro_record.py). Without that helper, the app hides Gyro and the command rejects the option. [Controller tests](tests/test-gyro.py) and `tests/test-video.py --simulate-gyro` run without camera hardware.

On 27 December the stationary A52 on review27 with BengalOS 0.26.1225.2 produced 152 center crops before trimming a five-second clip. In a separate headless GTK session, **Stop and save** produced 103 center crops and a portrait MP4 with two-channel AAC. Both clips decoded. Neither recording applied a motion correction. Handheld performance and physical audio synchronization remain unverified.

### Pro video

Tick **Pro** with the Main camera at 1080p, 4K, 720p, Square or Full. Shutter, ISO, focus and white balance then change at once, also while recording, so you can pull focus or follow the light during a clip. In the preview, sharp edges turn green while the finger is on the focus slider. They do not while recording. The shutter goes from 1/30 to 1/6000 s and ISO from 50 to 3200 in Samsung’s steps. As in Samsung’s app, the shutter never stays open for longer than one picture of the video. Each of the two can stay on **Auto**, and brightness then goes from −2 to +2 EV. Moving the slider ends automatic focus. **Reset** returns everything to automatic.

This needs the private `pro.json` of [Pro photos](#jpeg-photos) beside the app in `~/.local/lib/a52-video`. On 30 December the [window test](tests/test-video-pro.py) changed every setting during one recording. The camera reported each requested value, the clip’s brightness followed within half a second, and all 425 pictures arrived at 30 per second. There is no Pro for 60 pictures per second yet.

### Colour filters in video

Choose one of the stock camera’s filters beside the white balance and its strength under the viewfinder. Both work at once, also while recording, and photos taken during the clip have the filter too. As on the stock camera, filters are for ordinary video up to 1080p, 720p, Square and Full. They are off in 4K, at high speeds, in Gyro, Main’s Hyperlapse, Single Take and Pro. They need the same private tables in `/var/lib/a52q-camera/filters` as [the photo filters](#jpeg-photos).

[filters.py](photos/filters.py) changes each picture in the camera’s own buffer on the graphics chip before the encoder and the window get it. On 30 December this took 10 ms per picture. In the [window test](tests/test-video-filter.py) on Main and Front, all 517 and 515 pictures arrived at 30 per second while the filter changed four times.

### Smoother skin in video

The button with the person beside **HEVC** opens a slider from 0 to 8. As on the stock camera it starts at 0, Front and the back cameras keep their own level until you close the app, and it works where filters do. It can change while recording, and photos taken during the clip are smoothed too. [beauty.py](photos/beauty.py) hands each picture to Samsung’s own video library in the same closed box as [the photo settings](#jpeg-photos), before the encoder and the window get it. Its files are not included here, and without them the button is missing. On the phone a 1080p clip with it runs at 30 pictures a second on Main and Front, 17 ms for each picture. Tested with a painted portrait; a real face and a comparison with Samsung’s app remain open.

### Lamp while recording

The button with the sun lights the lamp from the start of a recording to its end, as on the stock camera. The button is there on Main and Macro in every video mode except Night hyperlapse, and you can switch it during the recording. Tested on 31 December in a dark room at 30 pictures a second: the brightness rose from 6 to 132 of 255 on Main and to 110 on Macro. The other modes have not been tried with it. The brightness is the highest the lamp has as a torch. Samsung’s **Auto** is missing. If the app is killed while recording, the lamp stays on until you use the **Torch** tile. The [lamp test](tests/test-video-lamp.py) records in a dark room with and without it.

### Super Slow motion

Choose **Super slow** in the size menu of the Main camera and open the camera. Hold the phone still and tap **Record** when something happens. The app keeps the 0.4 seconds after the tap at 240 pictures per second, with up to a second at normal speed before and after them. It then makes three pictures between any two of the slow part and saves a silent 720p clip of about 15 seconds, which shows the moment 32 times slower. This takes about as long as the clip. It needs good light, best daylight, because no picture can stay open for longer than 1/240 s.

As in Samsung’s app the viewfinder already runs at full speed, so the tap loses nothing. [super_slow.py](recording/super_slow.py) keeps the pictures in memory, about 220 MB, and nothing is saved if you leave the app before they are complete. The graphics chip follows the movement of each block of 8 × 8 points between two pictures and places the new ones along it. Against a computed scene with known movement the new pictures reach 48 dB and more. Very fast or spinning objects can still break up at their edges. If the picture follows the beat of 50 or 60 Hz lamps, the app takes that out before.

On 31 December the [test](tests/test-super-slow.py) recorded with the real camera in a dark room. All 96 pictures arrived without a gap, and the clip was ready 14 seconds after the tap. A moving subject, a clip in lamp light and a comparison with Samsung’s app remain open.

### Take a photo while recording

During ordinary 1080p or 4K recording, tap the camera button next to **Stop and save**. Wait for **Photo saved** before taking another. Photos go to **Pictures → A52 Video**. After stopping, choose **View photo** to open the last successful shot. The app reports how many photos it saved, even when the video needs recovery. Gyro, Hyperlapse and Single Take use separate recording modes without this button.

The [recorder](recording/recorder.py) copies a full camera frame before H.264 compression. It removes the encoder padding, rotates the picture for portrait viewing and mirrors the front photo only if the video is mirrored too. A worker encodes one JPEG at a time. A photo error leaves the recording running. If you press Stop immediately after the shutter, the app uses the last available frame for the pending photo. The [stop test](tests/test-camera-stop.py) covers that timing. The [save screen test](tests/test-photo-result.py) checks partial failures.

On 27 December the [installed app test](tests/test-live-ui.py) on December review27 saved a 2160 × 3840 JPEG during Main 4K video. Front, Ultra-wide and Macro each saved a 1080 × 1920 JPEG during 1080p video. Main also saved three separate 1080 × 1920 photos in one 1080p clip, including a final press immediately followed by Stop. All five clips decoded with stereo audio. The tests used real cameras, simulated presses, a private display and temporary storage. The [generated frames](tests/test-live-photo.py) also checked cropping, front rotation, filename collisions and failed saves. Physical lip sync and touch remain open.

Since 29 December Main saves a full-width 4624 × 2604 photo during 1080p and 4K recording, and Front a 3264 × 1836 photo. These are the sizes Samsung uses. The [snapshot worker](recording/video_snap.py) needs the matching private camera library. Without it, and on Ultra-wide and Macro, the app saves a video frame as before. In the phone test the file was ready 0.64 s after the press, and the 1080p and 4K clips kept all their pictures.

### Single Take

Choose a camera, enable **Single Take · 10 seconds**, open the camera and tap **Record**. The app switches to 1080p with sound. It stops automatically after about ten seconds. Tap **Stop and save** to finish earlier.

The video goes to **Videos**. The app then saves up to three distinct moments in **Pictures → A52 Video** and adds a black-and-white version of its first choice. Tap **View best shot** to open the color version in Loupe. If selection fails, the MP4 remains available under **Play last clip** and you can choose a frame yourself.

For takes long enough to make an edit, tap **Play silent replay** to open a second MP4 in **Videos**. It repeats 1.5 seconds three times. **Play last clip** still opens the original with sound. The replay needs FFmpeg with libx264. If the edit fails, the original and completed photos remain available.

The [selector](recording/single_take.py) checks every eighth video frame for detail and exposure. It skips similar views and keeps the selected moments at least a second apart. On 27 December the stationary review27 phone saved one 1080 × 1920 frame in color and monochrome. Both JPEGs and the MP4 decoded. Moving subjects and touch remain untested.

The replay favors sustained movement across a grid of brightness samples. It discounts global brightness shifts and isolated changes. If no movement stands out, the selected section stays near the top photo. Clips with less than 1.6 seconds between first and last video frames skip the edit.

On 27 December, stopping early on Main left a clip with 125 video frames and 194 audio packets, two photos and a separate silent 1080 × 1920 replay. The three groups of 45 frames had identical encoded content and matching decoded thumbnails. The test did not open the player.

The [selection](tests/test-single-take.py) and [replay tests](tests/test-replay.py) use generated scenes. Run [the GTK exercise](tests/test-take-ui.py) with `simulate` in a private headless Phoc session. Its `--installed` and `--replay` options use the real camera and microphone. The latter stops early.

### Silent Hyperlapse

On the December test phone, choose **4×**, **8×**, **16×**, **32×** or **64×** on Main, Front or Ultra-wide, or **Auto TL** or **Night TL** on Main, and tap **Open camera**, then **Record**. Hold the phone upright. Record for at least a second, then tap **Stop and save**. All use automatic white balance. 8× keeps every eighth picture, and so on, so eight seconds become one. The microphone stays off. On Main the recording ends after one minute.

Main also steadies the picture. Its speeds above 4× need a newer private gyro helper and are hidden without it. Front and Ultra-wide do not steady the picture; zoom works as in an ordinary video. On 31 December the [window test](tests/test-video-lapse.py) recorded 8× and 64× on Front, 4× on Ultra-wide and, with the newer helper, 8× and 64× on Main on the phone, with the expected number of pictures.

```sh
a52-record --hyperlapse --seconds 8 clip.mp4
a52-record --camera front --speed x16 --seconds 32 clip.mp4
```

On 27 December the first command produced a two-second, 60-frame 1080p clip on review27. In the separate headless app test, a simulated tap on **Stop and save** saved 64 frames. Both portrait MP4s decoded. The phone stayed still, so handheld stabilization remains unverified.

Auto starts at 4×. Every tenth of a second it checks for brightness changes across the picture and within smaller regions. It discounts uniform shifts in brightness. When the scene stays quiet, it can move up to 8× and then 16×. It returns to a lower speed when it detects movement.

```sh
a52-record --auto-hyperlapse --seconds 8 clip.mp4
```

With the phone still, the installed app selected 26 of 253 processed frames and saved a silent 1080p MP4. A separate one-second command-line recording saved eight frames. Motion response has only been checked with generated pictures.

**Night TL** combines the first two frames, then groups of four. It favors the newest sample where brightness or color changes sharply. It brightens shadows in dim scenes. The preview during recording shows the merged frames.

```sh
a52-record --night-hyperlapse --seconds 8 clip.mp4
```

On 27 December the installed app saved a 63-frame silent MP4 on review27. The phone stayed still. A separate test with a temporary client shortened the exposure to check the shadow lift. The clip stayed very dark even with the lift. Natural low-light quality, motion trails and handheld correction remain unverified.

The app shows each option of Main only when the installed private gyro helper supports it. [Host tests](tests/test-hyperlapse.py) check frame timing, cancellation and recovery of silent clips. Use `python3 tests/test-video.py` with `--simulate-night-hyperlapse`, `--simulate-auto-hyperlapse` or `--simulate-hyperlapse` to exercise the controls without camera hardware.

### Recover an interrupted recording

If saving fails, reopen **A52 Video**. Select the time and camera, then tap **Recover clip**. A successful retry writes a new MP4 in Videos and removes the private source. The camera and microphone stay off during recovery. If you have run out of space, free space for the MP4 first. **Discard…** asks before permanently deleting the selected source.

Until recovery or deletion, a hidden `.a52-*.mkv` file in the recording folder can contain microphone audio from before the first frame and, for timed clips, after the requested end. The recorder gives the file owner-only permissions. An incomplete file may still fail the audio and video checks. For a command-line recording, use `./recording/a52-record --recover "$capture" recovered.mp4` with `capture` set to the path in the error message.

On 25 December UTC the [installed app](https://github.com/miromraz/bengalos-device-packaging/commit/3eee9815cb03814a2b1cddfdfcdfd375d5629515) encountered an occupied filename after starting a 1080p recording on review27. In a new process it recovered all 65 frames and 100 AAC packets without overwriting the occupied file. The test used headless Phoc and temporary storage. Power loss and physical storage failures remain untested.

On 26 December UTC a short recording on review27 lost the first 30 frames during MP4 conversion. The microphone started 140 ms after the recording clock began in the successful follow-up. The [recorder fix](https://github.com/miromraz/bengalos-device-packaging/commit/c9d56ecfc96db82af77ae4d66a5c59172926ce0c) preserves the input timestamps while trimming. The installed recorder saved all 72 video frames and 113 AAC packets. The [regression test](tests/test-recording.sh) covers automatic and timed clips with a delayed microphone start.

The [host checks](tests/test-recovery.py) cover failed conversion, an occupied filename, capture errors, process exit and a failed retry. The [GTK test](tests/test-recovery-ui.py) simulates recording by default. Its explicit `--installed` mode uses the real camera and microphone in a private A52 test session with at least 360 MB free in a private RAM directory under the user runtime directory. It deletes the test recording.

### Save a photo from a video

Tap **Frames from last clip** after recording or **Open video** to choose a local MP4. Drag the slider, then use the arrows to step one frame at a time. **Save photo** writes a full-resolution JPEG in **Pictures → A52 Video**. The app applies the video’s rotation and gives repeated saves separate names. The camera and microphone stay off while choosing frames.

The [frame picker](recording/frame_picker.py) uses the [presentation times](recording/frames.py) in the file. The small preview and the saved photo come from the same JPEG. The reader accepts H.264 and HEVC video with encoded dimensions up to 3840 × 2160. The output folder must support hard links. Hardware evidence covers a local H.264 clip.

On 25 December UTC, [006fcea](https://github.com/miromraz/bengalos-device-packaging/commit/006fceaf05dd8b04b69f262ca0faba3956e53dfb) on review27 with a52q13wb3 recorded a portrait 4K clip, selected frame 66 of 98 at 2.151 s and saved a 2160 × 3840 JPEG. Decoding from the beginning and selecting by frame number produced identical JPEG bytes. The phone used headless Phoc and a private temporary directory. The regular file chooser, Pictures folder, gallery visibility and touch controls still need handset checks.

The [host test](tests/test-frames.sh) covers variable frame spacing, reordered frames, a nonzero start time, portrait rotation and filename collisions. The [GTK test](tests/test-frames-ui.py) simulates the file chooser by default. Its explicit `--installed-4k` mode uses the real camera and microphone. Run it only in a private A52 test session with at least 1.1 GB free in a private RAM directory under the user runtime directory. It removes the temporary video and photo.

## Record a short rear-camera clip

On the test phone, run the [recorder](recording/a52-record) as the logged-in user with the camera free. It needs the matching GStreamer libcamera plugin, the Venus encoder, PipeWire’s PulseAudio service, AAC, Matroska, FFmpeg and Python 3. Keep [gyro_record.py](recording/gyro_record.py), [gst_run.py](recording/gst_run.py), [recorder.py](recording/recorder.py) and [white_balance.py](recording/white_balance.py) beside the command.

```sh
./recording/a52-record --seconds 5 rear.mp4
./recording/a52-record --height 2160 --seconds 5 rear-4k.mp4
./recording/a52-record --camera front --seconds 6 selfie.mp4
```

The command defaults to `--camera main`. Choose `front`, `wide` or `macro` for the other 1080p cameras. The command keeps sensor orientation except in Hyperlapse. Hyperlapse and the GTK app add portrait rotation metadata. On 25 December UTC the updated command recorded a six-second front clip with 181 frames and 281 AAC packets. The tracks ended 5 ms apart.

For ordinary video, the command uses the default microphone and keeps 1–60 seconds. It captures five extra seconds for startup, discards audio before the first picture and trims both tracks to the requested length. Use a private directory on a filesystem that supports hard links. Existing files are left untouched. The command reports frame rate and track times. It enables the fixed frame duration only for its own process.

On 25 December, review27 recorded and decoded both five-second MP4s at about 30 fps. The track endpoints differed by 1 ms at 1080p and 3 ms at 4K. Physical lip sync, image quality, longer recordings and Snapshot integration remain unverified. The command is a separate user install. The December system image predates it.

## Sensor discovery

The first app to connect to the September sensor service could see only proximity and wait indefinitely for the accelerometer. On 25 December UTC the A52 reproduced that failure with the old startup script. All four sensors appeared later, but the client received no update. With [56cf3cc](https://github.com/miromraz/bengalos-device-packaging/commit/56cf3ccd94bbe5ea788ebf9998575dea30f1cefc), the first reply included all four and the service announced availability without readings. A client that requested acceleration then received `normal` and `vertical`. Rotation lock stayed on.

The [build script](sensors/build.sh) applies [Jan-Michael Brummer’s discovery change](https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/merge_requests/415) and [Michael McAllister’s availability change](https://gitlab.freedesktop.org/hadess/iio-sensor-proxy/-/merge_requests/418) to iio-sensor-proxy 3.9. Both are pinned proposals. The [local input driver fix](sensors/input-proximity.patch) lets the last client release the touchscreen’s ear detection device. The A52 keeps its four-second registry delay and board orientation correction. It no longer needs to hide or reannounce sensors through udev.

For a new image, run these steps on an x86-64 build host from this directory immediately after `./prepare.sh recipes` below. Without this step the profile retains the original Debian service and workaround.

```sh
work=$(mktemp -d)
git init -q "$work/upstream"
git -C "$work/upstream" fetch https://gitlab.freedesktop.org/hadess/iio-sensor-proxy.git \
  refs/tags/3.9:refs/tags/3.9 refs/merge-requests/415/head:refs/remotes/origin/415 \
  refs/merge-requests/418/head:refs/remotes/origin/418
docker build -t a52q-iio:3.9 - < sensors/Dockerfile
docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$work:/build" -v "$PWD/sensors:/build/sensors:ro" -w /build \
  a52q-iio:3.9 bash sensors/build.sh upstream fixed
./sensors/stage.sh recipes/mkosi.conf.d/mkosi.profiles/device-a52q "$work/fixed"
```

The [staging script](sensors/stage.sh) checks the ARM64 output and original profile files. It installs the new executable alongside Debian’s and replaces the old discovery workaround. The [handset check](tests/test-sensor-start.py) uses `--restart-proxy` to restart just the sensor service. Run it under the phone lock when changing the stack. It observes availability before requesting any measurements. It does not change rotation lock.

The installed phone uses separate extensions for the September and December systems. Both selected the correct files in isolated mounts. The December loader resolved the proxy’s dependencies. On 26 December UTC a passive observer on the September system saw all four capabilities at the first bus reply after boot. The service did not restart. A separate timed sleep test stopped the service before suspend and restarted it after wake. All four were present afterwards. Continuous resume, physical screen rotation and compass calibration remain unverified.

On 27 December the December default kept the touchscreen device open after the last proximity request ended. With the new proxy (`8f3e3c3d`) on review27, the device opened and closed with the request. Two clients running as the desktop user then shared it. It stayed open after the first released it and closed when the other disconnected. A physical near/far transition and screen blanking during calls still need testing. September retains the earlier proxy.

The [proximity test](tests/test-proximity.py) uses a private bus, two clients and the upstream mock input device. Its recorded switch bitmap needs padding to match the 64-bit driver. With the old binary the final release left one device descriptor open. With the fix, releasing the first client kept the second connected. The final release and a separate disconnect each closed the device.

Run this in a 64-bit native test build with PyGObject, python3-dbusmock and umockdev. Set `src` to the patched source and `proxy` to the native executable.

```sh
data=$src/tests/input-proximity-data
bitmap=$(mktemp)
trap 'rm -f "$bitmap"' EXIT
sed 's/ 4 \([0-9A-F]*\)$/ 8 \100000000/' "$data/ioctl" >"$bitmap"
dbus-run-session -- umockdev-run -d "$data/device" -i "/dev/input/event4=$bitmap" -- \
  python3 tests/test-proximity.py "$proxy"
```

Use `--observe-boot` for a passive startup check. Start it before the sensor service acquires its bus name. It waits for the desktop to start the service and exits after checking the first and settled replies. It does not claim a sensor. The [OBS source recipe](obs/PACKAGING.md) is a draft for building the proxy separately. It has not produced an installable package.

## Compositor fixes

Two fixes for [Phoc](https://gitlab.gnome.org/World/Phosh/phoc) `822c0fb6` (0.59.0) run on the December system. Apply both with `patch -p1` and build it like the Debian package, with its own wlroots (`-Dembed-wlroots=enabled`).

| Patch | What changes | Tested on the phone |
| --- | --- | --- |
| [phoc-mode.patch](desktop/phoc-mode.patch) | Choosing 60 Hz in the display settings had no effect, because only the preferred mode was accepted. | 1 January: 60, 90, 60 and 90 Hz chosen, 60.3, 90.0, 60.3 and 89.9 Hz measured. |
| [phoc-dark.patch](desktop/phoc-dark.patch) | Apps behind the lock screen were not told that the display went off, so Snapshot kept the camera running. Includes a test for Phoc's own suite. | 1 January: Snapshot used 2.1 s of processor time in 3 s with the display on and none with it off. |

The image recipe does not build Phoc. The test phone starts its copy from the home directory and falls back to the packaged one.

## Prepare a configuration

The profile fits the [31 December recipe](https://salsa.debian.org/BengalOS-team/bengalos-recipes/-/commit/f24cc3297f19ce405df13bddaa7b7bca3d3c0137) and the matching [package sources](https://salsa.debian.org/BengalOS-team/pkgs/bengalos/-/commit/4c9b80c20a5c02c3d7e0f4cb3e0fcbf441a91148). `prepare.sh` refuses any recipe revision it has not been tested with. The package version still reads 0.0.7, so several different builds share one filename. Use a fresh package directory and a checksum list saved by the build that produced it.

Use a fresh checkout and an empty output directory on a build host with the BengalOS build dependencies and [mkosi v27.1](https://github.com/systemd/mkosi/tree/v27.1). Run these commands from this directory. The scripts do not install anything on a phone.

```sh
git clone https://salsa.debian.org/BengalOS-team/bengalos-recipes.git recipes
git -C recipes checkout --detach f24cc3297f19ce405df13bddaa7b7bca3d3c0137
./prepare.sh recipes
bash tests/test-sysupdate.sh recipes/mkosi.conf.d/mkosi.profiles
bash tests/test-gnss.sh recipes/mkosi.conf.d/mkosi.profiles/device-a52q
bash tests/test-wifi-recover.sh
python3 -B tests/test_fixgate.py
mkdir -p packages
packages=$(realpath packages)
cd recipes
./bengalos-builder.py build --version 0.27.0101.2
mkosi -C build --profile image-immutable,device-a52q,phosh --package-directory="$packages" --dependency= summary
```

Replace `summary` with `build` once the package directory holds the BengalOS packages and the kernel package. Keep the build directory inside the recipes checkout so mkosi can find the splash artwork one directory above it. The [builder change](preserve-links.patch) preserves symbolic links to files supplied by packages at image build time. The profile locks the root password inherited from the development recipe and leaves the radio country unset. This setting applies to new images. Existing accounts keep their settings.

mkosi copies the whole system several times. A work directory on Btrfs with `compress=zstd:1` needs about 10 GB instead of 25.

For the private kernel input, run `kernel/package.sh ARTIFACT_DIRECTORY` from the package output directory using an absolute script path. It checks hashes and dependency resolution. The kernel needs these settings, or the image will not start.

| Setting | Reason |
| --- | --- |
| `CONFIG_DM_VERITY_VERIFY_ROOTHASH_SIG=y` | Lets the kernel check the signature of the system’s root hash. |
| `CONFIG_SYSTEM_TRUSTED_KEYS="certs/release.pem"` | Builds in the public certificate that belongs to the image’s signing key. |

The profile asks for a signed `/usr` and sets `dm_verity.require_signatures=1`. Without that option systemd 262 logs “Required key not available”, tries again without the signature and starts anyway.

If the system cannot be mounted, the initial RAM disk would wait in an emergency shell, which needs a keyboard. The [restart rule](initrd/50-a52q-restart.conf) restarts the phone after 30 seconds instead, so a counted start can fall back to the previous system.

The sources for this kernel are still under review. The patches in [kernel](kernel) apply to review27 and are already part of review34. They include the camera bus change, which earlier images only had as an extension.

On this A52, both buses on a controller share a reset. The driver serializes transfers per controller and resets it before the first combined register read for each address on each bus if the controller is already active. A transfer acknowledgement cannot complete the reset wait. The driver never repeats an arbitrary write. The [December review of a related patch](https://lkml.rescloud.iu.edu/2612.0/10424.html) explains why that could send a command twice. This is a downstream experiment. In an isolated 20 fps trial, Main and Ultra-wide delivered 55 and 75 frames. All 4,186 bus transactions succeeded. Two metering updates arrived late with ordinary scheduling. The trial did not measure how long each transfer waited for the other sensor.

## Check a private image

The build used device-specific board data, DSP software and local signing material. This repository excludes those inputs and the image. For a build with the same kernel and package versions, use the [offline checker](tests/check-image.py) with python3-pefile, sbsigntool, OpenSSL 3, cryptsetup-bin and zstd. Supply the trusted public build certificate from an independent source. This profile uses the same certificate for the EFI files, the signed root hash and the kernel’s built-in key.

```sh
python3 tests/check-image.py /path/to/split-files 0.27.0101.2 /path/to/mkosi.crt
```

On 1 January the checker passed on the new image. It verifies the signatures on the boot image, the embedded kernel and the root hash, the complete hash tree, the boot labels and the start options. It also requires the verity driver in the initial RAM disk and the certificate inside the kernel.

The same image was started in QEMU from a blank disk with the phone’s partition layout.

| Case | Result |
| --- | --- |
| Signed image | Starts up to `multi-user.target`. `/usr` is mounted read-only through dm-verity with an accepted signature. Without the phone’s hardware there is no desktop, and the storage interrupt and vendor firmware services fail. |
| Root hash signed by another key | The kernel refuses `/usr`. The initial RAM disk prints a message and restarts after 30 seconds. |

QEMU has none of the phone’s hardware. The image lacks the private firmware and camera software, and the phone has not started it.

The December image passed the earlier version of this check on 25 December, and that checker rejected an older kernel, a missing boot image and a mismatched root hash.

## Upgrade trial · 25 December

On a disposable disk with the A52’s partition layout, systemd 262.2 installed 0.26.1225.2 and restored 0.26.1210.2. The release files matched after both operations. Negative tests rejected incorrect inputs, partition metadata and update plans.

On the handset, two independently verified backups preserved all three 0.26.1210.2 partitions and the partition tables. The phone’s systemd 261.2 installed 0.26.1225.2 into the spare slot. All three payloads matched their release hashes. The system mounted read-only and reported the correct version. The active partitions and all boot files retained their hashes. The phone then restored 0.26.1210.2 and reinstalled 0.26.1225.2 using the corrected local transfers. Before each write, two hosts independently checked the complete spare partitions and both partition tables. Each release passed readback and mounted read-only. The restore covers release files. Bytes beyond the end of the earlier system image changed.

The original checker accepted a copy of the release with the detached signature missing from its root hash record. The revised checker verified the December signature and the full hash tree. The [signature tests](tests/test-image-signature.py) rejected a missing signature, invalid encoding, a changed root and an unrelated signer. They take the build’s `usr-verity-sig.raw` file, the trusted public certificate and a second unrelated public certificate as arguments. A successful offline check still leaves the boot policy warning in place.

### Read-only flags

The updater left GPT bit 60 clear on all three new partitions. The same issue reproduced with synthetic files on the A52 and the build host. Both systemd 261.2 and 262.2 left the flags clear with `ReadOnly=1` when `PartitionFlags` was zero or absent. An explicit `PartitionFlags=0x1000000000000000` set the bit on all three. The A52 profile now overrides those transfers. The A52 set all three flags in both partition tables on the physical restore and reinstallation. These runs used local transfer definitions. The image itself predates the recipe change.

The [transfer test](tests/test-sysupdate.sh) uses systemd-sysupdate 262.2, Python 3.11 or newer and sfdisk with `--sector-size`. It checks synthetic payloads and both partition tables in a temporary 64 MiB image. Run it in an isolated build container. Keep `device-a52q` after `image-immutable` in the profile list so that its definitions take precedence.

### Recognizing both installed systems

On 27 December, `systemd-sysupdate --offline list` showed three incomplete releases on the A52. The old September boot file is ARM64 despite an `_x86-64` suffix. Its embedded release identifies the A52. December uses a counted review27 filename. The [boot file rules](updates/90-a52q-uki.conf) let the updater match both names to their releases. The uncounted review27 fallback and review26 remain outside these rules. The [partition override](updates/90-a52q-readonly.conf) carries the same GPT setting as the profile.

The phone now reports two complete, protected releases. This is a local inventory check. The [A52 release manifest](https://bengalos.phosh.mobi/images/roaming/arm64/a52q/SHA256SUMS) still returned HTTP 403. Neither slot is free. Keep both versions protected.

For new images, the profile also recognizes `_arm64+2-1.efi` after the first boot attempt. The earlier rule included `_arm64` in the version at that point. The [transfer test](tests/test-sysupdate.sh) reproduced the false extra release and checked both sets of rules with fresh, attempted, exhausted and confirmed filenames. Only the disposable disk allowed replacement of the older test release.

### Boot and camera checks

The 216 MiB image exceeded the 92 MiB free on the boot partition. The trial used a separate 70 MiB image with the review27 kernel. December automatically installed its signed systemd-boot loader. The previous loader remained available as a fallback. Both active loader files matched the December image and September booted through the updated loader.

The December image includes PipeWire 1.6.12, Snapshot 51 and libcamera 0.8. The original extensions left PipeWire on 0.8 while the camera tool and GStreamer used 0.7. A December-only extension supplies the local Snapshot 50 build and matching plugins. A later check caught two 0.8 camera modules still visible beside the 0.7 set. A second December extension now supplies a52q13wb3 and isolates its module and worker directories. Preserve the overlay extended attributes when backing it up.

On the December test phone, Snapshot 3f28c947 initially saved identical framing for both selfie angles. WirePlumber used the generic camera pipeline for Front, which omitted the crop control. The original [WirePlumber setting](photos/60-a52q-front.conf) selected the CAMSS front pipeline. After a normal boot on 27 December with review27, the narrow view magnified the center by 1.239× in preview and 1.231× in the saved photos. Both JPEGs decoded at 3264 × 2448.

The test used the December extension’s `usr/lib/systemd/user/wireplumber.service.d/` directory, a52q13wb3 with the clock fix and camera plugin 938d78a9. Keep the setting with those compatible camera files. It replaces the list of optional CAMSS sensors, so merge any existing list before adding Front. The base image profile leaves this setting out. A52 Photo and A52 Video select their own cameras.

For front video, Snapshot 3f28c947 with the front setting recorded at 14.16 fps. Later on 27 December, the test phone booted with Snapshot 26b42c2e and camera plugin 118cc568. The same setting remained in place. In 16∶9 H.264 mode with hardware encoding enabled, Snapshot used Venus to record Front at 1080p and 30.00 fps with microphone audio. The earlier camera plugin alone cannot enable this behavior. The updated camera binaries are local to the test phone’s December extension.

On the same December system, the [updated WirePlumber setting](photos/60-a52q-cameras.conf) replaces the front-only file in that directory. It selects Front, Ultra-wide and Macro. Main already uses CAMSS. Depth stays on the generic path. The companion [PipeWire setting](photos/60-a52q-buffers.conf) goes under `usr/share/pipewire/pipewire.conf.d/`. Keep both with plugin e792f3c8. Snapshot 4bef0eb0 recorded Ultra-wide at 30.01 fps with these settings.

On 27 December, Macro showed a 66.67 ms gap in the recorded video even though the PipeWire frame timestamps showed no gap. Snapshot 172a1d2f isolates the recording from late preview feedback. After reboot, the same plugin and settings delivered a 1080p Macro clip with sound at 30.02 fps. All 228 frames decoded and the longest interval was 33.33 ms. Both rear lenses saved a 1080p JPEG during recording. The tests used simulated keys on a virtual display.

**Compatibility warning.** The server ceiling rises from 16 to 24 buffers for all negotiated connections. The A52 plugin requests 24 for Macro at 1920 × 1088 NV12 and 30 fps. This stream failed allocation with the original ceiling. All nine connected clients at inspection advertised a limit of 64. Older clients may have a limit of 16. The base image profile leaves these overrides out. To undo the change, restore the previous plugin and front-only setting together with the original server limit.

On 25 December, the A52 selected each slot’s camera libraries in isolated mounts. With December’s system files, all six module signatures passed and all three camera clients resolved libcamera 0.7. Each of five sensors returned two frames. A 98-frame stream reported the expected white balance changes. A52 Video received 33 off-screen preview frames. The running kernel and services came from the September boot.

In a separate test the review27 kernel verified all 611,298 data blocks of the spare through a temporary dm-verity mapping. The mapped bytes matched the release digest. The image mounted read-only and the mapping closed cleanly. The check used a pinned root hash. At startup on 27 December, the A52 mounted `/usr` read-only through dm-verity with the same root hash. September still permits a plain `/usr`. Both systems use mutable extensions.

The first two starts failed to mount the boot and home partitions. Checking only the release file missed nonzero bytes after the signature. The corrected installer checks the entire 16 KiB partition. The startup hash also made systemd expect partition IDs different from those on disk. Passing the hash only to the initial RAM disk retained verification and restored both mounts.

The first return required manual help. The revised service mounted the boot partition and returned automatically. A conflicting local account blocked desktop login until the camera setup rule and account were repaired. The next December trial started Phosh, connected to Wi-Fi and returned to the September desktop. A follow-up with the updated loader received two frames from each of the five cameras. The running sensor service reported all four capabilities. The configured A52 update feed returned HTTP 403. The December image came from a private build.

### December default · 27 December

The default image gives December one attempt. On the handset, withholding confirmation and restarting selected the September desktop. On a normal December restart the phone verified the read-only base, checked the encrypted home and Phosh, then renewed the attempt after 47 seconds. A restart before renewal can select September. Automatic recovery from a hang remains unverified.

The December image keeps the review27 kernel and checks the signed root hash. Its combined boot image is unsigned. The writable root and extensions remain outside the check. Each of the five cameras returned two frames and the sensor service reported four capabilities.

The installed update rules protect both versions. In a systemd 262.2 simulation, separate `ProtectVersion=` lines prevented eviction. A space-separated list failed to do so. The update needs a separate recovery copy and a new slot plan before either release can be replaced.

The December build omitted the USB networking service, leaving its startup link disconnected. A local extension uses the existing A52 USB settings and releases the legacy driver before it creates the network interface. A wired SSH session reached the phone after reboot. The fix leaves SSH configuration unchanged. It applies to the development phone only.

### Verified startup rehearsal · 25 December

The September review27 boot arguments clear the system hash and permit a plain mount. The initial RAM disks from review27 and the December build also lack the kernel’s dm-verity module. A separate 70 MiB trial image keeps review27's kernel and device tree, adds its matching module and verifies the signed December root before it mounts the system. The trial image itself is unsigned. This check covers the base system only. It does not authenticate the boot chain or the extensions.

In QEMU the first attempt to find the root partition automatically ended at a maintenance prompt. Selecting the Btrfs root by its partition label worked. The kernel mounted the December system through dm-verity and reached the handoff to the installed system. A different signing certificate prevented the mount. The first recovery command conflicted with the emergency service. The revised trial shut down the filesystems and restarted the VM. The VM used the actual December release files, a blank root and a virtual disk. It stopped before the desktop started.

A second rehearsal used U-Boot, systemd-boot and an EFI test app. The trial image sits outside automatic discovery and gets no extra boot options. Only the first start in the one-time case selected the trial path. Cancellation, a missing menu entry and a missing image all selected the default. All four disks started the default on their next boot.

## Linux patch review

- The [initial device tree](https://github.com/torvalds/linux/commit/e3738a846e67c27bb0ca0e0c5f0bff73e0a65d49), [grip sensor](https://github.com/torvalds/linux/commit/f3203edeeeb769f636fac890198e9538368e9723) and [label cleanup](https://github.com/torvalds/linux/commit/9f5f09bd5a8581bc46dca29fab48a2704277e8ec) overlap the development tree.
- The [thermistor change](https://github.com/torvalds/linux/commit/286c11fc35dcd121fed499cbab4ca5f0dbc9f35d) assigns THM3 to the connector. The [Samsung A52 battery description](https://github.com/LineageOS/android_kernel_samsung_sm7125/blob/927608463640a9867c95bc05d44cfab3f24e4fe1/arch/arm64/boot/dts/samsung/drivers/atoll-sec-a52q-battery-common.dtsi#L244) and local measurements support the battery assignment. Kept the local mapping pending a controlled comparison.
- The [remote processor v4 series](https://kernelthread.org/t/20261211-sm7125-samsung-remoteprocs-v4-0-6373edc3cf60%40gmail.com) overlaps local protection-domain mapping. Vitalii Skorkin’s domain mapping patch applied to both sensor-fix revisions. The ARM64 driver compiled with the review27 configuration. The patch is outside the December image. Firmware names and masks also differ. Recovery after a DSP stall still needs a separate hardware trial.

The recipe overlay derives from the BengalOS contributors' [GPLv3 recipes](COPYING) and the A52 integration in the local recipes revision `f7b92c492923cd869a30c80d34e70f093e6d2ed5`. The kernel changes retain the licensing of the affected drivers. The GNSS helpers retain GPL-3.0-or-later and incorporate Miroslav Mráz’s Pixel 4a changes to the earlier A52 implementation. Integration, tests and documentation used AI assistance.
