// Scans barcodes with the camera of a phone or laptop.
import { useEffect, useRef, useState } from 'react';

interface Detector { detect: (from: HTMLVideoElement) => Promise<{ rawValue: string }[]> }
type DetectorClass = new (options: { formats: string[] }) => Detector;
const FORMATS = ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128', 'code_39', 'qr_code'];

/** Chrome on Android reads barcodes itself. Other browsers get a library, loaded only when needed. */
async function makeReader(): Promise<(video: HTMLVideoElement) => Promise<string | undefined>> {
  const Built = (window as { BarcodeDetector?: DetectorClass }).BarcodeDetector;
  if (Built) {
    try {
      const detector = new Built({ formats: FORMATS });
      return async (video) => (await detector.detect(video))[0]?.rawValue;
    } catch { /* It is there but does not work on this computer. */ }
  }
  const { BinaryBitmap, HTMLCanvasElementLuminanceSource, HybridBinarizer, MultiFormatReader } = await import('@zxing/library');
  const reader = new MultiFormatReader(), canvas = document.createElement('canvas');
  return async (video) => {
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d', { willReadFrequently: true })!.drawImage(video, 0, 0);
    try {
      return reader.decode(new BinaryBitmap(new HybridBinarizer(new HTMLCanvasElementLuminanceSource(canvas)))).getText();
    } catch { return undefined; } // Nothing in this picture.
  };
}

export function CameraButton({ onCode }: { onCode: (code: string) => void }) {
  const [open, setOpen] = useState(false);
  // Browsers give the camera only to pages on HTTPS and on this computer.
  if (!navigator.mediaDevices) return null;
  return <>
    <button type="button" className="plain link camera" onClick={() => setOpen(true)}>Scan with the camera</button>
    {open && <Viewer onClose={() => setOpen(false)} onCode={(code) => { setOpen(false); onCode(code); }} />}
  </>;
}

function Viewer({ onCode, onClose }: { onCode: (code: string) => void; onClose: () => void }) {
  const box = useRef<HTMLDialogElement>(null), video = useRef<HTMLVideoElement>(null);
  const found = useRef(onCode);
  found.current = onCode;
  const [problem, setProblem] = useState('');
  useEffect(() => {
    let stream: MediaStream | undefined, timer = 0, over = false;
    if (!box.current!.open) box.current!.showModal();
    void (async () => {
      try {
        const [read, camera] = await Promise.all([makeReader(), navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment', width: { ideal: 1280 } } })]);
        stream = camera;
        if (over) return camera.getTracks().forEach((track) => track.stop());
        video.current!.srcObject = camera;
        await video.current!.play();
        const look = async () => {
          const code = await read(video.current!).catch(() => undefined);
          if (over) return;
          if (code) { navigator.vibrate?.(80); found.current(code); } else timer = window.setTimeout(() => void look(), 150);
        };
        void look();
      } catch (reason) {
        if (!over) setProblem((reason as Error).name === 'NotAllowedError' ? 'The browser may not use the camera. Allow it in the settings of this page.' : 'No camera was found.');
      }
    })();
    return () => { over = true; clearTimeout(timer); stream?.getTracks().forEach((track) => track.stop()); };
  }, []);
  return (
    <dialog ref={box} aria-label="Scan with the camera" onCancel={(event) => { event.preventDefault(); onClose(); }}>
      <header><h2>Scan with the camera</h2><button type="button" className="plain" onClick={onClose} aria-label="Close">✕</button></header>
      {problem ? <p className="problem" role="alert">{problem}</p> : <><video ref={video} muted playsInline className="viewfinder" /><p className="quiet">Hold the barcode in front of the camera.</p></>}
    </dialog>
  );
}
