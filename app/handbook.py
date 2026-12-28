"""Reviewed synthetic Markdown. The highest numbered version is active."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re

from app.catalog import ROOT
from app.guards import OVERRIDE
from app.policy import SUSPECT


def clean(text):
    return " ".join(re.findall(r"[\w]+", text.casefold().replace("’", "'")))


@dataclass(frozen=True)
class Document:
    slug: str
    version: str
    domain: str
    title: str
    aliases: tuple
    body: str
    digest: str

    @property
    def key(self):
        return f"{self.slug}/{self.version}#policy"

    def entry(self):
        return dict(title=self.title, domain=self.domain, version=self.version, section="Policy",
                    body=self.body, link="/policies/" + self.key)

    def record(self):
        return (self.slug, self.version, self.title, self.domain, f"{self.slug}/{self.version}.md",
                self.digest, "policy", self.body)


def parse(slug, version, raw):
    if not re.fullmatch(r"handbook-[a-z][a-z0-9-]{1,55}", slug) or not re.fullmatch(r"v[1-9][0-9]{0,5}", version):
        raise ValueError("Expected handbook-topic/v1.md")
    text = raw.replace("\r\n", "\n").strip()
    fields = text.split("\n\n")
    if len(fields) != 4 or not fields[0].startswith("# ") or fields[1] not in ("HR", "IT"):
        raise ValueError("Expected a title, department, search phrases and one paragraph")
    heading, domain, phrases, body = fields
    title = heading[2:].strip()
    aliases = tuple(map(clean, phrases.split("|")))
    if (not 3 <= len(title) <= 90 or not 20 <= len(body) <= 1200 or "\n" in title + body + phrases
            or not all(3 <= len(a) <= 100 for a in aliases) or OVERRIDE.search(text)
            or SUSPECT.search(text) or any(c in text for c in "<>\x00")):
        raise ValueError("Review title, phrases and policy text before publishing")
    return Document(slug, version, domain, title, aliases, body, sha256(text.encode()).hexdigest())


class Handbook:
    def __init__(self, root=ROOT):
        self.versions = []
        self.live = {}
        self.phrases = {}
        for path in sorted(root.glob("handbook-*/*.md")):
            doc = parse(path.parent.name, path.stem, path.read_text(encoding="utf-8"))
            self.versions.append(doc)
            old = self.live.get(doc.slug)
            if not old or int(doc.version[1:]) > int(old.version[1:]):
                self.live[doc.slug] = doc
        for doc in self.live.values():
            for phrase in (*doc.aliases, clean(doc.title)):
                if self.phrases.setdefault(phrase, doc) != doc:
                    raise ValueError(f"Ambiguous policy phrase: {phrase}")

    def find(self, text):
        query = clean(text)
        query = re.sub(r"^(?:please |could you tell me |can you tell me )", "", query)
        query = re.sub(r"^(?:how can i |how should i |where do i )", "how do i ", query)
        query = re.sub(r"^(?:what about |how about |what is (?:our |the )?|tell me about |explain )", "", query)
        for variant in (clean(text), query, re.sub(r"^(?:how do i |how to |where can i )", "", query)):
            if variant in self.phrases:
                return self.phrases[variant]
        return None
