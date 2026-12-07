import json, re, requests
u = "https://store.steampowered.com/events/ajaxgetadjacentpartnerevents/"
p = {"clan_accountid": 43587230, "appid": 1973530, "count_before": 0, "count_after": 8, "lang_list": "4_0"}
r = requests.get(u, params=p, headers={"User-Agent": "MirrorRouletteSync/1.0"}, timeout=60)
print("status", r.status_code)
d = r.json()
for ev in d.get("events", [])[:8]:
    name = ev.get("event_name", "")
    if "Identity" not in name and "인격" not in name:
        print("-", name); continue
    ab = ev.get("announcement_body", {})
    print("== ", name, "| headline:", ab.get("headline"), "| lang:", ab.get("language"))
    jd = json.loads(ev.get("jsondata") or "{}")
    print("   localized languages:", [i for i, v in enumerate(jd.get("localized_title_image", []) or []) if v][:20], "| subtitle langs:", [i for i, v in enumerate(jd.get("localized_subtitle", []) or []) if v][:20])
    body = ab.get("body", "")
    print("   body:", re.sub(r"\s+", " ", body)[:800])
