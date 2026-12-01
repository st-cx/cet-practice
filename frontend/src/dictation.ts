type Edit = { kind: 'missing' | 'extra' | 'changed'; expected?: string; typed?: string }

function tokens(text: string) {
  // Keep decimals intact and consider U.S. and US the same spoken word.
  return (text.normalize('NFKC').match(/(?:[A-Za-z]\.){2,}|[A-Za-z]+(?:['’][A-Za-z]+)*|\d+(?:[.,]\d+)*/g) || [])
    .map(raw => ({ raw, key: /^\d/.test(raw) ? raw.replace(/,/g, '') : raw.toLowerCase().replace(/['’.]/g, '') }))
}

/** Align complete sequences, so missing one word does not shift every later correction. */
export function compareDictation(reference: string, attempt: string): Edit[] {
  const expected = tokens(reference), typed = tokens(attempt)
  const cost = Array.from({ length: expected.length + 1 }, () => new Uint32Array(typed.length + 1))
  for (let i = 0; i <= expected.length; i++) cost[i][0] = i
  for (let j = 0; j <= typed.length; j++) cost[0][j] = j
  for (let i = 1; i <= expected.length; i++) {
    for (let j = 1; j <= typed.length; j++) {
      const change = Number(expected[i - 1].key !== typed[j - 1].key)
      cost[i][j] = Math.min(cost[i - 1][j - 1] + change, cost[i - 1][j] + 1, cost[i][j - 1] + 1)
    }
  }
  let i = expected.length, j = typed.length
  const edits: Edit[] = []
  while (i || j) {
    if (i && j && expected[i - 1].key === typed[j - 1].key) { i--; j--; continue }
    if (i && j && cost[i][j] === cost[i - 1][j - 1] + 1) {
      edits.push({ kind: 'changed', expected: expected[--i].raw, typed: typed[--j].raw })
    } else if (i && cost[i][j] === cost[i - 1][j] + 1) {
      edits.push({ kind: 'missing', expected: expected[--i].raw })
    } else {
      edits.push({ kind: 'extra', typed: typed[--j].raw })
    }
  }
  return edits.reverse()
}
