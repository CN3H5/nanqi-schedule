# 离线天气地点数据

应用查询随附的 `geodata.sqlite3`。输入采用 WGS84 十进制度，保留六位小数。SQLite R-tree 筛选覆盖坐标的范围，再逐个判断多边形内部和边界。多部分行政区保留离岛和飞地，各多边形保留内部空洞。相同层级的区划边界重合时，显示覆盖该坐标的区划名称。

中国数据优先返回区县，其次返回地市和省级区划。全球数据采用 Terrae 的连续地表分区。各地区的区划层级及海岸线精度取决于随附地图。坐标落在全部地图范围之外时，界面显示未找到地点。

| 构建输入 | 地图来源 |
| --- | --- |
| `china_county.geojson`、`china_city.geojson`、`china_province.geojson` | [GeoCode 中国行政区划快照](https://github.com/zzhonglei/GeoCode-Release/tree/6e3534f7af3675b19bd3c5d54c94022959dccdd2/contributions/china-admin-boundaries/skill/data)。GeoCode 说明数据来自天地图。 |
| `terrae-adm2.gpkg` | [Terrae 2026.10 全球 ADM2，150 米级](https://huggingface.co/buckets/geodataset/terrae/resolve/adm2/2026.10/world/terrae-adm2-2026.10-medium-reference-polygons.gpkg) |
| `terrae-australia-high.gpkg` | [Terrae 2026.10 澳大利亚 ADM2，15 米级](https://huggingface.co/buckets/geodataset/terrae/resolve/full/adm2/2026.10/places/high/reference/polygons/AUS.gpkg) |
| `london-boroughs.geojson` | [大伦敦政府与 Ordnance Survey 区划图层](https://gis.london.gov.uk/arcgis/rest/services/apps/Air_Quality_map_service_01/MapServer/0)。使用 `query` 接口，参数为 `where=1%3D1&outFields=*&outSR=4326&f=geojson`。 |

Terrae 的地图来自 © OpenStreetMap 贡献者，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。[Terrae 数据说明](https://github.com/terraecore/world-administrative-boundaries)

伦敦数据包含按 [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) 许可的公共部门信息。Ordnance Survey Open Data，© Crown copyright and database right。中国数据的上游来源和仓库许可见 [GeoCode 数据说明](https://github.com/zzhonglei/GeoCode-Release/blob/6e3534f7af3675b19bd3c5d54c94022959dccdd2/contributions/china-admin-boundaries/manifest/README.md)。

按表格保存构建输入和文件名。在数据构建环境安装 `shapely==2.2.0` 后执行以下命令。应用运行时使用 Python 标准库。

```powershell
python packaging/generate_weather_geodata.py <构建输入目录> <新数据库文件>
```
