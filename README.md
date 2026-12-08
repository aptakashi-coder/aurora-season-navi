# オーロラ旅行時期ナビ（aurora-season-navi）

アラスカ・フェアバンクス周辺のオーロラ旅行を「いつ行くか」で考えるための1ページ。HP に iframe で埋め込んで使う。

- `index.html` … ページ本体。暗さ・月の計算はブラウザ内（`vendor/astronomy.browser.min.js`, Astronomy Engine 2.1.19, MIT）。
- `data/climate.json` … 月別・地点別の夜の晴天率（静的。集計方法は JSON 内に記載）。
- `data/outlook.json` … NOAA SWPC 27日予報。`.github/workflows/update.yml` が12時間ごとに `scripts/update.py` で自動更新。人の作業は不要。

## HP への埋め込み

```html
<iframe id="aurora-season" src="https://aptakashi-coder.github.io/aurora-season-navi/"
  style="width:100%;border:0;height:2400px" loading="lazy" title="オーロラ旅行時期プランナー"></iframe>
<script>
addEventListener("message", e => {
  if (e.origin === "https://aptakashi-coder.github.io" && e.data && e.data.type === "aurora-season-navi:height")
    document.getElementById("aurora-season").style.height = e.data.height + "px";
});
</script>
```

script を貼れない HP では iframe の1行だけでも動く（高さは固定値になり、枠の中でスクロールする）。
