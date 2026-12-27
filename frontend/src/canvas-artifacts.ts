import type { AgentRunArtifact } from './types'

export function latestArtifacts(artifacts: AgentRunArtifact[]) {
  const byPath = new Map<string, AgentRunArtifact>()
  for (const art of artifacts) {
    const key = `${art.run_id}:${art.path || art.id}`
    const prev = byPath.get(key)
    if (!prev || art.version >= prev.version) byPath.set(key, art)
  }
  return [...byPath.values()]
}

export function artifactKind(art: AgentRunArtifact) {
  if (!art.preview_url) return ''
  const path = (art.path || art.title || '').toLowerCase()
  if (/\.html?$/.test(path)) return 'html'
  if (/\.(pptx|docx|xlsx|pdf|zip|csv|tsv)$/.test(path) || art.mime_type === 'application/pdf') return 'file'
  if (art.mime_type?.startsWith('image/') || /\.(png|svg|jpe?g|webp)$/.test(path)) return 'sandbox-fig'
  return ''
}

export function deckPreview(deck: AgentRunArtifact, artifacts: AgentRunArtifact[]) {
  const stem = (deck.path || deck.title).split('/').pop()?.toLowerCase()
  if (!stem?.endsWith('.pptx')) return
  return artifacts.find(art => art.run_id === deck.run_id && art.step_id === deck.step_id
    && artifactKind(art) === 'sandbox-fig'
    && (art.path || art.title).split('/').pop()?.toLowerCase().replace(/_preview\.(png|jpe?g|webp)$/, '.pptx') === stem)
}

// Keep requests for original figures distinct from instructions to illustrate slides.
export function wantsSeparateFigures(goal: string) {
  const separate = /(?:单独|另外|另行|同时|一并|独立|额外|另存|打包|下载|附上|交付|导出|发给我|给我|保留|输出).{0,10}(?:原图|图片|配图|插图|图表|图件|图像|png|svg|jpe?g)/i
  const original = /(?:提供|以及|和|及|还有|、|要|发).{0,4}(?:原图|png|svg|jpe?g)|(?:pptx?|演示文稿|幻灯片)\s*(?:以及|和|及|还有|、)\s*(?:图表|图片|配图)/i
  const suffix = /(?:原图|图片|配图|插图|图表|图件|图像|png|svg|jpe?g).{0,8}(?:单独|另存|分别|打包|下载|也给|发给我|一并|独立)/i
  const english = /\b(?:separate(?:ly)?|also (?:send|provide|export)|and (?:the )?original)\b.{0,34}\b(?:figures?|images?|charts?|plots?|pngs?|svgs?)\b|\b(?:figures?|images?|charts?|plots?)\b.{0,18}\bseparately\b/i
  // A later supplement can also withdraw an earlier request for separate assets.
  for (const part of goal.split(/[，。；,;\n]/).reverse()) {
    if (/(?:只要|仅需|只交付)\s*(?:pptx?|演示文稿|幻灯片)/i.test(part)) return false
    if (![separate, original, suffix, english].some(pattern => pattern.test(part))) continue
    return !/(无需|不必|不要|不用|不需要|别|do not|don't|no separate)/i.test(part)
  }
  return false
}

export function primaryArtifact(artifacts: AgentRunArtifact[]) {
  const items = latestArtifacts(artifacts).filter(artifactKind)
  return items.find(a => /\.pptx$/i.test(a.path || a.title))
    ?? items.find(a => /\.(docx|pdf|xlsx|html?)$/i.test(a.path || a.title) || a.mime_type === 'application/pdf')
    ?? items.find(a => artifactKind(a) === 'sandbox-fig')
    ?? items[0]
}
