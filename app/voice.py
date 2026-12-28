"""Local, bounded audio decoding. Never write uploads to disk."""
import io
import re
from fractions import Fraction
from pathlib import Path
from threading import Lock

from fastapi import HTTPException

from app.employee_refs import ID_CONTEXT, leave_terms
from app.pii import DIGITS, WORD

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


# A retry may supply the question opening, never the employee initial or
# digits. Limit it to a single short clause with numeric evidence. Do not
# discard extra clauses, conjunctions, wrong initials or malformed E references.
_NUMBER = re.compile(rf"[0-9]|{WORD}", re.I)
_BALANCE = re.compile(
    r"how many (?P<topic>leaves?|leaf|league games) "
    r"(?:(?:days|bays|been|they['’]ve) )?(?:does|done|do|they need only),? "
    rf"(?:the )?(?P<subject>E?[0-9](?: ?[0-9]){{2}}|"
    rf"{WORD} (?:{WORD}|near or|hero) (?:{WORD}|to)) (?:have|hand|and) left[.?!]?", re.I)
# A browser recording can split "leave days" with a hyphen or mishear
# "days" as "dains". Only retry one complete, explicit employee reference.
_LEAVE_EVIDENCE = re.compile(
    r"how many leave[- ](?:days|dains) (?:does|done) "
    r"(?P<subject>E[0-9](?: ?[0-9]){2}) have left[.?!]?", re.I)
_OPENING = "How many leave days does"
_RETRY = re.compile(
    rf"{_OPENING} (?P<subject>E ?[0-9](?: ?[0-9]){{2}}) have left[.?!]?", re.I)


def _digits(subject):
    return "".join(DIGITS.get(m[0].lower(), m[0]) for m in _NUMBER.finditer(subject))


def _recognize(samples, **options):
    segments, _ = _model.transcribe(
        samples, language="en", condition_on_previous_text=False, **options)
    text = " ".join(s.text.strip() for s in segments).strip()
    text = _LEAF_DAYS.sub(r"\1leave", text)
    return _SPELLED_ID.sub(lambda match: match[0].replace("-", " "), text)


def _retry_balance(samples, text):
    # Restrict a vocabulary-assisted retry to the complete self question.
    # Never repair employee references, extra clauses or an ambiguous "earthly".
    if re.fullmatch(r"how many earnedly days do i have left[?.!]?",text,re.I):
        again = _recognize(samples,initial_prompt="Annual leave. Sick leave. Earned leave. Casual leave. Unpaid leave.",temperature=0)
        return again if re.fullmatch(r"how many earned leave days do i have left[?.!]?",again,re.I) else None
    match = _BALANCE.fullmatch(text) or _LEAVE_EVIDENCE.fullmatch(text)
    if not match or re.match(r"how many leave days (?:do|does) E", text, re.I):
        return text
    subject = match["subject"]
    heard = _digits(subject)
    if match.re is _BALANCE and match["topic"].lower() == "league games":
        # Verify the topic without prompting the decoder with "leave".
        check = _recognize(samples, prefix="How many", beam_size=1, temperature=0)
        evidence = _LEAVE_EVIDENCE.fullmatch(check)
        if not evidence or _digits(evidence["subject"]) != heard:
            return None

    retry = _recognize(samples, prefix=_OPENING, beam_size=1, temperature=0)
    candidate = _RETRY.fullmatch(retry)
    if candidate:
        digits = _digits(candidate["subject"])
        if len(heard) == 3:
            return retry if heard == digits else None
        # For broken digit words require two complete, matching readings
        # and agreement with every identifiable position in the first pass.
        words = subject.lower().split()
        if DIGITS[words[0]] != digits[0] or DIGITS.get(words[-1], digits[-1]) != digits[-1]:
            return None
        if words[1] in DIGITS and DIGITS[words[1]] != digits[1]:
            return None
        check = _recognize(samples, prefix=_OPENING, beam_size=3, temperature=0)
        evidence = _RETRY.fullmatch(check)
        if evidence and _digits(evidence["subject"]) == digits:
            return retry
    # No safe transcript. Route through the shared clarification path.
    return None


def display_transcript(result):
    """Keep uncertain number fragments out of unsuccessful voice replies."""
    text = result.get("text", "")
    status = result["answer"].status
    if status in ("clarify", "out_of_scope") and _NUMBER.search(text):
        # A partial reference can accompany "my" or a misheard topic.
        if ID_CONTEXT.search(leave_terms(text)) or status == "out_of_scope":
            return ""
    return text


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
            samples = np.concatenate(parts).astype(np.float32) / 32768
            # Browser capture can start well before speech. Align the first
            # nonzero sample to the first 20 ms Whisper encoder frame. Only
            # discard whole frames of digital silence, after duration checks.
            frame_size = 320
            first = int(np.argmax(samples != 0)) if samples.size else 0
            return samples[first // frame_size * frame_size:]
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Audio could not be decoded. Please type your question.") from None


def available():
    if _model is not None:
        return True
    try:
        return all((Path("/speech/small.en") / name).stat().st_size > 0
                   for name in ("model.bin", "tokenizer.json", "config.json", "vocabulary.txt"))
    except OSError:
        return False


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
        text = _recognize(samples, beam_size=5)
        return _retry_balance(samples, text)
