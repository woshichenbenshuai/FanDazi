import base64
import io
import math
import re
import subprocess
import tempfile
from pathlib import Path

import imageio_ffmpeg
import pillow_heif
from PIL import Image, ImageDraw, ImageOps

from .kitchen import UserError

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = 35000000
MAX_SECONDS = 600


def data_url(mime, raw):
    return "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")


def image_input(data):
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 35000000:
                raise UserError("图片分辨率太高，请压缩后重试。")
            im.thumbnail((1500, 1500))
            out = io.BytesIO()
            ImageOps.exif_transpose(im).convert("RGB").save(out, "JPEG", quality=87)
            return {
                "type": "image_url",
                "image_url": {"url": data_url("image/jpeg", out.getvalue())},
            }
    except (OSError, ValueError, Image.DecompressionBombError):
        raise UserError("读不到图片，请使用 JPG、PNG、HEIC 或 WebP。") from None


def ffmpeg(*args, check=True):
    try:
        r = subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-hide_banner",
                "-nostdin",
                "-y",
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov,matroska,webm,avi,flv,mpeg,mpegts",
                *map(str, args),
            ],
            check=False,
            capture_output=True,
            timeout=95,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if check and r.returncode:
            raise UserError("视频解码失败，请使用可播放的 MP4、MOV 或 WebM。")
        return r.stderr.decode("utf8", "replace")
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        raise UserError("视频处理失败，请检查 FFmpeg 或剪短视频再试。") from None


def _caption_sheet(frames):
    """Tile the lower part of neighboring frames with their approximate offsets."""
    with Image.open(io.BytesIO(frames[0][1])) as first:
        portrait = first.height > first.width
        width = 380 if portrait else 500
        height = round(width * first.height / first.width)
    top, bottom = (0.55, 0.86) if portrait else (0.55, 1.0)
    height = min(210, max(1, round(height * (bottom - top))))
    row_height = height + 16
    sheet = Image.new("RGB", (2 * width, math.ceil(len(frames) / 2) * row_height))
    draw = ImageDraw.Draw(sheet)
    for index, (seconds, data) in enumerate(frames):
        x, y = (index % 2) * width, (index // 2) * row_height
        draw.text((x + 4, y), f"{seconds:.1f} s", fill="white")
        with Image.open(io.BytesIO(data)) as frame:
            band = frame.crop(
                (
                    0,
                    int(frame.height * top),
                    frame.width,
                    math.ceil(frame.height * bottom),
                )
            )
            band.thumbnail((width, height))
            sheet.paste(band, (x + (width - band.width) // 2, y + 16))
    out = io.BytesIO()
    sheet.save(out, "JPEG", quality=88)
    return out.getvalue()


def frame_content(frames, *, captions):
    """Send at most 24 images, including extra subtitle samples when speech is missing."""

    def image(raw):
        return {"type": "image_url", "image_url": {"url": data_url("image/jpeg", raw)}}

    content = []
    include_bands = captions and len(frames) > 24
    count = min(len(frames), 12 if include_bands else 24)
    for i in range(count):
        start = i * len(frames) // count
        end = (i + 1) * len(frames) // count
        seconds, data = frames[start]
        content.extend([{"type": "text", "text": f"约 {seconds:.1f} 秒"}, image(data)])
        if include_bands:
            content.extend(
                [
                    {
                        "type": "text",
                        "text": "同一段画面的字幕区域，按行从左到右，标注为视频位置（秒），非烹饪时长。",
                    },
                    image(_caption_sheet(frames[start:end])),
                ]
            )
    return content


def video_parts(data, native=False, transcribe=True):
    # All intermediates disappear before the network request or on any exception.
    with tempfile.TemporaryDirectory(prefix="fandazi-") as td:
        root = Path(td)
        path = root / "input.video"
        path.write_bytes(data)
        info = ffmpeg("-i", path, check=False)
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
        if not m or "Video:" not in info:
            raise UserError("未识别视频时长，请转成 MP4 或 MOV 后再试。")
        duration = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
        if not 0 < duration <= MAX_SECONDS:
            raise UserError("单段视频请控制在 10 分钟以内。")
        source = ["-v", "error", "-threads", "2", "-i", path, "-t", str(duration)]
        if native:
            output = root / "clip.mp4"
            ffmpeg(
                *source,
                "-vf",
                "fps=4,scale=640:640:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "veryfast",
                "-b:v",
                "220k",
                "-maxrate",
                "260k",
                "-bufsize",
                "520k",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-ac",
                "1",
                "-b:a",
                "40k",
                output,
            )
            if output.stat().st_size > 7000000:
                raise UserError("千问视频压缩后仍偏大，请剪短至 3 分钟或分段上传。")
            return (
                [
                    {
                        "type": "video_url",
                        "video_url": {"url": data_url("", output.read_bytes())},
                    }
                ],
                None,
                duration,
            )
        # Decode once. The caller selects the final images after transcription.
        interval = max(1, duration / 168)
        ffmpeg(
            *source,
            "-vf",
            f"fps=1/{interval:.4f}:round=up,scale=800:800:force_original_aspect_ratio=decrease",
            "-frames:v",
            "168",
            "-q:v",
            "4",
            root / "frame%03d.jpg",
        )
        frames = []
        for i, frame in enumerate(sorted(root.glob("frame*.jpg"))):
            frames.append((i * interval, frame.read_bytes()))
        if not frames:
            raise UserError("没有读到有效画面，请换一段视频。")
        audio = None
        if transcribe and "Audio:" in info:
            ffmpeg(
                *source,
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                root / "audio.wav",
            )
            audio = (root / "audio.wav").read_bytes()
        return frames, audio, duration
