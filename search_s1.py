"""
搜索 / 绘图 / 下载 Sentinel-1 IW SLC（ASF）

用法：
  # 1) 搜索：按轨道和帧汇总，并画出升轨、降轨的分幅图（footprints.png）
  python search_s1.py --bbox -119.75 35.95 -119.45 36.20 --start 2025-07-01 --end 2025-08-05

  # 2) 只看某条轨道（可再加 --frame 只看某几帧），列出每一景
  python search_s1.py --bbox ... --start ... --end ... --path 144 --direction DESCENDING --frame 110

  # 3) 下载到 RAW（会提示输入 Earthdata 账号，密码只在本机输入）
  python search_s1.py --bbox ... --start ... --end ... --path 144 --direction DESCENDING \
      --frame 110 --download --outdir RAW

依赖：conda install -c conda-forge asf_search shapely matplotlib pillow requests
"""

import argparse
import getpass
import math
import os
import time
from collections import defaultdict
from pathlib import Path

import asf_search as asf
import numpy as np
import requests
from PIL import Image

DIR_CN = {"ASCENDING": "升轨", "DESCENDING": "降轨"}

# ----------------------------- 光学底图（XYZ 瓦片） -----------------------------
TILE_SOURCES = {
    "esri": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    "eox": "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2023_3857/default/g/{z}/{y}/{x}.jpg",
}
TILE_NAMES = {"esri": "Esri World Imagery", "eox": "Sentinel-2 cloudless 2023 (EOX)"}


def deg2tile(lat, lon, z):
    """经纬度 -> 瓦片坐标（带小数，Web 墨卡托）"""
    n = 2**z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def auto_zoom(la0, la1, lo0, lo1, max_tiles=8):
    """选一个瓦片级别，让长边大约不超过 max_tiles 个瓦片"""
    for z in range(15, 2, -1):
        x0, y0 = deg2tile(la1, lo0, z)
        x1, y1 = deg2tile(la0, lo1, z)
        if max(x1 - x0, y1 - y0) <= max_tiles:
            return z
    return 3


def get_tile(src, z, x, y, cache, sess):
    path = os.path.join(cache, src, f"{z}_{x}_{y}.jpg")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return Image.open(path).convert("RGB")
    url = TILE_SOURCES[src].format(z=z, x=x, y=y)
    for attempt in range(3):
        try:
            r = sess.get(url, timeout=20)
            if r.status_code == 200 and r.content[:2] in (b"\xff\xd8", b"\x89P"):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(r.content)
                return Image.open(path).convert("RGB")
        except requests.RequestException:
            pass
        time.sleep(1 + attempt)
    return None


def imagery(src, la0, la1, lo0, lo1, z, cache, sess, tile_fn=None):
    """下载并拼接瓦片，裁到范围内，再按纬度逐行重采样成"经纬度线性"的图像"""
    tile_fn = tile_fn or get_tile
    x0, y0 = deg2tile(la1, lo0, z)  # 左上
    x1, y1 = deg2tile(la0, lo1, z)  # 右下
    tx = range(int(x0), int(x1) + 1)
    ty = range(int(y0), int(y1) + 1)
    mos = Image.new("RGB", (256 * len(tx), 256 * len(ty)), (230, 230, 230))
    got = 0
    for i, X in enumerate(tx):
        for j, Y in enumerate(ty):
            t = tile_fn(src, z, X, Y, cache, sess)
            if t is not None:
                mos.paste(t.resize((256, 256)), (256 * i, 256 * j))
                got += 1
    if got == 0:
        return None
    arr = np.asarray(mos)
    # 列：经度和瓦片 x 是线性关系，直接裁剪
    c0 = int(round((x0 - tx[0]) * 256))
    c1 = int(round((x1 - tx[0]) * 256))
    arr = arr[:, c0:c1]
    # 行：墨卡托 y 和纬度不是线性关系，按目标纬度逐行取对应的墨卡托行
    nrow = max(2, int(round((y1 - y0) * 256)))
    lats = np.linspace(la1, la0, nrow)  # 从北到南
    ys = np.array([deg2tile(la, lo0, z)[1] for la in lats])
    rows = np.clip(((ys - ty[0]) * 256).astype(int), 0, arr.shape[0] - 1)
    return arr[rows]


