import pytest

from app.titles import is_placeholder_title, waiting_among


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


def _rows(show_id, season_titles):
    """(id, show_id, season, title) rows; ids are show_id * 100 + running number."""
    rows, n = [], 0
    for season, titles in season_titles:
        for t in titles:
            n += 1
            rows.append((show_id * 100 + n, show_id, season, t))
    return rows


def test_every_episode_named_episode_n_is_real():
    rows = _rows(1, [(1, ["Episode 1", "Episode 2", "Episode 3"]), (2, ["Episode 1", "Episode 2"])])
    assert waiting_among(rows) == set()


def test_one_episode_n_among_real_titles_waits():
    rows = _rows(2, [(1, ["Pilot", "Low Tide", "The Long Way Home", "Episode 4"])])
    assert waiting_among(rows) == {204}


def test_tbd_and_empty_always_wait():
    rows = _rows(3, [(1, ["Episode 1", "Episode 2", "TBD", "", None])])
    assert waiting_among(rows) == {303, 304, 305}


def test_older_season_of_episode_n_is_real_but_newest_waits():
    named = [f"Title {i}" for i in range(10)]
    rows = _rows(4, [(1, named), (2, ["Episode 1", "Episode 2", "Episode 3"]), (3, named), (4, ["Episode 1", "Episode 2"])])
    # season 2 (older, all "Episode N") is real; season 4 is the newest, so it still waits
    assert waiting_among(rows) == {424, 425}


def test_shows_are_judged_apart():
    rows = _rows(5, [(1, ["Episode 1", "Episode 2"])]) + _rows(6, [(1, ["Pilot", "Episode 2"])])
    assert waiting_among(rows) == {602}
