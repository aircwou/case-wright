"""Turn whatever the professor gives us (URL, PDF, DOCX, TXT, voice) into plain text."""
import codecs
import io
import re
import secrets
import zipfile
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup

from . import config, fetch

MAX_CHARS = 120_000  # ~30k tokens; plenty for one news story or report
MAX_REF = 500        # also used for titles; matches limits.CaseIn
MAX_URL = 2000
MAX_HTML_BYTES = 5_000_000
MAX_DOCX_BYTES = 60_000_000     # everything inside the .docx, decompressed
MAX_DOCX_XML_BYTES = 20_000_000  # the parts that have to be parsed
MAX_DOCX_PARTS = 2000


class IngestError(Exception):
    """A problem we can explain to the professor in plain words."""


def _clean(text: str) -> str:
    text = re.sub(r"\r", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = ""
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        title = og["content"]
    elif soup.title and soup.title.string:
        title = soup.title.string
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    paras = [p.get_text(" ", strip=True) for p in root.find_all(["h1", "h2", "h3", "p", "li", "td"])]
    paras = [p for p in paras if len(p) > 30 or p.endswith(":")]
    text = "\n\n".join(paras) if paras else root.get_text("\n", strip=True)
    return title.strip(), _clean(text)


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


def _unpack_docx(data: bytes) -> bytes:
    """Re-pack a .docx, reading every part in small pieces and refusing one that expands too far.

    The sizes written inside a zip file can be false, so the parser is only ever given a copy
    built from the bytes actually counted here."""
    too_big = IngestError("That Word file is too large once opened. Please remove large pictures or "
                          "split the document, then try again.")
    out = io.BytesIO()
    total = xml_total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as dst:
        parts = src.infolist()
        if len(parts) > MAX_DOCX_PARTS:
            raise too_big
        for info in parts:
            # other compression methods cannot be decompressed in bounded pieces
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("unsupported compression")
            is_xml = not info.filename.lower().endswith(
                (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".emf", ".wmf"))
            body = bytearray()
            with src.open(info) as f:
                while chunk := f.read(65536):
                    body += chunk
                    total += len(chunk)
                    xml_total += len(chunk) if is_xml else 0
                    if total > MAX_DOCX_BYTES or xml_total > MAX_DOCX_XML_BYTES:
                        raise too_big
            dst.writestr(info.filename, bytes(body))
    return out.getvalue()


def from_docx(data: bytes) -> str:
    import docx
    from docx.table import _Cell
    try:
        d = docx.Document(io.BytesIO(_unpack_docx(data)))
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        size = sum(map(len, parts))
        for t in d.tables:
            # Walk the cells in the file; row.cells repeats merged cells as often as the file claims.
            for tr in t._tbl.tr_lst:
                if size > MAX_CHARS:
                    break
                parts.append(" | ".join(_Cell(tc, t).text.strip() for tc in tr.tc_lst))
                size += len(parts[-1]) + 1
    except IngestError:
        raise
    except Exception:
        raise IngestError("We couldn't open that Word file. Please save it as .docx and try again.")
    return _clean("\n\n".join(parts))[:MAX_CHARS]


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
