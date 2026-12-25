// What the customer sees on a second screen. The counter tells it, in another window of the same browser.
export interface Shown {
  shop: string; lines: { name: string; qty: string; amount: number }[]; saved: number; total: number; pay: number;
  upi: string; // What a UPI app scans, when the customer pays that way.
  done?: { total: number; change: number };
}
const NAME = 'customer-screen';
const open = () => (typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(NAME));

/** The counter's side: tells every change, and the whole again to a screen that has just opened. */
export function shows() {
  const channel = open();
  let last = '';
  if (channel) channel.onmessage = ({ data }) => { if (data === 'hello' && last) channel.postMessage(last); };
  return {
    tell(shown: Shown) {
      const next = JSON.stringify(shown);
      if (next !== last) channel?.postMessage(last = next);
    },
    close(shop: string) { this.tell({ shop, lines: [], saved: 0, total: 0, pay: 0, upi: '' }); channel?.close(); },
  };
}
export function watch(onShown: (shown: Shown) => void) {
  const channel = open();
  if (channel) {
    channel.onmessage = ({ data }) => { if (data !== 'hello') onShown(JSON.parse(data) as Shown); };
    channel.postMessage('hello');
  }
  return () => channel?.close();
}
export const openSecondScreen = () => { window.open('/#/customer-screen', NAME, 'popup,width=1024,height=700'); };
