"""Load and retrieve short, local planning notes."""

from pathlib import Path
import re

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"^[a-z0-9-]{1,40}$")
    title: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=450)


NOTES = TypeAdapter(list[Note])
COMMON_WORDS = {
    "a", "an", "and", "for", "i", "in", "it", "make", "me", "my",
    "of", "on", "please", "the", "to", "with", "plan", "day", "time",
}


def load_notes(path: Path) -> list[Note]:
    with path.expanduser().open("rb") as file:
        content = file.read(65_537)
    if len(content) > 65_536:
        raise ValueError("Notes file exceeds 64 KiB.")
    notes = NOTES.validate_json(content)
    if len({note.id for note in notes}) != len(notes):
        raise ValueError("Note IDs must be unique.")
    return notes


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{2,}", text.casefold())) - COMMON_WORDS


def retrieve_notes(notes: list[Note], query: str) -> list[Note]:
    terms = words(query)
    ranked = []
    for note in notes:
        score = 3 * len(terms & words(note.title)) + len(terms & words(note.text))
        if score:
            ranked.append((-score, note.id, note))
    ranked.sort()
    return [note for _, _, note in ranked[:2]]
