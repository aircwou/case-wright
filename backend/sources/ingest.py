"""Turn whatever the professor gives us (URL, PDF, DOCX, TXT, voice) into plain text."""
import codecs
import io
import re
import secrets
import threading
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit, urlunsplit
from xml.parsers import expat

from .. import config
from . import fetch

MAX_CHARS = 120_000  # ~30k tokens; plenty for one news story or report
MAX_REF = 500        # also used for titles; matches limits.CaseIn
MAX_URL = 2000
MAX_HTML_BYTES = 5_000_000
MAX_DOCX_BYTES = 60_000_000    # everything inside the .docx, decompressed (as the file declares it)
MAX_DOCX_XML_BYTES = 5_000_000  # the XML actually read, counted while decompressing
MAX_DOCX_ELEMENTS = 300_000
MAX_DOCX_PARTS = 2000


class IngestError(Exception):
    """A problem we can explain to the professor in plain words."""


def _clean(text: str) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0e-\x1f\r]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_SKIPPED = frozenset(("script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"))
_PARAGRAPHS = frozenset(("h1", "h2", "h3", "p", "li", "td"))
_VOID = frozenset(("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source",
                   "track", "wbr"))
_MAX_DEPTH = 1000
_MAX_TAG_CHARS = 50_000   # a longer tag is dropped unread: its attributes would use far more memory than the page
_MAX_TAGS = 300_000       # reading stops here (real articles have a few thousand)


# Where a start tag ends: the first ">" that is not inside a quoted value. The alternatives never overlap,
# so a failed match cannot backtrack badly. It is only ever tried on a window of _MAX_TAG_CHARS.
_TAG = re.compile(r"""<(?:[^=>]+(?![^=>])|=\s*"[^"]*"|=\s*'[^']*'|=(?!\s*(?:"[^"]*"|'[^']*')))*>""")


class _EnoughTags(Exception):
    pass


class _Collected:
    """Text found inside one candidate root. Everything it holds is capped at about MAX_CHARS."""

    def __init__(self):
        self.paragraphs, self.size = [], 0
        self._buf, self._buf_size = [], 0
        self.raw, self._raw_size = [], 0

    def add(self, piece: str, in_paragraph: bool) -> None:
        if self._raw_size <= MAX_CHARS:
            self.raw.append(piece[:MAX_CHARS])
            self._raw_size += len(self.raw[-1]) + 1
        if in_paragraph and self.size + self._buf_size <= MAX_CHARS:
            self._buf.append(piece[:MAX_CHARS])
            self._buf_size += len(self._buf[-1]) + 1

    def flush(self) -> None:
        if self._buf:
            p = " ".join(self._buf)
            self._buf, self._buf_size = [], 0
            if len(p) > 30 or p.endswith(":"):
                self.paragraphs.append(p)
                self.size += len(p) + 2

    def text(self) -> str:
        self.flush()
        return "\n\n".join(self.paragraphs) if self.paragraphs else "\n".join(self.raw)


