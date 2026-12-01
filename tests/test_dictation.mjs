// Node 22: node --experimental-strip-types --test tests/test_dictation.mjs
import assert from 'node:assert/strict'
import test from 'node:test'
import { compareDictation } from '../frontend/src/dictation.ts'

test('case, punctuation, initials and curly apostrophes can vary', () => {
  assert.deepEqual(compareDictation('The U.S. price isn’t $4.25.', ' the US price ISNT 4.25! '), [])
  assert.deepEqual(compareDictation('A long-term plan', 'a long term plan'), [])
})

test('one missing word leaves the rest of the sentence aligned', () => {
  assert.deepEqual(compareDictation('The price has gone up.', 'The price gone up.'),
    [{ kind: 'missing', expected: 'has' }])
  assert.deepEqual(compareDictation('We agree.', 'We all agree.'),
    [{ kind: 'extra', typed: 'all' }])
})

test('a changed word or decimal is reported with both forms', () => {
  assert.deepEqual(compareDictation('It costs 4.25 today.', 'It costs 425 today.'),
    [{ kind: 'changed', expected: '4.25', typed: '425' }])
  assert.deepEqual(compareDictation('went home', 'go home'),
    [{ kind: 'changed', expected: 'went', typed: 'go' }])
})
