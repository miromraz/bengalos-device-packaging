#!/usr/bin/python3
"""Exercise the A52 input sequences with a virtual ALSA card and marker commands."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

profile = Path(__file__).resolve().parents[1] / 'device-a52q/mkosi.extra/usr/share/alsa/ucm2/Samsung/a52q'
alsa = Path('/usr/share/alsa/ucm2')
codec = Path('codecs/wcd938x')
mute = "name='TX_DEC0 Volume' 0"
start = '${var:Q6VoicePcm} start VoiceMMode1'


def replace_actions(text, actions):
    # No hardware verbs. Log only generated step numbers.
    def marker(match):
        actions.append(match[1])
        return f'exec "./mark step{len(actions) - 1}"'

    text = re.sub(r'(?:cset|exec)\s+"([^"]+)"', marker, text)
    return text.replace('${CardId}', '0')


def simulate(root):
    actions = []
    for name in ('ucm.conf', 'lib'):
        (root / name).symlink_to(alsa / name)
    (root / 'conf.virt.d').mkdir()
    (root / 'conf.virt.d/A52Sim.conf').write_text(
        'Syntax 4\nSectionUseCase."Voice Call".File "/Samsung/a52q/VoiceCall.conf"\n')
    directory = root / 'Samsung/a52q'
    directory.mkdir(parents=True)
    (directory / 'VoiceCall.conf').write_text(
        replace_actions((profile / 'VoiceCall.conf').read_text(), actions))
    for action in ('Enable', 'Disable'):
        (directory / f'Earpiece{action}Seq.conf').touch()
        for output in (codec, Path('codecs/qcom-lpass/rx-macro')):
            (root / output).mkdir(parents=True, exist_ok=True)
            (root / output / f'Headphone{action}Seq.conf').touch()
        name = codec / f'HeadphoneMic{action}Seq.conf'
        (root / name).write_text(replace_actions((alsa / name).read_text(), actions))
    (root / 'mark').write_text('#!/bin/sh\necho "$1" >>trace\n')
    (root / 'mark').chmod(0o700)
    errors = []
    for mic, adc in [('Mic1', 'ADC1'), ('Headset', 'ADC2')]:
        log = root / 'trace'
        log.write_text('')
        subprocess.run(
            ['alsaucm', '-c', 'A52Sim', 'set', '_verb', 'Voice Call', 'set', '_enadev', mic],
            check=True, timeout=8, env=dict(os.environ, ALSA_CONFIG_UCM2=str(root)),
            cwd=root)
        seq = [actions[int(x)] for x in re.findall(r'^step([0-9]+)$', log.read_text(), re.M)]
        print(mic, len(seq), "actions")
        if seq.count(start) != 1 or seq.count(mute) != 1:
            errors.append(f'{mic} needs one initial mute and one voice start')
        if start not in seq or f"name='{adc} Switch' 1" not in seq or (
                seq.index(f"name='{adc} Switch' 1") > seq.index(start)):
            errors.append(f'{mic} starts before the ADC is ready')
        route = "name='TX DEC0 MUX' SWR_MIC"
        if route not in seq or (mute in seq and seq.index(mute) > seq.index(route)):
            errors.append(f'{mic} missing route or routes the mic before mute')
        if not seq or seq[-1] != start:
            errors.append(f'{mic} voice start must follow all codec controls')
        if [step for step in seq if step.startswith("name='TX_DEC0 Volume'")] != [mute]:
            errors.append(f'{mic} must leave TX gain at zero until source restoration')
    if errors:
        raise SystemExit('\n'.join(errors))


with tempfile.TemporaryDirectory() as tmp:
    simulate(Path(tmp))
