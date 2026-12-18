export async function adminRequest(path, { method = 'GET', body, csrf, signal } = {}) {
  const multipart = body instanceof FormData
  const response = await fetch('/api/admin/' + path, {
    method,
    signal,
    headers: {
      ...(body && !multipart ? { 'Content-Type': 'application/json' } : {}),
      ...(csrf ? { 'X-CSRFToken': csrf } : {}),
    },
    body: body && (multipart ? body : JSON.stringify(body)),
  })
  if (response.status === 204) return null
  const result = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error('Admin request failed')
    if (path === 'login/' && response.status === 403) error.translationKey = 'invalidCredentials'
    else if (response.status === 403) error.translationKey = 'accessDenied'
    else if (path.startsWith('iiko/') && response.status === 409) error.translationKey = 'iikoConflict'
    else if (path.startsWith('iiko/') && response.status === 502) error.translationKey = 'iikoSyncFailed'
    else if (result?.status === 'pin_reused') error.translationKey = 'pinReused'
    else if (response.status === 409) error.translationKey = 'protectedRecord'
    else if (response.status === 400) {
      if (path.startsWith('iiko/') && result?.size_uuid) error.translationKey = 'iikoInvalidSize'
      else if (result?.cover) error.translationKey = 'invalidImage'
      else if (result?.subcategory) error.translationKey = 'invalidSubcategory'
      else if (path.startsWith('hours/')) error.translationKey = 'invalidSchedule'
      else error.translationKey = 'invalidData'
    }
    throw error
  }
  if (!result) throw new Error('Missing admin response')
  return result
}

export const resources = {
  products: '▤',
  categories: '◫',
  subcategories: '☷',
  gallery: '▧',
  hours: '◷',
  iiko: '⇄',
  orders: '▤',
  orderSecurity: '◈',
}