def add_basemap(ax, extent, source="esri", zoom=None, cache="tile_cache"):
    """在 ax 上按经纬度范围画光学底图；失败时依次尝试其他源，全部失败就跳过"""
    lo0, lo1, la0, la1 = extent
    z = zoom or auto_zoom(la0, la1, lo0, lo1)
    sess = requests.Session()
    sess.headers["User-Agent"] = "Mozilla/5.0 (s1-footprint script)"
    for src in [source] + [s for s in TILE_SOURCES if s != source]:
        img = imagery(src, la0, la1, lo0, lo1, z, cache, sess)
        if img is not None:
            ax.imshow(
                img,
                extent=[lo0, lo1, la0, la1],
                origin="upper",
                interpolation="bilinear",
                zorder=1,
            )
            ax.text(
                0.99,
                0.01,
                f"底图：{TILE_NAMES[src]}（z={z}）",
                transform=ax.transAxes,
                ha="right",
                va="bottom",
                fontsize=7,
                color="white",
                zorder=6,
                bbox=dict(facecolor="black", alpha=0.4, edgecolor="none", pad=1),
            )
            return src
    print("（光学底图下载失败，只画框）")
    return None


def search(a):
    w, s, e, n = a.bbox
    wkt = f"POLYGON(({w} {s},{e} {s},{e} {n},{w} {n},{w} {s}))"
    opts = dict(
        dataset=asf.constants.DATASET.SENTINEL1,
        processingLevel=asf.constants.PRODUCT_TYPE.SLC,
        beamMode=asf.constants.BEAMMODE.IW,
        intersectsWith=wkt,
        start=a.start,
        end=a.end,
    )
    if a.path:
        opts["relativeOrbit"] = a.path
    if a.direction:
        opts["flightDirection"] = a.direction
    if a.frame:
        opts["frame"] = a.frame
    return asf.search(**opts)


def group(results):
    """{方向: {(轨道号, 帧号): [影像, ...]}}"""
    g = defaultdict(lambda: defaultdict(list))
    for r in results:
        pr = r.properties
        g[pr.get("flightDirection")][
            (pr.get("pathNumber"), pr.get("frameNumber"))
        ].append(r)
    for d in g:
        for k in g[d]:
            g[d][k].sort(key=lambda r: r.properties["startTime"])
    return g


def print_summary(g, show_scenes):
    for d in ("ASCENDING", "DESCENDING"):
        if d not in g:
            continue
        print(f"===== {DIR_CN[d]} {d} =====")
        for (path, frame), items in sorted(g[d].items()):
            sats = sorted(
                {
                    r.properties.get("platform", "?").replace("Sentinel-", "S")
                    for r in items
                }
            )
            gb = sum((r.properties.get("bytes") or 0) for r in items) / 1e9
            print(
                f"  轨道 P{path:<3}  帧 F{frame:<4}  {len(items):>3} 景  "
                f"卫星 {','.join(sats):<8}  约 {gb:.0f} GB"
            )
            if show_scenes:
                for r in items:
                    pr = r.properties
                    print(
                        f"      {pr['startTime'][:10]}  {pr.get('platform', '')}  {pr['sceneName']}"
                    )
        print()


def label_point(geom, aoi, span):
    """标签位置：默认在框的中心；如果会挡住研究区，就挪到框内离中心最近、不挡研究区的位置"""
    from shapely.geometry import Point, box

    lw, lh = 0.08 * span, 0.12 * span  # 标签大概占的范围（度）
    c = geom.centroid

    def clear(pt):
        return not box(
            pt.x - lw / 2, pt.y - lh / 2, pt.x + lw / 2, pt.y + lh / 2
        ).intersects(aoi)

    if clear(c):
        return c
    minx, miny, maxx, maxy = geom.bounds
    best, best_d = c, None
    for x in np.linspace(minx, maxx, 40):
        for y in np.linspace(miny, maxy, 40):
            pt = Point(x, y)
            if geom.contains(pt) and clear(pt):
                dd = pt.distance(c)
                if best_d is None or dd < best_d:
                    best, best_d = pt, dd
    return best