class _PageText(HTMLParser):
    """Reads a page in one pass without building a tree: each piece of text is kept at most once
    per candidate root, so deeply nested or unclosed tags cost nothing extra."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.open: dict[str, int] = {}
        self.skipping = self.in_paragraph = 0
        self.og_title = None
        self.title: list[str] = []
        self.title_state = 0                      # 0 not seen, 1 inside, 2 done
        self.root_depth: dict[str, int] = {}      # "article"/"main" -> where the first one is on the stack
        self.found = {"all": _Collected()}
        self.active = [self.found["all"]]
        self.tags = 0

    def parse_starttag(self, i):
        # The standard parser's own matching uses memory many times the size of a long tag, so
        # a long one is stepped over before it gets that far.
        if len(self.rawdata) - i > _MAX_TAG_CHARS and not _TAG.match(self.rawdata, i, i + _MAX_TAG_CHARS):
            end = self.rawdata.find(">", i + _MAX_TAG_CHARS)
            return end + 1 if end >= 0 else len(self.rawdata)
        return super().parse_starttag(i)

    def _flush(self) -> None:
        for c in self.active:
            c.flush()

    def handle_starttag(self, tag, attrs):
        self.tags += 1
        if self.tags > _MAX_TAGS:
            raise _EnoughTags
        if tag == "meta":
            if self.og_title is None:
                a = dict(attrs)
                if a.get("property") == "og:title":
                    self.og_title = a.get("content") or ""
            return
        if tag in _PARAGRAPHS:
            self._flush()
        if tag in _VOID:
            return
        # Past the depth limit only the first of each skipped element still has to be tracked.
        if len(self.stack) >= _MAX_DEPTH and not (tag in _SKIPPED and not self.open.get(tag)):
            return
        if tag == "title" and not self.title_state:
            self.title_state = 1
        if tag in ("article", "main") and tag not in self.found and not self.skipping:
            self.found[tag] = _Collected()
            self.active.append(self.found[tag])
            self.root_depth[tag] = len(self.stack)
        self.stack.append(tag)
        self.open[tag] = self.open.get(tag, 0) + 1
        self.skipping += tag in _SKIPPED
        self.in_paragraph += tag in _PARAGRAPHS

    def handle_endtag(self, tag):
        if not self.open.get(tag):
            return
        while True:
            closed = self.stack.pop()
            self.open[closed] -= 1
            if closed in _PARAGRAPHS:
                self._flush()
                self.in_paragraph -= 1
            self.skipping -= closed in _SKIPPED
            if closed == "title" and self.title_state == 1:
                self.title_state = 2
            if self.root_depth.get(closed) == len(self.stack):
                del self.root_depth[closed]
                self.found[closed].flush()
                self.active.remove(self.found[closed])
            if closed == tag:
                return

    def handle_data(self, data):
        if self.title_state == 1 and self.open.get("title"):
            if sum(map(len, self.title)) < MAX_REF:
                self.title.append(data[:MAX_REF])
            return
        if self.skipping or self.open.get("title"):
            return
        piece = data.strip()
        if piece:
            for c in self.active:
                c.add(piece, self.in_paragraph > 0)


def html_to_text(html: str) -> tuple[str, str]:
    page = _PageText()
    try:
        page.feed(html)
        page.close()
    except _EnoughTags:
        pass
    root = page.found.get("article") or page.found.get("main") or page.found["all"]
    title = page.og_title or "".join(page.title)
    return title.strip(), _clean(root.text()[:MAX_CHARS * 2])


def _short_ref(url: str) -> str:
    """A final address short enough to be stored with a case (tracking parameters go first)."""
    if len(url) > MAX_REF:
        p = urlsplit(url)
        url = urlunsplit((p.scheme, p.netloc, p.path, "", ""))
    return url[:MAX_REF]


def from_url(url: str) -> dict:
    url = (url or "").strip()
    if len(url) > MAX_URL:
        raise IngestError("That web address is too long. Please paste the article text instead.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    try:
        r = fetch.safe_fetch(url, headers={"Accept": "text/html,application/pdf,*/*"},
                             timeout=25, max_bytes=config.MAX_UPLOAD_MB * 1024 * 1024)
    except fetch.FetchError as e:
        raise IngestError(f"{e} You can copy the article text and paste it instead.")
    if r.status >= 400:
        raise IngestError(f"The website refused our request (error {r.status}). Many news sites block automated reading; "
                          "please download the article as PDF or paste the text instead.")
    if "pdf" in r.content_type.lower() or urlsplit(r.url).path.lower().endswith(".pdf"):
        text = from_pdf(r.content)
        title = ""
    else:
        if len(r.content) > MAX_HTML_BYTES:
            raise IngestError("That page is too large to read. Please copy the article text and paste it instead.")
        try:
            title, text = html_to_text(r.text)
        except Exception:
            raise IngestError("We couldn't read that page. Please copy the article text and paste it instead.")
    if len(text) < 400:
        raise IngestError("We could only read a few lines from that page (it may be behind a paywall). "
                          "Please upload the article as a PDF or paste the text instead.")
    return {"title": title[:MAX_REF], "text": text[:MAX_CHARS], "ref": _short_ref(r.url)}


def from_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        pages, size = [], 0
        for p in reader.pages:
            pages.append(p.extract_text() or "")
            size += len(pages[-1])
            if size > MAX_CHARS * 2:  # more than we keep
                break
        text = "\n\n".join(pages)
    except Exception:
        raise IngestError("We couldn't read that PDF. If it is a scanned image, please upload a text-based PDF or a Word file.")
    text = _clean(text)
    if len(text) < 200:
        raise IngestError("This PDF seems to contain images only (no selectable text). Please upload a text-based version.")
    return text[:MAX_CHARS]


_WORD_NS = ("http://schemas.openxmlformats.org/wordprocessingml/2006/main",
            "http://purl.oclc.org/ooxml/wordprocessingml/main")
_docx_lock = threading.Lock()  # one Word file is parsed at a time


class _EnoughText(Exception):
    pass


def _too_big() -> IngestError:
    return IngestError("That Word file is too large once opened. Please remove large pictures or "
                       "split the document, then try again.")


def _parse_part(archive: zipfile.ZipFile, name: str, start, end=None, chars=None) -> None:
    """Feed one XML part to a streaming parser, counting the bytes actually decompressed (the sizes
    written inside a zip file can be false) and the elements. The part is chosen by what points to
    it, never by its file name, so every XML part read is subject to the same limits."""
    info = archive.getinfo(name)
    # other compression methods cannot be decompressed in bounded pieces
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError("unsupported compression")
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    elements = total = 0

    def on_start(tag, attrs):
        nonlocal elements
        elements += 1
        if elements > MAX_DOCX_ELEMENTS:
            raise _too_big()
        start(tag, attrs)

    def refuse_doctype(*_):
        raise ValueError("a Word file has no document type declaration")

    parser.StartElementHandler = on_start
    parser.StartDoctypeDeclHandler = refuse_doctype
    if end:
        parser.EndElementHandler = end
    if chars:
        parser.CharacterDataHandler = chars
    with archive.open(info) as f:
        while chunk := f.read(65536):
            total += len(chunk)
            if total > MAX_DOCX_XML_BYTES:
                raise _too_big()
            parser.Parse(chunk, False)
    parser.Parse(b"", True)


def _main_part(archive: zipfile.ZipFile) -> str:
    targets = []

    def start(tag, attrs):
        if attrs.get("Type", "").endswith("/officeDocument"):
            targets.append(attrs.get("Target", "").lstrip("/"))

    if "_rels/.rels" in archive.namelist():
        _parse_part(archive, "_rels/.rels", start)
    return targets[0] if targets else "word/document.xml"


class _DocumentText:
    """Collects paragraphs, then table rows as "cell | cell", from the main part of a .docx."""
    # content that is not part of the visible body text
    SKIP = ("txbxContent", "Fallback", "del", "moveFrom")

    def __init__(self):
        self.paragraphs, self.rows = [], []
        self.size = 0
        self.skip = self.tables = self.runs = 0
        self.in_text = False
        self.para: list[str] = []
        self.cell: list[str] = []
        self.row: list[str] = []

    @staticmethod
    def _name(tag: str) -> str:
        ns, _, name = tag.rpartition(" ")
        return name if ns in _WORD_NS or name == "Fallback" else ""

    def _add(self, text: str) -> None:
        self.para.append(text)
        self.size += len(text)
        if self.size > MAX_CHARS:
            raise _EnoughText

    def start(self, tag, attrs):
        name = self._name(tag)
        if name in self.SKIP:
            self.skip += 1
        if self.skip:
            return
        if name == "t":
            self.in_text = True
        elif name == "r":
            self.runs += 1
        elif name in ("tab", "br", "cr") and self.runs:
            self._add("\t" if name == "tab" else "\n")
        elif name == "noBreakHyphen" and self.runs:
            self._add("-")
        elif name == "tbl":
            self.tables += 1
        elif name == "tr" and self.tables == 1:
            self.row = []
        elif name == "tc" and self.tables == 1:
            self.cell = []

    def end(self, tag):
        name = self._name(tag)
        if self.skip:
            self.skip -= name in self.SKIP
            return
        if name == "t":
            self.in_text = False
        elif name == "r":
            self.runs -= 1
        elif name == "p":
            self.finish_paragraph()
        elif name == "tbl":
            self.tables -= 1
        elif name == "tc" and self.tables == 1:
            self.row.append("\n".join(self.cell).strip())
            self.cell = []
        elif name == "tr" and self.tables == 1:
            self.finish_row()

    def finish_paragraph(self) -> None:
        text = "".join(self.para)
        self.para = []
        if self.tables:
            self.cell.append(text)
        elif text.strip():
            self.paragraphs.append(text)

    def finish_row(self) -> None:
        if self.cell:
            self.row.append("\n".join(self.cell).strip())
        if self.row:
            self.rows.append(" | ".join(self.row))
            self.size += 3 * len(self.row)
        self.row, self.cell = [], []

    def chars(self, data):
        if self.in_text and not self.skip:
            self._add(data)


def from_docx(data: bytes) -> str:
    """The text of a .docx. Only the main text part is decompressed, in small pieces, and read by a
    streaming parser; pictures and other parts are never opened."""
    doc = _DocumentText()
    try:
        if data.count(b"PK\x01\x02") > MAX_DOCX_PARTS:  # before any per-part objects are made
            raise _too_big()
        with _docx_lock, zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
            if len(parts) > MAX_DOCX_PARTS or sum(i.file_size for i in parts) > MAX_DOCX_BYTES:
                raise _too_big()
            try:
                _parse_part(archive, _main_part(archive), doc.start, doc.end, doc.chars)
            except _EnoughText:
                doc.finish_paragraph()
                doc.finish_row()
    except IngestError:
        raise
    except Exception:
        raise IngestError("We couldn't open that Word file. Please save it as .docx and try again.")
    return _clean("\n\n".join(doc.paragraphs + doc.rows))[:MAX_CHARS]


def from_txt(data: bytes) -> str:
    # UTF-16 only with its byte-order mark: almost any even-length file "decodes" as UTF-16.
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return _clean(data.decode("utf-16"))[:MAX_CHARS]
        except UnicodeDecodeError:
            raise IngestError("We couldn't read that text file.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")  # Windows "ANSI" text
    return _clean(text)[:MAX_CHARS]


AUDIO_EXT = {".mp3", ".m4a", ".wav", ".ogg", ".webm", ".mp4", ".aac", ".flac"}


def from_audio(path: str) -> str:
    """Transcribe a voice recording offline with faster-whisper, if installed."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise IngestError("Voice-file transcription isn't installed on this server. Use the 'Speak now' button "
                          "(it types as you talk in Chrome or Edge), or ask your administrator to install faster-whisper.")
    try:
        model = WhisperModel("small", device="auto", compute_type="int8")
        segments, _ = model.transcribe(path, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments)
    except Exception:
        raise IngestError("We couldn't transcribe that recording. Please try another file or type the text.")
    if len(text) < 40:
        raise IngestError("The recording was too short or too quiet to understand. Please try again.")
    return _clean(text)[:MAX_CHARS]


