import { describe, expect, it } from 'vitest'
import { citedNumbers, escapeHtml, renderAnswer } from './render.js'

describe('escapeHtml', () => {
  it('escapes HTML metacharacters', () => {
    expect(escapeHtml('<img src=x onerror=alert(1)>')).toBe('&lt;img src=x onerror=alert(1)&gt;')
    expect(escapeHtml(`"'&`)).toBe('&quot;&#39;&amp;')
  })
})

describe('renderAnswer', () => {
  it('escapes HTML so model output cannot inject markup', () => {
    expect(renderAnswer('<img src=x onerror=alert(1)>')).toBe('<p>&lt;img src=x onerror=alert(1)&gt;</p>')
  })

  it('turns citations, bold and bullet lists into markup', () => {
    const html = renderAnswer('Prices:\n- **Whitening** ₹14,000 [1]\n- Kit ₹8,000 [2]')
    expect(html).toContain('<ul>')
    expect(html).toContain('<strong>Whitening</strong>')
    expect(html).toContain('₹14,000')
    expect(html).toContain('<sup class="cite" data-n="1">[1]</sup>')
    expect(html).toContain('<sup class="cite" data-n="2">[2]</sup>')
    expect(html.endsWith('</ul>')).toBe(true)
  })

  it('A27: separates citation from preceding digit so amounts are not merged', () => {
    // "₹60,000[1]" should NOT render as "₹60,0001"
    const html = renderAnswer('The price is ₹60,000[1].')
    expect(html).toContain('₹60,000')
    expect(html).not.toContain('₹60,0001')
    expect(html).toContain('<sup class="cite" data-n="1">[1]</sup>')
  })

  it('A30: adjacent citations render as separate superscripts', () => {
    const html = renderAnswer('See price [1][2] for details.')
    expect(html).toContain('<sup class="cite" data-n="1">[1]</sup>')
    expect(html).toContain('<sup class="cite" data-n="2">[2]</sup>')
    // They should not appear merged as "12" or "21"
    expect(html).not.toContain('>12<')
    expect(html).not.toContain('>21<')
  })

  it('A27: amount followed immediately by citation gets a space inserted', () => {
    const html = renderAnswer('Total: ₹24,000[2].')
    expect(html).toContain('₹24,000')
    expect(html).toContain('<sup class="cite" data-n="2">[2]</sup>')
    expect(html).not.toContain('₹24,0002')
  })

  it('handles 【n】 and 【n†source】 citation format', () => {
    const html = renderAnswer('Whitening costs ₹14,000 【1】 and 【2†source】.')
    expect(html).toContain('<sup class="cite" data-n="1">[1]</sup>')
    expect(html).toContain('<sup class="cite" data-n="2">[2]</sup>')
  })
})

describe('citedNumbers', () => {
  it('lists unique cited passage numbers', () => {
    expect(citedNumbers('a [1] b [3][1]')).toEqual([1, 3])
    expect(citedNumbers('fee 【2】 and 【4†source】')).toEqual([2, 4])
  })

  it('does not confuse currency amounts with citation refs', () => {
    // ₹60,000 should not produce citation 60 or 0
    const nums = citedNumbers('Price ₹60,000 [1].')
    expect(nums).toEqual([1])
  })
})
