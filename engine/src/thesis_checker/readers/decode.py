"""Turns the bytes of a text file into a string."""

from .errors import UnreadableFile


def decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
    if "\x00" in text:
        raise UnreadableFile("This doesn’t look like a text file.")
    return text.replace("\r\n", "\n").replace("\r", "\n")
