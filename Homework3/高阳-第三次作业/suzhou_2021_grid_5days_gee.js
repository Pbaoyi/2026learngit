// 苏州 2021 年夏季：按原生 MODIS 网格进行水体分区面积统计。
// 在 https://code.earthengine.google.com/ 运行。
// 使用 2025 GAUL 苏州市范围作为固定边界，不代表 2021 历史区划。
var START='2021-06-01', END='2021-09-01';
var MIN_PAIRS=5, MAX_ANGLE=60;
var FOLDER='Suzhou_water_temperature_2021';
var city=ee.FeatureCollection('FAO/GAUL/2025/level2')
  .filter(ee.Filter.eq('GAUL2_CODE',124942));
var roi=city.geometry(1);
var raw=ee.ImageCollection('MODIS/061/MYD11A1').filterDate(START,END).filterBounds(roi);
var proj=ee.Image(raw.first()).select('LST_Day_1km').projection();
var side=proj.nominalScale();
var metric=ee.Projection(proj.crs()); // identity transform; geometry coordinates are metres
function qa(q){return q.bitwiseAnd(3).lte(1)
 .and(q.rightShift(2).bitwiseAnd(3).eq(0))
 .and(q.rightShift(4).bitwiseAnd(3).lte(1))
 .and(q.rightShift(6).bitwiseAnd(3).lte(1));}
var pairs=raw.map(function(im){
 var rd=im.select('LST_Day_1km'), rn=im.select('LST_Night_1km');
 var mask=qa(im.select('QC_Day')).and(qa(im.select('QC_Night')))
  .and(rd.gt(0)).and(rn.gt(0))
  .and(im.select('Day_view_angle').subtract(65).abs().lte(MAX_ANGLE))
  .and(im.select('Night_view_angle').subtract(65).abs().lte(MAX_ANGLE));
 var d=rd.multiply(.02).subtract(273.15).rename('lst_day_c');
 var n=rn.multiply(.02).subtract(273.15).rename('lst_night_c');
 return d.addBands(n).addBands(d.subtract(n).rename('delta_lst_c'))
  .addBands(im.select('Day_view_time').multiply(.1).rename('day_obs_hour'))
  .addBands(im.select('Night_view_time').multiply(.1).rename('night_obs_hour'))
  .updateMask(mask).copyProperties(im,['system:time_start']);
});
var count=pairs.select('lst_day_c').count().unmask(0).rename('n_pair_days');
var mean=pairs.mean().setDefaultProjection(proj);
var xy=ee.Image.pixelCoordinates(proj).floor().toInt().rename(['grid_col','grid_row']);
var temp=mean.addBands(count).addBands(xy).addBands(ee.Image.pixelLonLat())
 .setDefaultProjection(proj);
var points=temp.sample({region:roi,projection:proj,geometries:true,dropNulls:false,tileScale:16});
// 将原生像元中心构成完整像元方格；不将约1km温度上采样为10m独立样本。
var cells=points.map(function(f){
 var p=f.geometry().transform(metric,1).coordinates();
 var x=ee.Number(p.get(0)),y=ee.Number(p.get(1)),h=side.divide(2);
 var xmin=x.subtract(h),xmax=x.add(h),ymin=y.subtract(h),ymax=y.add(h);
 var box=ee.Geometry.Polygon([[[xmin,ymin],[xmax,ymin],[xmax,ymax],[xmin,ymax],[xmin,ymin]]],metric,false,1)
  .transform('EPSG:4326',1);
 return f.setGeometry(box).set({
  grid_id:ee.Number(f.get('grid_col')).toInt().format('%d').cat('_').cat(ee.Number(f.get('grid_row')).toInt().format('%d')),
  start_date:START,end_exclusive:END,n_cover_days:1});
});
// 仅在各个小网格内统计10m分类，不对全市分类图显式重投影。
var cover=ee.ImageCollection('ESA/WorldCover/v200').first().select('Map');
var known=cover.mask().unmask(0,false).rename('cover_valid_fraction');
var water=cover.eq(80).unmask(0,false).rename('water_area');
var built=cover.eq(50).unmask(0,false).rename('built_area');
var green=cover.eq(10).or(cover.eq(20)).or(cover.eq(30)).or(cover.eq(40))
 .or(cover.eq(90)).or(cover.eq(95)).or(cover.eq(100))
 .unmask(0,false).rename('vegetated_area');
