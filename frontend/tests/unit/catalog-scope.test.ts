import { describe, expect, it } from 'vitest'
import { sourceQueryRadiusArcmin } from '../../src/utils/catalogScope'

describe('versioned source query radius', () => {
  it('uses the active VizieR version provenance, not the asset introduction or coverage radius', () => {
    expect(sourceQueryRadiusArcmin('VizieR (vizier.cfa.harvard.edu) catalog=II/246/out target=M67 r=30.0′')).toBe(30)
    expect(sourceQueryRadiusArcmin('VizieR catalog=II/246/out target=M67 r=3 arcmin')).toBe(3)
  })

  it('does not treat undocumented numbers, other units or other providers as VizieR scope', () => {
    expect(sourceQueryRadiusArcmin('中心 (132.83°, 11.82°)，覆盖半径 30.5′')).toBeNull()
    expect(sourceQueryRadiusArcmin('VizieR catalog=II/246/out target=M67 r=30°')).toBeNull()
    expect(sourceQueryRadiusArcmin('another provider with r=30.0′')).toBeNull()
  })

  it('recognizes the original IRSA cone without treating general coverage prose as a query', () => {
    const irsaScope = 'M67 中心 (132.83°, 11.82°)，半径 3 角分；选取 2MASS 编号与经纬度。'
    expect(sourceQueryRadiusArcmin(irsaScope, null, 'NASA/IPAC IRSA')).toBe(3)
    expect(sourceQueryRadiusArcmin(irsaScope, null, 'Other archive')).toBeNull()
  })

  it('can extract the radius from a structured origin query when scope is prose', () => {
    expect(sourceQueryRadiusArcmin('M67', "VizieR target=M67 r=12.5' limit=500")).toBe(12.5)
  })
})
