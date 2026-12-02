#!/usr/bin/env python3
"""E.G.O 기프트 데이터 수집기 (UI 없이 데이터만): data/ego_gifts.json

출처
- 기프트 목록(등급·가격·키워드·분류·획득처): limbuscompany.wiki.gg 의 List_of_E.G.O_Gifts
- 합성 조합: List_of_E.G.O_Gifts/Fusion
- 한국어 이름과 설명: LocalizeLimbusCompany 저장소의 KR/EN EGOgift*.json (같은 id로 짝지음, CC BY-NC-SA 4.0)
  번역 파일에 아직 없는 신규 기프트는 data/name_overrides.json 의 "gifts" {위키 영문: 한국어}로 보완합니다.

출력 형식
{
  "gifts": [{"id": 파일 이름용 영문 id, "name": 한국어(모르면 영문), "en": 위키 영문, "ko": true/false(한국어 이름 확보 여부),
             "img": "gifts/<id>.webp" 또는 "" (위키 그림을 96px WebP로 줄여 저장),
             "tier": "I"|"II"|"III"|"IV"|"V"|"EX", "cost": 숫자|null, "keyword": "burn"|"bleed"|…|"",
             "categories": ["general"|"themed"|"extreme"|"cursed"], "source": 획득 이벤트/테마팩(영문), "desc": 한국어 설명([Combustion] 같은 키워드 표시는 한국어로 바꿈)}],
  "fusions": [{"group": 위키 표의 구분(키워드나 테마팩), "result": 영문, "ingredients": [영문, …]}]
}
합성 조합은 영문 이름으로 기프트를 가리키므로, gifts 의 "en"으로 찾아 한국어 이름을 쓰면 됩니다.

사용법: python scripts/sync_gifts.py [--dry-run] [--report PATH]
"""
import argparse
import json
import os
import re
import sys

from bs4 import BeautifulSoup

from sync_deck_data import (LOC_RAW, LOC_TREE, OVERRIDES_PATH, ROOT, WIKI, get, key, load_json, norm,
                            write_json)
from sync_theme_packs import save_wiki_image, save_wiki_thumb, slug

GIFT_PAGE = WIKI + "/wiki/List_of_E.G.O_Gifts"
FUSION_PAGE = WIKI + "/wiki/List_of_E.G.O_Gifts/Fusion"
GIFTS_PATH = os.path.join(ROOT, "data", "ego_gifts.json")
GIFT_IMG_DIR = os.path.join(ROOT, "gifts")
GIFT_IMG_WIDTH = 96
KEYWORD_ICON_DIR = os.path.join(ROOT, "icons", "keywords")
# 키워드 아이콘(위키 '<영문>.png'): 7가지 상태 키워드 + 3가지 공격 유형. 플래너의 키워드 선택·스킬·기프트 표시에 씀
KEYWORD_ICONS = ["Burn", "Bleed", "Tremor", "Rupture", "Sinking", "Poise", "Charge", "Slash", "Pierce", "Blunt"]


def ensure_keyword_icons():
    """icons/keywords/<소문자>.webp 로 저장. 이미 있으면 건드리지 않으므로 직접 넣은 그림이 있으면 그대로 쓰임."""
    got, missing = [], []
    for name in KEYWORD_ICONS:
        ok, fresh = save_wiki_image(os.path.join(KEYWORD_ICON_DIR, name.lower() + ".webp"), name + ".png", 64)
        if fresh:
            got.append(name)
        if not ok:
            missing.append(name)
    return got, missing
CATEGORY_BY_HEADING = [("general", "General"), ("themed", "Themed"), ("extreme", "EXTREME"), ("cursed", "Cursed")]
GIFT_IMG_RE = re.compile(r"^(.+) Gift\.png$")
TIERS = {"I", "II", "III", "IV", "V", "EX"}


_TREE = None


def loc_tree():
    global _TREE
    if _TREE is None:
        _TREE = [t["path"] for t in get(LOC_TREE).json().get("tree", [])]
    return _TREE


def keyword_names():
    """설명 속 [Combustion] 같은 키워드 표시를 한국어(화상)로 바꾸기 위한 표: KR BattleKeywords*.json 의 id -> name"""
    out = {}
    try:
        files = sorted(p[3:] for p in loc_tree() if re.match(r"^KR/BattleKeywords[^/]*\.json$", p))
    except Exception as e:
        print(f"키워드 파일 목록 확인 실패({e}), 기본 파일만 읽습니다.")
        files = []
    # 기본 파일을 먼저 읽어 같은 id면 기본 파일 이름을 씀
    for f in ["BattleKeywords.json"] + [f for f in files if f != "BattleKeywords.json"]:
        for d in load_list("KR", f):
            if isinstance(d, dict) and d.get("id") and d.get("name"):
                out.setdefault(str(d["id"]), norm(d["name"]))
    return out


