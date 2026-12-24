"""Small everyday functions: weather, internet, music, media keys, alarms, battery warnings, the camera."""

import asyncio
import subprocess
import sys
import types

import pytest
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from jarvis.agents.intent import parse
from jarvis.core.hardware import BatteryWatch
from jarvis.security.permissions import Requester
from jarvis.voice.service import BrowserLink

from .fake_desktop import FakeDesktop
from .test_agents import finish
from .test_seclab import Server
from .test_voice import FakeHost, voice  # noqa: F401

OWNER = Requester("owner", "ui")


async def use(app, tool, who=OWNER, **args):
    return await app.executor.execute(tool, args, who)


class TestCommands:
    """Said or typed, no model needed."""

    @pytest.mark.parametrize(
        "text, tool, args",
        [
            ("What's the weather in New Delhi tomorrow", "weather", {"place": "New Delhi", "day": "tomorrow"}), ("aaj mausam kaisa hai", "weather", {}), ("Patna ka mausam kaisa hai", "weather", {"place": "Patna"}), ("पटना का मौसम कैसा है", "weather", {"place": "पटना"}), ("will it rain tomorrow", "weather", {"day": "tomorrow"}),
            ("internet speed check karo", "internet_speed", {}), ("run a speed test", "internet_speed", {}), ("what is my ip address", "network_info", {}), ("internet chal raha hai kya", "network_info", {}), ("check battery percentage", "system_status", {"only": "battery"}), ("battery kitni hai", "system_status", {"only": "battery"}),
            ("check volume level", "volume", {"action": "get"}), ("volume kitna hai", "volume", {"action": "get"}), ("check brightness", "brightness", {}), ("What is using my memory right now?", "process_list", {"sort": "memory", "limit": 8}), ("which apps are running", "window_list", {}),
            ("new tab kholo", "press_keys", {"keys": "ctrl+t"}), ("tab band karo", "press_keys", {"keys": "ctrl+w"}), ("next tab par jao", "press_keys", {"keys": "ctrl+tab"}), ("page refresh karo", "press_keys", {"keys": "ctrl+r"}), ("zoom in karo", "press_keys", {"keys": "ctrl+plus"}), ("peeche jao", "press_keys", {"keys": "alt+left"}), ("aage jao", "press_keys", {"keys": "alt+right"}),
            ("private window kholo", "press_keys", {"keys": "ctrl+shift+n"}), ("dev tools kholo", "press_keys", {"keys": "ctrl+shift+i"}), ("history kholo", "press_keys", {"keys": "ctrl+h"}), ("full screen karo", "press_keys", {"keys": "f11"}), ("scroll to top", "press_keys", {"keys": "ctrl+home"}), ("ant par jao", "press_keys", {"keys": "ctrl+end"}),
            ("pause the music", "media_control", {"action": "play_pause"}), ("gaana roko", "media_control", {"action": "play_pause"}), ("next song", "media_control", {"action": "next"}), ("pichla gaana", "media_control", {"action": "previous"}),
            ("play Arijit Singh songs", "play_music", {"query": "Arijit Singh songs"}), ("Kesariya bajao", "play_music", {"query": "Kesariya"}), ("play tum hi ho on spotify", "play_music", {"query": "tum hi ho", "service": "spotify"}), ("what do you see through the camera", "camera_look", {}),
        ],
    )  # fmt: skip
    def test_understood(self, text, tool, args):
        steps = parse(text).steps
        assert [(s.tool, s.args) for s in steps] == [(tool, args)]

    @pytest.mark.parametrize("text, hour", [("set alarm at 6:30 am", "06:30"), ("wake me up at 6", "06:00"), ("subah 6 baje jaga dena", "06:00"), ("6 baje ka alarm lagao", "06:00"), ("set an alarm for 5 pm", "17:00"), ("raat 10 baje ka alarm lagao", "22:00")])
    def test_alarms(self, text, hour):
        step = parse(text).steps[0]
        assert step.tool == "reminder_set" and step.args["alarm"] and step.args["when"][11:16] == hour

    @pytest.mark.parametrize("text", ["play it", "play the video game store", "how does weather form", "close the deal with Ravi today please", "open bookmarks folder", "run the speed test script"])
    def test_other_sentences_are_left_alone(self, text):
        assert not [s for s in parse(text).steps if s.tool in ("play_music", "weather", "press_keys", "internet_speed")]


