---
name: astrophysics-computation-observing
description: 当用户需要进行精确天文物理计算、坐标与单位换算、宇宙学红移距离、黑体辐射、观测可观测性评估、符号公式推导或机器学习聚类/统计建模时使用。
metadata:
  title: 天文物理计算与观测规划
  version: "1.0.0"
  category: computation
  allowed_tools:
    - astronomy_calculator
    - query_simbad
    - query_gaia
    - query_vizier
    - sandbox_execute
    - sandbox_run_notebook
    - search_web
  intent_keywords:
    - 宇宙学距离
    - 红移距离
    - 距离模数
    - 黑体辐射
    - 维恩位移
    - 坐标转换
    - 角距
    - 可观测性
    - 大气质量
    - airmass
    - 观测规划
    - 单位换算
    - 符号推导
    - sympy
    - 聚类分析
  example_prompts:
    - 计算红移 z=6.5 类星体在 Planck18 宇宙学下的光度距离、角直径距离、回溯时间与角尺度
    - 评估今晚北京时间 22:00 在青海冷湖天文台观测 M31 的高度角、大气质量与月距
    - 把 656.28 nm（H-alpha）换算成频率（THz）与光子能量（eV），并计算 5778 K 黑体的维恩峰值
  delivery_summary: 基于 Astropy 精确计算坐标、角距、距离模数、Planck18 宇宙学、光谱单位、黑体辐射与天文台可观测性，复杂建模无缝衔接隔离沙箱中的 SciPy/SymPy/scikit-learn。
  boundaries: 严禁对宇宙学积分、球面三角、大气质量或误差传递进行口算估算；必须明确列出所用宇宙学参数、历元、消光假设与物理单位。
---

# 天文物理计算与观测规划规范

## 1. 工具路由原则

1. **标准天文计算首选 `astronomy_calculator`**：
   - `coordinate_transform`：ICRS ↔ 银道 `(l, b)` ↔ 黄道坐标与时角/度分秒互转。
   - `angular_separation`：两目标精确球面角距与方位角。
   - `distance_modulus`：视差 / 距离 / 距离模数 / 绝对与视星等换算（可选消光）。
   - `cosmology`：基于 `Planck18` 平坦 ΛCDM 计算光度距离、角直径距离、共动距离、回溯时间、当时宇宙年龄与物理角尺度（kpc/arcsec）。
   - `unit_convert`：支持波段/频率/光子能量（`u.spectral()` 等价换算）以及长度、质量、光度、流量单位精确转换。
   - `blackbody`：维恩峰值波长、峰值光子能量、Stefan-Boltzmann 表面能流及可选半径下的热光度。
   - `observability`：支持兴隆（`xinglong`）、冷湖（`lenghu`）、丽江（`lijiang`）、Maunakea、Paranal、Palomar 等预设台址及任意经纬度，输出高度角、方位角、大气质量 `secz`、太阳高度/晨昏蒙影状态与月距。
2. **若用户仅给出天体名称（如 M31、NGC 224）**：先调用 `query_simbad` 获取精确 ICRS 坐标，再传入 `astronomy_calculator`。
3. **进阶建模与整夜可见性曲线**：当需要绘制整夜高度角/大气质量曲线、执行 `SymPy` 符号推导、`SciPy` 非线性拟合或 `scikit-learn` 星团成员聚类（HDBSCAN/GMM/PCA）时，使用 `sandbox_execute` 编写完整脚本验证并出图。

## 2. 科学严谨性核查

1. 明确标出所有数值的物理单位、参考系（ICRS / Galactic / AltAz）、UTC 与北京时间换算关系以及宇宙学模型假设。
2. 视差距离换算时注明是否未做视差零点偏移及消光校正。
