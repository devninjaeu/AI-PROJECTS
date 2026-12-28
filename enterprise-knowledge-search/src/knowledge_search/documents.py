"""Read Markdown files and split them into passages."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

MAX_WORDS = 160
OVERLAP_WORDS = 30


@dataclass(frozen=True)
class Chunk:
    heading: str
    body: str


@dataclass(frozen=True)
class Document:
    path: str
    title: str
    groups: tuple[str, ...]
    text: str

    @property
    def hash(self) -> str:
        return hashlib.sha256("\0".join([self.title, *self.groups, self.text]).encode()).hexdigest()


def parse(path: str, raw: str) -> Document:
    match = re.match(r"---\n(.*?)\n---\n(.*)", raw, re.DOTALL)
    if not match:
        raise ValueError(f"{path}: missing the --- header with title and groups")
    header = dict(line.split(":", 1) for line in match[1].splitlines() if ":" in line)
    groups = tuple(sorted({g.strip() for g in header.get("groups", "").split(",") if g.strip()}))
    title = header.get("title", "").strip()
    if not title or not groups:
        # Refuse rather than guess: a document without groups must not become public by accident.
        raise ValueError(f"{path}: title and groups are both required")
    return Document(path, title, groups, match[2].strip())


def load_folder(folder: Path) -> list[Document]:
    return [
        parse(p.relative_to(folder).as_posix(), p.read_text(encoding="utf-8")) for p in sorted(folder.rglob("*.md"))
    ]


def split(document: Document) -> list[Chunk]:
    """One passage per section. Long sections are cut into overlapping windows."""
    chunks = []
    for section in re.split(r"(?m)^(?=#{1,3} )", document.text):
        if not section.strip():
            continue
        first, _, rest = section.partition("\n")
        is_heading = first.startswith("#")
        heading = f"{document.title} > {first.lstrip('# ').strip()}" if is_heading else document.title
        words = (rest if is_heading else section).split()
        for start in range(0, len(words), MAX_WORDS - OVERLAP_WORDS):
            chunks.append(Chunk(heading, " ".join(words[start : start + MAX_WORDS])))
            if start + MAX_WORDS >= len(words):
                break
    return chunks
