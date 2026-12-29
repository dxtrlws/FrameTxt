"""Pictures drawn for the pages and kept: another request never gets one half written."""

import pytest

from app import assets


class HalfWay:
    """Stands in for a picture that looks around while it's being saved."""

    def __init__(self, look):
        self.look = look

    def save(self, to, fmt):
        to.write_bytes(b"half")
        self.look()
        to.write_bytes(b"half and half")


def test_a_picture_gets_its_name_once_its_whole():
    path = assets.root() / "thumbs" / "one.jpg"
    there = []
    assert assets.cached("one.jpg", lambda: HalfWay(lambda: there.append(path.exists())), "JPEG") == path
    assert there == [False]
    assert path.read_bytes() == b"half and half"
    assets.cached("one.jpg", lambda: pytest.fail("drawn twice"), "JPEG")


def test_two_drawing_the_same_picture_dont_mix():
    def meanwhile():
        assets.cached("one.jpg", lambda: HalfWay(lambda: None), "JPEG")

    path = assets.cached("one.jpg", lambda: HalfWay(meanwhile), "JPEG")
    assert path.read_bytes() == b"half and half"
    assert [p.name for p in path.parent.iterdir()] == ["one.jpg"]


def test_one_that_cant_be_drawn_leaves_nothing_behind():
    with pytest.raises(ZeroDivisionError):
        assets.cached("one.jpg", lambda: HalfWay(lambda: 1 / 0), "JPEG")
    assert list((assets.root() / "thumbs").iterdir()) == []
