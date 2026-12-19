// Pro features locked for this user (the "pro" block of /api/dashboard). Without that block, or with PRO_ENABLED off
// on the server, nothing is locked, so the app works as before.
export function isProLocked(data, feature) {
  return Array.isArray(data?.pro?.locked) && data.pro.locked.includes(feature);
}
