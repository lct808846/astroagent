/** Parse the explicit arcminute radius from recognized versioned cone-query provenance. */
export function sourceQueryRadiusArcmin(coverage: string, originQuery?: string | null, institution?: string): number | null {
  for (const record of [coverage, originQuery]) {
    if (!record || !/^VizieR\b/i.test(record.trim())) continue
    const match = record.match(/\br\s*=\s*(\d+(?:\.\d+)?)\s*(?:′|'|arcmin\b)(?=$|[\s,;.)])/i)
    if (!match) continue
    const radius = Number(match[1])
    if (radius > 0 && radius <= 10_800) return radius
  }
  // Legacy IRSA imports recorded the cone in Chinese prose, not a structured query.
  if (institution?.trim() === 'NASA/IPAC IRSA') {
    const match = coverage.match(/中心\s*\([^)]*\)\s*[，,]\s*半径\s*(\d+(?:\.\d+)?)\s*角分(?:[；;。]|$)/)
    const radius = Number(match?.[1])
    if (radius > 0 && radius <= 10_800) return radius
  }
  return null
}
