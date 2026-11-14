import json
from pathlib import Path

from seatmate.radio.audio import AudioStore
from seatmate.radio.music import MusicLibrary, load_tracks
from seatmate.radio.producers import MockProducer
from seatmate.radio.show import RadioService

from .test_radio_show import T0, settle

MANIFEST = Path(__file__).resolve().parents[1] / "music" / "tracks.json"
KNOWN_TAGS = {"calm", "evening", "rain", "bright", "morning", "night"}


def write_manifest(folder: Path, tracks: list[dict]) -> Path:
    path = folder / "tracks.json"
    path.write_text(json.dumps({"tracks": tracks}), encoding="utf-8")
    return path


def song(track_id: str, **extra) -> dict:
    return {
        "id": track_id,
        "title": f"Song {track_id}",
        "artist": "HoliznaCC0",
        "spokenArtist": "홀리즈나",
        "license": "CC0-1.0",
        "sourceUrl": "https://freemusicarchive.org/music/x/",
        "file": f"{track_id}.mp3",
        "durationSec": 150.0,
        "tags": ["rain", "calm"],
        **extra,
    }


def test_repo_manifest_is_all_public_domain_with_known_tags():
    tracks = json.loads(MANIFEST.read_text(encoding="utf-8"))["tracks"]
    assert len(tracks) >= 10
    assert len({t["id"] for t in tracks}) == len(tracks)
    for track in tracks:
        assert track["license"] == "CC0-1.0"
        assert track["fileUrl"].startswith("https://files.freemusicarchive.org/")
        assert set(track["tags"]) <= KNOWN_TAGS and track["tags"]
        assert 90 <= track["durationSec"] <= 300
    assert {"rain", "evening", "bright", "night"} <= {tag for t in tracks for tag in t["tags"]}


def test_load_tracks_keeps_only_songs_whose_file_exists(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    (files / "a.mp3").write_bytes(b"ID3fake")
    manifest = write_manifest(tmp_path, [song("a"), song("b"), {"id": "broken"}, song("c", file="../x.mp3")])
    tracks = load_tracks(manifest, files)
    assert [t.id for t in tracks] == ["a"]
    assert (tracks[0].artist, tracks[0].spoken_artist, tracks[0].license) == ("HoliznaCC0", "홀리즈나", "CC0-1.0")
    assert load_tracks(tmp_path / "missing.json", files) == []


def test_library_folder_is_served_but_never_deleted(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    (files / "a.mp3").write_bytes(b"ID3fake")
    store = AudioStore(tmp_path / "store", library_dirs=(files,))
    assert store.path("a.mp3") == files / "a.mp3"
    store.delete(["a.mp3"])
    assert (files / "a.mp3").is_file()
    assert store.path("../files/a.mp3") is None


async def test_real_songs_carry_credits_and_the_dj_names_the_artist(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    for track_id in ("a", "b", "c"):
        (files / f"{track_id}.mp3").write_bytes(b"ID3fake")
    store = AudioStore(tmp_path / "store", library_dirs=(files,))
    songs = load_tracks(write_manifest(tmp_path, [song("a"), song("b"), song("c")]), files)
    library = MusicLibrary.placeholder(store, seconds=0.2).with_songs(songs)
    radio = RadioService(MockProducer(time_scale=0), store, library, now=lambda: T0)
    show = radio.start("trip-1", ("일상",), "warm_counsel", {"remainingMin": 20, "wiperOn": True})
    await settle(show)
    signal, opening = show.produced[0].payload(), show.produced[1].payload()
    assert signal["song"]["id"] == "signal-01" and signal["song"]["artist"] is None  # 시그널은 우리가 만든 소리
    assert "홀리즈나의 Song " in opening["text"]  # 다음 곡을 아티스트와 함께 소개
    assert opening["bgm"]["id"] == "calm-01"  # 멘트 밑 배경음도 우리가 만든 소리
    radio.segments(show, show.produced[1].id)
    await settle(show)
    first = show.produced[2].payload()["song"]
    assert first["artist"] == "HoliznaCC0" and first["license"] == "CC0-1.0" and first["audioUrl"].endswith(".mp3")
    radio.end_all()


async def test_mp3_songs_are_served_as_mpeg(tmp_path):
    from .test_radio_api import client_for

    files = tmp_path / "files"
    files.mkdir()
    (files / "a.mp3").write_bytes(b"ID3fake")
    store = AudioStore(tmp_path / "store", library_dirs=(files,))
    radio = RadioService(MockProducer(time_scale=0), store, MusicLibrary.placeholder(store, seconds=0.2), now=lambda: T0)
    async with client_for(radio) as client:
        response = await client.get("/radio/audio/a.mp3")
    assert response.status_code == 200 and response.headers["content-type"] == "audio/mpeg"