def clean_desc(text, kw):
    text = re.sub(r"\[([A-Za-z0-9_]+)\]", lambda m: kw.get(m.group(1), m.group(1)), text or "")
    text = re.sub(r"</?[A-Za-z][^>]*>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def loc_gift_files():
    try:
        names = sorted({p[3:] for p in loc_tree() if re.match(r"^EN/EGOgift[^/]*\.json$", p)})
        if names:
            # 거울 던전 기프트를 먼저 읽어, 같은 영문 이름이 여러 파일에 있으면 거울 던전 쪽을 씀
            return sorted(names, key=lambda n: (0 if n.startswith("EGOgift_MirrorDungeon") else 1, n))
    except Exception as e:
        print(f"번역 저장소 파일 목록 확인 실패({e}), 기본 파일만 읽습니다.")
    return ["EGOgift_MirrorDungeon.json"]


def load_list(lang, fname):
    try:
        text = get(LOC_RAW + lang + "/" + fname).content.decode("utf-8-sig").lstrip("﻿")
        return json.loads(text).get("dataList") or []
    except Exception as e:
        print(f"번역 파일 읽기 실패({lang}/{fname}): {e}")
        return []


def build_gift_names():
    """영문키 -> (한국어 이름, 한국어 설명)"""
    out = {}
    kw = keyword_names()
    print(f"게임 텍스트: 키워드 {len(kw)}개의 한국어 이름")
    for fname in loc_gift_files():
        kr = {d.get("id"): d for d in load_list("KR", fname) if isinstance(d, dict)}
        for d in load_list("EN", fname):
            if not isinstance(d, dict) or not d.get("name"):
                continue
            k, ko = key(d["name"]), kr.get(d.get("id"))
            if k and ko and ko.get("name") and k not in out:
                out[k] = (norm(ko["name"]), clean_desc(ko.get("desc"), kw))
    for en, ko in ((load_json(OVERRIDES_PATH, {}).get("gifts")) or {}).items():
        if isinstance(ko, str) and ko.strip():
            prev = out.get(key(en))
            out[key(en)] = (norm(ko), prev[1] if prev else "")
    return out


def direct_rows(table):
    body = table.find("tbody", recursive=False) or table
    return body.find_all("tr", recursive=False)


def cells(tr):
    return tr.find_all(["td", "th"], recursive=False)


def gift_names_in(tag):
    seen = []
    for im in tag.find_all("img"):
        m = GIFT_IMG_RE.match(im.get("alt") or "")
        if m and norm(m.group(1)) not in seen:
            seen.append(norm(m.group(1)))
    return seen


def heading_before(table):
    h = table.find_previous(["h2", "h3", "h4"])
    return norm(h.get_text(" ")) if h else ""


def parse_gift_list(html):
    """List_of_E.G.O_Gifts -> [{en, tier, cost, keyword, category, source}]"""
    soup = BeautifulSoup(html, "html.parser")
    body = soup.find(id="mw-content-text") or soup
    out = []
    for table in body.find_all("table"):
        if table.find_parent("table"):
            continue
        rows = direct_rows(table)
        if not rows:
            continue
        head = [norm(c.get_text(" ")) for c in cells(rows[0])]
        if not head or head[0] != "Gift" or "Tier" not in head:
            continue
        heading = heading_before(table)
        category = next((c for c, word in CATEGORY_BY_HEADING if word in heading), "other")
        col = {h: i for i, h in enumerate(head)}
        src_col = next((col[h] for h in ("Event", "Theme Pack") if h in col), None)
        for tr in rows[1:]:
            cs = cells(tr)
            if len(cs) < len(head) or cs[0].get("colspan"):
                continue  # 표 중간의 소제목 줄
            names = gift_names_in(cs[0])
            en = names[0] if names else norm(cs[0].get_text(" "))
            if not en:
                continue
            tier = norm(cs[col["Tier"]].get_text(" "))
            cost = None
            if "Cost" in col:
                m = re.search(r"\d+", cs[col["Cost"]].get_text(" "))
                cost = int(m.group()) if m else None
            keyword = ""
            if "Keyword" in col:
                im = cs[col["Keyword"]].find("img")
                if im and (im.get("alt") or "").endswith(".png"):
                    keyword = im["alt"][:-4].strip().lower()
            source = norm(cs[src_col].get_text(" ")) if src_col is not None else ""
            out.append({"en": en, "tier": tier if tier in TIERS else "", "cost": cost, "keyword": keyword,
                        "category": category, "source": source})
    return out


def parse_fusions(html):
    """List_of_E.G.O_Gifts/Fusion -> [{group, result, ingredients}]. 각 줄의 마지막 기프트 칸이 결과물."""
    soup = BeautifulSoup(html, "html.parser")
    body = soup.find(id="mw-content-text") or soup
    out = []
    for table in body.find_all("table"):
        if table.find_parent("table"):
            continue
        rows = direct_rows(table)
        if not rows or [norm(c.get_text(" ")) for c in cells(rows[0])][:1] != ["Fused Gifts"]:
            continue
        group = ""
        for tr in rows[1:]:
            cs = cells(tr)
            gifts = [gift_names_in(c) for c in cs]
            if cs and not gifts[0] and norm(cs[0].get_text(" ")):
                group = norm(cs[0].get_text(" "))  # 키워드(줄 병합) 또는 소제목 줄
            idx = [i for i, g in enumerate(gifts) if g]
            if len(idx) >= 2:
                out.append({"group": group, "result": gifts[idx[-1]][0],
                            "ingredients": [gifts[i][0] for i in idx[:-1]]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", help="PR 본문에 덧붙일 마크다운 경로")
    args = ap.parse_args()

    names = build_gift_names()
    print(f"게임 텍스트: 기프트 {len(names)}개의 한국어 이름")
    rows = parse_gift_list(get(GIFT_PAGE).text)
    fusions = parse_fusions(get(FUSION_PAGE).text)
    print(f"위키 기프트 {len(rows)}줄, 합성 조합 {len(fusions)}개")
    if len(rows) < 200 or len(names) < 200:
        sys.exit("기프트 수가 너무 적습니다. 위키나 번역 저장소 구조가 바뀐 것 같아 중단합니다.")

    gifts, by_en, unnamed, new_imgs = [], {}, [], []
    for r in rows:
        g = by_en.get(r["en"])
        if g:  # 여러 표에 나오는 기프트(예: 테마 기프트이면서 저주 기프트)
            if r["category"] not in g["categories"]:
                g["categories"].append(r["category"])
            continue
        hit = names.get(key(r["en"]))
        if not hit:
            unnamed.append(r["en"])
        gid = slug(r["en"])
        if args.dry_run:
            has_img = os.path.exists(os.path.join(GIFT_IMG_DIR, gid + ".webp"))
        else:
            has_img, fresh = save_wiki_thumb(os.path.join(GIFT_IMG_DIR, gid + ".webp"), r["en"] + " Gift.png",
                                             GIFT_IMG_WIDTH, quality=85)
            if fresh:
                new_imgs.append(r["en"])
        g = {"id": gid, "name": hit[0] if hit else r["en"], "en": r["en"], "ko": bool(hit),
             "img": f"gifts/{gid}.webp" if has_img else "", "tier": r["tier"],
             "cost": r["cost"], "keyword": r["keyword"], "categories": [r["category"]],
             "source": r["source"], "desc": hit[1] if hit else ""}
        by_en[r["en"]] = g
        gifts.append(g)
    missing_in_fusion = sorted({n for f in fusions for n in [f["result"], *f["ingredients"]] if n not in by_en})

    print(f"결과: 기프트 {len(gifts)}개(한국어 이름 없음 {len(unnamed)}개, 새 그림 {len(new_imgs)}개, "
          f"그림 없음 {sum(1 for g in gifts if not g['img'])}개), 합성 조합 {len(fusions)}개")
    for n in unnamed:
        print("한국어 이름 없음(영문 표시): " + n)
    for n in missing_in_fusion:
        print("합성 조합에만 나오는 기프트: " + n)
    if args.dry_run:
        for g in gifts[:3]:
            print("  ", {k: v for k, v in g.items() if k != "desc"})
        for f in fusions[:3]:
            print("  ", f)
        return

    write_json(GIFTS_PATH, {"gifts": gifts, "fusions": fusions})
    kw_got, kw_missing = ensure_keyword_icons()
    print(f"키워드 아이콘: 새로 받음 {len(kw_got)}개, 없음 {kw_missing}")
    if args.report:
        lines = ["", "### E.G.O 기프트", f"- 기프트 {len(gifts)}개, 합성 조합 {len(fusions)}개 (`data/ego_gifts.json`)"]
        if unnamed:
            lines.append("- 한국어 이름을 몰라 영문으로 넣은 기프트(`data/name_overrides.json`의 `gifts`에 적으면 바뀜): "
                         + ", ".join(unnamed))
        if kw_got:
            lines.append("- 키워드 아이콘 새로 받음(`icons/keywords/`): " + ", ".join(kw_got))
        if kw_missing:
            lines.append("- 키워드 아이콘을 받지 못함: " + ", ".join(kw_missing))
        lines.append(f"- 출처: {GIFT_PAGE}, {FUSION_PAGE}")
        with open(args.report, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
