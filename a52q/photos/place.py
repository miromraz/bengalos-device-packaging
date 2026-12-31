"""Where photos are taken, from the desktop's location service. It tells only while Location is on in the quick settings."""
import json
from pathlib import Path

import gi
from gi.repository import Gio, GLib

try:
    gi.require_version('Geoclue', '2.0')
    from gi.repository import Geoclue
except ValueError:
    Geoclue = None          # the package gir1.2-geoclue-2.0 is missing

# One setting for both camera apps, as on the stock camera. A52 Photo has it in its menu.
OPTIONS = Path(GLib.get_user_config_dir()) / 'a52-photo.json'


def wanted():
    try:
        return json.loads(OPTIONS.read_text()).get('place') is True
    except (OSError, ValueError, AttributeError):
        return False


class Place:
    asked = service = None

    def __init__(self, tell):
        self.tell = tell

    def run(self, wanted):
        if wanted and not Geoclue:
            self.tell('No location tags: the location service is not installed.')
        elif wanted and not self.asked:
            self.asked = Gio.Cancellable()
            # Answers with the first position, which can take a minute.
            Geoclue.Simple.new('org.a52q.Photo', Geoclue.AccuracyLevel.EXACT, self.asked, self.found)
        elif not wanted and self.asked:
            self.asked.cancel()
            if self.service:
                self.service.get_client().call_stop(None, None)
            self.asked = self.service = None

    def found(self, _source, result):
        try:
            service = Geoclue.Simple.new_finish(result)
        except GLib.Error as error:
            if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                print(f'Location tags: {error.message}', flush=True)
                self.tell('No location tags. Turn on Location in the quick settings.')
                self.asked = None
            return
        if self.asked:
            self.service = service
        else:
            service.get_client().call_stop(None, None)

    def now(self):
        """Latitude, longitude, metres above the sea or None, and the time in seconds since 1970"""
        at = self.service and self.service.get_location()
        if not at or not (at.props.latitude or at.props.longitude):
            return None
        height, when = at.props.altitude, at.props.timestamp.unpack()
        return at.props.latitude, at.props.longitude, height if height > -1e5 else None, when[0]
