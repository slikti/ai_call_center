"""Knowledge base: load client .md files, store, index, search.

Storage: raw markdown persisted on disk under settings.knowledge_base_dir and
mirrored as a row in the knowledge_documents table for tenant/scenario scoping.
Indexing: documents are chunked by markdown structure; search ranks chunks with
a lightweight TF-IDF over the active document set (no external deps).
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.entities import KnowledgeDocument

_WORD_RE = re.compile(r"[\w\-]+", re.UNICODE)
_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)


def tokenize(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text or "")]


def chunk_markdown(content: str, max_chars: int = 700) -> list[str]:
    """Split markdown into semantic chunks: keep a heading with its body, then
    pack paragraphs up to max_chars so each chunk stays retrieval-sized."""
    content = (content or "").strip()
    if not content:
        return []
    # Split on headings while keeping them attached to following text.
    sections: list[str] = []
    last = 0
    for match in _HEADING_RE.finditer(content):
        if match.start() > last:
            sections.append(content[last:match.start()].strip())
        last = match.start()
    sections.append(content[last:].strip())
    sections = [s for s in sections if s]

    chunks: list[str] = []
    for section in sections:
        if len(section) <= max_chars:
            chunks.append(section)
            continue
        cur = ""
        for para in re.split(r"\n\s*\n", section):
            para = para.strip()
            if not para:
                continue
            if len(cur) + len(para) + 2 <= max_chars:
                cur = (cur + "\n\n" + para).strip()
            else:
                if cur:
                    chunks.append(cur)
                cur = para[:max_chars]
        if cur:
            chunks.append(cur)
    return chunks


@dataclass
class KBHit:
    score: float
    text: str
    source: str


@dataclass
class _IndexedChunk:
    text: str
    source: str
    tf: dict[str, int] = field(default_factory=dict)
    length: int = 0


def storage_dir() -> str:
    os.makedirs(settings.knowledge_base_dir, exist_ok=True)
    return settings.knowledge_base_dir


def _doc_path(doc_id: int) -> str:
    return os.path.join(storage_dir(), f"doc_{doc_id}.md")


def save_document(
    db: Session,
    tenant_id: int,
    title: str,
    filename: str,
    content: str,
    scenario_id: int | None = None,
) -> KnowledgeDocument:
    """Persist an uploaded .md file: row + on-disk copy."""
    doc = KnowledgeDocument(
        tenant_id=tenant_id,
        scenario_id=scenario_id,
        title=title or filename,
        filename=filename,
        content=content,
        char_count=len(content),
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    try:
        with open(_doc_path(doc.id), "w", encoding="utf-8") as fh:
            fh.write(content)
    except OSError:
        pass  # DB copy remains the source of truth
    return doc


def delete_document(db: Session, doc: KnowledgeDocument) -> None:
    path = _doc_path(doc.id)
    db.delete(doc)
    db.commit()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass


class KnowledgeBase:
    """Search interface over a tenant's (optionally scenario-scoped) documents."""

    def __init__(self, db: Session, tenant_id: int, scenario_id: int | None = None):
        self.db = db
        self.tenant_id = tenant_id
        self.scenario_id = scenario_id
        self._index: list[_IndexedChunk] | None = None
        self._idf: dict[str, float] = {}

    def documents(self) -> list[KnowledgeDocument]:
        q = self.db.query(KnowledgeDocument).filter(
            KnowledgeDocument.tenant_id == self.tenant_id,
            KnowledgeDocument.is_active == True,  # noqa: E712
        )
        docs = q.all()
        if self.scenario_id is None:
            return docs
        # Scenario-scoped docs + tenant-wide (scenario_id is NULL) docs.
        return [d for d in docs if d.scenario_id in (None, self.scenario_id)]

    def _build_index(self) -> None:
        chunks: list[_IndexedChunk] = []
        df: dict[str, int] = {}
        for doc in self.documents():
            for chunk in chunk_markdown(doc.content):
                toks = tokenize(chunk)
                if not toks:
                    continue
                tf: dict[str, int] = {}
                for t in toks:
                    tf[t] = tf.get(t, 0) + 1
                chunks.append(_IndexedChunk(text=chunk, source=doc.title, tf=tf, length=len(toks)))
                for term in tf:
                    df[term] = df.get(term, 0) + 1
        n = max(len(chunks), 1)
        self._idf = {term: math.log(1 + n / count) for term, count in df.items()}
        self._index = chunks

    def search(self, query: str, top_k: int = 3) -> list[KBHit]:
        if self._index is None:
            self._build_index()
        assert self._index is not None
        q_terms = set(tokenize(query))
        if not q_terms or not self._index:
            return []
        scored: list[KBHit] = []
        for chunk in self._index:
            if chunk.length == 0:
                continue
            score = 0.0
            for term in q_terms:
                if term in chunk.tf:
                    score += (chunk.tf[term] / chunk.length) * self._idf.get(term, 0.0)
            if score > 0:
                scored.append(KBHit(score=score, text=chunk.text, source=chunk.source))
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:top_k]

    def context_for(self, query: str, top_k: int = 3, max_chars: int = 1200) -> str:
        """Flatten top hits into a prompt-ready context block."""
        hits = self.search(query, top_k=top_k)
        if not hits:
            return ""
        out: list[str] = []
        used = 0
        for hit in hits:
            piece = f"[{hit.source}] {hit.text}".strip()
            if used + len(piece) > max_chars:
                piece = piece[: max(0, max_chars - used)]
            if not piece:
                break
            out.append(piece)
            used += len(piece)
        return "\n\n".join(out)
