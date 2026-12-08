"""NOAA SWPC の 27日予報（27-day Space Weather Outlook）を取得して data/outlook.json に保存する。
GitHub Actions から12時間ごとに実行。失敗したときは前回のファイルをそのまま残す。"""
import json, re, sys, urllib.request, datetime, pathlib

URL = "https://services.swpc.noaa.gov/text/27-day-outlook.txt"
OUT = pathlib.Path(__file__).resolve().parent.parent / "data" / "outlook.json"
MON = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def parse(text):
    issued = None
    m = re.search(r":Issued:\s*(\d{4}) (\w{3}) (\d{1,2}) (\d{2})(\d{2}) UTC", text)
    if m:
        issued = datetime.datetime(int(m[1]), MON[m[2]], int(m[3]), int(m[4]), int(m[5])).strftime("%Y-%m-%dT%H:%MZ")
    rows = []
    for line in text.splitlines():
        m = re.match(r"^(\d{4}) (\w{3}) (\d{1,2})\s+(\d+)\s+(\d+)\s+(\d+)\s*$", line.strip())
        if not m or m[2] not in MON:
            continue
        f107, ap, kp = int(m[4]), int(m[5]), int(m[6])
        if not (50 <= f107 <= 400 and 0 <= ap <= 400 and 0 <= kp <= 9):
            continue  # 欠測・異常値は捨てる
        rows.append({"date": f"{int(m[1]):04d}-{MON[m[2]]:02d}-{int(m[3]):02d}", "f107": f107, "ap": ap, "kp": kp})
    return issued, rows


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": "aurora-season-navi (GitHub Actions)"})
    try:
        text = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    except Exception as e:  # 取れなければ前回のまま
        print("fetch failed:", e)
        return 0
    issued, rows = parse(text)
    if len(rows) < 20 or not issued:
        print("unexpected format; keep previous file. rows=", len(rows))
        return 0
    data = {"source": URL, "issued": issued, "rows": rows}
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    if old.get("issued") == issued and old.get("rows") == rows:
        print("no change")
        return 0
    data["fetched"] = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ")
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    print("updated", issued, len(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
