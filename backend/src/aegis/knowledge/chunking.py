"""Markdown documents → section-aware chunks with front-matter metadata."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_FM = re.compile(r"^---\n(.*?)\n---\n", re.S)
_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
MAX_CHARS = 900
OVERLAP = 120


@dataclass
class Doc:
    id: str
    path: str
    title: str
    kind: str
    services: list[str]
    fault_classes: list[str]
    actions: list[str]
    synthetic: bool
    body: str
    checksum: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chunk:
    id: str  # "<doc id>#<n>"
    doc_id: str
    title: str
    section: str
    text: str
    kind: str
    services: list[str]
    fault_classes: list[str]
    path: str

    def embed_text(self) -> str:
        return f"{self.title} — {self.section}\n{self.text}"


def load_doc(path: Path, root: Path) -> Doc:
    raw = path.read_text(encoding="utf-8")
    m = _FM.match(raw)
    meta: dict[str, Any] = yaml.safe_load(m.group(1)) if m else {}
    body = raw[m.end() :] if m else raw
    rel = path.relative_to(root).as_posix()
    return Doc(
        id=str(meta.get("id") or rel.rsplit(".", 1)[0].replace("/", "-")),
        path=rel,
        title=str(meta.get("title") or path.stem),
        kind=str(meta.get("kind") or "reference"),
        services=list(meta.get("services") or []),
        fault_classes=list(meta.get("fault_classes") or []),
        actions=list(meta.get("actions") or []),
        synthetic=bool(meta.get("synthetic", False)),
        body=body,
        checksum=hashlib.sha256(raw.encode()).hexdigest(),
        meta=meta,
    )


def load_corpus(root: str | Path) -> list[Doc]:
    r = Path(root)
    return [load_doc(p, r) for p in sorted(r.rglob("*.md")) if p.name.lower() != "readme.md"]


def _split(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        if cur and len(cur) + len(para) + 2 > MAX_CHARS:
            parts.append(cur)
            cur = cur[-OVERLAP:] + "\n\n" + para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts


def chunk_doc(doc: Doc) -> list[Chunk]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    path: list[str] = []
    for line in doc.body.splitlines():
        h = _HEADING.match(line)
        if h:
            level = len(h.group(1))
            path = [*path[: level - 1], h.group(2).strip()]
            sections.append((" > ".join(path[1:] or path), []))
        else:
            sections[-1][1].append(line)
    chunks: list[Chunk] = []
    for name, lines in sections:
        text = "\n".join(lines).strip()
        if not text:
            continue
        for piece in _split(text):
            chunks.append(
                Chunk(
                    id=f"{doc.id}#{len(chunks)}",
                    doc_id=doc.id,
                    title=doc.title,
                    section=name or doc.title,
                    text=piece,
                    kind=doc.kind,
                    services=doc.services,
                    fault_classes=doc.fault_classes,
                    path=doc.path,
                )
            )
    return chunks
