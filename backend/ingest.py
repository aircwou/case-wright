"""Turn whatever the professor gives us (URL, PDF, DOCX, TXT, voice) into plain text."""
import io
import ipaddress
import re
import secrets
import socket
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from . import config

MAX_CHARS = 120_000  # ~30k tokens; plenty for one news story or report

UA = "Mozilla/5.0 (compatible; CasewrightBot/1.0; +case-research)"


class IngestError(Exception):
    """A problem we can explain to the professor in plain words."""


def _clean(text: str) -> str:
    text = re.sub(r"\r", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _assert_public_host(url: str) -> None:
    host = urlparse(url).hostname
    if not host:
        raise IngestError("That web address doesn't look complete. Please paste the full link, starting with https://")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise IngestError("We couldn't find that website. Please check the link.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise IngestError("That address points to a private network and can't be read.")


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


def from_url(url: str) -> dict:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    _assert_public_host(url)
    try:
        r = httpx.get(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf,*/*"},
                      follow_redirects=True, timeout=25)
    except httpx.HTTPError as e:
        raise IngestError(f"We couldn't open that page ({e.__class__.__name__}). You can copy the article text and paste it instead.")
    if r.status_code >= 400:
        raise IngestError(f"The website refused our request (error {r.status_code}). Many news sites block automated reading; "
                          "please download the article as PDF or paste the text instead.")
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or url.lower().endswith(".pdf"):
        text = from_pdf(r.content)
        title = ""
    else:
        title, text = html_to_text(r.text)
    if len(text) < 400:
        raise IngestError("We could only read a few lines from that page (it may be behind a paywall). "
                          "Please upload the article as a PDF or paste the text instead.")
    return {"title": title, "text": text[:MAX_CHARS], "ref": str(r.url)}


def from_pdf(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception:
        raise IngestError("We couldn't read that PDF. If it is a scanned image, please upload a text-based PDF or a Word file.")
    text = _clean(text)
    if len(text) < 200:
        raise IngestError("This PDF seems to contain images only (no selectable text). Please upload a text-based version.")
    return text[:MAX_CHARS]


def from_docx(data: bytes) -> str:
    import docx
    try:
        d = docx.Document(io.BytesIO(data))
    except Exception:
        raise IngestError("We couldn't open that Word file. Please save it as .docx and try again.")
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return _clean("\n\n".join(parts))[:MAX_CHARS]


def from_txt(data: bytes) -> str:
    for enc in ("utf-8", "utf-16", "latin-1"):
        try:
            return _clean(data.decode(enc))[:MAX_CHARS]
        except UnicodeDecodeError:
            continue
    raise IngestError("We couldn't read that text file.")


AUDIO_EXT = {".mp3", ".m4a", ".wav", ".ogg", ".webm", ".mp4", ".aac", ".flac"}


def from_audio(path: str) -> str:
    """Transcribe a voice recording offline with faster-whisper, if installed."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise IngestError("Voice-file transcription isn't installed on this server. Use the 'Speak now' button "
                          "(it types as you talk in Chrome or Edge), or ask your administrator to install faster-whisper.")
    model = WhisperModel("small", device="auto", compute_type="int8")
    segments, _ = model.transcribe(path, vad_filter=True)
    text = " ".join(s.text.strip() for s in segments)
    if len(text) < 40:
        raise IngestError("The recording was too short or too quiet to understand. Please try again.")
    return _clean(text)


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


def read_upload(filename: str, stream: BinaryIO) -> dict:
    """Read an uploaded file into {"kind", "title", "ref", "text"}."""
    data = stream.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise IngestError(f"That file is larger than {config.MAX_UPLOAD_MB} MB.")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename or "upload")
    path = config.UPLOAD_DIR / f"{secrets.token_hex(6)}_{safe}"
    path.write_bytes(data)
    body = from_file(safe, data, str(path))
    kind = "voice" if any(safe.lower().endswith(e) for e in AUDIO_EXT) else "file"
    return {"kind": kind, "title": Path(safe).stem.replace("_", " "), "ref": safe, "text": body}


def read_source(kind: str, url: str = "", text: str = "", filename: str | None = None,
                stream: BinaryIO | None = None) -> dict:
    """Read any kind of source into {"kind", "title", "ref", "text", "chars"}; raises IngestError."""
    if kind == "url":
        r = from_url(url)
        out = {"kind": kind, "title": r["title"], "ref": r["ref"], "text": r["text"]}
    elif kind in ("text", "voice"):
        body = text.strip()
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
