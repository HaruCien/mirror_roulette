#!/usr/bin/env python3
"""Steam 공식 공지(패치노트)에서 신규 인격 한국어 이름 후보를 찾습니다.

Valve가 공개로 제공하는 Steam 뉴스 API(ISteamNews/GetNewsForApp)로 림버스 컴퍼니 공지를 받고,
공지 본문 텍스트와 본문 속 이미지(Tesseract OCR, 한국어)에서 "수감자 이름으로 끝나는 줄"을 모읍니다.
이미지 인식은 틀릴 수 있으므로, 여기서 나온 이름은 항상 PR에서 확인받는 후보로만 씁니다.

단독 실행: python scripts/steam_notes.py  (최근 공지의 인식 결과를 출력)
"""
import html
import os
import re
import shutil
import subprocess
import tempfile
import time

import requests

APP_ID = 1973530
EVENTS_API = "https://store.steampowered.com/events/ajaxgetadjacentpartnerevents/"
CLAN_ID = 43587230
CLAN_IMAGE = "https://clan.akamai.steamstatic.com/images/"
USER_AGENT = "MirrorRouletteSync/1.0 (weekly identity sync for a fan roulette site)"
SINNERS_KO = ["이상", "파우스트", "돈키호테", "료슈", "뫼르소", "홍루", "히스클리프",
              "이스마엘", "로쟈", "싱클레어", "오티스", "그레고르"]


def fetch_news(count=10, max_age_days=21):
    """한국어판 공식 공지 목록. 기본 뉴스 API(ISteamNews)는 영어판만 주므로,
    Steam 상점 이벤트 페이지가 쓰는 공지 목록(언어 4=한국어)을 읽습니다."""
    r = requests.get(EVENTS_API, params={"clan_accountid": CLAN_ID, "appid": APP_ID, "count_before": 0,
                                         "count_after": count, "lang_list": "4_0"},
                     headers={"User-Agent": USER_AGENT}, timeout=60)
    r.raise_for_status()
    cutoff = time.time() - max_age_days * 86400
    out = []
    for ev in r.json().get("events", []):
        ab = ev.get("announcement_body") or {}
        if (ab.get("posttime") or ev.get("rtime32_start_time") or 0) < cutoff:
            continue
        out.append({"title": ab.get("headline") or ev.get("event_name", ""),
                    "date": ab.get("posttime") or ev.get("rtime32_start_time") or 0,
                    "contents": ab.get("body", "")})
    return out


def image_urls(contents):
    urls = re.findall(r"\[img[^\]]*\](.*?)\[/img\]", contents, flags=re.I | re.S)
    urls += re.findall(r'<img[^>]+src="([^"]+)"', contents, flags=re.I)
    out = []
    for u in urls:
        u = u.strip().replace("{STEAM_CLAN_IMAGE}", CLAN_IMAGE)
        if u.startswith("//"):
            u = "https:" + u
        if u.startswith("http") and u not in out:
            out.append(u)
    return out


def plain_text(contents):
    t = re.sub(r"\[/?[a-z0-9*]+[^\]]*\]", "\n", contents, flags=re.I)
    t = re.sub(r"<[^>]+>", "\n", t)
    return html.unescape(t)


def ocr_available():
    return shutil.which("tesseract") is not None


def ocr_image(url):
    data = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=60).content
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "img")
        with open(src, "wb") as f:
            f.write(data)
        try:  # 작은 글씨 인식률을 위해 2배 확대 + 흑백
            from PIL import Image, ImageOps
            im = Image.open(src).convert("L")
            im = im.resize((im.width * 2, im.height * 2))
            im = ImageOps.autocontrast(im)
            src = os.path.join(d, "img.png")
            im.save(src)
        except Exception:
            pass
        res = subprocess.run(["tesseract", src, "stdout", "-l", "kor+eng", "--psm", "6"],
                             capture_output=True, text=True, timeout=120)
        return res.stdout


def candidate_lines(text):
    """수감자 이름으로 끝나는 줄 = 인격명 후보."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip(" -·•|[]")
        line = re.sub(r"^\[?0{1,3}\]?\s*\|?\s*", "", line)  # 앞의 [000] 등급 표기 제거
        if 4 <= len(line) <= 60 and any(line.endswith(" " + s) or line.endswith(s) for s in SINNERS_KO):
            if line not in out:
                out.append(line)
    return out


def collect(log=print, max_images=12):
    """최근 Steam 공지에서 [{name, source, news_title, date}] 후보 목록."""
    found = []
    news = fetch_news()
    log(f"Steam 한국어 공지 {len(news)}개(최근 3주)를 확인합니다. OCR {'사용 가능' if ocr_available() else '없음'}")
    used = 0
    for it in news:
        title = it.get("title", "")
        date = time.strftime("%Y-%m-%d", time.gmtime(it.get("date", 0)))
        contents = it.get("contents", "")
        imgs = image_urls(contents)
        log(f"  공지: {date} {title} (이미지 {len(imgs)}개)")

        for name in candidate_lines(plain_text(contents)):
            found.append({"name": name, "source": "steam_text", "news_title": title, "date": date})
        if not ocr_available():
            continue
        for url in imgs:
            if used >= max_images:
                break
            used += 1
            try:
                text = ocr_image(url)
            except Exception as e:
                log(f"    이미지 인식 실패: {e}")
                continue
            if os.environ.get("OCR_DEBUG") and "인격" in title:
                log(f"    [OCR {url.rsplit('/',1)[-1][:40]}] " + re.sub(r"\s+", " ", text)[:400])
            for name in candidate_lines(text):
                found.append({"name": name, "source": "steam_ocr", "news_title": title, "date": date})
    for f in found:
        log(f"    후보({f['source']}): {f['name']}")
    return found


if __name__ == "__main__":
    collect()
