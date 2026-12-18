import assert from 'node:assert/strict'
import test from 'node:test'
import { adjustLine, offerIndex, readLines, summarize } from './state.js'

const offers = offerIndex([
  { product_id: 5, variant_key: 'hot', unit_price: 10000 },
  { product_id: 5, variant_key: 'iced', unit_price: 12000 },
])

test('adds only server-eligible variants and tracks each variant separately', () => {
  assert.deepEqual(adjustLine([], offers, 7, 'default', 1), [])
  const hot = adjustLine([], offers, 5, 'hot', 1)
  const both = adjustLine(adjustLine(hot, offers, 5, 'hot', 1), offers, 5, 'iced', 1)
  assert.deepEqual(summarize(both, offers), { quantity: 3, amount: 32000, unavailable: false })
  assert.deepEqual(adjustLine(hot, offers, 5, 'hot', -1), [])
})

test('storage only retains valid identity and quantity, never cached prices', () => {
  const lines = readLines('[{"productId":5,"variantKey":"hot","quantity":2,"unitPrice":1},null,{"productId":5,"variantKey":"iced","quantity":100}]')
  assert.deepEqual(lines, [{ productId: 5, variantKey: 'hot', quantity: 2 }])
  assert.equal(summarize(lines, offers).amount, 20000)
  assert.deepEqual(readLines('invalid json'), [])
})

test('removed offers contribute no price and cannot be increased', () => {
  const lines = adjustLine([], offers, 5, 'hot', 1)
  assert.deepEqual(summarize(lines, new Map()), { quantity: 1, amount: 0, unavailable: true })
  assert.equal(adjustLine(lines, new Map(), 5, 'hot', 1), lines)
  assert.deepEqual(adjustLine(lines, new Map(), 5, 'hot', -1), [])
})
