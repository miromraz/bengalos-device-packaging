// SPDX-License-Identifier: GPL-3.0-or-later
// Private to cad-pulse.c. A52 UCM uses one QUIN voice backend and two TAS2562s.
// Only the amp controls differ. A card profile change would reopen voice TX.
#include <alsa/asoundlib.h>
#include <stdbool.h>

enum a52_field {
    QUIN, HP, TX, JACK, RIGHT, LEFT, LEFT_GAIN, RIGHT_GAIN, LEFT_CH, RIGHT_CH
};

static const char *const a52_names[] = {
    [QUIN] = "QUIN_MI2S_RX Voice Mixer VoiceMMode1",
    [HP] = "RX_CODEC_DMA_RX_0 Voice Mixer VoiceMMode1",
    [TX] = "VoiceMMode1 Capture Mixer TX_CODEC_DMA_TX_3",
    [JACK] = "Headphone Jack",
    [RIGHT] = "Right Digital Volume Control",
    [LEFT] = "Left Digital Volume Control",
    [LEFT_GAIN] = "Left Amp Gain Volume",
    [RIGHT_GAIN] = "Right Amp Gain Volume",
    [LEFT_CH] = "Left ASI1 Sel",
    [RIGHT_CH] = "Right ASI1 Sel"
};

static int a52_ctl(snd_ctl_t *ctl, enum a52_field field, int target)
{
    snd_ctl_elem_value_t *v;
    bool channel = field == LEFT_CH || field == RIGHT_CH;

    snd_ctl_elem_value_alloca(&v);
    snd_ctl_elem_value_set_interface(v, field == JACK ? SND_CTL_ELEM_IFACE_CARD :
                                                       SND_CTL_ELEM_IFACE_MIXER);
    snd_ctl_elem_value_set_name(v, a52_names[field]);
    if (target >= 0) {
        if (channel)
            snd_ctl_elem_value_set_enumerated(v, 0, target);
        else
            snd_ctl_elem_value_set_integer(v, 0, target);
        if (snd_ctl_elem_write(ctl, v) < 0)
            return -1;
    }
    if (snd_ctl_elem_read(ctl, v) < 0)
        return -1;
    if (channel)
        return snd_ctl_elem_value_get_enumerated(v, 0);
    return snd_ctl_elem_value_get_integer(v, 0);
}

static bool a52_voice(snd_ctl_t *ctl)
{
    return a52_ctl(ctl, QUIN, -1) == 1 && a52_ctl(ctl, HP, -1) == 0 &&
           a52_ctl(ctl, TX, -1) == 1 && a52_ctl(ctl, JACK, -1) == 0;
}

static bool a52_route(snd_ctl_t *ctl, bool speaker)
{
    // Match VoiceCall.conf and EarpieceEnableSeq.conf. Silence the lower
    // amplifier first, only raise it after checking the route and gains.
    if (!a52_voice(ctl))
        return false;
    if (a52_ctl(ctl, RIGHT, 0) == 0 &&
        a52_ctl(ctl, LEFT_GAIN, 0) == 0 &&
        a52_ctl(ctl, LEFT_CH, speaker ? 1 : 3) == (speaker ? 1 : 3) &&
        a52_ctl(ctl, LEFT, speaker ? 98 : 94) == (speaker ? 98 : 94) &&
        (!speaker || (a52_ctl(ctl, RIGHT_GAIN, 8) == 8 &&
                      a52_ctl(ctl, RIGHT_CH, 2) == 2 &&
                      a52_voice(ctl) && a52_ctl(ctl, RIGHT, 110) == 110)) &&
        a52_voice(ctl))
        return true;

    // Best-effort receiver fallback on partial writes. Do not overwrite
    // the media route if the call has already ended.
    if (a52_ctl(ctl, QUIN, -1) == 1) {
        a52_ctl(ctl, RIGHT, 0);
        a52_ctl(ctl, LEFT_GAIN, 0);
        a52_ctl(ctl, LEFT_CH, 3);
        a52_ctl(ctl, LEFT, 94);
    }
    return false;
}

static bool a52_speaker(bool enable)
{
    snd_ctl_t *ctl;
    bool ok;

    if (snd_ctl_open(&ctl, "hw:A52", SND_CTL_NONBLOCK) < 0)
        return false;
    ok = a52_route(ctl, enable);
    snd_ctl_close(ctl);
    return ok;
}

// Read-only. The Pulse port is Earpiece in both voice configurations.
static bool a52_amplifiers_active(snd_ctl_t *ctl)
{
    return a52_voice(ctl) && a52_ctl(ctl, LEFT, -1) == 98 &&
           a52_ctl(ctl, RIGHT, -1) == 110 && a52_ctl(ctl, LEFT_GAIN, -1) == 0 &&
           a52_ctl(ctl, RIGHT_GAIN, -1) == 8 && a52_ctl(ctl, LEFT_CH, -1) == 1 &&
           a52_ctl(ctl, RIGHT_CH, -1) == 2 && a52_voice(ctl);
}

static inline bool a52_speaker_active(void)
{
    snd_ctl_t *ctl;
    bool active;

    if (snd_ctl_open(&ctl, "hw:A52", SND_CTL_NONBLOCK) < 0)
        return false;
    active = a52_amplifiers_active(ctl);
    snd_ctl_close(ctl);
    return active;
}
