"""Local, bounded audio decoding. Never write uploads to disk."""
import io
import re
from fractions import Fraction
from threading import Lock

from fastapi import HTTPException

MAX_BYTES = 5 * 1024 * 1024
MAX_SECONDS = 30
_model = None
_lock = Lock()

# Whisper sometimes punctuates three individually spoken digits as E1-0 2
# or E1-0-2. Preserve every character position for the shared length and
# reference checks. Never supply a missing initial or digit.
_SPELLED_ID = re.compile(r"\b[Ee][0-9][ -][0-9][ -][0-9]\b")


# Correct this homophone only in a spoken balance question. The replacement
# expands the input and leaves every reference for the normal access checks.
_LEAF_DAYS = re.compile(
    r"^(how many (?:annual )?)leaf(?= days\b.*\b(?:left|remaining|available)\b)", re.I)


def decode(data):
    import av
    import numpy as np

    try:
        with av.open(io.BytesIO(data), options={"protocol_whitelist": "pipe,custom"}) as source:
            if len(source.streams.audio) != 1 or source.streams.video:
                raise ValueError
            elapsed = Fraction()
            converter = av.AudioResampler(format="s16", layout="mono", rate=16000)
            parts = []
            for frame in source.decode(audio=0):
                elapsed += Fraction(frame.samples, frame.sample_rate)
                if elapsed > MAX_SECONDS:
                    raise HTTPException(413, "Please record at most 30 seconds or type your question.")
                frame.pts = None
                parts.extend(f.to_ndarray().flatten() for f in converter.resample(frame))
            parts.extend(f.to_ndarray().flatten() for f in converter.resample(None))
            return np.concatenate(parts).astype(np.float32) / 32768
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Audio could not be decoded. Please type your question.") from None


def transcribe(samples):
    global _model
    with _lock:
        from faster_whisper.vad import get_speech_timestamps

        # Gate silence only. Keep the entire utterance for subject and privacy checks.
        if not get_speech_timestamps(samples):
            return ""
        if _model is None:
            from faster_whisper import WhisperModel

            _model = WhisperModel("/speech/small.en", device="cpu", compute_type="int8",
                                  local_files_only=True, cpu_threads=2)
        # Prompt text can be echoed as speech and change the intent or subject.
        # Decode only the recording. Never strip a possible second subject.
        segments, _ = _model.transcribe(
            samples, language="en", beam_size=5, condition_on_previous_text=False,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        text = _LEAF_DAYS.sub(r"\1leave", text)
        return _SPELLED_ID.sub(lambda match: match[0].replace("-", " "), text)
