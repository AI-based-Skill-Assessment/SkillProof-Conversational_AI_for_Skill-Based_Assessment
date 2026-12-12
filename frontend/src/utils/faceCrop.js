/**
 * Small face crop + 5 landmarks for the server's ArcFace check
 * (backend/app/core/arcface.py aligns and embeds it).
 *
 * Built from the detection face-api.js already made, so it costs one canvas
 * draw and a JPEG encode (~2-5 ms) — no extra detection.
 *
 * Coordinates: face-api measures the RAW camera frame (the on-screen preview is
 * only mirrored with CSS), and the crop is drawn from that same raw frame, so
 * the landmarks line up with the pixels the server receives.
 */

const MAX_SIDE = 224;      // crop is scaled down to at most 224x224 (~10-20 KB JPEG)
const MARGIN = 0.6;        // square side = face box * 1.6, so the alignment has context
const JPEG_QUALITY = 0.85;

let canvas = null;

function mean(points) {
  let x = 0;
  let y = 0;
  for (const p of points) { x += p.x; y += p.y; }
  return [x / points.length, y / points.length];
}

/**
 * @param {HTMLVideoElement|HTMLImageElement|HTMLCanvasElement} source
 * @param {object} det face-api result with .detection.box (or .box) and .landmarks
 * @returns {{image: string, landmarks: number[][]} | null}
 */
export function faceCrop(source, det) {
  try {
    const box = det?.detection?.box || det?.box;
    const pts = det?.landmarks?.positions;
    if (!box || !pts || pts.length < 68) return null;
    const srcW = source.videoWidth || source.naturalWidth || source.width;
    const srcH = source.videoHeight || source.naturalHeight || source.height;
    if (!srcW || !srcH) return null;

    // Square region around the face, kept inside the frame
    const side = Math.min(Math.max(box.width, box.height) * (1 + MARGIN), srcW, srcH);
    const cx = box.x + box.width / 2;
    const cy = box.y + box.height / 2;
    const sx = Math.min(Math.max(0, cx - side / 2), srcW - side);
    const sy = Math.min(Math.max(0, cy - side / 2), srcH - side);
    const scale = Math.min(1, MAX_SIDE / side);
    const out = Math.max(1, Math.round(side * scale));

    if (!canvas) canvas = document.createElement('canvas');
    canvas.width = out;
    canvas.height = out;
    canvas.getContext('2d').drawImage(source, sx, sy, side, side, 0, 0, out, out);

    // ArcFace order: left eye, right eye, nose tip, left mouth corner, right mouth corner (image left/right)
    const five = [mean(pts.slice(36, 42)), mean(pts.slice(42, 48)), [pts[30].x, pts[30].y], [pts[48].x, pts[48].y], [pts[54].x, pts[54].y]];
    const landmarks = five.map(([x, y]) => [
      Math.round((x - sx) * scale * 100) / 100,
      Math.round((y - sy) * scale * 100) / 100,
    ]);
    // Face partly outside the camera frame: aligning it would use missing
    // pixels, so skip ArcFace for this frame (the server uses face-api instead).
    if (landmarks.some(([x, y]) => x < 0 || y < 0 || x > out || y > out)) return null;
    return { image: canvas.toDataURL('image/jpeg', JPEG_QUALITY), landmarks };
  } catch {
    return null; // never block a check on the crop; the server falls back to face-api
  }
}
