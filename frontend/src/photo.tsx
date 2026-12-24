// Photos of items: made small here, so that the online page is quick on a phone.
import { useRef, useState } from 'react';
import { remove, request } from './api';
import { Problem, useAction } from './ui';

const SIDE = 800, MOST = 300_000; // pixels and bytes

/** A JPEG that is small enough. This also drops the place where the photo was taken. */
export async function shrink(file: File, side = SIDE, most = MOST): Promise<Blob> {
  const picture = await createImageBitmap(file).catch(() => { throw new Error('This file is not a photo that the browser can open'); });
  const scale = Math.min(1, side / Math.max(picture.width, picture.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(picture.width * scale));
  canvas.height = Math.max(1, Math.round(picture.height * scale));
  const paper = canvas.getContext('2d')!;
  paper.fillStyle = '#fff'; // A see-through picture would turn black.
  paper.fillRect(0, 0, canvas.width, canvas.height);
  paper.drawImage(picture, 0, 0, canvas.width, canvas.height);
  for (const quality of [0.85, 0.7, 0.5, 0.3]) {
    const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', quality));
    if (blob && blob.size <= most) return blob;
  }
  throw new Error('This photo cannot be made small enough');
}

export function PhotoBox({ id, version, name }: { id: string; version: number | null; name: string }) {
  const [shown, setShown] = useState(version);
  const input = useRef<HTMLInputElement>(null);
  const { busy, error, run } = useAction();
  return (
    <div className="photo-box">
      {shown ? <img src={`/api/items/${id}/photo?v=${shown}`} alt={name} /> : <span className="quiet">No photo</span>}
      <span className="actions"><button type="button" disabled={busy} onClick={() => input.current!.click()}>{shown ? 'Change the photo' : 'Add a photo'}</button>
        {shown && <button type="button" disabled={busy} onClick={() => void run(async () => { await remove(`items/${id}/photo`); setShown(null); })}>Remove</button>}</span>
      <input ref={input} type="file" accept="image/*" hidden aria-label="Photo" onChange={(event) => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) void run(async () => { await request('PUT', `items/${id}/photo`, await shrink(file)); setShown(Date.now()); });
      }} />
      <Problem text={error} />
    </div>
  );
}