def from_file(filename: str, data: bytes, save_path: str | None = None) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        return from_pdf(data)
    if name.endswith(".docx"):
        return from_docx(data)
    if name.endswith((".txt", ".md", ".text")):
        return from_txt(data)
    if name.endswith(".doc"):
        raise IngestError("Old .doc files aren't supported. In Word, choose File > Save As > .docx and upload again.")
    if any(name.endswith(e) for e in AUDIO_EXT):
        if not save_path:
            raise IngestError("Audio could not be saved for transcription.")
        return from_audio(save_path)
    raise IngestError("Please upload a PDF, Word (.docx), text (.txt) or audio file.")


def _safe_name(filename: str) -> str:
    """An ASCII file name of limited length that keeps its extension."""
    name = re.sub(r"[^A-Za-z0-9._-]", "_", filename or "upload")
    if len(name) > 100:
        suffix = Path(name).suffix[:10]
        name = name[:100 - len(suffix)] + suffix
    return name


def _read_limited(stream: BinaryIO) -> bytes:
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    data = bytearray()
    while chunk := stream.read(min(1024 * 1024, limit + 1 - len(data))):
        data += chunk
        if len(data) > limit:
            raise IngestError(f"That file is larger than {config.MAX_UPLOAD_MB} MB.")
    return bytes(data)


