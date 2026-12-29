"""One-shot PNG sanitizer. Invoked as a resource-bounded subprocess in the Linux service."""

import io
import sys

LIMIT = 5 * 1024 * 1024


def sanitize(raw):
    from PIL import Image

    if not 0 < len(raw) <= LIMIT:
        raise ValueError()
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as source:
        if source.width * source.height > 8_000_000 or getattr(source, "is_animated", False):
            raise ValueError()
        source.verify()
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as source:
        image = source.convert("RGBA")
        image.info.clear()
        out = io.BytesIO()
        image.save(out, format="PNG")
        if out.tell() > LIMIT:
            raise ValueError()
        return out.getvalue()


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
    try:
        sys.stdout.buffer.write(sanitize(sys.stdin.buffer.read(LIMIT + 1)))
    except Exception:
        sys.exit(1)
