from pathlib import Path
from typing import Protocol


class TranscriptionService(Protocol):
    async def transcribe(self, audio_path: Path) -> list[dict]:
        """Return timestamped transcript segments from an approved transcription provider."""


class WhisperTranscriber:
    async def transcribe(self, audio_path: Path) -> list[dict]:
        raise RuntimeError(
            f"Whisper transcription is not configured; no transcript was produced for {audio_path.name}."
        )
