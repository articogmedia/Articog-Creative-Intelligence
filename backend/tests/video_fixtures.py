from pathlib import Path
import subprocess


def generate_video_fixtures(directory: Path, ffmpeg: str) -> dict[str, Path]:
    videos = {
        "black": directory / "black-section.mp4",
        "silent": directory / "silent-audio.mp4",
        "clean": directory / "clean-video.mp4",
        "exposure": directory / "clipped-exposure.mp4",
        "repeated": directory / "repeated-cadence.mp4",
        "flicker": directory / "rapid-flicker.mp4",
        "clipped_audio": directory / "clipped-audio.mkv",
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
        "exposure": [
            "-f", "lavfi", "-i", "color=c=white:s=320x240:r=25:d=2",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(videos["exposure"]),
        ],
        "repeated": [
            "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=3",
            "-vf", "select='not(mod(n,2))',setpts=N/(12.5*TB),fps=25",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(videos["repeated"]),
        ],
        "flicker": [
            "-f", "lavfi", "-i", "nullsrc=size=160x120:rate=25:duration=2",
            "-vf", "geq=lum='if(mod(N,2),255,0)':cb=128:cr=128",
            "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(videos["flicker"]),
        ],
        "clipped_audio": [
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25:duration=5",
            "-f", "lavfi", "-i", "aevalsrc=2*sin(440*2*PI*t):s=48000:d=5",
            "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "pcm_f32le", "-shortest", str(videos["clipped_audio"]),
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
