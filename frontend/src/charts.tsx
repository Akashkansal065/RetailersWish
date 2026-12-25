// Bars for one series. The numbers are also there as a table, for reading and for screen readers.
import { useState } from 'react';
import { rupees } from './format';

export interface Bar { label: string; value: number; short?: string }

/** Rupees in few characters, such as 12.4K, 3.1L and 1.2Cr. */
export function shortRupees(paise: number): string {
  const amount = Math.abs(paise) / 100, sign = paise < 0 ? '-' : '';
  const [by, unit] = amount >= 1e7 ? [1e7, 'Cr'] : amount >= 1e5 ? [1e5, 'L'] : amount >= 1e3 ? [1e3, 'K'] : [1, ''];
  return `${sign}₹${Number((amount / by).toFixed(amount / by < 100 && unit ? 1 : 0))}${unit}`;
}

/** The next round number, so that the line at the top has a readable value. */
export function roundUp(value: number): number {
  if (value <= 0) return 100;
  const size = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 4, 6, 8, 10].map((step) => step * size).find((step) => step >= value)!;
}

export function Bars({ title, bars }: { title: string; bars: Bar[] }) {
  const [over, setOver] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const top = roundUp(Math.max(...bars.map((one) => one.value), 0));
  const shown = over === null ? null : bars[over];
  return (
    <section className="card chart">
      <header><h2>{title}</h2><button type="button" className="plain link" onClick={() => setTable(!table)}>{table ? 'Show chart' : 'Show numbers'}</button></header>
      {table ? <div className="chart-table"><table><tbody>{bars.map((one) => <tr key={one.label}><td>{one.label}</td><td className="number">{rupees(one.value)}</td></tr>)}</tbody></table></div> : <>
        <p className="chart-read" aria-hidden="true">{shown ? <><b>{rupees(shown.value)}</b> {shown.label}</> : 'Point at a bar to see its amount'}</p>
        <div className="chart-plot" role="img" aria-label={`${title}. Choose “Show numbers” for the amounts.`} onMouseLeave={() => setOver(null)}>
          <span className="chart-line" style={{ bottom: '100%' }}><small>{shortRupees(top)}</small></span>
          <span className="chart-line" style={{ bottom: '50%' }}><small>{shortRupees(top / 2)}</small></span>
          {bars.map((one, place) => (
            <span key={one.label} className={`chart-slot ${over === place ? 'over' : ''}`} onMouseEnter={() => setOver(place)} onClick={() => setOver(place)}>
              <i style={{ height: `${Math.max(0, one.value) / top * 100}%` }} /></span>))}
        </div>
        <div className="chart-names" aria-hidden="true">{bars.map((one) => <small key={one.label}>{one.short}</small>)}</div>
      </>}
    </section>
  );
}

/** A line through points that follow each other in time. It may go below zero. */
export function Line({ title, points }: { title: string; points: Bar[] }) {
  const [over, setOver] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const most = Math.max(...points.map((one) => one.value), 0), least = Math.min(...points.map((one) => one.value), 0);
  const top = most || !least ? roundUp(most) : 0, bottom = least ? -roundUp(-least) : 0;
  const height = (value: number) => (value - bottom) / (top - bottom) * 100;
  const across = (place: number) => (place + 0.5) / points.length * 100;
  const shown = over === null ? null : points[over];
  // Below zero the middle line would be close to the one at zero.
  const lines = bottom ? [top, 0, bottom] : [top, top / 2];
  return (
    <section className="card chart">
      <header><h2>{title}</h2><button type="button" className="plain link" onClick={() => setTable(!table)}>{table ? 'Show chart' : 'Show numbers'}</button></header>
      {table ? <div className="chart-table"><table><tbody>{points.map((one) => <tr key={one.label}><td>{one.label}</td><td className="number">{rupees(one.value)}</td></tr>)}</tbody></table></div> : <>
        <p className="chart-read" aria-hidden="true">{shown ? <><b>{rupees(shown.value)}</b> {shown.label}</> : 'Point at the line to see its amount'}</p>
        <div className="chart-plot" role="img" aria-label={`${title}. Choose “Show numbers” for the amounts.`} onMouseLeave={() => setOver(null)}>
          {[...new Set(lines)].map((one) => <span key={one} className="chart-line" style={{ bottom: `${height(one)}%` }}><small>{shortRupees(one)}</small></span>)}
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline points={points.map((one, place) => `${across(place)},${100 - height(one.value)}`).join(' ')} /></svg>
          {points.map((one, place) => (
            <span key={one.label} className={`chart-slot ${over === place ? 'over' : ''}`} onMouseEnter={() => setOver(place)} onClick={() => setOver(place)}>
              <b className={one.value < 0 ? 'below' : ''} style={{ bottom: `${height(one.value)}%` }} /></span>))}
        </div>
        <div className="chart-names" aria-hidden="true">{points.map((one) => <small key={one.label}>{one.short}</small>)}</div>
      </>}
    </section>
  );
}
