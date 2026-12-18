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
