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


def aggregate_file(f):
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
        for nd, (n, cl) in nights.items():
            if n < 3:
                continue
            yr = res.setdefault(nd.year, {kk: {str(m): [0, 0, 0, 0] for m in range(1, 13)} for kk in SITES})
            a = yr[k][str(nd.month)]; a[0] += n; a[1] += cl; a[2] += 1; a[3] += int(cl >= 2)  # 時間, 晴れ時間, 夜数, 2時間以上晴れた夜
    ds.close()
    return res  # {年: {地点: {月: [...]}}}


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


def request_for(years):
    return {
        "product_type": ["reanalysis"],
        "variable": ["low_cloud_cover", "medium_cloud_cover", "high_cloud_cover"],
        "year": [str(y) for y in years],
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
    """CDS（Copernicus）は「1データセットにつき同時に3件まで」しか受け付けず、順番待ちが数時間〜十数時間かかる。
    そこで最大5年分を1件にまとめて頼み、受付番号を data/era5_jobs.json に保存しておき、
    実行のたびに状態を確認して、できたものから取得・年別に集計して data/era5_years/ に保存する。"""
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
    MAXQ, CHUNK = 3, int(os.environ.get("YEARS_PER_REQUEST", "5"))
    jobs = json.loads(JOBS.read_text()) if JOBS.exists() else {}  # {"1998-2002": 受付番号}

    def years_of(k):
        a, _, b = k.partition("-")
        return list(range(int(a), int(b or a) + 1))

    def missing():
        return [y for y in range(Y0, Y1 + 1) if not (YEARS_DIR / f"{y}.json").exists()]

    budget = float(os.environ.get("TIME_BUDGET_MIN", "40")) * 60
    t0 = time.time()
    while True:
        miss = missing()
        if not miss:
            break
        states = {}
        for k, rid in list(jobs.items()):
            ys = [y for y in years_of(k) if y in miss]
            if not ys:
                jobs.pop(k); continue
            try:
                r = client.get_remote(rid); st = r.status
            except Exception as e:
                print("status error", k, e, flush=True); st = "error"
            states[k] = st
            if st == "successful":
                f = RAW / f"era5_{k}.nc"
                r.download(str(f))
                for y, res in aggregate_file(f).items():
                    if y in ys:
                        (YEARS_DIR / f"{y}.json").write_text(json.dumps(res))
                        print("done", y, flush=True)
                f.unlink(missing_ok=True)
                jobs.pop(k)
                git_save(f"ERA5 {k} を集計")
            elif st in ("failed", "rejected", "error", "dismissed", "deleted"):
                try:
                    r.get_results()
                except Exception as e:
                    print("drop", k, str(e).splitlines()[-1][:300], flush=True)
                jobs.pop(k)
        # 空いている枠に、まだ頼んでいない年をまとめて頼む
        pending_years = {y for k in jobs for y in years_of(k)}
        free = [y for y in missing() if y not in pending_years]
        active = sum(1 for k in jobs if states.get(k, "accepted") in ("accepted", "running"))
        while free and active < MAXQ:
            chunk = [free[0]]
            while len(chunk) < CHUNK and len(free) > len(chunk) and free[len(chunk)] == chunk[-1] + 1:
                chunk.append(free[len(chunk)])
            k = f"{chunk[0]}-{chunk[-1]}" if len(chunk) > 1 else str(chunk[0])
            try:
                jobs[k] = client.submit(COLLECTION, request_for(chunk)).request_id
                print("submitted", k, flush=True)
            except Exception as e:
                print("submit failed", k, " / ".join(str(e).splitlines())[:800], flush=True)
                if len(chunk) > 1 and ("403" in str(e) or "400" in str(e)):
                    CHUNK = max(1, len(chunk) // 2)  # 大きすぎると断られるので小さくして出し直す
                    print("chunk ->", CHUNK, flush=True)
                    continue
                break
            free = free[len(chunk):]; active += 1
        JOBS.write_text(json.dumps(jobs, indent=1, sort_keys=True))
        git_save("ERA5 リクエストの受付番号を保存")
        print(time.strftime("%H:%M"), "残り", len(missing()), "年", states, flush=True)
        if time.time() - t0 > budget:
            break
        time.sleep(120)
    build_climate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