def plot_footprints(
    g, bbox, out_png, basemap=True, source="esri", zoom=None, cache="tile_cache"
):
    import matplotlib.pyplot as plt
    from shapely.geometry import box, shape

    plt.rcParams["font.sans-serif"] = [
        "PingFang SC",
        "Arial Unicode MS",
        "Heiti SC",
        "Noto Sans CJK SC",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False

    dirs = [d for d in ("ASCENDING", "DESCENDING") if d in g]
    if not dirs:
        return
    fig, axes = plt.subplots(1, len(dirs), figsize=(8 * len(dirs), 8), squeeze=False)
    aoi = box(*bbox)
    cmap = plt.get_cmap("tab10")

    for ax, d in zip(axes[0], dirs):
        frames = g[d]
        color = {
            k: cmap(i % 10) for i, k in enumerate(sorted(frames))
        }  # 每个轨道-帧一个颜色
        # 同一帧不同日期的范围几乎一样，取第一景的范围代表这一帧
        geoms = {k: shape(items[0].geometry) for k, items in frames.items()}

        b = np.array([aoi.bounds] + [gm.bounds for gm in geoms.values()])
        x0, y0, x1, y1 = b[:, 0].min(), b[:, 1].min(), b[:, 2].max(), b[:, 3].max()
        span = max(x1 - x0, y1 - y0)
        pad = 0.05 * span

        for (path, frame), items in sorted(frames.items()):
            geom = geoms[(path, frame)]
            col = color[(path, frame)]
            polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
            for poly in polys:
                x, y = poly.exterior.xy
                ax.fill(x, y, facecolor=col, alpha=0.15, edgecolor="none", zorder=2)
                ax.plot(x, y, color=col, linewidth=2, zorder=3)
            c = label_point(geom, aoi, span)
            ax.text(
                c.x,
                c.y,
                f"P{path}\nF{frame}\n{len(items)} 景",
                ha="center",
                va="center",
                fontsize=10,
                color="white",
                zorder=4,
                bbox=dict(
                    facecolor=col, alpha=0.8, boxstyle="round,pad=0.3", edgecolor="none"
                ),
            )

        ax.plot(*aoi.exterior.xy, color="red", linewidth=2.5, label="研究区", zorder=5)
        ax.set_xlim(x0 - pad, x1 + pad)
        ax.set_ylim(y0 - pad, y1 + pad)
        ax.set_aspect(1 / np.cos(np.deg2rad((y0 + y1) / 2)))  # 经纬度等比例

        if basemap:
            add_basemap(
                ax,
                [x0 - pad, x1 + pad, y0 - pad, y1 + pad],
                source=source,
                zoom=zoom,
                cache=cache,
            )

        ax.set_title(f"{DIR_CN[d]} {d}：{len(frames)} 个轨道-帧组合", fontsize=13)
        ax.set_xlabel("经度")
        ax.set_ylabel("纬度")
        ax.legend(loc="upper right")

    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    print(f"分幅图已保存：{out_png}")
    plt.show()


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--bbox",
        type=float,
        nargs=4,
        required=True,
        metavar=("W", "S", "E", "N"),
        help="研究区经纬度范围",
    )
    p.add_argument("--start", required=True, help="开始日期 YYYY-MM-DD")
    p.add_argument("--end", required=True, help="结束日期 YYYY-MM-DD")
    p.add_argument("--path", type=int, help="相对轨道号")
    p.add_argument("--direction", choices=["ASCENDING", "DESCENDING"])
    p.add_argument("--frame", type=int, nargs="+", help="帧号，可以给多个")
    p.add_argument("--no-plot", action="store_true", help="不画分幅图")
    p.add_argument("--no-basemap", action="store_true", help="不加载光学底图")
    p.add_argument(
        "--basemap-source",
        default="esri",
        choices=list(TILE_SOURCES),
        help="光学底图来源（失败时自动换另一个）",
    )
    p.add_argument("--zoom", type=int, default=None, help="瓦片级别，默认按范围自动选")
    p.add_argument("--tile-cache", default="tile_cache", help="瓦片缓存文件夹")
    p.add_argument("--fig", default="footprints.png", help="分幅图文件名")
    p.add_argument("--download", action="store_true")
    p.add_argument("--outdir", default="RAW")
    p.add_argument("--processes", type=int, default=2, help="同时下载几个文件")
    a = p.parse_args()

    results = search(a)
    print(f"找到 {len(results)} 景 IW SLC\n")
    if not results:
        return
    g = group(results)
    n_combo = sum(len(v) for v in g.values())
    print_summary(g, show_scenes=bool(a.path) or n_combo == 1)

    if not a.no_plot and not a.download:
        plot_footprints(
            g,
            a.bbox,
            a.fig,
            basemap=not a.no_basemap,
            source=a.basemap_source,
            zoom=a.zoom,
            cache=a.tile_cache,
        )

    if not a.download:
        print(
            "（只搜索，未下载。选定 --path、--direction（以及 --frame）后加 --download 下载）"
        )
        return
    if not (a.path and a.direction):
        raise SystemExit(
            "下载前请用 --path 和 --direction 指定一条轨道（建议再用 --frame 指定帧）"
        )
    if n_combo > 1:
        print(
            "注意：当前条件下有多个轨道-帧组合，会全部下载。只要其中一帧请加 --frame。"
        )

    outdir = Path(a.outdir).expanduser()
    outdir.mkdir(parents=True, exist_ok=True)
    print("\n请输入 NASA Earthdata 账号（密码只在你本机终端输入，不会显示）")
    session = asf.ASFSession().auth_with_creds(
        input("用户名: "), getpass.getpass("密码: ")
    )
    print(f"下载 {len(results)} 个文件到 {outdir} …（已存在的文件会跳过）")
    results.download(path=str(outdir), session=session, processes=a.processes)
    print("完成。")


if __name__ == "__main__":
    main()
