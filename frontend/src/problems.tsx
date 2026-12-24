// When a screen breaks, the people who run the service hear about it without anyone writing to them.
import { Component, type ReactNode } from 'react';
import { ApiError, Offline, post } from './api';

const told = new Set<string>();

async function tell(message: string, details: string): Promise<string> {
  if (told.has(message) || told.size >= 10) return ''; // Once for each problem and visit is enough.
  told.add(message);
  try {
    const place = location.hash.split('?')[0].slice(0, 300) || '/';
    return (await post<{ reference: string }>('screen-problem', { place, message: message.slice(0, 1000), details: details.slice(0, 8000) })).reference;
  } catch {
    return ''; // Offline or signed out.
  }
}

export function watchForProblems() {
  const report = (error: unknown) => {
    // Answers of the server and a lost connection are not faults of the screen.
    if (error instanceof Error && !(error instanceof ApiError) && !(error instanceof Offline)) void tell(`${error.name}: ${error.message}`, error.stack ?? '');
  };
  window.addEventListener('error', (event) => report(event.error));
  window.addEventListener('unhandledrejection', (event) => report(event.reason));
}

export class Safe extends Component<{ children: ReactNode }, { broken: boolean; reference: string }> {
  state = { broken: false, reference: '' };
  static getDerivedStateFromError() { return { broken: true }; }
  componentDidCatch(error: Error) {
    void tell(`${error.name}: ${error.message}`, error.stack ?? '').then((reference) => this.setState({ reference }));
  }
  render() {
    if (!this.state.broken) return this.props.children;
    return <main className="sign-in"><div className="card"><h1>This page broke</h1>
      <p>Your saved bills are safe. Reload the page to go on.</p>
      {this.state.reference && <p>If you write to support, mention <b>{this.state.reference}</b>.</p>}
      <button className="primary" onClick={() => location.reload()}>Reload</button></div></main>;
  }
}