def read_upload(filename: str, stream: BinaryIO) -> dict:
    """Read an uploaded file into {"kind", "title", "ref", "text"}. Nothing is kept on disk."""
    data = _read_limited(stream)
    safe = _safe_name(filename)
    audio = any(safe.lower().endswith(e) for e in AUDIO_EXT)
    path = None
    try:
        if audio:  # only transcription needs a file; it is removed straight afterwards
            config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            path = config.UPLOAD_DIR / f"{secrets.token_hex(6)}_{safe}"
            path.write_bytes(data)
        body = from_file(safe, data, str(path) if path else None)
    finally:
        if path:
            path.unlink(missing_ok=True)
    return {"kind": "voice" if audio else "file", "title": Path(safe).stem.replace("_", " "), "ref": safe,
            "text": body}


def read_source(kind: str, url: str = "", text: str = "", filename: str | None = None,
                stream: BinaryIO | None = None) -> dict:
    """Read any kind of source into {"kind", "title", "ref", "text", "chars"}; raises IngestError."""
    if kind == "url":
        r = from_url(url)
        out = {"kind": kind, "title": r["title"], "ref": r["ref"], "text": r["text"]}
    elif kind in ("text", "voice"):
        body = text.strip()[:MAX_CHARS]
        if len(body) < 200:
            raise IngestError("Please give a little more detail (at least a few sentences) so we can build a case.")
        out = {"kind": kind, "title": "", "ref": "Typed or dictated by the professor", "text": body}
    elif kind == "file":
        if stream is None:
            raise IngestError("Please choose a file to upload.")
        out = read_upload(filename or "", stream)
    else:
        raise IngestError("Unknown source type.")
    return {**out, "chars": len(out["text"])}
