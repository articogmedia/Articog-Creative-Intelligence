from pathlib import Path
import subprocess


def generate_video_fixtures(directory: Path, ffmpeg: str) -> dict[str, Path]:
    videos = {
        "black": directory / "black-section.mp4",
        "silent": directory / "silent-audio.mp4",
        "clean": directory / "clean-video.mp4",
    }
    commands = {
        "black": [
            "-f", "lavfi", "-i", "color=c=black:s=320x240:r=25:d=1",
            "-f", "lavfi", "-i", "color=c=white:s=320x240:r=25:d=4",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
            str(videos["black"]),
        ],
        "silent": [
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=5",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000:duration=5",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(videos["silent"]),
        ],
        "clean": [
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=5",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(videos["clean"]),
        ],
    }
    for arguments in commands.values():
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-nostdin", "-v", "error", *arguments],
            check=True,
            capture_output=True,
            timeout=30,
        )
    return videos
