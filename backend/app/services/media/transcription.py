import asyncio
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Protocol


@dataclass(frozen=True)
class TranscriptSegment:
    start_seconds: float
    end_seconds: float
    text: str


@dataclass(frozen=True)
class SpeechTranscript:
    segments: list[TranscriptSegment]
    detected_language: str | None


class TranscriptionService(Protocol):
    async def transcribe(
        self,
        audio_path: Path,
        language_hint: str | None = None,
    ) -> SpeechTranscript:
        """Return local timestamped transcript segments and the detected language."""


class WhisperSegmentLike(Protocol):
    start: float
    end: float
    text: str


class WhisperInfoLike(Protocol):
    language: str | None


class WhisperModelLike(Protocol):
    def transcribe(
        self,
        audio: str,
        *,
        language: str | None,
        task: str,
        beam_size: int,
        vad_filter: bool,
    ) -> tuple[Iterable[WhisperSegmentLike], WhisperInfoLike]:
        ...


class WhisperTranscriber:
    def __init__(self, model_loader: Callable[[], WhisperModelLike] | None = None) -> None:
        self._model_loader = model_loader or _load_whisper_model

    async def transcribe(
        self,
        audio_path: Path,
        language_hint: str | None = None,
    ) -> SpeechTranscript:
        return await asyncio.to_thread(
            self._transcribe_sync,
            audio_path,
            language_hint,
        )

    def _transcribe_sync(
        self,
        audio_path: Path,
        language_hint: str | None,
    ) -> SpeechTranscript:
        model = self._model_loader()
        raw_segments, info = model.transcribe(
            str(audio_path),
            language=language_hint,
            task="transcribe",
            beam_size=5,
            vad_filter=True,
        )
        segments = [
            TranscriptSegment(
                start_seconds=float(segment.start),
                end_seconds=float(segment.end),
                text=str(segment.text).strip(),
            )
            for segment in raw_segments
            if str(segment.text).strip()
        ]
        return SpeechTranscript(
            segments=segments,
            detected_language=getattr(info, "language", None),
        )


@lru_cache(maxsize=1)
def _load_whisper_model() -> WhisperModelLike:
    try:
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise RuntimeError("Faster Whisper is not installed.") from error
    return WhisperModel("small", device="cpu", compute_type="int8")
