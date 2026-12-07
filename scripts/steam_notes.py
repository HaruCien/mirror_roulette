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


def new_identity_fragments(text):
    """업데이트 공지의 신규 인격 줄("3성 : 이름, 이름")에서 (등급, 이름 조각) 목록을 뽑습니다."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        m = re.match(r"^.{0,4}?([123])\s*성\s*[:：]\s*(.+)$", line)
        if not m:
            continue
        for frag in re.split(r"\s*[,，]\s*", m.group(2)):
            frag = frag.strip(" -·•|[]")
            if 3 <= len(frag) <= 60 and re.search(r"[가-힣]", frag):
                out.append(("0" * int(m.group(1)), frag))
    return out


def ends_with_sinner(frag):
    return next((s for s in SINNERS_KO if frag == s or frag.endswith(" " + s)), None)


def best_match(frags, sinner_ko, guess):
    """같은 수감자로 끝나는 조각을 우선, 없으면 수감자명이 깨진 조각 중 추정 이름과 가장 겹치는 것.
    깨진 조각은 마지막 낱말을 수감자 이름으로 바꿔 씁니다. 반환: (등급, 이름) 또는 None."""
    toks = {t for t in re.findall(r"[가-힣]+", guess) if t != sinner_ko}
    def overlap(f):
        return len(toks & set(re.findall(r"[가-힣]+", f)))
    exact = [(st, f) for st, f in frags if ends_with_sinner(f) == sinner_ko]
    if exact:
        return max(exact, key=lambda x: overlap(x[1]))
    broken = [(st, f) for st, f in frags if not ends_with_sinner(f) and overlap(f) > 0]
    if broken:
        st, f = max(broken, key=lambda x: overlap(x[1]))
        head = f.rsplit(" ", 1)[0] if " " in f else f
        return st, f"{head} {sinner_ko}"
    return None


def collect(log=print, max_images=30):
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

        for st, frag in new_identity_fragments(plain_text(contents)):
            found.append({"stars": st, "name": frag, "source": "steam_text", "news_title": title, "date": date})
        if not ocr_available() or not re.search(r"정기 업데이트|신규 인격", title):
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
            for st, frag in new_identity_fragments(text):
                found.append({"stars": st, "name": frag, "source": "steam_ocr", "news_title": title, "date": date})
    for f in found:
        log(f"    후보({f['source']}): [{f['stars']}] {f['name']}")
    return found


if __name__ == "__main__":
    collect()
