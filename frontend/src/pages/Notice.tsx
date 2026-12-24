// The privacy notices, the terms and the form for requests. Open to everyone, without signing in.
import { useState } from 'react';
import { post } from '../api';
import { day } from '../format';
import {
  contactLine, HEADS, KINDS, LANGUAGES, serviceNotice, shopNotice, termsText,
  type Contact, type Kind, type Language, type Section, type ServiceNotice, type ShopNotice, type Text as Words,
} from '../notices';
import { Field, Form, Loading, Pick, Text, useLoad } from '../ui';

function Part({ section, language }: { section: Section; language: Language }) {
  return <section>
    <h2>{section.title}</h2>
    {section.text?.map((text) => <p key={text}>{text}</p>)}
    {section.list && <ul>{section.list.map((text) => <li key={text}>{text}</li>)}</ul>}
    {section.rows && <div className="table-box"><table>
      <thead><tr>{HEADS[language].map((head) => <th key={head}>{head}</th>)}</tr></thead>
      <tbody>{section.rows.map((row) => <tr key={row[0]}>{row.map((cell, place) => <td key={place} data-head={HEADS[language][place]}>{cell}</td>)}</tr>)}</tbody>
    </table></div>}
  </section>;
}

const WORDS = {
  en: { contact: 'Contact for questions about your data', version: 'Version of', ask: 'Ask about your data', what: 'What would you like?', name: 'Your name', phone: 'Phone',
    phoneHint: 'The number that the shop knows. The shop calls it to check that it is you.', email: 'Email', optional: 'You can leave this empty', more: 'Anything else the shop should know', send: 'Send',
    thanks: (number: number, by: string) => `Thank you. Your request is number ${number}. The shop answers by ${by} at the latest. It may call you first.`, terms: 'Terms' },
  hi: { contact: 'अपनी जानकारी के बारे में पूछने के लिए', version: 'संस्करण', ask: 'अपनी जानकारी के बारे में पूछिए', what: 'आप क्या चाहते हैं?', name: 'आपका नाम', phone: 'फ़ोन',
    phoneHint: 'वही नंबर जो दुकान के पास है। दुकान इस पर फ़ोन करके पक्का करेगी कि यह आप ही हैं।', email: 'ईमेल', optional: 'इसे ख़ाली छोड़ सकते हैं', more: 'दुकान को और कुछ बताना हो तो', send: 'भेजिए',
    thanks: (number: number, by: string) => `धन्यवाद। आपके अनुरोध का नंबर ${number} है। दुकान ज़्यादा से ज़्यादा ${by} तक जवाब देगी। हो सकता है वह पहले आपको फ़ोन करे।`, terms: 'शर्तें' },
};

function Languages({ value, onChange }: { value: Language; onChange: (value: Language) => void }) {
  return <div className="actions" role="group" aria-label="Language">{(Object.keys(LANGUAGES) as Language[]).map((one) => (
    <button key={one} type="button" lang={one} aria-pressed={one === value} className={one === value ? 'primary' : ''} onClick={() => onChange(one)}>{LANGUAGES[one]}</button>))}</div>;
}

function Whole({ words, language, onLanguage, contact, version, children }: {
  words: Words; language: Language; onLanguage?: (value: Language) => void; contact: Contact; version: string; children?: React.ReactNode;
}) {
  document.title = words.title;
  const label = WORDS[language];
  return <main className="notice" lang={language}>
    <header><h1>{words.title}</h1>{onLanguage && <Languages value={language} onChange={onLanguage} />}</header>
    <p>{words.intro}</p>
    {words.sections.map((section) => <Part key={section.title} section={section} language={language} />)}
    {contactLine(contact) && <section><h2>{label.contact}</h2>
      <p>{contact.privacy_name}</p>
      {contact.privacy_phone && <p><a href={`tel:${contact.privacy_phone.replaceAll(' ', '')}`}>{contact.privacy_phone}</a></p>}
      {contact.privacy_email && <p><a href={`mailto:${contact.privacy_email}`}>{contact.privacy_email}</a></p>}</section>}
    {children}
    <p className="quiet">{label.version} {day(version)}</p>
  </main>;
}

const first = (): Language => (navigator.language.startsWith('hi') ? 'hi' : 'en');

export function ShopNoticePage({ code }: { code: string }) {
  const { data, error } = useLoad<ShopNotice>(`privacy/${encodeURIComponent(code)}`);
  const [language, setLanguage] = useState(first);
  if (!data) return <main className="notice"><Loading error={error} /></main>;
  return <Whole words={shopNotice(data, language)} language={language} onLanguage={setLanguage} contact={data} version={data.notice}>
    <section className="card"><h2>{WORDS[language].ask}</h2><RequestForm code={code} language={language} /></section>
  </Whole>;
}

function RequestForm({ code, language }: { code: string; language: Language }) {
  const label = WORDS[language];
  const [id] = useState(() => crypto.randomUUID());
  const [kind, setKind] = useState<Kind>('see');
  const [name, setName] = useState('');
  const [phone, setPhone] = useState('');
  const [email, setEmail] = useState('');
  const [text, setText] = useState('');
  const [sent, setSent] = useState<{ number: number; answer_by: string }>();
  if (sent) return <p className="done" role="status">{label.thanks(sent.number, day(sent.answer_by))}</p>;
  return <Form label={label.send} save={async () => setSent(await post(`privacy/${encodeURIComponent(code)}/requests`, { id, kind, name, phone, email, text }))}>
    <Pick label={label.what} value={kind} onChange={(value) => setKind(value as Kind)} options={Object.entries(KINDS[language])} />
    <Text label={label.name} value={name} onChange={setName} required maxLength={120} autoComplete="name" />
    <Text label={label.phone} value={phone} onChange={setPhone} required type="tel" pattern="[0-9+ \-]{10,20}" autoComplete="tel" hint={label.phoneHint} />
    <Text label={label.email} value={email} onChange={setEmail} type="email" maxLength={200} autoComplete="email" hint={label.optional} />
    <Field label={label.more}><textarea rows={3} maxLength={2000} value={text} onChange={(event) => setText(event.target.value)} /></Field>
  </Form>;
}

export function ServiceNoticePage() {
  const { data, error } = useLoad<ServiceNotice>('privacy');
  const [language, setLanguage] = useState(first);
  if (!data) return <main className="notice"><Loading error={error} /></main>;
  return <Whole words={serviceNotice(data, language)} language={language} onLanguage={setLanguage} contact={data} version={data.notice}>
    <p><a href="#/terms">{WORDS[language].terms}</a></p></Whole>;
}

export function TermsPage() {
  const { data, error } = useLoad<ServiceNotice>('privacy');
  if (!data) return <main className="notice"><Loading error={error} /></main>;
  return <Whole words={termsText(data)} language="en" contact={data} version={data.terms}><p><a href="#/privacy">Privacy notice</a></p></Whole>;
}
