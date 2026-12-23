import { FaceLandmarker, FilesetResolver } from '@mediapipe/tasks-vision'

const VISION_WASM_BASE =
  'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.1.1/wasm'
const FACE_LANDMARKER_MODEL =
  'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task'
const BLINK_TIMEOUT_MS = 20_000
const MIN_INFERENCE_INTERVAL_MS = 80
const CLOSED_EYE_SCORE = 0.55
const OPEN_EYE_SCORE = 0.25

let faceLandmarkerPromise: Promise<FaceLandmarker> | null = null

async function getFaceLandmarker(): Promise<FaceLandmarker> {
  if (!faceLandmarkerPromise) {
    faceLandmarkerPromise = FilesetResolver.forVisionTasks(VISION_WASM_BASE)
      .then((wasmFileset) => FaceLandmarker.createFromOptions(wasmFileset, {
        baseOptions: { modelAssetPath: FACE_LANDMARKER_MODEL },
        runningMode: 'VIDEO',
        numFaces: 2,
        outputFaceBlendshapes: true,
      }))
      .catch((error: unknown) => {
        faceLandmarkerPromise = null
        throw new Error(
          `Could not load blink detection. Check your internet connection and try again. ${
            error instanceof Error ? error.message : ''
          }`.trim(),
        )
      })
  }

  return faceLandmarkerPromise
}

export async function waitForEyeBlink(
  video: HTMLVideoElement,
  onStatus: (message: string) => void,
  signal?: AbortSignal,
  checkFraming?: (landmarks: { x: number; y: number }[]) => string | null,
): Promise<void> {
  await captureEyeBlinkSequence(video, 1, 0, null, onStatus, signal, checkFraming)
}

export interface KioskLivenessChallenge {
  challenge_id: string
  message: string
  required_blinks: number
  minimum_interval_ms: number
  required_gesture: 'look_left' | 'look_right'
}

export interface KioskLivenessFrame {
  file: File
  state: 'open' | 'closed' | 'look_left' | 'look_right'
  captured_at: number
}

export interface KioskLivenessCapture {
  challenge: KioskLivenessChallenge
  frames: KioskLivenessFrame[]
}

