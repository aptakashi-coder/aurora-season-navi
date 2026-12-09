"""ERA5（Copernicus Climate Data Store）から夜間の低層・中層・上層雲量を取得し、
月別・地点別の「夜が晴れている割合」を data/climate.json に書き出す（一度だけ実行する集計）。

必要なもの：GitHub リポジトリの Secret「CDSAPI_KEY」（ecmwf-datastores-client で利用）（CDS のプロフィール画面の API Token）。
ERA5 は Copernicus のライセンス（商用利用可・出典表示）で利用。
"""
import json, os, pathlib, sys, datetime
import numpy as np
import xarray as xr


ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "era5_raw"
RAW.mkdir(exist_ok=True)
Y0, Y1 = 1995, 2024
SITES = {  # 地点（ERA5 0.25° 格子の最寄り点を使う）
    "fbk": (64.84, -147.72),
    "nen": (64.56, -149.09),
    "hly": (63.80, -148.95),
    "anc": (61.17, -149.99),
}
AREA = [65.25, -150.5, 60.75, -147.0]  # N, W, S, E
HOURS = [f"{h:02d}:00" for h in range(6, 13)]  # UTC 06–12 = アラスカ 21〜翌4時台（夏時間も含めて22–3時を覆う）


def ak_offset(ts):  # 米国夏時間ルール
    y = ts.year
    mar1 = datetime.date(y, 3, 1).weekday()  # Mon=0
    second_sun = 1 + (6 - mar1) % 7 + 7
    nov1 = datetime.date(y, 11, 1).weekday()
    first_sun = 1 + (6 - nov1) % 7
    v = ts.month * 100 + ts.day
    return -8 if (300 + second_sun) <= v < (1100 + first_sun) else -9


YEARS_DIR = ROOT / "data" / "era5_years"


def aggregate_year(f):
    ds = xr.open_dataset(f)
    tname = "valid_time" if "valid_time" in ds.coords else "time"
    res = {}
    for k, (lat, lon) in SITES.items():
        p = ds.sel(latitude=lat, longitude=lon, method="nearest")
        low, mid, high = (p[v].values * 100 for v in ("lcc", "mcc", "hcc"))
        eff = np.minimum(100, low * 1.0 + mid * 0.7 + high * 0.3)
        times = [datetime.datetime.fromtimestamp(int(t.astype("datetime64[s]").astype(int)), datetime.timezone.utc).replace(tzinfo=None) for t in p[tname].values]
        nights = {}
        for t, e in zip(times, eff):
            if np.isnan(e):
                continue
            lt = t + datetime.timedelta(hours=ak_offset(t - datetime.timedelta(hours=9)))
            h = lt.hour
            if not (h >= 22 or h < 3):
                continue
            nd = (lt - datetime.timedelta(days=1)).date() if h < 3 else lt.date()
            n = nights.setdefault(nd, [0, 0]); n[0] += 1; n[1] += int(e <= 30)
        agg = {m: [0, 0, 0, 0] for m in range(1, 13)}  # hours, clear hours, nights, nights>=2 clear
        for nd, (n, cl) in nights.items():
            if n < 3:
                continue
            a = agg[nd.month]; a[0] += n; a[1] += cl; a[2] += 1; a[3] += int(cl >= 2)
        res[k] = {str(m): agg[m] for m in range(1, 13)}
    ds.close()
    return res


def build_climate():
    files = sorted(YEARS_DIR.glob("*.json"))
    years = [int(f.stem) for f in files]
    if len(years) < (Y1 - Y0 + 1):
        print(f"{len(years)}/{Y1 - Y0 + 1} 年分そろった。まだ climate.json は作らない")
        return False
    tot = {k: {m: [0, 0, 0, 0] for m in range(1, 13)} for k in SITES}
    for f in files:
        d = json.loads(f.read_text())
        for k in SITES:
            for m in range(1, 13):
                for i in range(4):
                    tot[k][m][i] += d[k][str(m)][i]
    site_pct = {k: [round(100 * tot[k][m][1] / tot[k][m][0]) for m in range(1, 13)] for k in SITES}
    site_nights = {k: [round(100 * tot[k][m][3] / tot[k][m][2]) for m in range(1, 13)] for k in SITES}
    clim = {
        "status": "final",
        "source": f"ERA5 再解析（ECMWF / Copernicus Climate Change Service）{Y0}–{Y1}年の毎時の低層・中層・上層雲量。Contains modified Copernicus Climate Change Service information {datetime.date.today().year}.",
        "method": "各地点に最も近い 0.25° 格子点で、夜（アラスカ時間 22時〜翌3時）の毎時の実効雲量 = min(100, 低層×1.0 + 中層×0.7 + 上層×0.3) を求め、30%以下だった時間の割合を月別に集計。",
        "caveat": "<b>注意</b>　ERA5 は観測を取り込んだ数値モデルの再現データで、約30km四方の平均です。真冬の内陸で地表付近にできる氷霧や薄い低い雲は再現しにくいことが知られています。数字は「その時期の傾向」としてご覧ください。",
        "period": f"{Y0}-{Y1}",
        "sites": site_pct,
        "nights_with_2h_clear": site_nights,
        "built": datetime.date.today().isoformat(),
    }
    (ROOT / "data" / "climate.json").write_text(json.dumps(clim, ensure_ascii=False, indent=1))
    print(json.dumps(site_pct))
    return True