var summarized=water.addBands(built).addBands(green).addBands(known).reduceRegions({
 collection:cells.filter(ee.Filter.gte('n_pair_days',MIN_PAIRS)),reducer:ee.Reducer.mean(),scale:10,crs:cover.projection(),
 tileScale:16,maxPixelsPerRegion:1000000});
var table=summarized.map(function(f){
 var valid=ee.Number(f.get('cover_valid_fraction'));
 var denom=valid.max(1e-9);
 return f.set({water_fraction:ee.Number(f.get('water_area')).divide(denom),
  built_fraction:ee.Number(f.get('built_area')).divide(denom),
  vegetated_fraction:ee.Number(f.get('vegetated_area')).divide(denom),
  eligible:ee.Number(f.get('n_pair_days')).gte(MIN_PAIRS).and(valid.gte(.9))});
});
print('固定研究区',city);
print('原生像元边长（米）',side);
print('温度配对次数分布',count.reduceRegion({
 reducer:ee.Reducer.minMax().combine({reducer2:ee.Reducer.mean(),sharedInputs:true}),
 geometry:roi,crs:proj,scale:side,maxPixels:1e8}));
print('配对温度均值检查',mean.reduceRegion({reducer:ee.Reducer.mean(),
 geometry:roi,crs:proj,scale:side,maxPixels:1e8}));
print('温度候选网格数量',points.size());
print('达到5个配对日的网格数',points.filter(ee.Filter.gte('n_pair_days',MIN_PAIRS)).size());
// 面积统计在后台导出；不反复打印全区表格或绘制交互图。
Map.centerObject(city,9);
Map.addLayer(city.style({color:'222222',fillColor:'00000000'}),{},'苏州固定研究范围');
Map.addLayer(mean.select('delta_lst_c').updateMask(count.gte(MIN_PAIRS)).clip(roi),
 {min:0,max:16,palette:['f7fbff','6baed6','08306b']},'2021年夏季过境时刻温差');
Map.addLayer(cover.eq(80).selfMask().clip(roi),{palette:['2373b7']},'2021年永久水体',false);
var fields=['grid_id','grid_col','grid_row','longitude','latitude','water_fraction',
 'built_fraction','vegetated_fraction','cover_valid_fraction','lst_day_c','lst_night_c',
 'delta_lst_c','n_pair_days','n_cover_days','day_obs_hour','night_obs_hour','eligible',
 'start_date','end_exclusive'];
Export.table.toDrive({collection:table,description:'Suzhou_2021_grid_zonal_v6',
 folder:FOLDER,fileNamePrefix:'Suzhou_2021_grid_zonal_v6',fileFormat:'CSV',selectors:fields});
Export.table.toDrive({collection:points,description:'Suzhou_2021_temperature_all_v6',
 folder:FOLDER,fileNamePrefix:'Suzhou_2021_temperature_all_v6',fileFormat:'CSV',
 selectors:['grid_col','grid_row','longitude','latitude','lst_day_c','lst_night_c','delta_lst_c','n_pair_days','day_obs_hour','night_obs_hour']});
var daily=ee.FeatureCollection(pairs.toList(pairs.size()).map(function(item){
 var im=ee.Image(item);
 var stats=im.reduceRegion({reducer:ee.Reducer.mean(),geometry:roi,crs:proj,
  scale:side,maxPixels:1e8,tileScale:16});
 var n=im.select('lst_day_c').reduceRegion({reducer:ee.Reducer.count(),geometry:roi,
  crs:proj,scale:side,maxPixels:1e8,tileScale:16}).get('lst_day_c');
 return ee.Feature(null,stats).set({date:ee.Date(im.get('system:time_start')).format('YYYY-MM-dd'),n_valid_grid:n});
}));
Export.table.toDrive({collection:daily,description:'Suzhou_2021_daily_zonal_QA_v6',
 folder:FOLDER,fileNamePrefix:'Suzhou_2021_daily_zonal_QA_v6',fileFormat:'CSV',
 selectors:['date','n_valid_grid','lst_day_c','lst_night_c','delta_lst_c','day_obs_hour','night_obs_hour']});
print('请在 Tasks 提交这三个任务；最终图形必须使用导出的实际观测值。');

