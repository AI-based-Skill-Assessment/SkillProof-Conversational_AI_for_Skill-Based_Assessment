/**
 * Is this camera frame good enough to judge identity on?
 *
 * face-api.js descriptors from a dark, distant, turned or half-detected face
 * are unreliable, and comparing them with the registration photo produced most
 * of the pilot study's false "face mismatch" flags. Such frames are skipped
 * (not counted as a mismatch) and the candidate gets a hint instead.
 *
 * Used for the identity check during the interview and at face registration.
 */
import { headPose } from './faceProctor.js';

export const FACE_QUALITY = {
  minScore: 0.5,          // detector confidence
  minFaceWidth: 0.16,     // face width as a share of the frame width
  yaw: [0.3, 0.7],        // 0.5 = facing the camera (see faceProctor.headPose)
  pitch: [0.18, 0.78],
  luma: [45, 215],        // mean brightness of the face, 0-255
};

let lumaCanvas = null;

/** Mean brightness (0-255) of the face box, sampled on a tiny 24x24 canvas. */
export function faceLuma(video, box) {
  try {
    if (!video || !box || !video.videoWidth) return null;
    if (!lumaCanvas) {
      lumaCanvas = document.createElement('canvas');
      lumaCanvas.width = 24;
      lumaCanvas.height = 24;
    }
    const ctx = lumaCanvas.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(video, box.x, box.y, box.width, box.height, 0, 0, 24, 24);
    const { data } = ctx.getImageData(0, 0, 24, 24);
    let sum = 0;
    for (let i = 0; i < data.length; i += 4) {
      sum += 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    }
    return sum / (data.length / 4);
  } catch {
    return null; // e.g. a tainted canvas; don't block the check on this
  }
}

/**
 * @param {object} det  face-api.js result with .detection (or .score/.box) and .landmarks
 * @param {HTMLVideoElement} video
 * @returns {{ ok: boolean, reason?: string, hint?: string }}
 */
export function frameQuality(det, video, limits = FACE_QUALITY) {
  const detection = det?.detection || det;
  const score = detection?.score ?? detection?._score;
  const box = detection?.box || detection?._box;
  if (!detection || !box) return { ok: false, reason: 'no_face', hint: 'Keep your face in view.' };

  if (typeof score === 'number' && score < limits.minScore) {
    return { ok: false, reason: 'unclear', hint: 'Your face is not clearly visible. Face the camera in good light.' };
  }
  const width = video?.videoWidth || 0;
  if (width && box.width / width < limits.minFaceWidth) {
    return { ok: false, reason: 'too_far', hint: 'Move a little closer to the camera.' };
  }
  const pose = headPose(det?.landmarks?.positions);
  if (pose) {
    if (pose.yaw < limits.yaw[0] || pose.yaw > limits.yaw[1] || pose.pitch < limits.pitch[0] || pose.pitch > limits.pitch[1]) {
      return { ok: false, reason: 'turned', hint: 'Look straight at the camera.' };
    }
  }
  const luma = faceLuma(video, box);
  if (luma !== null) {
    if (luma < limits.luma[0]) return { ok: false, reason: 'too_dark', hint: 'Your face is too dark. Move into better light.' };
    if (luma > limits.luma[1]) return { ok: false, reason: 'too_bright', hint: 'Too much light on your face. Avoid a bright light or window behind the camera.' };
  }
  return { ok: true };
}