JOBS = ROOT / "data" / "era5_jobs.json"
COLLECTION = "reanalysis-era5-single-levels"


def request_for(year):
    return {
        "product_type": ["reanalysis"],
        "variable": ["low_cloud_cover", "medium_cloud_cover", "high_cloud_cover"],
        "year": [str(year)],
        "month": [f"{m:02d}" for m in range(1, 13)],
        "day": [f"{d:02d}" for d in range(1, 32)],
        "time": HOURS,
        "area": AREA,
        "data_format": "netcdf",
        "download_format": "unarchived",
    }


def git_save(msg):
    import subprocess
    if os.environ.get("COMMIT_EACH") != "1":
        return
    subprocess.run(f"git add data/era5_years data/era5_jobs.json && (git diff --cached --quiet || (git commit -q -m '{msg}' && git pull -q --rebase && git push -q))", shell=True, cwd=ROOT)


def main():
    """CDS は順番待ちが数時間〜十数時間かかることがあるため、
    1) 年ごとのリクエストを先に全部出して受付番号を data/era5_jobs.json に保存し、
    2) 実行のたびに受付番号の状態を見て、できた年から取得・集計して保存する。
    実行が時間切れで終わっても、受付番号が残っているので出し直しにはならない。"""
    import time
    from ecmwf.datastores import Client
    YEARS_DIR.mkdir(parents=True, exist_ok=True)
    cj = ROOT / "data" / "climate.json"
    if cj.exists() and json.loads(cj.read_text()).get("status") == "final":
        print("集計済み。何もしない"); return 0
    key = os.environ.get("CDSAPI_KEY", "").strip()
    if not key:
        print("CDSAPI_KEY が設定されていません"); return 1
    client = Client(url="https://cds.climate.copernicus.eu/api", key=key)
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else {}
    todo = [y for y in range(Y0, Y1 + 1) if not (YEARS_DIR / f"{y}.json").exists()]
    # すでに CDS 側にある自分のリクエスト（以前の実行で出したもの）を引き継ぐ
    try:
        for st in ("accepted", "running", "successful"):
            for rid in client.get_jobs(limit=100, status=st).request_ids:
                try:
                    r = client.get_remote(rid); rq = r.request
                    if r.collection_id == COLLECTION and len(rq.get("year", [])) == 1 and set(rq.get("variable", [])) == {"low_cloud_cover", "medium_cloud_cover", "high_cloud_cover"}:
                        y = rq["year"][0]
                        if int(y) in todo and y not in jobs:
                            jobs[y] = rid
                except Exception as e:
                    print("skip job", rid, e)
    except Exception as e:
        print("get_jobs failed:", e)
    MAXQ = int(os.environ.get("MAX_OUTSTANDING", "4"))  # CDS は1人あたりの同時受付数に上限があるため少しずつ出す

    def topup(states):
        """受付中・処理中が MAXQ 件未満なら、まだ出していない年（または却下された年）を出す。"""
        active = [y for y, st in states.items() if st in ("accepted", "running")]
        for y in [y for y in range(Y0, Y1 + 1) if not (YEARS_DIR / f"{y}.json").exists()]:
            if len(active) >= MAXQ:
                break
            if states.get(y) in ("accepted", "running", "successful"):
                continue
            try:
                jobs[str(y)] = client.submit(COLLECTION, request_for(y)).request_id
                active.append(y); states[y] = "accepted"
                print("submitted", y, flush=True)
            except Exception as e:
                print("submit failed", y, e, flush=True)
                break
        JOBS.write_text(json.dumps(jobs, indent=1, sort_keys=True))
        git_save("ERA5 リクエストの受付番号を保存")
    budget = float(os.environ.get("TIME_BUDGET_MIN", "40")) * 60
    t0 = time.time()
    printed = set()
    while time.time() - t0 < budget:
        todo = [y for y in range(Y0, Y1 + 1) if not (YEARS_DIR / f"{y}.json").exists()]
        if not todo:
            break
        states = {}
        for y in todo:
            rid = jobs.get(str(y))
            if not rid:
                states[y] = "none"; continue
            try:
                r = client.get_remote(rid); stt = r.status
            except Exception as e:
                stt = "error"; print("status error", y, e, flush=True)
            states[y] = stt
            if stt == "successful":
                f = RAW / f"era5_{y}.nc"
                r.download(str(f))
                (YEARS_DIR / f"{y}.json").write_text(json.dumps(aggregate_year(f)))
                f.unlink(missing_ok=True)
                print("done", y, flush=True)
                git_save(f"ERA5 {y}年を集計")
            elif stt in ("failed", "rejected"):
                if y not in printed:
                    printed.add(y)
                    try:
                        r.get_results()
                    except Exception as e:
                        print("rejected/failed", y, str(e)[:1500], flush=True)
        topup(states)
        summary = {}
        for v in states.values():
            summary[v] = summary.get(v, 0) + 1
        print(time.strftime("%H:%M"), summary, flush=True)
        time.sleep(120)
    build_climate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
