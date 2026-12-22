# -*- coding: utf-8 -*-
"""
《知荫·安行》核心空间分析算法引擎包 (core)
=============================================
- coord_transform   : WGS-84 <-> GCJ-02 精确坐标纠偏与向量化批量转换
- solar_and_shadow  : 太阳天文位置解算、2.5D 建筑阴影矢量投射与 STRtree 线面遮阴比计算
- safety_kde        : 实测营业时间解析、Silverman 时序核密度 (Temporal KDE) 与三源夜光安全场耦合
- spatial_stats     : Global Moran's I、Anselin LISA 聚类与 Getis-Ord Gi* 冷热点盲区诊断
- router            : 基于动态遮阴/安全阻抗的 NetworkX A* 多准则路由与帕累托三路线对比
- workspace_service : 空间数据库内存索引、60m 规划走廊实时三维裁剪与前后端统一调度服务
"""

from core.coord_transform import gcj02_to_wgs84, geojson_fc_wgs84_to_gcj02, wgs84_to_gcj02, wgs84_to_gcj02_array
from core.router import PedestrianRouter
from core.safety_kde import NightSafetyEngine
from core.solar_and_shadow import ShadowEngine, SolarPosition, compute_solar_position
from core.spatial_stats import SpatialDiagnosticsEngine
from core.workspace_service import SpatialAnalysisService

__all__ = [
    "SpatialAnalysisService",
    "ShadowEngine",
    "SolarPosition",
    "compute_solar_position",
    "NightSafetyEngine",
    "SpatialDiagnosticsEngine",
    "PedestrianRouter",
    "wgs84_to_gcj02",
    "wgs84_to_gcj02_array",
    "gcj02_to_wgs84",
    "geojson_fc_wgs84_to_gcj02",
]
