#!/usr/bin/env python3
"""거울 던전 테마팩 수집기: data/theme_packs.json + themepacks/<id>.webp

출처
- 테마팩 목록: limbuscompany.wiki.gg 의 Theme_Packs 문서(노말/하드/익스트림 구분 표)
- 난이도별로 나오는 층과 전용 기프트: 각 테마팩 문서의 정보 상자(Featured Floors, Unique E.G.O Gifts)
- 한국어 이름: LocalizeLimbusCompany 저장소의 KR/EN MirrorDungeonTheme*.json (같은 id로 짝지음)
  번역에 아직 없는 신규 테마팩은 data/name_overrides.json 의 "theme_packs" {위키 영문: 한국어}로 보완합니다.

출력 형식
{"packs": [{"id": 파일 이름용 영문 id, "name": 한국어(모르면 영문), "en": 위키 영문, "ko": true/false,
            "img": "themepacks/<id>.webp" 또는 "",
            "floors": {"normal": [1, 2], "hard": [1, 2, 6, 7, 8, 9, 10], "extreme": [11, 12, 13, 14, 15]},
            "gifts": [전용 기프트 영문 이름, …]}]}
층은 노말 1~5층, 하드 1~10층(6~10층은 같은 풀), 익스트림 11~15층입니다.

사용법: python scripts/sync_theme_packs.py [--dry-run] [--report PATH]
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.parse

from bs4 import BeautifulSoup

from sync_deck_data import LOC_RAW, LOC_TREE, OVERRIDES_PATH, ROOT, WIKI, get, key, load_json, norm, write_json

LIST_PAGE = WIKI + "/wiki/Theme_Packs"
PACKS_PATH = os.path.join(ROOT, "data", "theme_packs.json")
IMG_DIR = os.path.join(ROOT, "themepacks")
IMG_WIDTH = 240          # 화면에는 120px 정도로 보이므로 고해상도 화면을 위해 두 배로 받음
MODES = ("normal", "hard", "extreme")
PACK_IMG_RE = re.compile(r"^(.+) Theme Pack\.png$")
GIFT_IMG_RE = re.compile(r"^(.+) Gift\.png$")


def slug(en):
    return re.sub(r"[^0-9a-z]+", "-", norm(en).lower()).strip("-")


def parse_floors(texts):
    """["1F", "6F-10F", "11F-15F"] -> [1, 6, 7, 8, 9, 10, 11, …]"""
    out = set()
    for t in texts:
        m = re.match(r"^\s*(\d+)\s*F?\s*(?:[-~–]\s*(\d+)\s*F?)?\s*$", t)
        if m:
            a = int(m.group(1))
            b = int(m.group(2) or a)
            out.update(range(a, b + 1))
    return sorted(out)


def parse_list(html):
    """Theme_Packs 문서 -> [{"en": 그림 이름, "href": 문서 경로}] (노말/하드/익스트림에 겹쳐 나오는 팩은 한 번만)"""
    soup = BeautifulSoup(html, "html.parser")
    body = soup.find(id="mw-content-text") or soup
    out, seen = [], set()
    for b in body.find_all("b"):
        if not re.match(r"^(Normal|Hard|EXTREME) Mode$", norm(b.get_text(" ")), re.I):
            continue
        box = b.find_parent("table")
        for im in box.find_all("img") if box else []:
            m = PACK_IMG_RE.match(im.get("alt") or "")
            a = im.find_parent("a")
            if not m or not a or not (a.get("href") or "").startswith("/wiki/"):
                continue
            href = a["href"]
            if href not in seen:
                seen.add(href)
                out.append({"en": re.sub(r"\s+MD\d+$", "", norm(m.group(1))), "href": href, "img_file": im["alt"]})
    return out


def parse_pack(html):
    """테마팩 문서 -> {"title", "floors": {mode: [층]}, "gifts": [영문], "img_file"}"""
    soup = BeautifulSoup(html, "html.parser")
    ib = soup.select_one("aside.portable-infobox")
    if not ib:
        return None
    title = ib.select_one(".pi-title")
    floors = {}
    for td in ib.select("td[data-source]"):
        mode = td["data-source"].lower()
        if mode in MODES:
            fl = parse_floors([c.get_text(" ") for c in td.find_all("code")] or [td.get_text(" ")])
            if fl:
                floors[mode] = fl
    gifts = []
    uq = ib.select_one('[data-source="unique"]')
    for im in uq.find_all("img") if uq else []:
        m = GIFT_IMG_RE.match(im.get("alt") or "")
        if m and norm(m.group(1)) not in gifts:
            gifts.append(norm(m.group(1)))
    fig = ib.select_one('[data-source="img"] img')
    return {"title": norm(title.get_text(" ")) if title else "", "floors": floors, "gifts": gifts,
            "img_file": (fig.get("alt") if fig else "") or ""}


def build_pack_names():
    """영문키 -> 한국어 이름"""
    files = ["MirrorDungeonTheme-1.json"]
    try:
        tree = get(LOC_TREE).json().get("tree", [])
        found = sorted(t["path"][3:] for t in tree if re.match(r"^EN/MirrorDungeonTheme[^/]*\.json$", t["path"]))
        files = found or files
    except Exception as e:
        print(f"번역 저장소 파일 목록 확인 실패({e}), 기본 파일만 읽습니다.")

    def load(lang, f):
        try:
            return json.loads(get(LOC_RAW + lang + "/" + f).content.decode("utf-8-sig")).get("dataList") or []
        except Exception as e:
            print(f"번역 파일 읽기 실패({lang}/{f}): {e}")
            return []

    out = {}
    for f in files:
        kr = {d.get("id"): d.get("name") for d in load("KR", f) if isinstance(d, dict)}
        for d in load("EN", f):
            if isinstance(d, dict) and d.get("name") and kr.get(d.get("id")):
                out.setdefault(key(d["name"]), norm(kr[d["id"]]).replace("BokGak", "(복각)"))
    for en, ko in ((load_json(OVERRIDES_PATH, {}).get("theme_packs")) or {}).items():
        if isinstance(ko, str) and ko.strip():
            out[key(en)] = norm(ko)
    return out


def save_wiki_thumb(path, img_file, width, quality=80):
    """위키 그림(파일 이름 img_file)을 width 폭으로 받아 WebP로 path에 저장. 이미 있으면 건드리지 않음.
    반환: (파일 있음, 이번에 새로 받음)"""
    if os.path.exists(path):
        return True, False
    if not img_file:
        return False, False
    name = urllib.parse.quote(img_file.replace(" ", "_"))
    try:
        time.sleep(0.5)
        data = get(f"{WIKI}/images/thumb/{name}/{width}px-{name}").content
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        im.save(path, "WEBP", quality=quality, method=6)
        return True, True
    except Exception as e:
        print(f"그림 받기 실패({img_file}): {e}")
        return False, False


def save_wiki_image(path, img_file, max_w, quality=90):
    """작은 아이콘용: 위키 원본 그림(/images/파일)을 받아 max_w 폭 이하로 줄여 WebP로 저장. 이미 있으면 건드리지 않음."""
    if os.path.exists(path):
        return True, False
    name = urllib.parse.quote(img_file.replace(" ", "_"))
    try:
        time.sleep(0.5)
        data = get(f"{WIKI}/images/{name}").content
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im = im.convert("RGBA")
        if im.width > max_w:
            im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        im.save(path, "WEBP", quality=quality, method=6)
        return True, True
    except Exception as e:
        print(f"그림 받기 실패({img_file}): {e}")
        return False, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", help="PR 본문에 덧붙일 마크다운 경로")
    args = ap.parse_args()

    names = build_pack_names()
    listed = parse_list(get(LIST_PAGE).text)
    print(f"게임 텍스트: 테마팩 {len(names)}개의 한국어 이름, 위키 목록: 테마팩 {len(listed)}개")
    if len(listed) < 60 or len(names) < 60:
        sys.exit("테마팩 수가 너무 적습니다. 위키나 번역 저장소 구조가 바뀐 것 같아 중단합니다.")

    prev = {key(p["en"]): p for p in load_json(PACKS_PATH, {}).get("packs", [])}
    packs, unnamed, failed, new_imgs, used = [], [], [], [], set()
    for it in listed:
        try:
            time.sleep(0.5)
            info = parse_pack(get(WIKI + it["href"]).text)
        except Exception as e:
            info = None
            print(f"문서 읽기 실패({it['href']}): {e}")
        en = (info or {}).get("title") or it["en"]
        if not info or not info["floors"]:
            failed.append(en)
            old = prev.get(key(en)) or prev.get(key(it["en"]))
            if old:  # 이번에 못 읽으면 지난번 값을 유지
                packs.append(old)
            continue
        pid = slug(en)
        while pid in used:
            pid += "-2"
        used.add(pid)
        ko = names.get(key(en)) or names.get(key(it["en"]))
        if not ko:
            unnamed.append(en)
        if args.dry_run:
            has_img, fresh = os.path.exists(os.path.join(IMG_DIR, pid + ".webp")), False
        else:
            has_img, fresh = save_wiki_thumb(os.path.join(IMG_DIR, pid + ".webp"), info["img_file"] or it["img_file"], IMG_WIDTH)
        if fresh:
            new_imgs.append(en)
        packs.append({"id": pid, "name": ko or en, "en": en, "ko": bool(ko),
                      "img": f"themepacks/{pid}.webp" if has_img else "",
                      "floors": {m: info["floors"][m] for m in MODES if m in info["floors"]},
                      "gifts": info["gifts"]})

    added = [p["en"] for p in packs if key(p["en"]) not in prev]
    print(f"결과: 테마팩 {len(packs)}개(새로 추가 {len(added)}, 새 그림 {len(new_imgs)}, 한국어 이름 없음 {len(unnamed)}, "
          f"읽기 실패 {len(failed)})")
    for n in unnamed:
        print("한국어 이름 없음(영문 표시): " + n)
    if args.dry_run:
        for p in packs[:3]:
            print("  ", p)
        return

    write_json(PACKS_PATH, {"packs": packs})
    if args.report:
        lines = ["", "### 테마팩", f"- 테마팩 {len(packs)}개 (`data/theme_packs.json`, 그림은 `themepacks/`)"]
        if added and prev:
            lines.append("- 새로 추가: " + ", ".join(added))
        if unnamed:
            lines.append("- 한국어 이름을 몰라 영문으로 넣은 테마팩(`data/name_overrides.json`의 `theme_packs`에 적으면 바뀜): "
                         + ", ".join(unnamed))
        if failed:
            lines.append("- 이번에 읽지 못한 문서(지난 값 유지): " + ", ".join(failed))
        lines.append(f"- 출처: {LIST_PAGE} 와 각 테마팩 문서")
        with open(args.report, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
