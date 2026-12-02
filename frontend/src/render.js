// Safe rendering of assistant replies: escape HTML first, then add a tiny subset of formatting.
// A27: Citations are rendered AFTER the preceding text with a space separator.
// A30: Adjacent citations like [1][2] rendered as separate superscripts.
// A27: Numbers inside currency amounts (₹14,000) are NOT confused with citation refs.

export const escapeHtml = (s) =>
  String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

// Normalise 【1】 or 【1†source】 → [1]
const normalise = (t) => String(t).replace(/【(\d{1,2})[^】]*】/g, '[$1]')

// Insert a space before a citation marker if it's immediately preceded by a digit
// (e.g. "₹14,000[1]" → "₹14,000 [1]", "words[1]" → "words [1]")
// but NOT if already preceded by a space.
const spaceCitations = (t) => t.replace(/([^\s\[])\[(\d{1,2})\]/g, '$1 [$2]')

// Render multiple adjacent citations like [1][2] as separate <sup> elements
const renderCiteTokens = (segment) => {
  // segment may contain multiple [n] patterns; replace each separately
  return segment.replace(/\[(\d{1,2})\]/g, (_, n) => `<sup class="cite" data-n="${n}">[${n}]</sup>`)
}

export function renderAnswer(text) {
  // 1. Normalise citation format
  const normalised = spaceCitations(normalise(text))
  // 2. Escape HTML on the normalised text
  const escaped = escapeHtml(normalised)
  // 3. Re-apply citation markup (we need raw brackets for this, so we work on escaped text
  //    after HTML-escaping so there's no XSS risk)
  const lines = escaped.split('\n')
  const out = []
  let list = false
  for (const raw of lines) {
    // Bold and citations (after HTML escape, brackets are still literal)
    const line = raw
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/\[(\d{1,2})\]/g, '<sup class="cite" data-n="$1">[$1]</sup>')
    const item = line.match(/^\s*[-*•]\s+(.*)/)
    if (item) {
      if (!list) { out.push('<ul>'); list = true }
      out.push(`<li>${item[1]}</li>`)
      continue
    }
    if (list) { out.push('</ul>'); list = false }
    if (line.trim()) out.push(`<p>${line.replace(/^#+\s*/, '')}</p>`)
  }
  if (list) out.push('</ul>')
  return out.join('')
}

export const citedNumbers = (text) =>
  [...new Set([...normalise(text).matchAll(/\[(\d{1,2})\]/g)].map((m) => Number(m[1])))]
