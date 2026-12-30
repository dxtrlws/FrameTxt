"""Title styles: label formats, validation, rendering options, Google Fonts fetching."""

import pytest
from fakehttp import FakeHTTP
from PIL import Image

from app import gfonts, style
from app.fonts import FONTS_DIR, FontRegistry
from app.imaging import layout, render


@pytest.fixture(scope="module")
def fonts():
    return FontRegistry(FONTS_DIR)


def test_label_formats():
    assert style.format_label(style.LABEL_PRESETS["short"], 2, 5) == "S02 · E05"
    assert style.format_label(style.LABEL_PRESETS["words"], 2, 1) == "SEASON TWO ▸ EPISODE ONE"
    assert style.format_label("Ep {episode_word}", 1, 23) == "Ep TWENTY-THREE"
    assert style.format_label("{nonsense}", 1, 2) == "S01 · E02"  # bad placeholder falls back
    assert style.format_label(style.LABEL_PRESETS["words"], 0, 3) == "SPECIAL · E03"


def test_normalize_keeps_only_valid_values(fonts):
    base = style.defaults("Montserrat", "#E07020", fonts)
    out = style.normalize(
        {"title_font": "Not A Font", "title_color": "red", "title_case": "upper", "label_position": "below",
         "effect": "glow", "title_tracking": 5, "label_color": "#ffffff"},
        base, fonts,
    )
    assert out["title_font"] == "Montserrat"  # unknown font ignored
    assert out["title_color"] == "#E07020"  # not a hex colour
    assert out["title_case"] == "upper" and out["label_position"] == "below" and out["effect"] == "glow"
    assert out["title_tracking"] == 0.3  # clamped
    assert out["label_color"] == "#FFFFFF"


@pytest.mark.parametrize("effect", ["glow", "outline", "shadow", "none"])
def test_style_options_render(fonts, effect):
    s = style.normalize(
        {"source": "user", "title_case": "upper", "label_position": "below", "effect": effect, "effect_color": "#FF2200", "title_tracking": 0.05},
        style.defaults("Archivo Black", "#D02020", fonts), fonts,
    )
    theme = style.to_theme(s)
    img = Image.new("RGB", (1920, 1080), (30, 40, 50))
    res = layout.build(img, title="Risky Business", label=style.format_label(style.LABEL_PRESETS["words"], 2, 1),
                       zone="middle_right", theme=theme, fonts=fonts, title_scale=0.15)
    title, label = res.doc["layers"][3], res.doc["layers"][2]
    assert title["lines"][0].isupper() and title["color"] == "#D02020"
    assert label["text"] in ("SEASON TWO ▸ EPISODE ONE", "SEASON TWO › EPISODE ONE")  # › when the font has no ▸
    assert label["y"] > title["y"]  # label below the title
    assert (title["stroke"] is not None) == (effect == "outline")
    out = render.render(res.doc, img, fonts)
    assert out.size == (1920, 1080)


def test_fetch_google_font(monkeypatch, fonts):
    ttf = (FONTS_DIR / "anton" / "Anton-Regular.ttf").read_bytes()

    def css(r):
        q = r["query"].get("family", "")
        if not q.startswith("Permanent Marker"):
            return 400, {}
        if ":wght@" in q and not q.endswith("@400"):
            return 400, {}
        return 200, {"_": "@font-face { src: url(https://fonts.gstatic.com/s/pm/x.ttf) format('truetype'); }"}

    with FakeHTTP({("GET", "/css2"): css}) as srv:
        monkeypatch.setattr(gfonts, "CSS_URL", srv.url + "/css2")
        real_get = gfonts.requests.get

        def fake_get(url, **kw):
            if url.endswith("/x.ttf"):
                class R:
                    content = ttf
                return R()
            resp = real_get(url, **kw)
            if resp.status_code == 200:
                resp._content = resp.json()["_"].encode()
            return resp

        monkeypatch.setattr(gfonts.requests, "get", fake_get)
        assert gfonts.fetch("Permanent Marker") == "Permanent Marker"
        with pytest.raises(gfonts.FontFetchError):
            gfonts.fetch("No Such Family")
        with pytest.raises(gfonts.FontFetchError):
            gfonts.fetch("bad/../name")
    from app.fonts import get_registry

    assert get_registry().has("Permanent Marker")


def test_bold_season_or_episode_number():
    from PIL import Image

    from app.fonts import FontRegistry
    from app.imaging import check, layout

    def part(text, which):
        span = layout.label_bold_span(text, which)
        return text[span[0] : span[1]] if span else None

    assert part("S01 · E05", "season") == "S01" and part("S01 · E05", "episode") == "E05"
    assert part("SEASON TWO ▸ EPISODE ONE", "episode") == "EPISODE ONE"
    assert part("S01E05", "season") == "S01" and part("S01E05", "episode") == "E05"
    assert part("EPISODE 5", "episode") == "EPISODE 5" and part("EPISODE 5", "season") is None
    assert part("S01 · E05", "none") is None

    fonts = FontRegistry()
    assert fonts.family("Fira Sans").heavier(400) == 800  # Fira Sans here has 600/800/900: a weight it really has

    still = Image.new("RGB", (1920, 1080), (40, 60, 80))
    theme = layout.Theme(title_font="Anton", title_color="#FFFFFF", label_font="Fira Sans", label_weight=400, label_bold="episode")
    doc = layout.build(still, title="Pilot", label="S01 · E05", zone="bottom_left", theme=theme, fonts=fonts).doc
    label = next(ly for ly in doc["layers"] if ly["id"] == "label")
    assert label["text"][label["bold"][0] : label["bold"][1]] == "E05" and label["bold_weight"] == 800
    plain = dict(label, bold=None)
    # The bold letters are wider, and the checks measure them that way.
    assert check.layer_box(label, fonts).w > check.layer_box(plain, fonts).w

    theme.label_bold = "none"
    doc = layout.build(still, title="Pilot", label="S01 · E05", zone="bottom_left", theme=theme, fonts=fonts).doc
    assert "bold" not in next(ly for ly in doc["layers"] if ly["id"] == "label")


