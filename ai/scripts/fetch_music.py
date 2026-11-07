"""music/tracks.json에 적은 곡 파일을 music/files/로 내려받는다. 이미 있는 파일은 건너뛴다.

곡 파일은 크기가 커서(곡당 5~9MB) git에 올리지 않는다. 서버를 띄우기 전에, 그리고 Docker 이미지를 만들기 전에 한 번 돌린다.
파일이 없으면 서버는 코드로 만든 임시 곡을 쓴다.

사용: .venv/bin/python scripts/fetch_music.py [music 폴더]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx

ALLOWED_HOSTS = {"files.freemusicarchive.org"}  # 목록에 적은 출처에서만 받는다
NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.mp3")
MAX_BYTES = 30_000_000


def looks_like_mp3(head: bytes) -> bool:
    return head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0)


def main() -> None:
    music = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "music")
    tracks = json.loads((music / "tracks.json").read_text(encoding="utf-8"))["tracks"]
    files = music / "files"
    files.mkdir(exist_ok=True)
    got = skipped = 0
    with httpx.Client(timeout=120, follow_redirects=False, headers={"User-Agent": "seatmate-radio-music-fetch"}) as client:
        for track in tracks:
            name, url = track["file"], track["fileUrl"]
            if not NAME.fullmatch(name) or urlparse(url).hostname not in ALLOWED_HOSTS or urlparse(url).scheme != "https":
                print(f"  건너뜀(이름이나 주소가 이상함): {track['id']}")
                continue
            target = files / name
            if target.is_file():
                skipped += 1
                continue
            response = client.get(url)
            data = response.content
            if response.status_code != 200 or not looks_like_mp3(data[:4]) or len(data) > MAX_BYTES:
                print(f"  실패: {track['id']} ({response.status_code}, {len(data)} bytes)")
                continue
            partial = target.with_suffix(".part")
            partial.write_bytes(data)
            partial.rename(target)
            got += 1
            print(f"  받음: {track['title']} - {track['artist']} ({len(data) / 1e6:.1f}MB)")
    print(f"끝: 새로 받음 {got}개, 이미 있음 {skipped}개, 전체 {len(tracks)}곡 → {files}")


if __name__ == "__main__":
    main()