@pytest.fixture
def services(app):
    state = {"down": 0, "up": 0}
    page = '<script>var ytInitialData = {"videoRenderer":{"videoId":"dQw4w9WgXcQ"}},{"videoId":"xxxxxxxxxxx"}</script>'
    names = {("patna", "en"): ("Patna", "Bihar", "India"), ("पटना", "hi"): ("पटना", "बिहार", "भारत")}  # like the real service: only names of the language asked for

    def places(r):
        found = names.get((r.query_params["name"].lower(), r.query_params["language"]))
        return JSONResponse({"results": [{**dict(zip(("name", "admin1", "country"), found, strict=True)), "latitude": 25.6, "longitude": 85.1}]} if found else {})

    routes = [
        Route("/v1/search", places),
        Route("/v1/forecast", lambda r: JSONResponse({"current": {"temperature_2m": 17.6, "apparent_temperature": 17.1, "relative_humidity_2m": 80, "weather_code": 45, "wind_speed_10m": 5.2}, "daily": {"time": ["2026-12-22", "2026-12-23"], "weather_code": [45, 61], "temperature_2m_max": [22.4, 21.0], "temperature_2m_min": [10.6, 11.2], "precipitation_probability_max": [5, 60]}})),
        Route("/__down", lambda r: (state.update(down=state["down"] + int(r.query_params["bytes"])), Response(bytes(int(r.query_params["bytes"]))))[1]),
        Route("/__up", lambda r: PlainTextResponse("ok"), methods=["POST"]),
        Route("/cdn-cgi/trace", lambda r: PlainTextResponse("fl=1\nip=203.0.113.9\nloc=IN\n")),
        Route("/results", lambda r: HTMLResponse(page if "song" in r.query_params["search_query"] else "<html>nothing here</html>")),
    ]  # fmt: skip
    with Server(routes) as server:
        base = f"http://127.0.0.1:{server.port}"
        app.settings.update({"services": {k: base for k in ("weather", "places", "speed", "youtube", "spotify")}})
        state["base"] = base
        yield state


class TestWeather:
    async def test_here_and_tomorrow(self, app, services):
        app.settings.update({"owner": {"city": "Patna"}})
        result = await use(app, "weather")
        assert result.summary == "Patna: 18 degrees and fog. Today 11 to 22 degrees, chance of rain 5%" and "Open-Meteo.com" in result.content and "Patna, Bihar, India" in result.content
        assert "tomorrow: light rain, 11 to 21 degrees, chance of rain 60%" in (await use(app, "weather", day="tomorrow")).summary

    async def test_answer_in_the_language_of_the_question(self, app, services):
        done, _ = await finish(app, "Patna ka mausam kaisa hai", source="voice")
        assert done["text"].startswith("Patna mein abhi 18 degree hai, kohra")
        done, _ = await finish(app, "पटना का मौसम कैसा है", source="voice")
        assert done["text"].startswith("पटना में अभी 18 डिग्री")

    async def test_problems(self, app, services):
        assert "Which town" in (await use(app, "weather")).summary and "no town called" in (await use(app, "weather", place="Nowhere")).summary
        app.settings.update({"services": {"places": "http://127.0.0.1:9"}})
        assert "Is the internet working" in (await use(app, "weather", place="Patna")).summary


class TestInternet:
    async def test_speed(self, app, services):
        result = await use(app, "internet_speed")
        assert result.data["down"] > 1 and result.data["up"] > 1 and result.data["ping_ms"] >= 0 and services["down"] <= 36_000_000 and "The test used" in result.content

    async def test_addresses_and_no_connection(self, app, services):
        assert "203.0.113.9" in (await use(app, "network_info")).summary
        app.settings.update({"services": {"speed": "http://127.0.0.1:9"}})
        result = await use(app, "network_info")
        assert result.ok and "no connection" in result.summary and "Is the internet working" in (await use(app, "internet_speed")).summary


class TestMusic:
    async def test_first_video_or_the_list(self, app, services, monkeypatch):
        opened = []
        monkeypatch.setattr("jarvis.tools.desktop._shell_open", opened.append)
        await use(app, "play_music", query="a song")
        await use(app, "play_music", query="something else")
        await use(app, "play_music", query="tum hi ho", service="spotify")
        base = services["base"]
        assert opened == [f"{base}/watch?v=dQw4w9WgXcQ", f"{base}/results?search_query=something+else", f"{base}/search/tum+hi+ho"]

    async def test_media_keys(self, app):
        app.desktop._backend = fake = FakeDesktop()
        for action, key in (("play_pause", "playpause"), ("next", "nexttrack"), ("previous", "prevtrack")):
            assert (await use(app, "media_control", action=action)).ok and any(key in str(entry) for entry in fake.log), fake.log