# -- saving and resetting, with fake Plex --------------------------------------------

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from test_cards import _laid_out, client  # noqa: E402,F401  (fixture re-used)


def _someone_else_can_write() -> bool:
    """Whether another request could save something right now."""
    import sqlite3

    from app.config import get_settings

    con = sqlite3.connect(get_settings().database_url.removeprefix("sqlite:///"), timeout=0)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.rollback()
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        con.close()


def _while_the_poster_loads(monkeypatch, meanwhile):
    """Runs `meanwhile` once, while the media server is being asked for a poster."""
    from app.servers.plex import PlexServerClient

    real, waiting = PlexServerClient.image, [meanwhile]

    def image(self, *args, **kwargs):
        if waiting:
            waiting.pop()()
        return real(self, *args, **kwargs)

    monkeypatch.setattr(PlexServerClient, "image", image)


def test_resetting_a_style_leaves_the_database_free_while_the_poster_loads(client, fake_plex, monkeypatch):  # noqa: F811
    show, _ = _laid_out(client, fake_plex)
    url = f"/api/shows/{show['id']}/style"
    automatic = client.get(url).json()["style"]
    client.put(url, json={"style": {**automatic, "title_color": "#33AAFF", "source": "user"}, "apply": False})
    free = []
    _while_the_poster_loads(monkeypatch, lambda: free.append(_someone_else_can_write()))
    assert client.delete(url).json()["style"] == automatic
    assert free == [True]
    assert client.get(url).json()["style"] == automatic


def test_a_style_saved_while_a_reset_waits_for_the_poster_stays(client, fake_plex, monkeypatch):  # noqa: F811
    show, _ = _laid_out(client, fake_plex)
    url = f"/api/shows/{show['id']}/style"
    style = client.get(url).json()["style"]

    def save(color):
        return client.put(url, json={"style": {**style, "title_color": color, "source": "user"}, "apply": False}).json()["style"]

    save("#33AAFF")
    _while_the_poster_loads(monkeypatch, lambda: save("#FF2200"))
    assert client.delete(url).json()["style"]["title_color"] == "#FF2200"
    assert client.get(url).json()["style"]["title_color"] == "#FF2200"


def test_a_reset_changes_nothing_when_the_poster_stops_partway(client, fake_plex):  # noqa: F811
    show, _ = _laid_out(client, fake_plex)
    url = f"/api/shows/{show['id']}/style"
    automatic = client.get(url).json()["style"]
    mine = client.put(url, json={"style": {**automatic, "title_color": "#33AAFF", "source": "user"}, "apply": False}).json()["style"]
    poster = next(s["thumb"] for s in fake_plex.shows if s["title"] == "Harbor Lights")

    fake_plex.cut_short.add(poster)
    refused = client.delete(url)
    assert refused.status_code == 502 and "poster" in refused.json()["detail"]
    assert client.get(url).json()["style"] == mine
    fake_plex.cut_short.clear()
    assert client.delete(url).json()["style"] == automatic


def test_a_show_whose_poster_is_gone_can_still_be_reset(client, fake_plex):  # noqa: F811
    show, _ = _laid_out(client, fake_plex)
    url = f"/api/shows/{show['id']}/style"
    automatic = client.get(url).json()["style"]
    client.put(url, json={"style": {**automatic, "title_case": "upper", "source": "user"}, "apply": False})
    fake_plex.missing.add(next(s["thumb"] for s in fake_plex.shows if s["title"] == "Harbor Lights"))
    reset = client.delete(url).json()["style"]
    assert reset["source"] == "auto" and reset["title_case"] == automatic["title_case"]


def test_saving_a_style_leaves_the_database_free_while_a_font_downloads(client, fake_plex, monkeypatch):  # noqa: F811
    from app.db import session_scope
    from app.models import Show

    show, _ = _laid_out(client, fake_plex)
    url = f"/api/shows/{show['id']}/style"
    with session_scope() as db:
        db.get(Show, show["id"]).theme.title_color = None  # an imported style can be without one, which is then made here
    free = []

    def download(*_args, **_kwargs):
        free.append(_someone_else_can_write())
        if len(free) == 1:  # and someone else saves
            client.put(url, json={"style": {"label_format": "Ep {episode}"}, "apply": False})
        raise gfonts.requests.ConnectionError

    monkeypatch.setattr(gfonts.requests, "get", download)
    saved = client.put(url, json={"style": {"title_font": "Rubik Moonrocks", "title_color": "#33AAFF"}, "apply": False}).json()
    assert free == [True]
    assert "Can't reach Google Fonts" in saved["notes"][0]
    assert saved["style"]["title_color"] == "#33AAFF" and saved["style"]["label_format"] == "Ep {episode}"  # on top of theirs
