export function spriteScale(cssPixelSize) {
  const ratio = window.devicePixelRatio || 1
  const pixels = Math.max(1, Math.round(cssPixelSize * ratio))
  return { pixels, ratio, cssPixels: pixels / ratio }
}

export function snapToDevicePixel(position) {
  const ratio = window.devicePixelRatio || 1
  return Math.round(position * ratio) / ratio
}
