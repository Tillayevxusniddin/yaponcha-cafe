export function locate() {
  return new Promise((resolve, reject) => {
    if (!globalThis.isSecureContext || !navigator.geolocation) {
      reject({ code: 1 })
      return
    }
    navigator.geolocation.getCurrentPosition(
      ({ coords, timestamp }) => resolve({
        latitude: coords.latitude, longitude: coords.longitude,
        accuracy: coords.accuracy, measured_at: timestamp,
      }),
      reject,
      { maximumAge: 0, enableHighAccuracy: true, timeout: 15000 },
    )
  })
}
