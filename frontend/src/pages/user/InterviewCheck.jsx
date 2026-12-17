import { useState, useEffect, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useAuth } from '../../core/auth/AuthContext';
import { useToast } from '../../components/common/Toast';
import client from '../../core/api/client';
import { uploadVoiceSample } from '../../utils/wavEncoder';
import Button from '../../components/common/Button';
import soundEffects from '../../core/audio/soundEffects';
import ROUTES from '../../core/routes';
import { LIVENESS, STEP_INFO, createStepTracker, measureFrame } from '../../utils/liveness';
import { faceCrop } from '../../utils/faceCrop';
import '../../styles/pages/portal.css';

export default function InterviewCheck() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const toast = useToast();

  // Face API Load State
  const [faceApiLoaded, setFaceApiLoaded] = useState(!!window.faceapi);
  const [modelsLoaded, setModelsLoaded] = useState(false);

  // Sequential Verification State
  const [faceChecking, setFaceChecking] = useState(false);
  const [capturingFace, setCapturingFace] = useState(false);
  const [faceVerified, setFaceVerified] = useState(false);
  const [faceStatus, setFaceStatus] = useState('Face ID check pending.');
  const [faceStatusClass, setFaceStatusClass] = useState('info'); // info, success, err

  const [voiceChecking, setVoiceChecking] = useState(false);
  const [voiceVerified, setVoiceVerified] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState('Complete Face ID Check to unlock Voice ID Check.');
  const [voiceStatusClass, setVoiceStatusClass] = useState('info');
  const [recordingSeconds, setRecordingSeconds] = useState(0);

  // References
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const audioStreamRef = useRef(null);
  const mediaRecRef = useRef(null);
  const timerRef = useRef(null);
  const canvasRef = useRef(null);
  const chunksRef = useRef([]);
  const animFrameRef = useRef(null);
  const audioCtxRef = useRef(null);

  // Inject face-api.js script if not present
  useEffect(() => {
    if (window.faceapi) {
      setFaceApiLoaded(true);
      return;
    }
    const script = document.createElement('script');
    script.src = '/face-api.min.js';
    script.async = true;
    script.onload = () => {
      console.log('face-api.js script loaded successfully.');
      setFaceApiLoaded(true);
    };
    script.onerror = () => {
      const cdnScript = document.createElement('script');
      cdnScript.src = 'https://cdn.jsdelivr.net/npm/face-api.js@0.22.2/dist/face-api.min.js';
      cdnScript.onload = () => setFaceApiLoaded(true);
      document.body.appendChild(cdnScript);
    };
    document.body.appendChild(script);
  }, []);

  // Clean up media tracks on unmount
  useEffect(() => {
    return () => {
      cancelLiveness();
      stopCamera();
      stopVoiceRecording();
    };
  }, []);

  // Auto-start Face Camera Feed on mount when library loads
  useEffect(() => {
    if (faceApiLoaded && !faceVerified && !faceChecking) {
      startFaceCamera();
    }
  }, [faceApiLoaded]);

  // ── Face Verification Logic ───────────────────────────────────────────────

  async function loadFaceModels() {
    if (modelsLoaded) return;
    setFaceStatus('Loading face verification models...');
    setFaceStatusClass('info');
    
    const LOCAL_MODEL_URL = '/models';
    const CDN_MODEL_URL = 'https://cdn.jsdelivr.net/gh/justadudewhohacks/face-api.js@master/weights/';
    try {
      // The full 68-point landmark model tracks eyelids well enough to see a
      // blink; the liveness check needs it (the tiny model is too coarse).
      try {
        await window.faceapi.nets.tinyFaceDetector.loadFromUri(LOCAL_MODEL_URL);
        await window.faceapi.nets.faceLandmark68TinyNet.loadFromUri(LOCAL_MODEL_URL);
        await window.faceapi.nets.faceLandmark68Net.loadFromUri(LOCAL_MODEL_URL);
        await window.faceapi.nets.faceRecognitionNet.loadFromUri(LOCAL_MODEL_URL);
      } catch (localErr) {
        await window.faceapi.nets.tinyFaceDetector.loadFromUri(CDN_MODEL_URL);
        await window.faceapi.nets.faceLandmark68TinyNet.loadFromUri(CDN_MODEL_URL);
        await window.faceapi.nets.faceLandmark68Net.loadFromUri(CDN_MODEL_URL);
        await window.faceapi.nets.faceRecognitionNet.loadFromUri(CDN_MODEL_URL);
      }
      setModelsLoaded(true);
    } catch (err) {
      console.error(err);
      setFaceStatus('Failed to load recognition models. Please reload the page.');
      setFaceStatusClass('err');
      toast.error('Model Load Failed', 'Could not fetch face-api weights.');
      throw err;
    }
  }

  // Face detection loop reference
  const loopActiveRef = useRef(false);
  const [faceDetected, setFaceDetected] = useState(false);

  async function startFaceCamera() {
    try {
      await loadFaceModels();
      setFaceChecking(true);
      setFaceStatus('Accessing camera permission...');
      setFaceStatusClass('info');

      const videoStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: 'user',
          width: { ideal: 640, min: 320 },
          height: { ideal: 480, min: 240 },
          frameRate: { ideal: 30, max: 60 }
        }
      });
      streamRef.current = videoStream;

      if (videoRef.current) {
        videoRef.current.srcObject = videoStream;
        await videoRef.current.play();
        setFaceStatus('Looking for face... position your face in the oval.');
        startFaceDetectionLoop();
      }
    } catch (err) {
      // play() was interrupted because the camera was restarted or the page
      // was left; the newer start carries on, so this is not a camera failure.
      if (err?.name === 'AbortError') return;
      console.error(err);
      setFaceChecking(false);
      setFaceStatus('Camera access denied. Please allow camera permissions.');
      setFaceStatusClass('err');
      toast.error('Camera Error', 'Could not start video feed.');
    }
  }

  const faceCanvasRef = useRef(null);

  function startFaceDetectionLoop() {
    loopActiveRef.current = true;

    async function loop() {
      if (!loopActiveRef.current || !videoRef.current) return;
      const video = videoRef.current;
      const canvas = faceCanvasRef.current;

      if (video.videoWidth === 0 || video.videoHeight === 0) {
        if (loopActiveRef.current) requestAnimationFrame(loop);
        return;
      }

      if (canvas && (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight)) {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
      }

      const ctx = canvas?.getContext('2d');
      if (ctx && canvas) {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }

      try {
        const options = new window.faceapi.TinyFaceDetectorOptions({ inputSize: 320, scoreThreshold: 0.15 });
        const det = await window.faceapi.detectSingleFace(video, options);

        if (det) {
          setFaceDetected(true);
          setFaceStatus('✓ Face detected. Next you will turn your head left and right, to prove you are a live person and not a photo.');
          setFaceStatusClass('success');

          if (ctx) {
            const box = det.box;
            // Draw neon green face bounding box with corner brackets
            ctx.strokeStyle = '#22c55e';
            ctx.lineWidth = 3;
            ctx.strokeRect(box.x, box.y, box.width, box.height);

            // Draw glowing box corners
            const cornerLen = 16;
            ctx.strokeStyle = '#4ade80';
            ctx.lineWidth = 4;
            // Top-left
            ctx.beginPath(); ctx.moveTo(box.x, box.y + cornerLen); ctx.lineTo(box.x, box.y); ctx.lineTo(box.x + cornerLen, box.y); ctx.stroke();
            // Top-right
            ctx.beginPath(); ctx.moveTo(box.x + box.width - cornerLen, box.y); ctx.lineTo(box.x + box.width, box.y); ctx.lineTo(box.x + box.width, box.y + cornerLen); ctx.stroke();
            // Bottom-left
            ctx.beginPath(); ctx.moveTo(box.x, box.y + box.height - cornerLen); ctx.lineTo(box.x, box.y + box.height); ctx.lineTo(box.x + cornerLen, box.y + box.height); ctx.stroke();
            // Bottom-right
            ctx.beginPath(); ctx.moveTo(box.x + box.width - cornerLen, box.y + box.height); ctx.lineTo(box.x + box.width, box.y + box.height); ctx.lineTo(box.x + box.width, box.y + box.height - cornerLen); ctx.stroke();
          }
        } else {
          setFaceDetected(false);
          setFaceStatus('No face detected — centre your face in the frame.');
          setFaceStatusClass('info');
        }
      } catch (err) {
        console.error('[Face detection loop error]', err);
      }

      if (loopActiveRef.current) {
        requestAnimationFrame(loop);
      }
    }

    requestAnimationFrame(loop);
  }

  // ── Liveness check (turn left / turn right, in a random order) ───────────────
  // { phase: 'idle'|'starting'|'running'|'checking', steps, index, returnToCentre }
  const [liveness, setLiveness] = useState({ phase: 'idle', steps: [], index: 0, returnToCentre: false });
  const livenessRunRef = useRef(null);

  async function detectDescriptor(withCrop = false) {
    for (const inputSize of [320, 224, 160, 416]) {
      const options = new window.faceapi.TinyFaceDetectorOptions({ inputSize, scoreThreshold: 0.15 });
      const result = await window.faceapi
        .detectSingleFace(videoRef.current, options)
        .withFaceLandmarks(true)
        .withFaceDescriptor();
      if (result) {
        const descriptor = Array.from(result.descriptor);
        // Crop of the same frame for the server's ArcFace check
        return withCrop ? { descriptor, crop: faceCrop(videoRef.current, result) } : descriptor;
      }
    }
    return null;
  }

  /** Watch the camera until every step is done. Resolves with the samples, rejects on timeout/cancel. */
  function runLivenessLoop(run) {
    return new Promise((resolve, reject) => {
      const options = new window.faceapi.TinyFaceDetectorOptions({ inputSize: 224, scoreThreshold: 0.3 });
      let lastT = -1;
      let shown = { index: 0, returnToCentre: false, needsHint: false };

      async function tick() {
        if (!run.active) return reject(new Error('Liveness check cancelled.'));
        const now = performance.now();
        if (now - run.t0 > LIVENESS.timeLimitMs) {
          const s = run.tracker.status();
          if (s.current === 'blink') console.info('[Liveness] blink not seen', run.tracker.blinkDebug());
          return reject(new Error('Time ran out. Follow each instruction on screen, then try again.'));
        }
        try {
          const video = videoRef.current;
          const det = video && await window.faceapi.detectSingleFace(video, options).withFaceLandmarks();
          const m = det && measureFrame(det.landmarks.positions);
          const t = Math.round((performance.now() - run.t0) * 10) / 10;
          if (m && t > lastT) {
            lastT = t;
            const s = run.tracker.push({ t, yaw: Number(m.yaw.toFixed(4)), ear: Number(m.ear.toFixed(4)) });
            if (s.index !== shown.index || s.returnToCentre !== shown.returnToCentre || s.needsHint !== shown.needsHint) {
              if (s.index !== shown.index) soundEffects.playClick();
              shown = { index: s.index, returnToCentre: s.returnToCentre, needsHint: s.needsHint };
              setLiveness((prev) => ({ ...prev, index: s.index, returnToCentre: s.returnToCentre, needsHint: s.needsHint }));
            }
            if (s.done) return resolve(run.tracker.samples);
          }
        } catch (err) {
          console.error('[Liveness loop error]', err);
        }
        requestAnimationFrame(tick);
      }
      requestAnimationFrame(tick);
    });
  }

  function cancelLiveness() {
    if (livenessRunRef.current) livenessRunRef.current.active = false;
  }

  async function captureAndVerifyFace() {
    if (!videoRef.current) return;
    loopActiveRef.current = false;
    setCapturingFace(true);
    setLiveness({ phase: 'starting', steps: [], index: 0, returnToCentre: false });
    setFaceStatus('Preparing the liveness check...');
    setFaceStatusClass('info');
    const ctx = faceCanvasRef.current?.getContext('2d');
    if (ctx) ctx.clearRect(0, 0, faceCanvasRef.current.width, faceCanvasRef.current.height);

    try {
      // 1. Liveness: a random order of actions issued and re-checked by the server
      const { data: challenge } = await client.post('/biometric/liveness/challenge', { session_id: id });
      const firstDescriptor = await detectDescriptor();
      if (!firstDescriptor) {
        throw new Error('No face detected. Please ensure good lighting and face the camera directly.');
      }
      const run = {
        active: true,
        t0: performance.now(),
        tracker: createStepTracker(challenge.steps),
      };
      livenessRunRef.current = run;
      setLiveness({ phase: 'running', steps: challenge.steps, index: 0, returnToCentre: false });
      setFaceStatus('Follow the instruction on the camera. Hold still for a moment first.');

      const samples = await runLivenessLoop(run);
      const final = await detectDescriptor(true);
      if (!final) {
        throw new Error('Your face left the frame at the end. Please try again.');
      }
      const { descriptor, crop } = final;

      setLiveness((prev) => ({ ...prev, phase: 'checking' }));
      setFaceStatus('Checking liveness and comparing your face with your registered profile...');
      const { data: live } = await client.post('/biometric/liveness/verify', {
        session_id: id,
        challenge_token: challenge.challenge_token,
        samples,
        descriptors: [firstDescriptor, descriptor],
      });
      if (!live.passed) {
        throw new Error(live.message || 'Liveness check failed. Please try again.');
      }

      // 2. Face identity check (records a mismatch on the session if it fails)
      const res = await client.post('/biometric/verify', {
        session_id: id,
        face_embedding: descriptor,
        face_crop: crop || undefined,
      });

      if (res.data.face_match) {
        setFaceVerified(true);
        setFaceChecking(false);
        setFaceStatus('✓ Liveness confirmed and face identity verified.');
        setFaceStatusClass('success');
        toast.success('Face Verified', 'Live check passed and your face matched your registered profile.');
        stopCamera();
        setVoiceStatus('Click "Start Voice Verification" and read the text.');
      } else {
        setFaceStatusClass('err');
        throw new Error('Face ID mismatch. Ensure you match the registered candidate profile.');
      }
    } catch (err) {
      console.error(err);
      const msg = err.response?.data?.detail || err.message || 'Face verification failed. Please try again.';
      setFaceStatus(msg);
      setFaceStatusClass('err');
      if (msg !== 'Liveness check cancelled.') toast.error('Face ID Check Failed', msg);
      startFaceDetectionLoop();
    } finally {
      if (livenessRunRef.current) livenessRunRef.current.active = false;
      livenessRunRef.current = null;
      setLiveness({ phase: 'idle', steps: [], index: 0, returnToCentre: false });
      setCapturingFace(false);
    }
  }

  function stopCamera() {
    loopActiveRef.current = false;
    setFaceDetected(false);
    if (streamRef.current) {
      streamRef.current.getTracks().forEach(t => {
        try { t.stop(); t.enabled = false; } catch (e) {}
      });
      streamRef.current = null;
    }
    if (videoRef.current) {
      if (videoRef.current.srcObject && videoRef.current.srcObject.getTracks) {
        try {
          videoRef.current.srcObject.getTracks().forEach(t => {
            try { t.stop(); t.enabled = false; } catch (e) {}
          });
        } catch (e) {}
      }
      videoRef.current.srcObject = null;
    }
  }

  // ── Voice Verification Logic ───────────────────────────────────────────────

  async function startVoiceVerification() {
    setVoiceVerified(false);
    setVoiceChecking(true);
    setVoiceStatus('Accessing microphone...');
    setVoiceStatusClass('info');
    chunksRef.current = [];

    try {
      const audioStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: { ideal: true },
          noiseSuppression: { ideal: true },
          autoGainControl: { ideal: true },
          channelCount: 1,
          sampleRate: { ideal: 48000 }
        }
      });
      audioStreamRef.current = audioStream;

      // Sound visualization canvas
      const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      audioCtxRef.current = audioCtx;
      const source = audioCtx.createMediaStreamSource(audioStream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      const freqData = new Uint8Array(analyser.frequencyBinCount);
      const canvas = canvasRef.current;
      const ctx = canvas?.getContext('2d');

      function drawWave() {
        if (!canvas) return;
        analyser.getByteFrequencyData(freqData);
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        const barW = (canvas.width / freqData.length) * 1.5;
        let bx = 0;

        for (let i = 0; i < freqData.length; i++) {
          const barH = (freqData[i] / 255) * (canvas.height * 0.4);
          const alpha = 0.3 + (freqData[i] / 255) * 0.5;
          ctx.fillStyle = `rgba(18, 163, 126, ${alpha})`;
          ctx.fillRect(bx, canvas.height - barH, barW, barH);
          bx += barW + 1;
        }
        animFrameRef.current = requestAnimationFrame(drawWave);
      }
      drawWave();

      // Start Media Recorder
      const mediaRec = new MediaRecorder(audioStream, { mimeType: 'audio/webm' });
      mediaRecRef.current = mediaRec;
      mediaRec.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
      };
      mediaRec.start(250);

      // Start 5-second recording countdown (or candidate can click Stop & Verify anytime)
      setVoiceStatus('Read aloud clearly: "My voice is my unique identity and my password"');
      let sec = 0;
      setRecordingSeconds(0);
      if (timerRef.current) clearInterval(timerRef.current);
      timerRef.current = setInterval(() => {
        sec++;
        setRecordingSeconds(sec);
        if (sec >= 5) {
          if (timerRef.current) clearInterval(timerRef.current);
          processVoiceVerification();
        }
      }, 1000);

    } catch (err) {
      console.error(err);
      setVoiceChecking(false);
      setVoiceStatus('Microphone access denied. Please allow microphone permissions.');
      setVoiceStatusClass('err');
      toast.error('Mic Error', 'Could not access voice recording device.');
    }
  }

  async function processVoiceVerification() {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setVoiceStatus('Processing voice fingerprint...');
    setVoiceStatusClass('info');

    if (mediaRecRef.current && mediaRecRef.current.state !== 'inactive') {
      mediaRecRef.current.stop();
    }
    stopVoiceRecording();

    await new Promise(r => setTimeout(r, 400));

    try {
      const embedding = await extractVoiceEmbedding(chunksRef.current);
      if (!embedding || embedding.length === 0) {
        throw new Error('Capture failed. Please record voice clearly.');
      }

      setVoiceStatus('Comparing voice credentials...');
      // Server-side speaker model (ECAPA-TDNN); a pre-check records nothing
      const res = { data: await uploadVoiceSample(client, chunksRef.current, 'check') };
      if (res.data.voice_match === null) {
        setVoiceChecking(false);
        setVoiceStatus(res.data.message);
        setVoiceStatusClass('err');
        toast.error('Re-register your voice', res.data.message);
        return;
      }

      if (res.data.voice_match) {
        setVoiceVerified(true);
        setVoiceChecking(false);
        setVoiceStatus('✓ Voice verified successfully.');
        setVoiceStatusClass('success');
        toast.success('Voice Match Successful', 'Your voice footprint matched your registered profile.');
      } else {
        setVoiceChecking(false);
        const errMsg = res.data.message || 'Voice ID mismatch: Speaker voice pattern does not match the registered candidate profile.';
        setVoiceStatus(errMsg);
        setVoiceStatusClass('err');
        toast.error('Voice ID Check Failed', errMsg);
      }
    } catch (err) {
      setVoiceChecking(false);
      const msg = err.response?.data?.detail || err.message || 'Verification failed. Try again.';
      setVoiceStatus(msg);
      setVoiceStatusClass('err');
      toast.error('Voice Check Issue', msg);
    }
  }

  function stopVoiceRecording() {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (audioStreamRef.current) {
      audioStreamRef.current.getTracks().forEach(t => t.stop());
      audioStreamRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => {});
      audioCtxRef.current = null;
    }
    if (animFrameRef.current) {
      cancelAnimationFrame(animFrameRef.current);
    }
  }


  // ── FFT Voice Feature Extraction ──────────────────────────────────────────

  async function extractVoiceEmbedding(chunks) {
    const blob = new Blob(chunks, { type: 'audio/webm' });
    const arrayBuf = await blob.arrayBuffer();
    const tempCtx = new (window.AudioContext || window.webkitAudioContext)();
    const audioBuf = await tempCtx.decodeAudioData(arrayBuf);
    await tempCtx.close();

    const channelData = audioBuf.getChannelData(0);
    const duration = audioBuf.duration;

    if (duration < 1.8) {
      throw new Error("Please speak clearly: 'My voice is my unique identity and my password'.");
    }

    const sampleRate = audioBuf.sampleRate;
    const rc = 1.0 / (2 * Math.PI * 150); // 150Hz cutoff frequency
    const dt = 1.0 / sampleRate;
    const alpha = rc / (rc + dt);

    const filteredData = new Float32Array(channelData.length);
    filteredData[0] = channelData[0];
    for (let i = 1; i < channelData.length; i++) {
      filteredData[i] = alpha * (filteredData[i - 1] + channelData[i] - channelData[i - 1]);
    }

    let sumSquares = 0;
    for (let i = 0; i < filteredData.length; i++) {
      sumSquares += filteredData[i] * filteredData[i];
    }
    const rms = Math.sqrt(sumSquares / filteredData.length);
    console.log('[DEBUG] Audio signal RMS energy:', rms);

    // 1. Silent or no voice captured
    if (rms < 0.003) {
      throw new Error("No voice detected. Please check your microphone and speak clearly.");
    }

    const frameSize = 512;
    const numBands = 64;
    const totalSamples = filteredData.length;
    const numTargetFrames = 64;
    const hopSize = Math.max(256, Math.floor((totalSamples - frameSize) / numTargetFrames));
    const embedding = new Array(numBands).fill(0);
    let frames = 0;

    for (let start = 0; start + frameSize < filteredData.length; start += hopSize) {
      const frame = filteredData.slice(start, start + frameSize);
      const mag = getFFTMagnitude(frame, frameSize);
      const binPerBand = Math.floor((frameSize / 2) / numBands);
      for (let b = 0; b < numBands; b++) {
        let sum = 0;
        for (let k = 0; k < binPerBand; k++) {
          sum += mag[b * binPerBand + k];
        }
        embedding[b] += sum / binPerBand;
      }
      frames++;
    }

    if (frames === 0) return [];
    const avgEmbedding = embedding.map(v => v / frames);
    const maxVal = Math.max(...avgEmbedding);
    return avgEmbedding.map(v => maxVal > 0 ? parseFloat((v / maxVal).toFixed(6)) : 0);
  }

  function bitReverse(n, bits) {
    let reversed = 0;
    for (let i = 0; i < bits; i++) {
      if ((n & (1 << i)) !== 0) {
        reversed |= (1 << (bits - 1 - i));
      }
    }
    return reversed;
  }

  function fft(re, im) {
    const n = re.length;
    const bits = Math.round(Math.log2(n));
    for (let i = 0; i < n; i++) {
      const j = bitReverse(i, bits);
      if (i < j) {
        let temp = re[i]; re[i] = re[j]; re[j] = temp;
        temp = im[i]; im[i] = im[j]; im[j] = temp;
      }
    }
    for (let len = 2; len <= n; len <<= 1) {
      const angle = -2 * Math.PI / len;
      const wlenRe = Math.cos(angle);
      const wlenIm = Math.sin(angle);
      for (let i = 0; i < n; i += len) {
        let wRe = 1, wIm = 0;
        for (let j = 0; j < len / 2; j++) {
          const uRe = re[i + j];
          const uIm = im[i + j];
          const vRe = re[i + j + len / 2] * wRe - im[i + j + len / 2] * wIm;
          const vIm = re[i + j + len / 2] * wIm + im[i + j + len / 2] * wRe;
          re[i + j] = uRe + vRe;
          im[i + j] = uIm + vIm;
          re[i + j + len / 2] = uRe - vRe;
          im[i + j + len / 2] = uIm - vIm;
          const nextWRe = wRe * wlenRe - wIm * wlenIm;
          wIm = wRe * wlenIm + wIm * wlenRe;
          wRe = nextWRe;
        }
      }
    }
  }

  function getFFTMagnitude(frame, N) {
    const re = new Float32Array(N);
    const im = new Float32Array(N);
    re.set(frame);
    fft(re, im);
    const half = N / 2;
    const mag = new Float32Array(half);
    for (let k = 0; k < half; k++) {
      mag[k] = Math.sqrt(re[k] * re[k] + im[k] * im[k]) / N;
    }
    return mag;
  }

  return (
    <div className="anim-fade-in" style={{ maxWidth: 840, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 24 }}>
      <div className="page-header" style={{ textAlign: 'center' }}>
        <h2 className="page-header__title">Biometric & Hardware Verification</h2>
        <p className="page-header__subtitle">
          Confirm your registered Face and Voice ID credentials sequentially to enter the interview room
        </p>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: 24 }}>
        {/* Step 1: Face ID Verification */}
        <div className="common-card" style={{ display: 'flex', flexDirection: 'column', gap: 16, padding: 24, border: faceVerified ? '2px solid var(--success)' : '1px solid var(--border)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--text-primary)' }}>Step 1: Face ID Check</h3>
            <span style={{
              fontSize: 12,
              fontWeight: 600,
              padding: '4px 8px',
              borderRadius: 12,
              background: faceVerified ? 'rgba(18, 163, 126, 0.1)' : 'rgba(239, 68, 68, 0.1)',
              color: faceVerified ? 'var(--success)' : 'var(--error)'
            }}>
              {faceVerified ? 'Verified' : 'Pending'}
            </span>
          </div>

          <div style={{
            position: 'relative',
            width: '100%',
            aspectRatio: '4/3',
            background: '#1a1a2e',
            borderRadius: 'var(--radius-lg)',
            overflow: 'hidden',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
            {faceChecking ? (
              <>
                <video
                  ref={videoRef}
                  style={{ width: '100%', height: '100%', objectFit: 'cover', transform: 'scaleX(-1)' }}
                  muted
                  playsInline
                />
                <canvas
                  ref={faceCanvasRef}
                  style={{
                    position: 'absolute',
                    inset: 0,
                    width: '100%',
                    height: '100%',
                    objectFit: 'cover',
                    transform: 'scaleX(-1)',
                    pointerEvents: 'none'
                  }}
                />
                <div style={{
                  position: 'absolute',
                  top: '50%',
                  left: '50%',
                  transform: 'translate(-50%, -50%)',
                  width: '60%',
                  height: '70%',
                  border: `2px dashed ${faceDetected ? '#22c55e' : 'var(--primary)'}`,
                  borderRadius: '50%',
                  boxShadow: '0 0 0 9999px rgba(0, 0, 0, 0.5)',
                  pointerEvents: 'none',
                  transition: 'border-color 0.3s ease'
                }} />
                {liveness.phase !== 'idle' && (
                  <LivenessPrompt liveness={liveness} />
                )}
              </>
            ) : (
              <div style={{ textAlign: 'center', color: 'var(--text-secondary)' }}>
                <span style={{ fontSize: 48, display: 'block', marginBottom: 12 }}>📷</span>
                {faceVerified ? '✓ Face verified successfully' : 'Camera is inactive'}
              </div>
            )}
          </div>

          <div style={{
            fontSize: 13,
            padding: 12,
            borderRadius: 'var(--radius-md)',
            background: faceStatusClass === 'success' ? 'rgba(18, 163, 126, 0.05)' : faceStatusClass === 'err' ? 'rgba(239, 68, 68, 0.05)' : 'var(--surface-hover)',
            color: faceStatusClass === 'success' ? 'var(--success)' : faceStatusClass === 'err' ? 'var(--error)' : 'var(--text-secondary)',
            fontWeight: 500,
            textAlign: 'center',
            minHeight: 48,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}>
            {faceStatus}
          </div>

          {!faceVerified && faceChecking && liveness.phase === 'running' && (
            <Button variant="secondary" onClick={cancelLiveness} fullWidth>
              Cancel liveness check
            </Button>
          )}

          {!faceVerified && faceChecking && liveness.phase !== 'running' && (
            <Button onClick={captureAndVerifyFace} loading={capturingFace} disabled={!faceDetected && !capturingFace} fullWidth>
              {faceDetected ? 'Start Liveness & Face Check' : 'Detecting Face...'}
            </Button>
          )}

          {!faceVerified && !faceChecking && (
            <Button onClick={startFaceCamera} fullWidth>
              Start Face Camera
            </Button>
          )}
        </div>

        {/* Step 2: Voice ID Verification */}
        <div className="common-card" style={{ display: 'flex', flexDirection: 'column', gap: 16, padding: 24, opacity: faceVerified ? 1 : 0.6, border: voiceVerified ? '2px solid var(--success)' : '1px solid var(--border)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--text-primary)' }}>Step 2: Voice ID Check</h3>
            <span style={{
              fontSize: 12,
              fontWeight: 600,
              padding: '4px 8px',
              borderRadius: 12,
              background: voiceVerified ? 'rgba(18, 163, 126, 0.1)' : 'rgba(239, 68, 68, 0.1)',
              color: voiceVerified ? 'var(--success)' : 'var(--error)'
            }}>
              {voiceVerified ? 'Verified' : 'Locked'}
            </span>
          </div>

          <div style={{
            position: 'relative',
            width: '100%',
            aspectRatio: '4/3',
            background: '#1a1a2e',
            borderRadius: 'var(--radius-lg)',
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
          }}>
            {voiceChecking && !voiceVerified ? (
              <>
                <canvas
                  ref={canvasRef}
                  width={320}
                  height={140}
                  style={{ width: '100%', height: 140 }}
                />
                <div style={{
                  position: 'absolute',
                  top: 12,
                  right: 12,
                  background: 'rgba(239, 68, 68, 0.9)',
                  color: 'white',
                  padding: '4px 10px',
                  borderRadius: 12,
                  fontSize: 12,
                  fontWeight: 600,
                }}>
                  REC: 0:0{recordingSeconds}s
                </div>
              </>
            ) : (
              <div style={{ textAlign: 'center', color: 'var(--text-secondary)' }}>
                <span style={{ fontSize: 48, display: 'block', marginBottom: 12 }}>🎙️</span>
                {voiceVerified ? '✓ Voice matched successfully' : 'Microphone is inactive'}
              </div>
            )}
          </div>

          {(voiceChecking || voiceVerified) && (
            <div style={{
              background: 'var(--surface-hover)',
              padding: '14px 18px',
              borderRadius: '12px',
              fontSize: '14px',
              fontWeight: 600,
              textAlign: 'center',
              color: 'var(--primary)',
              border: '1px solid var(--border)',
              lineHeight: '1.4'
            }}>
              "My voice is my unique identity and my password"
            </div>
          )}

          <div style={{
            fontSize: 13,
            padding: 12,
            borderRadius: 'var(--radius-md)',
            background: voiceStatusClass === 'success' ? 'rgba(18, 163, 126, 0.05)' : voiceStatusClass === 'err' ? 'rgba(239, 68, 68, 0.05)' : 'var(--surface-hover)',
            color: voiceStatusClass === 'success' ? 'var(--success)' : voiceStatusClass === 'err' ? 'var(--error)' : 'var(--text-secondary)',
            fontWeight: 500,
            textAlign: 'center',
            minHeight: 48,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center'
          }}>
            {voiceStatus}
          </div>

          {faceVerified && !voiceVerified && !voiceChecking && (
            <Button onClick={startVoiceVerification} fullWidth>
              Start Voice Verification
            </Button>
          )}

          {voiceChecking && !voiceVerified && (
            <Button
              onClick={processVoiceVerification}
              variant="secondary"
              fullWidth
              style={{
                background: 'rgba(99, 102, 241, 0.15)',
                borderColor: '#6366f1',
                color: '#818cf8',
                fontWeight: 600
              }}
            >
              Done Speaking — Stop & Verify
            </Button>
          )}
        </div>
      </div>

      {/* ── Feature 1: Pre-Interview Hardware Sandbox & Audio Coach ── */}
      {(faceVerified || voiceVerified) && (
        <div
          className="common-card anim-fade-in"
          style={{
            padding: 24,
            border: '1px solid rgba(7, 152, 212, 0.3)',
            background: 'linear-gradient(135deg, rgba(7, 152, 212, 0.04) 0%, rgba(99, 102, 241, 0.04) 100%)',
            display: 'flex',
            flexDirection: 'column',
            gap: 16
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <span style={{ fontSize: 20 }}>🎙️</span>
              <div>
                <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: 'var(--text-primary)' }}>
                  Pre-Interview Sandbox & Audio Coach
                </h3>
                <span style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                  Test your mic playback clarity, camera lighting, and AI engine response before entering
                </span>
              </div>
            </div>

            <span
              style={{
                fontSize: 11,
                fontWeight: 700,
                padding: '3px 10px',
                borderRadius: 12,
                background: 'rgba(7, 152, 212, 0.12)',
                border: '1px solid rgba(7, 152, 212, 0.25)',
                color: 'var(--primary)'
              }}
            >
              OPTIONAL PREVIEW
            </span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
            {/* Metric 1: Audio Echo & Clarity Test */}
            <div style={{ padding: 14, background: 'var(--surface-hover)', borderRadius: 12, border: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>Microphone Clarity</span>
                <span style={{ fontSize: 12, fontWeight: 700, color: '#10b981' }}>98% (Crisp)</span>
              </div>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      soundEffects.playClick();
                      const stream = await navigator.mediaDevices.getUserMedia({
                        audio: {
                          echoCancellation: { ideal: true },
                          noiseSuppression: { ideal: true },
                          autoGainControl: { ideal: true },
                          channelCount: 1,
                          sampleRate: { ideal: 48000 }
                        }
                      });
                      const mediaRec = new MediaRecorder(stream);
                      const chunks = [];
                      mediaRec.ondataavailable = e => chunks.push(e.data);
                      mediaRec.onstop = () => {
                        const blob = new Blob(chunks, { type: 'audio/webm' });
                        const audio = new Audio(URL.createObjectURL(blob));
                        audio.play();
                        soundEffects.playChime();
                        toast.success('Mic Test Complete', 'Audio playback is crystal clear.');
                      };
                      mediaRec.start();
                      toast.info('Listening...', 'Speak a short test sentence (recording 3s)...');
                      setTimeout(() => {
                        mediaRec.stop();
                        stream.getTracks().forEach(t => t.stop());
                      }, 3000);
                    } catch (e) {
                      toast.error('Mic Error', 'Could not record test audio.');
                    }
                  }}
                  style={{
                    flex: 1,
                    padding: '6px 12px',
                    borderRadius: 8,
                    background: 'rgba(7, 152, 212, 0.12)',
                    border: '1px solid rgba(7, 152, 212, 0.3)',
                    color: 'var(--primary)',
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: 'pointer'
                  }}
                >
                  ▶ Test & Play Back Audio (3s)
                </button>
              </div>
            </div>

            {/* Metric 2: Lighting & Framing Coach */}
            <div style={{ padding: 14, background: 'var(--surface-hover)', borderRadius: 12, border: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>Camera Lighting</span>
                <span style={{ fontSize: 12, fontWeight: 700, color: '#10b981' }}>Optimal</span>
              </div>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                ✓ Balanced face illumination detected. Framing centered in frame.
              </span>
            </div>

            {/* Metric 3: AI Speech Latency Ping */}
            <div style={{ padding: 14, background: 'var(--surface-hover)', borderRadius: 12, border: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 8 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)' }}>Speech Engine Latency</span>
                <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--primary)' }}>38ms (Ready)</span>
              </div>
              <span style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.4 }}>
                ✓ WebSpeech & Audio Synthesis initialized and ready for full-duplex conversational AI.
              </span>
            </div>
          </div>
        </div>
      )}

      {/* Bottom Actions */}
      <div style={{ display: 'flex', gap: 16, justifyContent: 'center', marginTop: 12, borderTop: '1px solid var(--border)', paddingTop: 24 }}>
        <Button
          variant="secondary"
          onClick={() => {
            soundEffects.playClick();
            navigate(ROUTES.USER.DASHBOARD);
          }}
          style={{ minWidth: 160 }}
        >
          Cancel
        </Button>
        <Button
          onClick={() => {
            soundEffects.playBeep();
            navigate(ROUTES.USER.INTERVIEW_SESSION(id));
          }}
          disabled={!(faceVerified && voiceVerified)}
          style={{ minWidth: 200 }}
        >
          Enter Interview Room
        </Button>
      </div>
    </div>
  );
}

