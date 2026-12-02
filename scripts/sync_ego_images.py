#!/usr/bin/env python3
"""E.G.O 그림 수집기: egos/<id>.webp (룰렛·플래너의 가로형 E.G.O 칸에 쓰는 띠 그림)

위키(limbuscompany.wiki.gg)에는 게임의 E.G.O 현황 화면처럼 가로로 긴 그림이 따로 없어서,
각 E.G.O 문서의 원형 일러스트("<영문 이름>.png", 1024×1024)를 받아 가운데 가로 띠만 잘라 씁니다.
data/ego.json(sync_deck_data.py가 만듦)의 각 항목에 "img": "egos/<id>.webp"를 붙입니다.
이미 받은 그림은 다시 받지 않습니다.

사용법: python scripts/sync_ego_images.py [--dry-run] [--report PATH]
"""
import argparse
import io
import os
import time
import urllib.parse

from sync_deck_data import ROOT, WIKI, get, load_json, write_json
from sync_theme_packs import slug

EGO_PATH = os.path.join(ROOT, "data", "ego.json")
IMG_DIR = os.path.join(ROOT, "egos")
SRC_W = 480                  # 위키에서 받을 정사각 그림 폭
BAND = (0.07, 0.36, 0.93, 0.64)   # 잘라 낼 가로 띠(왼, 위, 오른, 아래 비율). 원형 테두리를 피해 가운데만
OUT_W = 360
FILE_FIXES = {"Ya Śunyatā Tad Rupam": "Ya Śūnyatā Tad Rūpam"}  # 데이터 표와 그림 파일 이름 철자가 다른 경우


def save_band(path, en):
    if os.path.exists(path):
        return True, False
    data = None
    # 위키 파일 이름은 료슈를 "Ryōshū"로, ':'를 '-'로 적고, 일부는 장음 부호가 붙음
    base = en.replace("Ryoshu", "Ryōshū")
    for a, b in FILE_FIXES.items():
        base = base.replace(a, b)
    for cand in dict.fromkeys([en, base, base.replace(":", "-")]):
        name = urllib.parse.quote((cand + ".png").replace(" ", "_"))
        try:
            time.sleep(0.4)
            data = get(f"{WIKI}/images/thumb/{name}/{SRC_W}px-{name}").content
            break
        except Exception as e:
            err = e
    if data is None:
        print(f"그림 받기 실패({en}): {err}")
        return False, False
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        w, h = im.size
        im = im.crop((round(w * BAND[0]), round(h * BAND[1]), round(w * BAND[2]), round(h * BAND[3])))
        im = im.resize((OUT_W, round(im.height * OUT_W / im.width)), Image.LANCZOS)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        im.save(path, "WEBP", quality=82, method=6)
        return True, True
    except Exception as e:
        print(f"그림 받기 실패({en}): {e}")
        return False, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", help="PR 본문에 덧붙일 마크다운 경로")
    args = ap.parse_args()

    egos = load_json(EGO_PATH, {})
    total, fresh, missing = 0, [], []
    for sid, items in egos.items():
        for it in items:
            if not it.get("en"):
                continue
            total += 1
            pid = slug(it["en"])
            path = os.path.join(IMG_DIR, pid + ".webp")
            if args.dry_run:
                ok, new = os.path.exists(path), False
            else:
                ok, new = save_band(path, it["en"])
            if new:
                fresh.append(it["en"])
            if ok:
                it["img"] = f"egos/{pid}.webp"
            else:
                it.pop("img", None)
                missing.append(it["en"])
    print(f"E.G.O 그림: {total}개 중 {total - len(missing)}개 있음(새로 받음 {len(fresh)}, 없음 {len(missing)})")
    if args.dry_run:
        return
    write_json(EGO_PATH, egos)
    if args.report:
        lines = ["", "### E.G.O 그림", f"- {total - len(missing)} / {total}개 (`egos/`, 위키 일러스트의 가운데 가로 띠)"]
        if fresh:
            lines.append(f"- 새로 받음 {len(fresh)}개")
        if missing:
            lines.append("- 위키에서 그림을 찾지 못함: " + ", ".join(missing))
        with open(args.report, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
