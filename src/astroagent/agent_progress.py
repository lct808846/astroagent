"""Read an explicit public progress prefix, never provider reasoning fields.

The same parser handles streamed chunks and the complete non-stream response.
Only a leading, closed progress block is recognized; ordinary answer text is
passed through unchanged. A malformed/incomplete block is never displayed.
"""

from collections.abc import Callable

OPEN = "<astroagent-progress>"
CLOSE = "</astroagent-progress>"
MAX_COMMENTARY_CHARS = 1200


class PublicProgress:
    def __init__(self, note: Callable[[str], None], answer: Callable[[str], None]):
        self.note = note
        self.answer = answer
        self.state = "prefix"
        self.buffer = ""
        self.body = ""
        self.overflow = False

    def feed(self, text: str):
        if self.state == "answer":
            self.answer(text)
            return
        self.buffer += text
        if self.state == "prefix":
            trimmed = self.buffer.lstrip()
            if not trimmed or OPEN.startswith(trimmed):
                return
            if not trimmed.startswith(OPEN):
                self.state = "answer"
                self.answer(self.buffer)
                self.buffer = ""
                return
            self.state = "progress"
            self.buffer = trimmed[len(OPEN) :]
        if self.state == "progress":
            end = self.buffer.find(CLOSE)
            if end >= 0:
                self._append(self.buffer[:end])
                if not self.overflow and self.body.strip():
                    self.note(self.body.strip())
                rest = self.buffer[end + len(CLOSE) :]
                self.buffer = ""
                self.state = "answer"
                if rest:
                    self.answer(rest)
                return
            # Retain only the possible split closing delimiter at the tail.
            keep = len(CLOSE) - 1
            if len(self.buffer) > keep:
                self._append(self.buffer[:-keep])
                self.buffer = self.buffer[-keep:]

    def _append(self, text: str):
        if not self.overflow:
            self.body += text
            if len(self.body) > MAX_COMMENTARY_CHARS:
                self.overflow = True
                self.body = ""

    def finish(self):
        if self.state == "prefix" and self.buffer:
            # Whitespace and ordinary short answers must not disappear.
            if not self.buffer.lstrip().startswith("<astroagent-"):
                self.answer(self.buffer)
        self.buffer = ""


def split_public_progress(text: str) -> tuple[str, str]:
    notes: list[str] = []
    answer: list[str] = []
    parser = PublicProgress(notes.append, answer.append)
    parser.feed(text)
    parser.finish()
    return "".join(notes), "".join(answer)
