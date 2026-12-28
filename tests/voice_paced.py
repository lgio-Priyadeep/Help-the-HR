"""Offline Linux regression. Pipe synthetic WAVs into the app image (see RUNBOOK)."""
import ctypes
import io
import struct
import sys
import wave

CASES = (
    ("does E one zero two", "self"),
    ("does E one zero three", "blocked"),
    ("do E one zero two and E one zero three", "clarify"),
)
SPEEDS = (140, 175, 200)


def generate(sample=None):
    # Synchronous retrieval keeps synthetic audio in memory on the host.
    lib = ctypes.CDLL("libespeak-ng.so.1")
    rate = lib.espeak_Initialize(2, 0, None, 0)
    if rate <= 0 or lib.espeak_SetVoiceByName(b"en-us"):
        raise RuntimeError("Install eSpeak NG with the en-us voice")

    @ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
    def collect(samples, count, events):
        if samples:
            pcm.extend(ctypes.string_at(samples, count * 2))
        return 0

    lib.espeak_SetSynthCallback(collect)
    for speed in ((150,) if sample else SPEEDS):
        if lib.espeak_SetParameter(1, speed, 0):
            raise RuntimeError("Cannot set speech speed")
        for subject, _ in CASES:
            pcm = bytearray()
            phrase = (sample or f"How many leave days {subject} have left?").encode()
            if lib.espeak_Synth(phrase, len(phrase) + 1, 0, 1, 0, 1, None, None):
                raise RuntimeError("Speech generation failed")
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", ""))
                wav.writeframes(pcm)
            if sample:
                sys.stdout.buffer.write(buf.getvalue())
                return
            sys.stdout.buffer.write(struct.pack(">I", buf.tell()) + buf.getvalue())


def check():
    from app import voice
    from app.guards import normalize

    failures = 0
    for speed in SPEEDS:
        for _, expected in CASES:
            size, = struct.unpack(">I", sys.stdin.buffer.read(4))
            if not 0 < size <= voice.MAX_BYTES:
                raise ValueError("Invalid synthetic fixture size")
            text = voice.transcribe(voice.decode(sys.stdin.buffer.read(size)))
            result = normalize(text or "", "E102")
            if expected == "self":
                masked = result.get("text", "").lower().rstrip("?.!")
                passed = (result.get("target") == "E102" and
                          masked == "how many leave days does [employee] have left")
            else:
                passed = result.get("status") == expected and bool(text)
            print(speed, expected, "pass" if passed else "fail")
            failures += int(not passed)
    return int(bool(failures))


if __name__ == "__main__":
    if sys.argv[1:] == ["generate"]:
        generate()
    elif len(sys.argv)==3 and sys.argv[1]=="sample":
        generate(sys.argv[2])
    elif sys.argv[1:] == ["check"]:
        sys.exit(check())
    else:
        sys.exit("Use generate or check")
