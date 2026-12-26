---
name: celestial-identification-field-query
description: 当用户提供天体名称、星表编号或 ICRS 坐标，要求确认天体身份、坐标、光谱型或检索全站天文数据库、Gaia DR4（默认）或明确指定 DR3 的视场候选源及天体测量统计时使用。
metadata:
  title: 天体识别与视场查询
  version: "1.0.0"
  category: observation
  allowed_tools:
    - query_simbad
    - query_gaia
    - query_vizier
    - find_shared_catalogs
    - get_database_overview
    - query_database_catalogs
    - query_image_library
    - prepare_shared_catalog_action
  intent_keywords:
    - simbad
    - gaia
    - dr4
    - dr3
    - source_id
    - icrs
    - 赤经
    - 赤纬
    - 坐标
    - 视场
    - 圆锥查询
    - 邻近源
    - 候选源
    - 视差
    - 自行
    - 光谱型
    - 天体类型
    - ruwe
    - 星等
    - 径向速度
    - 近似距离
  example_prompts:
    - 查询 M45 的 ICRS 坐标并在 Gaia DR4 中检索 5 角分内 G < 15 的候选源
    - 核实 Betelgeuse 的主标识符、天体类型与光谱型
    - 按 Gaia DR4 source_id 查询单个源并估算高信噪比视差距离
  delivery_summary: 按需串联 SIMBAD 名称解析与 Gaia DR3/DR4 精确/圆锥查询（默认 DR4），清晰列出坐标系、查询半径、筛选条件、截断状态与来源链接。
  boundaries: 名称未解析时先澄清或改用用户确认的坐标；Gaia 圆锥样本明确标注为位置候选源，不做星团成员判定或自行传播。
---

# 天体识别与视场查询研究步骤

本技能仅提供天体识别与视场查询的标准研究步骤与科学核查要求，不扩展任何工具授权或覆盖系统安全边界。

## 1. 条件核对与名称解析

1. 判断用户给出的是天体名称/标识符、Gaia DR3/DR4 `source_id`，还是显式 ICRS 赤经/赤纬与半径。
2. 当用户只给出天体名称，并需要坐标、标识符、天体类型、光谱型或以该天体为中心检索 Gaia 视场时，**必须先单独调用 `query_simbad`**。已有用户确认的所选 Gaia 发布版编号或 ICRS 中心与半径时，Gaia 测量查询可直接执行。
3. 若 `query_simbad` 返回服务故障或超时，工具已自动尝试主站和官方镜像，本轮不重复检索同一名称或同义名称。不要将服务故障表述为无匹配。已有用户确认的所选 Gaia 发布版编号，或用户提供/本轮独立工具核实的 ICRS 中心及半径时，继续独立 Gaia 查询并标明来源；否则询问用户补充条件。
4. 若 `query_simbad` 返回无匹配、歧义或缺失坐标：
   - 立即停止依赖坐标的后续 Gaia 圆锥查询；
   - 如实说明未解析原因，向用户澄清更准确的标识符，或请用户直接提供确认的 ICRS 坐标与半径；
   - 严禁使用模型记忆补写坐标。

## 2. Gaia 测量与视场检索（默认 DR4）

默认 release=DR4；用户明确给出 DR3 时必须传 release=DR3。两版编号、字段和历元不得混用，不可用另一个版本代替未取得结果的版本。

1. 按编号精确查询时使用 `mode="source_id"`，确保 `source_id` 为十进制整数字符串且不携带圆锥字段。
2. 圆锥视场查询使用 `mode="cone"`，仅使用本轮 `query_simbad` 成功返回的 `ra_deg` / `dec_deg` 、用户显式指定的 ICRS 坐标或本轮独立工具核实的 ICRS 坐标（注明来源）；半径须在 `(0, 30]` 角分内。
3. 仅在用户明确提出要求时才设置 `ruwe_max`、`parallax_snr_min`、视差/自行/星等筛选或 `estimate_distance=true`。

## 3. 回答核查清单

- 标明数据发布版（SIMBAD / Gaia DR4 `gaiadr4.gaia_source` 或 DR3 `gaiadr3.gaia_source`）、参考历元、解析对象或中心坐标、检索半径、筛选条件及全部物理单位。
- 如实报告返回数量、`has_more` / `truncated` 与 `archive_overflow`，不宣称覆盖视场全部天体。
- 将 Gaia 圆锥样本明确标为**位置候选源**，不将其等同于已确认星团成员，也不自行推断星团距离、年龄或质量。
- 附上成功查询的原始来源链接；缺失字段标为未提供，绝不补写。
