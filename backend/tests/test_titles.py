import pytest

from app.titles import is_placeholder_title


@pytest.mark.parametrize(
    "title",
    [
        None,
        "",
        "   ",
        "Episode 5",
        "episode  12",
        "Episode #3",
        "Ep. 4",
        "Ep 04",
        "E05",
        "S01E05",
        "s1 e5",
        "1x05",
        "TBD",
        "TBA",
        "tba",
        "To Be Announced",
        "Untitled",
        "2026-11-20",
        "11/20/2026",
        "November 20, 2026",
        "Nov 20 2026",
        "20 November 2026",
        "Episode 5 (TBA)",
        "TBA - Episode 5",
    ],
)
def test_placeholders(title):
    assert is_placeholder_title(title)


@pytest.mark.parametrize(
    "title",
    [
        "Low Tide",
        "The Long Way Home",
        "1969",
        "42",
        "Episode of the Year",
        "Part 2",
        "Chapter 5: The Return",
        "The One Where Everybody Finds Out",
        "Pilot",
        "TBA Sessions",
    ],
)
def test_real_titles(title):
    assert not is_placeholder_title(title)
