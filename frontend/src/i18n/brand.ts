import appPackage from '../../package.json' with { type: 'json' }

export const BRAND = {
  productName: '苍穹数智系统',
  productNameEn: 'Firmament',
  version: appPackage.version,
  supportEmail: 'support@siderfolio.com',
  institute: {
    zhName: '大理大学天文与信息研究院',
    zhShort: '天信院',
    enName: 'Institute of Astronomy and Information, Dali University',
    enShort: 'IAI',
    url: 'https://www.dali.edu.cn/twy/',
    profileUrl: 'https://www.dali.edu.cn/twy/yjygk/yjyjs/f2259276acae4226a21dd93c9aa095f0.htm',
    mottoZh: '务实拼搏 · 追求卓越',
    mottoEn: 'Pragmatic, Persevering, Pursuing Excellence',
  },
  scopeZh:
    '网站标识由大理大学天文与信息研究院（天信院）学科意象与 苍穹数智系统 星轨星光视觉系统原创融合：顶部导航栏仅展示简洁产品标识，研究院中英文全称集中呈现于首页、项目信息区与关于说明，仅供本科研与教学平台识别使用。',
  scopeEn:
    'The site identity blends astronomical motifs from the Institute of Astronomy and Information, Dali University (IAI) with Firmament’s starlight-orbit system: global navigation keeps a concise product mark, while the full bilingual institute name appears on the homepage and in project info panels for research and teaching identification.',
} as const