export async function captureEyeBlinkSequence(
  video: HTMLVideoElement,
  requiredBlinks: number,
  minimumIntervalMs: number,
  requiredGesture: 'look_left' | 'look_right' | null,
  onStatus: (message: string) => void,
  signal?: AbortSignal,
  checkFraming?: (landmarks: { x: number; y: number }[]) => string | null,
  captureFrame?: () => Promise<File | null>,
): Promise<KioskLivenessFrame[]> {
  signal?.throwIfAborted()
  onStatus('Loading blink detection…')
  const landmarker = await getFaceLandmarker()
  signal?.throwIfAborted()
  onStatus(
    requiredGesture
      ? `Turn your head ${requiredGesture === 'look_left' ? 'left' : 'right'}, return to center, then blink ${requiredBlinks} times.`
      : `Look at the camera and blink ${requiredBlinks === 1 ? 'once' : `${requiredBlinks} times`}.`,
  )

  return await new Promise<KioskLivenessFrame[]>((resolve, reject) => {
    let frameId = 0
    let lastInferenceAt = 0
    let hasSeenOpenEyes = false
    let hasSeenClosedEyes = false
    let completedBlinks = 0
    let gestureSeen = requiredGesture === null
    let lastClosedAt = 0
    let settled = false
    let hasSeenFace = false
    let framingIssue: string | null = null
    let frames: KioskLivenessFrame[] = []
    const pendingFrames: Promise<void>[] = []
    let sequenceVersion = 0
    const timeoutId = window.setTimeout(() => {
      finish(new Error(
        framingIssue
          ? `${framingIssue} Then blink once to try again.`
          : hasSeenFace
            ? 'A blink was not detected. Look at the camera and blink once to try again.'
            : 'No face was detected. Center your face in the camera and try again.',
      ))
    }, BLINK_TIMEOUT_MS)

    async function finish(error?: Error) {
      if (settled) return
      settled = true
      window.clearTimeout(timeoutId)
      window.cancelAnimationFrame(frameId)
      signal?.removeEventListener('abort', abort)
      if (error) {
        reject(error)
        return
      }
      try {
        await Promise.all(pendingFrames)
        resolve(frames)
      } catch (captureError) {
        reject(captureError instanceof Error ? captureError : new Error('Could not capture the live blink sequence.'))
      }
    }

    function resetSequence() {
      sequenceVersion++
      hasSeenOpenEyes = false
      hasSeenClosedEyes = false
      completedBlinks = 0
      gestureSeen = requiredGesture === null
      lastClosedAt = 0
      frames = []
      pendingFrames.length = 0
    }

    function captureState(state: KioskLivenessFrame['state']) {
      const index = frames.length + pendingFrames.length
      const capturedAt = Date.now()
      const version = sequenceVersion
      if (!captureFrame) {
        frames[index] = { file: null as unknown as File, state, captured_at: capturedAt }
        return
      }
      const captureSlot = pendingFrames.length
      pendingFrames.push((async () => {
        const file = await captureFrame()
        if (!file) throw new Error('Could not capture the live blink sequence.')
        if (version === sequenceVersion) {
          frames[captureSlot] = { file, state, captured_at: capturedAt }
        }
      })())
    }

    function abort() {
      finish(new DOMException('Blink capture cancelled.', 'AbortError'))
    }

    function detectFrame(timestamp: number) {
      if (settled) return
      if (timestamp - lastInferenceAt < MIN_INFERENCE_INTERVAL_MS) {
        frameId = window.requestAnimationFrame(detectFrame)
        return
      }
      lastInferenceAt = timestamp

      try {
        if (video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
          const result = landmarker.detectForVideo(video, timestamp)
          if (result.faceLandmarks.length > 1) {
            finish(new Error('Only one person should be visible to the camera.'))
            return
          }
          if (result.faceLandmarks.length === 0) {
            resetSequence()
            onStatus('Center your face in the camera.')
          }

          framingIssue = result.faceLandmarks.length === 1
            ? checkFraming?.(result.faceLandmarks[0]) ?? null
            : null
          const categories = result.faceBlendshapes[0]?.categories
          const leftBlink = categories?.find((item) => item.categoryName === 'eyeBlinkLeft')?.score
          const rightBlink = categories?.find((item) => item.categoryName === 'eyeBlinkRight')?.score
          if (framingIssue) {
            // A blink only counts while the face is framed, so the captured frame is framed too.
            hasSeenFace = true
            resetSequence()
            onStatus(framingIssue)
          } else if (leftBlink !== undefined && rightBlink !== undefined) {
            hasSeenFace = true
            const landmarks = result.faceLandmarks[0]
            const left = landmarks[234]?.x
            const right = landmarks[454]?.x
            const nose = landmarks[1]?.x
            const nosePosition = left !== undefined && right !== undefined && nose !== undefined
              && right !== left ? (nose - left) / (right - left) : null
            if (requiredGesture && !gestureSeen && nosePosition !== null) {
              const gestureDetected = requiredGesture === 'look_left'
                ? nosePosition < 0.42
                : nosePosition > 0.58
              if (gestureDetected) {
                gestureSeen = true
                captureState(requiredGesture)
                onStatus(`Return your face to center, then blink ${requiredBlinks} times.`)
              } else {
                onStatus(`Turn your head ${requiredGesture === 'look_left' ? 'left' : 'right'} to continue.`)
              }
            }
            if (
              requiredGesture
              && (!gestureSeen || nosePosition === null || nosePosition < 0.44 || nosePosition > 0.56)
            ) {
              frameId = window.requestAnimationFrame(detectFrame)
              return
            }
            const bothEyesOpen = leftBlink < OPEN_EYE_SCORE && rightBlink < OPEN_EYE_SCORE
            const bothEyesClosed = leftBlink > CLOSED_EYE_SCORE && rightBlink > CLOSED_EYE_SCORE

            if (bothEyesOpen) {
              if (hasSeenClosedEyes) {
                captureState('open')
                completedBlinks++
                hasSeenClosedEyes = false
                if (completedBlinks === requiredBlinks) {
                  void finish()
                  return
                }
                onStatus(`Blink detected. Blink ${completedBlinks + 1} of ${requiredBlinks}.`)
              } else if (!hasSeenOpenEyes) {
                hasSeenOpenEyes = true
                captureState('open')
              }
            } else if (
              hasSeenOpenEyes
              && bothEyesClosed
              && !hasSeenClosedEyes
              && (lastClosedAt === 0 || timestamp - lastClosedAt >= minimumIntervalMs)
            ) {
              hasSeenClosedEyes = true
              lastClosedAt = timestamp
              captureState('closed')
            }
          }
        }
      } catch (error) {
        finish(error instanceof Error ? error : new Error('Blink detection failed. Please try again.'))
        return
      }

      frameId = window.requestAnimationFrame(detectFrame)
    }

    signal?.addEventListener('abort', abort, { once: true })
    if (signal?.aborted) abort()
    else frameId = window.requestAnimationFrame(detectFrame)
  })
}
