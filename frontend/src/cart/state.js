export const storageKey = 'yaponcha.cart.v1'
export const maxQuantity = 99

export function lineKey(productId, variantKey) {
  return productId + ':' + variantKey
}

function validIdentity(productId, variantKey) {
  return Number.isSafeInteger(productId) && productId > 0 && typeof variantKey === 'string'
    && variantKey.length <= 40 && /^[a-z0-9]+(?:[-_][a-z0-9]+)*$/.test(variantKey)
}

export function readLines(serialized) {
  try {
    const stored = JSON.parse(serialized)
    if (!Array.isArray(stored)) return []
    const lines = new Map()
    for (const entry of stored) {
      if (!entry) continue
      const { productId, variantKey, quantity } = entry
      if (!validIdentity(productId, variantKey)
        || !Number.isInteger(quantity) || quantity < 1 || quantity > maxQuantity) continue
      lines.set(lineKey(productId, variantKey), { productId, variantKey, quantity })
    }
    return [...lines.values()]
  } catch {
    return []
  }
}

export function offerIndex(items) {
  return new Map(items.filter((offer) =>
    offer && validIdentity(offer.product_id, offer.variant_key)
      && Number.isSafeInteger(offer.unit_price) && offer.unit_price > 0,
  ).map((offer) => [lineKey(offer.product_id, offer.variant_key), offer]))
}

export function adjustLine(lines, offers, productId, variantKey, delta) {
  const key = lineKey(productId, variantKey)
  if (delta > 0 && !offers.has(key)) return lines
  const previous = lines.find((line) => lineKey(line.productId, line.variantKey) === key)
  if (!previous) return delta > 0 ? [...lines, { productId, variantKey, quantity: 1 }] : lines
  const quantity = Math.min(previous.quantity + delta, maxQuantity)
  if (quantity <= 0) return lines.filter((line) => line !== previous)
  return lines.map((line) => line === previous ? { ...line, quantity } : line)
}

export function summarize(lines, offers) {
  return lines.reduce((totals, line) => {
    const offer = offers.get(lineKey(line.productId, line.variantKey))
    totals.quantity += line.quantity
    totals.amount += offer ? offer.unit_price * line.quantity : 0
    totals.unavailable ||= !offer
    return totals
  }, { quantity: 0, amount: 0, unavailable: false })
}
