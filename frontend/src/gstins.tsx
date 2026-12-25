// The choice of a GSTIN on the pages for GST returns, for a business that has several.
import { Pick } from './ui';

export interface Gstins { gstin: string | null; gstins: { gstin: string; names: string[] }[] }

export const forGstin = (gstin: string | null) => (gstin ? `&gstin=${gstin}` : '');

export const GstinPick = ({ data, onChange }: { data?: Gstins; onChange: (gstin: string) => void }) => (data && data.gstins.length > 1
  ? <Pick label="GSTIN" value={data.gstin!} onChange={onChange} options={data.gstins.map((one) => [one.gstin, [one.gstin, one.names.join(', ')].filter(Boolean).join(': ')])} /> : null);