class TestCamera:
    async def test_off_until_the_owner_wants_it(self, app):
        assert "switched off" in (await use(app, "camera_look")).summary

    async def test_asks_every_time_and_shows_the_picture_to_the_model(self, app, fleet, approve, monkeypatch):
        class Capture:
            def __init__(self, *_a): self.closed = False
            def isOpened(self): return True
            def read(self): return True, "frame"
            def release(self): Capture.released = True

        fake = types.SimpleNamespace(VideoCapture=Capture, IMWRITE_JPEG_QUALITY=1, imencode=lambda *_a: (True, types.SimpleNamespace(tobytes=lambda: b"\xff\xd8jpeg")))
        monkeypatch.setitem(sys.modules, "cv2", fake)
        monkeypatch.setattr("jarvis.tools.everyday.importlib.util.find_spec", lambda name: True)
        app.settings.update({"desktop": {"camera": True}, "routing": {"private_data_to_cloud": "allow"}})
        fleet.scripts["g1"] = [{"text": "A cup of tea."}]
        who = Requester("agent:vision", "text", "run_c")
        approve(True)
        for _ in range(2):
            assert (await use(app, "camera_look", who)).content == "A cup of tea."
        assert app.db.scalar("SELECT count(*) FROM approvals WHERE tool='camera_look'") == 2 and Capture.released
        assert "inlineData" in str(fleet.requests[0]["body"]) or "inline_data" in str(fleet.requests[0]["body"])


class TestBattery:
    def test_each_warning_comes_once(self):
        watch = BatteryWatch()
        said = [watch.check(p, False) for p in (50, 21, 20, 19, 11, 10, 9, 5, 4)]
        assert [bool(s) for s in said] == [False, False, True, False, False, True, False, True, False] and "Save your work" in said[5][1]
        assert watch.check(4, True) is None and watch.check(20, False)  # charged in between, so it counts again
        assert watch.check(100, True)[0] == "Battery full" and watch.check(100, True) is None
        assert watch.check(99, True) is None and watch.check(100, True) is None

    def test_starting_with_an_empty_battery_gives_one_warning(self):
        watch = BatteryWatch()
        assert watch.check(4, False) and watch.check(4, False) is None


class TestAlarm:
    async def test_it_rings_and_stops_when_told(self, app, voice):  # noqa: F811
        app.settings.update({"voice": {"speak_replies": "never"}})
        assert isinstance(voice.host, FakeHost)
        voice.host.slow = 5
        await use(app, "notify", text="Wake up", alarm=True)
        await asyncio.sleep(0.15)
        assert voice.state == "speaking"
        voice.quiet()
        async with asyncio.timeout(2):
            while not voice.host.played:
                await asyncio.sleep(0.01)
        assert voice.host.played[0][0] == "cut" and voice.tts.said == []

    async def test_a_timer_rings_through_the_panel_when_there_is_no_speaker(self, app, voice, monkeypatch):  # noqa: F811
        sent = []
        link = BrowserLink(lambda message, data: sent.append((message["type"], len(data or b""))))
        monkeypatch.setattr(voice, "where", lambda: "browser")
        voice.link = link
        voice.chime(1)
        async with asyncio.timeout(3):
            while not sent:
                await asyncio.sleep(0.01)
        assert sent[0][0] == "play" and sent[0][1] > 20_000
        link.silence()


async def test_keys_in_compiled_files_are_found(app):
    """A compiled Python file keeps the keys of its source, also where the source itself was left out on purpose."""
    root = app.work / "old"
    (root / "__pycache__").mkdir(parents=True)
    token = "hf_" + "AbCdEfGhIjKlMnOpQrStUvWxYzAbCdEfGh"
    (root / "__pycache__" / "user_info.cpython-312.pyc").write_bytes(b"\xcb\r\r\n\0\0\xe3" + b"\xda" + token.encode() + b")\x02")
    (root / "main.py").write_text("from user_info import KEY\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    app.settings.update({"security_lab": {"use_osv": False}})
    await app.projects.open("old")
    result = await use(app, "code_scan", kinds=["secrets"])
    found = app.security.findings()
    assert [f["severity"] for f in found] == ["critical"] and "compiled file" in found[0]["title"] and token not in str(found) and result.data["counts"]["critical"] == 1
    assert token not in app.secrets.redact(f"key={token}")


@pytest.mark.live_services
class TestLiveServices:
    """The real services on the internet. They tell when an address or an answer format changes."""

    async def test_weather(self, app, record_property):
        for place in ("Patna", "पटना"):
            result = await use(app, "weather", place=place)
            record_property(f"weather {place}", result.summary)
            assert result.ok, result.summary
            assert result.summary.startswith(place)

    async def test_internet(self, app, record_property):
        info, speed = await use(app, "network_info"), await use(app, "internet_speed")
        record_property("internet", speed.summary)
        assert info.ok and info.data["online"] and speed.ok and speed.data["down"] > 1

    async def test_search_without_a_key(self, app, record_property):
        result = await use(app, "web_search", query="Assam tea production")
        record_property("wikipedia", result.summary)
        assert result.ok and result.data["results"]
        page = await use(app, "web_read", url=result.data["results"][0]["url"])
        assert page.ok and len(page.content) > 1000

    async def test_first_video(self, app, monkeypatch, record_property):
        opened = []
        monkeypatch.setattr("jarvis.tools.desktop._shell_open", opened.append)
        result = await use(app, "play_music", query="Kesariya song")
        record_property("youtube", f"{result.summary} {result.data}")
        assert opened and opened[0].startswith("https://www.youtube.com/")