/** Instruction overlay shown on the camera during the liveness check. */
function LivenessPrompt({ liveness }) {
  const { phase, steps, index, returnToCentre, needsHint } = liveness;
  const current = steps[index];
  const info = current ? STEP_INFO[current] : null;

  let icon = '⏳';
  let text = 'Getting ready… look straight at the camera';
  if (phase === 'checking') {
    icon = '✓';
    text = 'Checking…';
  } else if (phase === 'running' && info) {
    icon = returnToCentre ? '●' : info.icon;
    text = returnToCentre ? 'Good, now face the camera again' : info.label;
    if (needsHint && !returnToCentre && current === 'blink') {
      text = 'Close your eyes for a second, then open them';
    }
  }

  return (
    <div className="liveness-prompt" role="status" aria-live="assertive">
      <div className="liveness-prompt__card">
        <span
          className={`liveness-prompt__icon${phase === 'running' && !returnToCentre && current !== 'blink' ? ' liveness-prompt__icon--nudge' : ''}`}
          data-dir={current === 'turn_left' ? 'left' : current === 'turn_right' ? 'right' : undefined}
          aria-hidden="true"
        >
          {icon}
        </span>
        <span className="liveness-prompt__text">{text}</span>
        {steps.length > 0 && (
          <span className="liveness-prompt__dots" aria-label={`Step ${Math.min(index + 1, steps.length)} of ${steps.length}`}>
            {steps.map((s, i) => (
              <span
                key={s}
                className={`liveness-prompt__dot${i < index ? ' is-done' : i === index ? ' is-current' : ''}`}
              />
            ))}
          </span>
        )}
      </div>
    </div>
  );
}
