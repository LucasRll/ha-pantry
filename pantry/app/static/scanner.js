// Reads barcodes from the live camera or from a single photo. These pictures never leave the device.
const NATIVE_FORMATS = ["ean_13", "ean_8", "upc_a"];
let decoder = null;

async function nativeDecoder() {
  if (!("BarcodeDetector" in window)) return null;
  try {
    const supported = await window.BarcodeDetector.getSupportedFormats();
    const formats = NATIVE_FORMATS.filter((f) => supported.includes(f));
    if (!formats.length) return null;
    const detector = new window.BarcodeDetector({ formats });
    return async (canvas) => (await detector.detect(canvas))[0]?.rawValue || null;
  } catch {
    return null;
  }
}

async function zxingDecoder() {
  // Loaded on first use only (about 1 MB WebAssembly)
  const mod = await import("./vendor/zxing/es/reader/index.js");
  const wasmUrl = new URL("./vendor/zxing/zxing_reader.wasm", import.meta.url).href;
  await mod.prepareZXingModule({
    overrides: { locateFile: (path, prefix) => (path.endsWith(".wasm") ? wasmUrl : prefix + path) },
    fireImmediately: true,
  });
  return async (canvas) => {
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    const results = await mod.readBarcodes(ctx.getImageData(0, 0, canvas.width, canvas.height),
      { formats: ["EANUPC"], tryHarder: true, maxNumberOfSymbols: 1 });
    return results.find((r) => r.isValid)?.text || null;
  };
}

export async function loadDecoder() {
  decoder = decoder || await nativeDecoder() || await zxingDecoder();
}

export const liveCameraAllowed = () => window.isSecureContext && Boolean(navigator.mediaDevices?.getUserMedia);

function draw(source, w, h, maxSide, crop) {
  const cw = Math.round(w * crop[0]);
  const ch = Math.round(h * crop[1]);
  const scale = Math.min(1, maxSide / Math.max(cw, ch));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(cw * scale);
  canvas.height = Math.round(ch * scale);
  canvas.getContext("2d", { willReadFrequently: true })
    .drawImage(source, (w - cw) / 2, (h - ch) / 2, cw, ch, 0, 0, canvas.width, canvas.height);
  return canvas;
}

/** Reads the current video frame, only the middle part where the frame is shown. */
export async function readVideo(video) {
  if (!video.videoWidth) return null;
  return decoder(draw(video, video.videoWidth, video.videoHeight, 1280, [0.9, 0.6]));
}

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => { URL.revokeObjectURL(url); resolve(img); };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("image")); };
    img.src = url;
  });
}

/** Scales a photo down for the recognition on the server. Returns base64 JPEG. */
export async function shrinkPhoto(file) {
  const img = await loadImage(file);
  return draw(img, img.naturalWidth, img.naturalHeight, 1024, [1, 1]).toDataURL("image/jpeg", 0.85).split(",")[1];
}

/** Tries several sizes and the middle of the picture, because phone photos are large and often blurry. */
export async function readPhoto(file) {
  const img = await loadImage(file);
  for (const [side, crop] of [[1600, [1, 1]], [1000, [1, 1]], [1600, [0.6, 0.6]], [2600, [1, 1]]]) {
    const code = await decoder(draw(img, img.naturalWidth, img.naturalHeight, side, crop));
    if (code) return code;
  }
  return null;
}
