import assert from 'node:assert/strict'
import test from 'node:test'
import { checkoutPayload, quotePricesMatch } from './checkoutPayload.js'

test('only local product, variant, quantity and optional fields go to checkout', () => {
  const lines = [{ productId: 4, variantKey: 'hot', quantity: 2, price: 1, tableId: 'forged' }]
  assert.deepEqual(checkoutPayload(lines, 'Guest', 'No ice'), {
    items: [{ product_id: 4, variant_key: 'hot', quantity: 2 }],
    customer_name: 'Guest', comment: 'No ice',
  })
  assert.equal(checkoutPayload(lines, '', '', 'signed').quote_token, 'signed')
})

test('checkout requires another confirmation when a displayed price, variant, or quantity changes', () => {
  const line = { product_id: 4, variant_key: 'hot', quantity: 2, unit_price: 25000 }
  assert.equal(quotePricesMatch([line], [{ ...line, unit_price: '25000.00' }]), true)
  for (const change of [{ unit_price: '30000' }, { variant_key: 'iced' }, { quantity: 1 }]) {
    assert.equal(quotePricesMatch([line], [{ ...line, ...change }]), false)
  }
  assert.equal(quotePricesMatch([line], []), false)
})
