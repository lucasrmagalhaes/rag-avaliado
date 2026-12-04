import re
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings, get_settings
from app.textutil import fold, split_sentences


@dataclass(frozen=True)
class Document:
    id: str
    law: str
    title: str
    source_url: str
    edition: str


@dataclass(frozen=True)
class Chunk:
    id: str
    document_id: str
    law: str
    article: str
    article_key: str
    title: str
    source_url: str
    content: str
    search_text: str

    @property
    def token_count(self) -> int:
        return len(self.content.split())


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        raise ValueError("Documento sem frontmatter")
    _, raw_meta, body = text.split("---", 2)
    meta: dict[str, str] = {}
    for line in raw_meta.strip().splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip()
    return meta, body


@dataclass(frozen=True)
class Article:
    label: str
    content: str
    number: int
    # Onde o artigo fica na norma: "Capítulo V: Das Práticas Comerciais > Seção III: Da Publicidade".
    section: str = ""


_HEADING = re.compile(r"^(T[ÍI]TULO|CAP[ÍI]TULO|SE[ÇC][ÃA]O|SUBSE[ÇC][ÃA]O|LIVRO|PARTE)\s+\S+\s*$", re.IGNORECASE)
_LEVELS = ("parte", "livro", "titulo", "capitulo", "secao", "subsecao")


def split_trailing_headings(body: str) -> tuple[str, list[tuple[str, str]]]:
    """Separa o texto do artigo dos títulos de seção que vêm depois dele.

    No Markdown do corpus, "SEÇÃO IV / Das Práticas Abusivas" aparece no fim do
    artigo anterior, porque o arquivo só marca os artigos. Esse título pertence
    aos artigos seguintes. Devolve o texto limpo e os títulos como
    (nível, "Seção IV: Das Práticas Abusivas").
    """

    lines = body.splitlines()
    start = next((index for index, line in enumerate(lines) if _HEADING.match(line.strip())), None)
    if start is None:
        return body.strip(), []
    headings: list[tuple[str, list[str]]] = []
    for line in (item.strip() for item in lines[start:]):
        if not line:
            continue
        if _HEADING.match(line):
            headings.append((line, []))
        else:
            headings[-1][1].append(line)
    parsed = []
    for name, title_lines in headings:
        level = fold(name.split()[0])
        label = name.title() if name.isupper() else name
        label = re.sub(r"\b([IVXLC]+)\b", lambda match: match.group(1).upper(), label, flags=re.IGNORECASE)
        title = " ".join(title_lines)
        parsed.append((level, f"{label}: {title}" if title else label))
    return "\n".join(lines[:start]).strip(), parsed


def load_documents(corpus_dir: Path) -> list[tuple[Document, list[Article]]]:
    documents = []
    for path in sorted(corpus_dir.glob("*.md")):
        meta, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        document = Document(
            id=meta["id"],
            law=meta["law"],
            title=meta["title"],
            source_url=meta["source_url"],
            edition=meta["edition"],
        )
        articles = []
        current: dict[str, str] = {}
        for section in re.split(r"(?m)^## ", body):
            section = section.strip()
            match = re.match(r"(Art\.\s*(\d+)\s*º?)\s*(.*)", section, flags=re.DOTALL)
            if not match:
                continue
            label = re.sub(r"\s+", " ", match.group(1)).strip()
            content, headings = split_trailing_headings(match.group(3))
            path_now = " > ".join(current[level] for level in _LEVELS if level in current)
            articles.append(Article(label, content, int(match.group(2)), path_now))
            for level, text in headings:
                # Um título novo encerra os níveis abaixo dele (capítulo novo zera seção e subseção).
                for lower in _LEVELS[_LEVELS.index(level) :]:
                    current.pop(lower, None)
                current[level] = text
        documents.append((document, articles))
    return documents


def _blocks(text: str, max_chars: int) -> list[str]:
    blocks: list[str] = []
    for paragraph in re.split(r"\n+", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) <= max_chars:
            blocks.append(paragraph)
            continue
        buffer = ""
        for sentence in split_sentences(paragraph):
            if buffer and len(buffer) + 1 + len(sentence) > max_chars:
                blocks.append(buffer)
                buffer = sentence
            else:
                buffer = f"{buffer} {sentence}".strip()
        if buffer:
            blocks.append(buffer)
    return blocks or [text.strip()]


def chunk_document(document: Document, articles: list[Article], settings: Settings | None = None) -> list[Chunk]:
    settings = settings or get_settings()
    chunks: list[Chunk] = []
    max_chars = settings.chunk_max_chars
    for article in articles:
        label, content, number = article.label, article.content, article.number
        article_key = f"{document.id}-art-{number}"
        header = f"{document.law}. {label}."
        blocks = _blocks(content, max_chars)
        packed: list[str] = []
        current = ""
        for block in blocks:
            candidate = block if not current else f"{current}\n{block}"
            if current and len(header) + 1 + len(candidate) > max_chars:
                packed.append(current)
                current = block
            else:
                current = candidate
        if current:
            packed.append(current)
        for index, piece in enumerate(packed, start=1):
            body = f"{header}\n{piece}".strip()
            # O texto indexado (embedding e BM25) leva também o caminho da seção. O
            # trecho mostrado ao leitor e ao LLM fica só com lei, artigo e texto.
            context = f" {article.section}." if article.section and settings.chunk_section_context else ""
            search_text = f"{document.law}. {document.title}.{context} {label}. {piece}"
            chunks.append(
                Chunk(
                    id=f"{article_key}-p{index}",
                    document_id=document.id,
                    law=document.law,
                    article=label,
                    article_key=article_key,
                    title=document.title,
                    source_url=document.source_url,
                    content=body,
                    search_text=search_text,
                )
            )
    return chunks


def load_chunks(corpus_dir: Path, settings: Settings | None = None) -> tuple[list[Document], list[Chunk]]:
    documents: list[Document] = []
    chunks: list[Chunk] = []
    for document, articles in load_documents(corpus_dir):
        documents.append(document)
        chunks.extend(chunk_document(document, articles, settings))
    return documents, chunks
