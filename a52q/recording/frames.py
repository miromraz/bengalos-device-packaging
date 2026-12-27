"""Frame-accurate stills from local A52 MP4s, including variable presentation times."""
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import tempfile


class Frames:
    def __init__(self, path):
        self.path = Path(path).absolute()
        if self.path.suffix.lower() != '.mp4' or not self.path.is_file():
            raise ValueError('Choose a local MP4 video')
        self.original = self.identity()
        self.input = ['-protocol_whitelist', 'file', '-f', 'mov', '-i', str(self.path)]
        result = subprocess.run([
            'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
            'stream=codec_name,width,height,time_base:stream_side_data=rotation:packet=pts,flags',
            '-of', 'json', *self.input,
        ], capture_output=True, timeout=15)
        if result.returncode:
            raise ValueError('Cannot read this MP4')
        data = json.loads(result.stdout)
        if not data.get('streams'):
            raise ValueError('No video track found')
        stream = data['streams'][0]
        self.width, self.height = stream['width'], stream['height']
        if not (0 < self.width <= 3840 and 0 < self.height <= 2160
                and stream['codec_name'] in ('h264', 'hevc')):
            raise ValueError('Choose an H.264 or HEVC clip up to 4K')
        rotation = next((s['rotation'] for s in stream.get('side_data_list', [])
                         if 'rotation' in s), 0)
        if rotation % 90:
            raise ValueError('Unsupported rotation')
        if rotation % 180:
            self.width, self.height = self.height, self.width
        self.unit = Fraction(stream['time_base'])
        # Decode order can differ from presentation order. Exclude samples
        # marked for discard by the MP4 edit list.
        self.pts = sorted(p['pts'] for p in data.get('packets', []) if 'D' not in p['flags'])
        if not self.pts or self.unit <= 0 or len(set(self.pts)) != len(self.pts):
            raise ValueError('Cannot identify individual video frames')

    def identity(self):
        info = self.path.stat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    def seconds(self, index):
        return float((self.pts[index] - self.pts[0]) * self.unit)

    def jpeg(self, index, *, monochrome=False):
        if not 0 <= index < len(self.pts):
            raise IndexError('Frame outside video')
        if self.identity() != self.original:
            raise ValueError('Video changed. Open it again.')
        pts = self.pts[index]
        # Seek just before the target, then require that exact presentation
        # timestamp. FFmpeg applies the MP4 display matrix before JPEG output.
        second = float(self.unit * pts)
        seek = ['-noaccurate_seek', '-seek_timestamp', '1', '-ss', f'{second - .002:.6f}'] if second > .002 else []
        filters = f"select='eq(pts,{pts})'"
        if monochrome:
            filters += ',hue=s=0,eq=contrast=1.08'
        result = subprocess.run([
            'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-copyts', '-threads', '3',
            *seek, *self.input, '-map', '0:v:0', '-an', '-sn', '-dn',
            '-filter_threads', '2', '-vf', filters,
            '-frames:v', '1', '-fps_mode', 'passthrough', '-c:v', 'mjpeg', '-pix_fmt', 'yuvj420p',
            '-threads', '2', '-q:v', '2', '-f', 'image2pipe', 'pipe:1',
        ], capture_output=True, timeout=15)
        data = result.stdout
        if result.returncode or not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
            raise ValueError('Could not decode the selected frame')
        if self.identity() != self.original:
            raise ValueError('Video changed. Open it again.')
        return data


def save_photo(folder, video, index, data):
    """Publish the exact JPEG used for preview, without replacing an earlier photo."""
    return save_jpeg(folder, f'{Path(video).stem[:48]}-frame-{index+1:04d}', data)


def save_jpeg(folder, name, data):
    if not name or Path(name).name != name:
        raise ValueError('Expected a photo name')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
        for n in range(1000):
            dest = folder / (name + (f'-{n}' if n else '') + '.jpg')
            try:
                os.link(temp.name, dest)
            except FileExistsError:
                continue
            return dest
    raise FileExistsError('Too many photos with the same name')
