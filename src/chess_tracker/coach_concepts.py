"""Short, attributed terminology notes retrieved only for detected motifs."""

from dataclasses import dataclass

SOURCE = "https://en.wikipedia.org/wiki/Glossary_of_chess"
LICENSE = "https://creativecommons.org/licenses/by-sa/4.0/"
ATTRIBUTION = (
    "Adapted and shortened from Glossary of chess by Wikipedia contributors (CC BY-SA 4.0)"
)


@dataclass(frozen=True)
class ConceptNote:
    tag: str
    term: str
    definition: str
    source: str = SOURCE
    license_url: str = LICENSE
    attribution: str = ATTRIBUTION


NOTES = {
    note.tag: note
    for note in (
        ConceptNote("fork", "Fork", "One piece threatens multiple targets at once."),
        ConceptNote("pin", "Pin", "Moving a pinned piece would expose a target behind it."),
        ConceptNote(
            "skewer",
            "Skewer",
            "An attack drives away the front piece in a line, exposing the piece behind it.",
        ),
        ConceptNote(
            "hanging_piece",
            "Hanging piece",
            "A piece is hanging if it can be taken without adequate compensation.",
        ),
        ConceptNote(
            "back_rank_mate",
            "Back-rank mate",
            "A rook or queen mates a king on its home rank while its escape squares are blocked.",
        ),
        ConceptNote(
            "passed_pawn",
            "Passed pawn",
            "No opposing pawn on its file or a neighboring file can stop its advance from ahead.",
        ),
        ConceptNote(
            "isolated_pawn",
            "Isolated pawn",
            "A pawn has no friendly pawn on either neighboring file.",
        ),
        ConceptNote(
            "king_safety",
            "King safety",
            "King safety describes how vulnerable a king is to attack, "
            "especially checks and mating threats.",
        ),
        ConceptNote(
            "opposition",
            "Direct opposition",
            "The kings face each other on a rank or file with one square between them. "
            "The side waiting has the opposition.",
        ),
    )
}
