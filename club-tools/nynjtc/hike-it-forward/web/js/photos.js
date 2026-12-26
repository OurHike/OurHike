// Photos: shrink on the phone, re-encode as JPEG, and turn into base64 for the Apps Script (SPEC.md, "Photos").
//
// Re-encoding through a canvas writes a fresh JPEG with no EXIF, so the camera's GPS position never leaves the
// phone. Measured in Chrome by the photo research (2026-12-11); iOS Safari untested (@unvalidated). What would
// settle it: on an iPhone, log a photo taken with Location on, then read the Drive copy's EXIF.
//
// fitWithin(), base64Length() and bytesToBase64() are pure and unit-tested; resizeToJpeg() needs a browser.

// SPEC.md: "≤ 1600 px on the long side … JPEG at quality 0.8". The organiser's settings, measured by the photo
// research at ~0.3–0.7 MB per photo.
export const PHOTO_MAX_SIDE = 1600;
export const PHOTO_QUALITY = 0.8;
// SPEC.md: "one photo per request, ≤ ~1 MB of base64". A target the app sets itself, not a measured limit: Apps
// Script documents none, and the community figure is 50 MB.
export const PHOTO_MAX_B64 = 1_000_000;
// Code.gs refuses a photo over 2,000,000 characters of base64 as `photo_too_large`, for good (apps-script/README.md).
export const SHEET_MAX_B64 = 2_000_000;
// SPEC.md screen 6: "up to 3 photos".
export const MAX_PHOTOS = 3;

// What to try, in order, until a photo's base64 fits PHOTO_MAX_B64. The first step is the SPEC's setting, which
// the photo research measured at well under the target; the steps after it are picked (@unvalidated) for the rare
// photo that comes out over, and the last is small enough (800 px at 0.5) to sit far below SHEET_MAX_B64. If even
// the last is over PHOTO_MAX_B64 it is sent anyway: that target is soft, the Sheet's limit is twice it.
export const ENCODE_PLAN = [
  { max: PHOTO_MAX_SIDE, quality: PHOTO_QUALITY },
  { max: PHOTO_MAX_SIDE, quality: 0.6 },
  { max: 1200, quality: 0.6 },
  { max: 800, quality: 0.5 },
];

/**
 * The size to draw a `width`×`height` image at so its long side is at most `max`, keeping its shape and never
 * enlarging it. Each side is rounded to whole pixels and is at least 1.
 */
export function fitWithin(width, height, max = PHOTO_MAX_SIDE) {
  if (!(width > 0 && height > 0)) throw new RangeError(`Image has no size: ${width}×${height}`);
  const scale = Math.min(1, max / Math.max(width, height));
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
    scale,
  };
}

/** How many base64 characters `byteLength` bytes become (padding included). */
export function base64Length(byteLength) {
  return 4 * Math.ceil(byteLength / 3);
}

/** Base64 (no `data:` prefix) of a Uint8Array, in chunks so a large photo does not overflow the call stack. */
export function bytesToBase64(bytes) {
  let binary = '';
  const CHUNK = 0x8000; // 32 768 arguments per String.fromCharCode call stays far below engine argument limits
  for (let i = 0; i < bytes.length; i += CHUNK) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
  }
  return btoa(binary);
}

/** Base64 of a Blob's bytes, as `data_b64` in the photo request. */
export async function blobToBase64(blob) {
  return bytesToBase64(new Uint8Array(await blob.arrayBuffer()));
}

async function decode(file) {
  // EXIF orientation must be applied before the pixels are redrawn, because the re-encoded JPEG carries no EXIF
  // to rotate it later. createImageBitmap with 'from-image' does that; an <img> does it by default.
  if (typeof createImageBitmap === 'function') {
    try {
      return await createImageBitmap(file, { imageOrientation: 'from-image' });
    } catch {
      // fall back to <img>, which decodes some formats createImageBitmap refuses in some engines
    }
  }
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.decoding = 'async';
    img.src = url;
    await img.decode();
    return img;
  } finally {
    URL.revokeObjectURL(url);
  }
}

function sizeOf(source) {
  return { width: source.naturalWidth || source.width, height: source.naturalHeight || source.height };
}

async function encode(source, { max, quality }) {
  const { width: w0, height: h0 } = sizeOf(source);
  const { width, height } = fitWithin(w0, h0, max);
  let canvas;
  if (typeof OffscreenCanvas === 'function') {
    canvas = new OffscreenCanvas(width, height);
  } else {
    canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext('2d');
  // JPEG has no transparency: a transparent PNG would otherwise come out black where it was clear.
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, width, height);
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(source, 0, 0, width, height);
  if (canvas.convertToBlob) return canvas.convertToBlob({ type: 'image/jpeg', quality });
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not encode the photo'))), 'image/jpeg', quality),
  );
}

/**
 * A chosen photo (File or Blob) as a JPEG Blob no more than PHOTO_MAX_SIDE on its long side, at PHOTO_QUALITY,
 * stepping down through ENCODE_PLAN only if the result's base64 would pass PHOTO_MAX_B64.
 */
export async function resizeToJpeg(file, { plan = ENCODE_PLAN, maxB64 = PHOTO_MAX_B64 } = {}) {
  const source = await decode(file);
  try {
    let blob = null;
    for (const step of plan) {
      blob = await encode(source, step);
      if (base64Length(blob.size) <= maxB64) break;
    }
    return blob;
  } finally {
    source.close?.(); // ImageBitmap holds decoded pixels until closed
  }
}
