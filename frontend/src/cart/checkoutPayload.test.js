import assert from 'node:assert/strict'
import test from 'node:test'
import { checkoutPayload } from './checkoutPayload.js'

test('only local product, variant, quantity and optional fields go to checkout', () => {
  const lines = [{ productId: 4, variantKey: 'hot', quantity: 2, price: 1, tableId: 'forged' }]
  assert.deepEqual(checkoutPayload(lines, 'Guest', 'No ice'), {
    items: [{ product_id: 4, variant_key: 'hot', quantity: 2 }],
    customer_name: 'Guest', comment: 'No ice',
  })
  assert.equal(checkoutPayload(lines, '', '', 'signed').quote_token, 'signed')
})
