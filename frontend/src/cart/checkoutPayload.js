export function checkoutPayload(lines, name, comment, quoteToken) {
  const payload = {
    items: lines.map(({ productId, variantKey, quantity }) => ({
      product_id: productId, variant_key: variantKey, quantity,
    })),
    customer_name: name,
    comment,
  }
  if (quoteToken) payload.quote_token = quoteToken
  return payload
}

export function quotePricesMatch(displayed, quoted) {
  if (!Array.isArray(quoted) || quoted.length !== displayed.length) return false
  return displayed.every((item) => item.unit_price != null && quoted.some((entry) =>
    entry.product_id === item.product_id && entry.variant_key === item.variant_key
    && entry.quantity === item.quantity && Number(entry.unit_price) === Number(item.unit_price)
  ))
}
