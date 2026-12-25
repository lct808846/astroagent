# 首页与登录页视觉素材来源

本文集中记录苍穹数智系统（Firmament）首页、页脚及登录页所使用的摄影、艺术素材及动态重建产物。界面不再逐处显示素材制作说明和摄影署名；发布与维护时应保留本文以及随静态资源分发的 `CREDITS.md`。

## 摄影素材

以下摄影来源为项目原有摄影素材的署名与链接记录。高分辨率源图沿用相同作者和摄影作品，不是替换为 AI 生成图片。

| 使用位置 | 原始内容 | 摄影作者 | 原始作品链接 | 原始素材 |
| --- | --- | --- | --- | --- |
| 首页首屏、页脚 | 昴星团（M45）与蓝色反射星云 | thibault henry | [Unsplash — The Pleiades](https://unsplash.com/photos/the-pleiades-star-cluster-in-a-dark-sky-EKJsD2WReOc) | 完整源图 3728 × 1884；仓库另存 `m45.webp`、`m45-mobile.webp` |
| 科研场景（望远镜） | 星空下的射电望远镜 | Mathéo Joubert | [Unsplash — Radio telescopes](https://unsplash.com/photos/radio-telescopes-under-a-starry-night-sky-G-1QQ6PevAQ) | 完整高分辨率源图 3600 × 4500；仓库另存 `radio.webp` |
| 研究院介绍 | 猎户座大星云（M42） | Bryan Goff | [Unsplash — Orion Nebula](https://unsplash.com/photos/orion-nebula-astrophotography-f7YQo-eYHdM) | `institute-orion.jpg`，4155 × 2770 |
| 登录页 | 夜空星轨与卫星天线剪影 | Vikram Nair | [Unsplash — Star trails](https://unsplash.com/photos/GMiyqOyOnu4) | 完整源图 4000 × 6000；仓库另存 `firmament-r3/images/observatory-trails.jpg` |
| 原有备用素材 | 大理洱海 | Mekal Zheng | [Unsplash — Erhai Lake](https://unsplash.com/photos/a-body-of-water-surrounded-by-mountains-and-trees-aYelCQepJBs) | `erhai.webp`，目前未作为上述动态场景使用 |

摄影许可记录：[Unsplash License](https://unsplash.com/license)。作者、作品与来源链接应在项目文档及素材署名文件中完整保留。

## 项目原有艺术图

| 使用位置 | 文件 | 备注 |
| --- | --- | --- |
| 研究院介绍横幅（Aphelion） | `frontend/public/1.jpeg`，3525 × 1500 | 项目作者原创，授权随项目发布 |
| 科研场景概念图（Discovery） | `frontend/public/2.jpeg`，1280 × 1846 | 项目作者原创，授权随项目发布 |

两张艺术图由项目作者（lct808846）原创，在提交 `b4d2f1d` 中加入仓库。2026 年 12 月 25 日，作者确认其为自制素材，并授权随 v2.8.0 项目发布及动态重建。

## 动态重建与输出文件

2026 年 12 月 25 日，使用本地 Blender 5.3.1 把以上已有视觉素材投影到具有艺术化景深的三维网格上，保留原有摄影及艺术纹理，并生成固定方向、微小平移的无缝循环动画。

| 场景 | 4K 母版分辨率 | 文件名前缀 |
| --- | --- | --- |
| 昴星团首屏 | 3840 × 2160 | `m45-motion-` |
| Aphelion 横幅 | 3840 × 1634 | `aphelion-motion-` |
| Discovery 概念图 | 2662 × 3840 | `discovery-motion-` |
| 射电望远镜 | 3072 × 3840 | `radio-motion-` |
| 猎户座大星云 | 3840 × 2560 | `orion-motion-` |
| 页脚星空 | 3840 × 1080 | `footer-motion-` |
| 登录星轨 | 2560 × 3840 | `login-motion-` |

所有动画为 30 FPS、180 帧、6 秒，H.264 无音轨。网页按屏幕及显示区域选择合适分辨率，带静态封面、视区暂停和减弱动效回退。运行资源在 `frontend/public/home-deep-space/`，可编辑的 .blend 工程及母版在本地 `outputs/home-visuals/final/`，不纳入日常源码提交。

**说明：** 动态重建的景深是视觉设计，不是精确的天体三维位置或设备结构测量；图像及科研流程图是用于界面介绍的示意材料，不表示大理大学或研究院实际持有该设备，也不表示本系统产生了相应观测研究结果。

## 现有素材署名文件

- [Deep Space 素材署名](../frontend/public/home-deep-space/CREDITS.md)
- [Firmament R3 素材与字体署名](../frontend/public/firmament-r3/CREDITS.txt)
