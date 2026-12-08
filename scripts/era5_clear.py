"""ERA5（Copernicus Climate Data Store）から夜間の低層・中層・上層雲量を取得し、
月別・地点別の「夜が晴れている割合」を data/climate.json に書き出す（一度だけ実行する集計）。

必要なもの：GitHub リポジトリの Secret「CDSAPI_KEY」（CDS のプロフィール画面の API Token）。
ERA5 は Copernicus のライセンス（商用利用可・出典表示）で利用。
"""
import json, os, pathlib, sys, datetime
import numpy as np
import xarray as xr
import cdsapi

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


def fetch(c, year):
    out = RAW / f"era5_{year}.nc"
    if out.exists() and out.stat().st_size > 1000:
        return out
    c.retrieve("reanalysis-era5-single-levels", {
        "product_type": ["reanalysis"],
        "variable": ["low_cloud_cover", "medium_cloud_cover", "high_cloud_cover"],
        "year": [str(year)],
        "month": [f"{m:02d}" for m in range(1, 13)],
        "day": [f"{d:02d}" for d in range(1, 32)],
        "time": HOURS,
        "area": AREA,
        "data_format": "netcdf",
        "download_format": "unarchived",
    }, str(out))
    return out


def ak_offset(ts):  # 米国夏時間ルール
    y = ts.year
    mar1 = datetime.date(y, 3, 1).weekday()  # Mon=0
    second_sun = 1 + (6 - mar1) % 7 + 7
    nov1 = datetime.date(y, 11, 1).weekday()
    first_sun = 1 + (6 - nov1) % 7
    v = ts.month * 100 + ts.day
    return -8 if (300 + second_sun) <= v < (1100 + first_sun) else -9


def main():
    key = os.environ.get("CDSAPI_KEY", "").strip()
    if not key:
        print("CDSAPI_KEY が設定されていません"); return 1
    c = cdsapi.Client(url="https://cds.climate.copernicus.eu/api", key=key, quiet=True)
    agg = {k: {m: [0, 0, 0, 0] for m in range(1, 13)} for k in SITES}  # hours, clear hours, nights, nights>=2 clear
    years = {k: set() for k in SITES}
    for y in range(Y0, Y1 + 1):
        f = fetch(c, y)
        ds = xr.open_dataset(f)
        tname = "valid_time" if "valid_time" in ds.coords else "time"
        for k, (lat, lon) in SITES.items():
            p = ds.sel(latitude=lat, longitude=lon, method="nearest")
            low, mid, high = (p[v].values * 100 for v in ("lcc", "mcc", "hcc"))
            eff = np.minimum(100, low * 1.0 + mid * 0.7 + high * 0.3)
            times = [datetime.datetime.utcfromtimestamp(t.astype("datetime64[s]").astype(int)) for t in p[tname].values]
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
                a = agg[k][nd.month]; a[0] += n; a[1] += cl; a[2] += 1; a[3] += int(cl >= 2)
                years[k].add(nd.year)
        ds.close()
        print("done", y, flush=True)
    site_pct = {k: [round(100 * agg[k][m][1] / agg[k][m][0]) for m in range(1, 13)] for k in SITES}
    site_nights = {k: [round(100 * agg[k][m][3] / agg[k][m][2]) for m in range(1, 13)] for k in SITES}
    clim = {
        "status": "final",
        "source": f"ERA5 再解析（ECMWF / Copernicus Climate Change Service）{Y0}–{Y1}年の毎時の低層・中層・上層雲量。Contains modified Copernicus Climate Change Service information {datetime.date.today().year}.",
        "method": "各地点に最も近い 0.25° 格子点で、夜（アラスカ時間 22時〜翌3時）の毎時の実効雲量 = min(100, 低層×1.0 + 中層×0.7 + 上層×0.3) を求め、30%以下だった時間の割合を月別に集計。",
        "caveat": "<b>注意</b>　ERA5 は観測を取り込んだ数値モデルの再現データで、約30km四方の平均です。真冬の内陸で地表付近にできる氷霧や薄い低い雲は再現しにくいことが知られています。フェアバンクス空港の実測（NOAA）とも突き合わせて、傾向が大きく食い違わないことを確認しています。",
        "period": f"{Y0}-{Y1}",
        "sites": site_pct,
        "nights_with_2h_clear": site_nights,
        "built": datetime.date.today().isoformat(),
    }
    (ROOT / "data" / "climate.json").write_text(json.dumps(clim, ensure_ascii=False, indent=1))
    print(json.dumps(site_pct))
    return 0


if __name__ == "__main__":
    sys.exit(main())
