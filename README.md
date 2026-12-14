# Sentinel-1 查找、下载脚本

按研究区范围**搜索、查看分幅、批量下载** Sentinel-1 IW SLC 数据（数据来自 [ASF](https://search.asf.alaska.edu)）。

Search Sentinel-1 IW SLC scenes from ASF by bounding box, plot ascending/descending
footprints on an optical basemap with path/frame labels, and batch-download the selected ones.

![升降轨分幅图](images/footprints1.png)

## 功能
- 按研究区范围（西 南 东 北）和时间，搜索 Sentinel-1 IW SLC
- 按升轨 / 降轨、轨道号（path）/ 帧号（frame），汇总景数、卫星和数据量
- 绘制升降轨分幅图（`footprints.png`）
  - 光学底图：Esri World Imagery 或 EOX Sentinel-2 cloudless，一个失败会自动换另一个
  - 每个分幅框中心标注 path、frame 和景数；标签会自动避开研究区
  - 瓦片级别按范围自动选择；瓦片缓存在本地，重复出图不会重新下载
  - 按纬度逐行重采样，消除 Web 墨卡托投影带来的偏差，底图和分幅框严格对齐
- 选定轨道和帧后批量下载（使用 asf_search 官方下载接口），已存在的文件自动跳过

## 安装
```bash
conda env create -f environment.yml
conda activate s1search
```
或者装进已有的环境：
```bash
conda install -c conda-forge asf_search shapely matplotlib numpy pillow requests
```
下载数据需要免费的 NASA Earthdata 账号：<https://urs.earthdata.nasa.gov>

## 快速开始
以美国加州科科伦（Corcoran）沉降区为例：

**1. 搜索并画分幅图**
```bash
python search_s1.py --bbox -119.75 35.95 -119.45 36.20 --start 2025-07-01 --end 2025-08-05
```
![搜索结果](images/step1.png)

**2. 查看选定轨道的每一景**
```bash
python search_s1.py --bbox -119.75 35.95 -119.45 36.20 --start 2025-07-01 --end 2025-08-05 \
    --path 144 --direction DESCENDING
```
![影像列表](images/step2.png)

**3. 下载到 `RAW` 文件夹**
```bash
python search_s1.py --bbox -119.75 35.95 -119.45 36.20 --start 2025-07-01 --end 2025-08-05 \
    --path 144 --direction DESCENDING --download
```
![下载过程](images/step3.png)
![下载结果](images/raw.png)

## 参数
| 参数 | 说明 |
|---|---|
| `--bbox W S E N` | 研究区范围（经度、纬度），必填 |
| `--start` / `--end` | 时间范围 `YYYY-MM-DD`，必填 |
| `--path` | 相对轨道号 |
| `--direction` | `ASCENDING`（升轨）或 `DESCENDING`（降轨） |
| `--frame` | 帧号，可以给多个 |
| `--download` | 下载（需要同时指定 `--path` 和 `--direction`） |
| `--outdir` | 下载文件夹，默认 `RAW` |
| `--processes` | 同时下载的文件数，默认 2 |
| `--fig` | 分幅图文件名，默认 `footprints.png` |
| `--no-plot` | 不画分幅图 |
| `--no-basemap` | 不加载光学底图 |
| `--basemap-source` | 底图来源 `esri`（默认）或 `eox` |
| `--zoom` | 瓦片级别，默认按范围自动选择 |
| `--tile-cache` | 瓦片缓存文件夹，默认 `tile_cache` |

## Earthdata 账号
下载时会在终端提示输入 Earthdata 用户名和密码（输入密码时屏幕不显示）。

## 输出
| 文件 / 文件夹 | 内容 |
|---|---|
| `footprints.png` | 升降轨分幅图 |
| `RAW/` | 下载的 SLC 压缩包 |
| `tile_cache/` | 光学底图瓦片缓存，可以随时删除 |

## 注意
- **同一位置，S1A 和 S1C 的 ASF 帧号可能不一样**（例如降轨 144 的 F471 是 S1A、F472 是 S1C，几乎是同一块区域）。两颗卫星的数据都要时，把帧号都写上（`--frame 471 472`），或者只指定 `--path` 和 `--direction`
- 建议把 `--end` 往后多写一天，确保包含结束当天的影像
- 一景 IW SLC 压缩包大约 4～8 GB，下载前先确认硬盘空间；下载过程中终端没有进度显示
- 下载中断时，`RAW` 里可能留下不完整的文件，而且再次运行时会被当成已下载而跳过。中断过的话，用 `ls -lh RAW` 检查文件大小，明显偏小的删掉重新下载
- 帧号是 **ASF 定义的帧号**，和 ISCE、COMPASS 等软件用的 **burst ID 不是一回事**
- 底图瓦片来自 Esri 和 EOX，使用时请遵守各自的使用条款并注明来源；脚本会在图的右下角标注底图来源

## 数据与底图来源
- Sentinel-1 数据：Copernicus Sentinel data，由 ASF DAAC 分发
- Esri World Imagery：Esri, Maxar, Earthstar Geographics 等
- Sentinel-2 cloudless：EOX IT Services GmbH（含修改的 Copernicus Sentinel 数据）

## 作者
- **何奇峰**，中南大学
- 邮箱：csuhqf@gmail.com
- 主页：<https://csuhqf.github.io/>
- 日期：2026-12-14

本项目由作者与 Claude（Anthropic）合作完成。
