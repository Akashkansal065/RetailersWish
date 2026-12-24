// The privacy notices and the terms. The versions also stand in backend/app/privacy.py, and a
// test compares them. Change both when the wording changes in a way that matters: every owner
// is then asked to accept the terms again. A lawyer should read these before the first real shop.

export const NOTICE = '2026-12-25';
export const TERMS = '2026-12-25';

export type Language = 'en' | 'hi';
export const LANGUAGES: Record<Language, string> = { en: 'English', hi: 'हिन्दी' };
export interface Contact { privacy_name: string; privacy_phone: string; privacy_email: string }
export interface ShopNotice extends Contact {
  name: string; code: string; keep_bills: number; keep_rx: number; keep_customers: number | null;
  medical: boolean; points: boolean; online: boolean; processor: string; notice: string;
}
export interface ServiceNotice extends Contact { name: string; address: string; notice: string; terms: string }

/** One kind of data: what it is, what it is for, and how long it stays. */
export type Row = [what: string, why: string, kept: string];
export interface Section { title: string; text?: string[]; list?: string[]; rows?: Row[] }
export interface Text { title: string; intro: string; sections: Section[] }
export const HEADS: Record<Language, Row> = {
  en: ['What', 'What for', 'How long'],
  hi: ['क्या जानकारी', 'किस काम के लिए', 'कब तक'],
};

/** What people may ask for. The keys are those of the server. */
export type Kind = 'see' | 'correct' | 'erase' | 'withdraw' | 'nominate' | 'complaint';
export const KINDS: Record<Language, Record<Kind, string>> = {
  en: {
    see: 'Show me what you hold about me', correct: 'Correct or complete my details', erase: 'Erase my details',
    withdraw: 'Stop offers and reminders', nominate: 'Name someone who may ask for me later', complaint: 'I have a complaint',
  },
  hi: {
    see: 'मेरी कौन-सी जानकारी आपके पास है, दिखाइए', correct: 'मेरी जानकारी सुधारिए या पूरी कीजिए', erase: 'मेरी जानकारी मिटाइए',
    withdraw: 'ऑफ़र और याद दिलाना बंद कीजिए', nominate: 'मेरे बाद मेरी ओर से पूछने वाले का नाम देना है', complaint: 'मुझे शिकायत है',
  },
};

const years = (count: number, language: Language) =>
  (language === 'hi' ? `${count} साल` : `${count} ${count === 1 ? 'year' : 'years'}`);

export function shopNotice(shop: ShopNotice, language: Language): Text {
  const kept = (count: number) => years(count, language);
  if (language === 'hi') return {
    title: `${shop.name} की निजता सूचना`,
    intro: `आपकी निजी जानकारी का इस्तेमाल कैसे होगा, यह ${shop.name} तय करती है। बिलिंग सॉफ़्टवेयर ${shop.processor} इसे दुकान के लिए सँभालता है और केवल दुकान के कहने पर ही इसका इस्तेमाल कर सकता है।`,
    sections: [
      { title: 'हम क्या जानकारी रखते हैं', rows: [
        ['नाम, फ़ोन, पता, और कारोबारी ग्राहक का GSTIN', 'बिल बनाने, खाता और बकाया रखने, और सामान पहुँचाने के लिए',
          shop.keep_customers ? `आपकी आख़िरी ख़रीद के ${kept(shop.keep_customers)} बाद तक` : 'जब तक आप मिटाने को न कहें'],
        ['आपके बिल और भुगतान', 'GST क़ानून के अनुसार दुकान को बिल रखने होते हैं', kept(shop.keep_bills)],
        ...(shop.points ? [['आपके पॉइंट', 'आपको छूट देने के लिए', 'जब तक आपका खाता है'] as Row] : []),
        ...(shop.online ? [['ऑनलाइन ऑर्डर में लिखा नाम, फ़ोन और पता', 'ऑर्डर तैयार करने और पहुँचाने के लिए', kept(1)] as Row] : []),
        ...(shop.medical ? [
          ['मरीज़ का नाम, पता और फ़ोन, डॉक्टर और दवाइयाँ', 'औषधि नियमों के अनुसार पर्चे वाली दवाइयों का रिकॉर्ड रखना होता है', kept(shop.keep_rx)] as Row,
          ['दवा कब ख़त्म होगी', 'आपको याद दिलाने के लिए, केवल आपकी सहमति से', 'जब तक आप मना न करें'] as Row] : []),
        ['मरम्मत या फ़िटिंग के लिए दिया सामान और नाप', 'काम करके सामान लौटाने के लिए', kept(3)],
        ['रोज़ पहुँचने वाला सामान, और किस्तों में चुकाया जाने वाला बकाया', 'सामान पहुँचाने और बिल बनाने के लिए', 'जब तक आपका खाता है'],
        ['आपका फ़ोन नंबर और जन्मदिन, ऑफ़र के लिए', 'आपको ऑफ़र भेजने के लिए, केवल आपकी सहमति से', 'जब तक आप मना न करें'],
      ] },
      { title: 'और कौन देख सकता है', text: ['दुकान के वे कर्मचारी जिन्हें काम के लिए इसकी ज़रूरत है, और क़ानून के कहने पर सरकारी अधिकारी। हम आपकी जानकारी बेचते नहीं हैं।',
        `अगर दुकान ये सेवाएँ इस्तेमाल करती है: WhatsApp (Meta), जो बिल और याद दिलाने के संदेश आपके फ़ोन तक पहुँचाता है; ऑनलाइन भुगतान पर Razorpay; और अमेरिका की Anthropic, जिसका सहायक दुकान के आँकड़े पढ़ता है और आपका नाम और बकाया देख सकता है, पर आपका फ़ोन${shop.medical ? ', पता या दवाइयाँ' : ' या पता'} नहीं।`] },
      { title: 'सहमति वापस लेना', text: ['सहमति देना आपकी मर्ज़ी है। आप इसे कभी भी उतनी ही आसानी से वापस ले सकते हैं: नीचे का फ़ॉर्म भेजिए या दुकान को फ़ोन कीजिए। इससे आपकी ख़रीदारी पर कोई असर नहीं पड़ेगा।'] },
      { title: 'आपके अधिकार', text: ['आप अपनी जानकारी देख सकते हैं, सुधरवा सकते हैं, मिटवा सकते हैं, और किसी ऐसे व्यक्ति का नाम दे सकते हैं जो आपकी मृत्यु या असमर्थता के बाद आपकी ओर से पूछ सके। हम जल्द से जल्द और ज़्यादा से ज़्यादा 90 दिन में जवाब देंगे। जो जानकारी क़ानून के अनुसार रखनी ज़रूरी है, वह उतने समय तक रहेगी।'] },
      { title: 'शिकायत', text: ['पहले दुकान को बताइए। अगर जवाब से आप संतुष्ट न हों, तो आप भारत के डेटा संरक्षण बोर्ड से शिकायत कर सकते हैं। बोर्ड ऑनलाइन काम करता है। जैसे ही वह शिकायतें लेना शुरू करेगा, उसका लिंक यहाँ दिया जाएगा।'] },
      { title: '18 साल से कम उम्र', text: ['बच्चे की जानकारी के लिए माता-पिता या अभिभावक की सहमति ज़रूरी है। हम बच्चों को ऑफ़र नहीं भेजते।'] },
    ],
  };
  return {
    title: `Privacy notice of ${shop.name}`,
    intro: `${shop.name} decides how your personal data is used. The billing software ${shop.processor} keeps it for the shop, and may use it only as the shop asks.`,
    sections: [
      { title: 'What we keep', rows: [
        ['Your name, phone and address, and the GSTIN of a business', 'To make your bill, keep your account and dues, and deliver goods',
          shop.keep_customers ? `Until ${kept(shop.keep_customers)} after you last bought something` : 'Until you ask us to erase it'],
        ['Your bills and payments', 'GST law asks the shop to keep its bills', kept(shop.keep_bills)],
        ...(shop.points ? [['Your points', 'To give you your reward', 'As long as your account'] as Row] : []),
        ...(shop.online ? [['The name, phone and address on an online order', 'To prepare and deliver the order', kept(1)] as Row] : []),
        ...(shop.medical ? [
          ['Patient’s name, address and phone, the doctor and the medicines', 'The Drugs Rules ask for a record of prescription medicines', kept(shop.keep_rx)] as Row,
          ['The day a medicine runs out', 'To remind you, only if you agreed', 'Until you tell us to stop'] as Row] : []),
        ['What you leave for repair or alteration, with measurements', 'To do the work and give it back', kept(3)],
        ['What is brought to you every day, dues that you pay in instalments, and crates that you have with their deposit', 'To deliver and to make your bill', 'As long as your account'],
        ['Your phone number and birthday, for offers', 'To send you offers, only if you agreed', 'Until you tell us to stop'],
      ] },
      { title: 'Who else sees it', text: ['People in the shop who need it for their work, and government officers when the law asks for it. We do not sell your data.',
        `If the shop uses these services: WhatsApp (Meta), which carries bills and reminders to your phone; Razorpay, when you pay online; and Anthropic in the United States, whose assistant reads the shop’s figures and can see your name and what you owe, but not your phone${shop.medical ? ', address or medicines' : ' or address'}.`] },
      { title: 'Changing your mind', text: ['It is your choice to agree to offers and reminders. You can take it back at any time, as easily as you gave it: send the form below or call the shop. You can go on shopping here as before.'] },
      { title: 'Your rights', text: ['You can ask to see your data, to have it corrected or erased, and you can name a person who may ask for you after your death or if you become unable to. We answer as soon as we can, and within 90 days at the latest. What the law asks us to keep stays for that long.'] },
      { title: 'Complaints', text: ['Please tell the shop first. If its answer does not help, you can complain to the Data Protection Board of India. The Board works online. Its link will be here as soon as it takes complaints.'] },
      { title: 'Under 18', text: ['A parent or guardian has to agree before we use a child’s data. We never send offers to children.'] },
    ],
  };
}

export function serviceNotice(service: ServiceNotice, language: Language): Text {
  if (language === 'hi') return {
    title: `${service.name} की निजता सूचना`,
    intro: `यह सूचना दुकान के मालिकों और उन लोगों के लिए है जो ${service.name} में साइन इन करते हैं। किसी दुकान के ग्राहकों के लिए उस दुकान की अपनी सूचना है, जिसका पता बिल पर लिखा होता है।`,
    sections: [
      { title: 'हम क्या जानकारी रखते हैं', rows: [
        ['मालिक का नाम, फ़ोन और ईमेल', 'दुकान खोलने, सदस्यता चलाने और ज़रूरी सूचना देने के लिए', 'जब तक दुकान है, और बंद करके मिटाने को कहने के 1 साल बाद तक'],
        ['साइन इन करने वालों का नाम, यूज़रनेम और भूमिका', 'ताकि हर व्यक्ति केवल अपना काम देखे', 'जब तक दुकान है'],
        ['पासवर्ड, ऐसे रूप में जिसे कोई पढ़ नहीं सकता', 'साइन इन के लिए', 'बदलने या हटाने तक'],
        ['साइन इन का समय, इंटरनेट पता और उपकरण', 'ग़लत इस्तेमाल पकड़ने के लिए। क़ानून भी इसे माँगता है', '1 साल'],
        ['हमें भेजे सवाल और गड़बड़ी की रिपोर्ट', 'आपकी मदद करने के लिए', 'सवाल 3 साल, रिपोर्ट 1 साल'],
        ['सदस्यता के भुगतान और बिल', 'कर क़ानून के लिए', '9 साल'],
      ] },
      { title: 'और कौन देख सकता है', text: ['हमारे सर्वर चलाने वाली कंपनी, और भुगतान करने पर Razorpay। अगर आप कोड या Google से साइन इन करते हैं, तो कोड भेजने वाली कंपनी या Google। हम आपकी जानकारी बेचते नहीं हैं।'] },
      { title: 'आपके अधिकार', text: ['“मेरा खाता” (My account) में आप देख सकते हैं कि हमारे पास आपकी क्या जानकारी है। सुधारने, मिटाने, सहमति वापस लेने, किसी को नामित करने या शिकायत के लिए “Help” में लिखिए या नीचे दिए संपर्क पर बताइए। हम ज़्यादा से ज़्यादा 90 दिन में जवाब देंगे।'] },
      { title: 'शिकायत', text: ['पहले हमें बताइए। अगर जवाब से आप संतुष्ट न हों, तो आप भारत के डेटा संरक्षण बोर्ड से शिकायत कर सकते हैं। बोर्ड ऑनलाइन काम करता है। जैसे ही वह शिकायतें लेना शुरू करेगा, उसका लिंक यहाँ दिया जाएगा।'] },
      { title: '18 साल से कम उम्र', text: ['दुकान खोलने के लिए 18 साल का होना ज़रूरी है।'] },
    ],
  };
  return {
    title: `Privacy notice of ${service.name}`,
    intro: `This is for shop owners and for everyone who signs in to ${service.name}. A shop’s customers have that shop’s own notice. Its address is on the bill.`,
    sections: [
      { title: 'What we keep', rows: [
        ['The owner’s name, phone and email', 'To open the shop, run the subscription and tell you what you need to know', 'As long as the shop, and 1 year after you close it and ask us to erase it'],
        ['Name, username and role of everyone who signs in', 'So that each person sees only their own work', 'As long as the shop'],
        ['Passwords, in a form that nobody can read', 'To sign in', 'Until you change it or leave'],
        ['Time, internet address and device of each sign-in', 'To notice misuse. The law asks for it too', '1 year'],
        ['Questions you send us, and reports of errors', 'To help you', 'Questions 3 years, reports 1 year'],
        ['Payments and invoices for the subscription', 'For tax law', '9 years'],
      ] },
      { title: 'Who else sees it', text: ['The company that runs our servers, and Razorpay when you pay. If you sign in with a code or with Google, also the company that sends the code, or Google. We do not sell your data.'] },
      { title: 'Your rights', text: ['“My account” shows what we hold about you. To have it corrected or erased, to take back your consent, to name someone who may ask for you later, or to complain, write to us under “Help” or use the contact below. We answer within 90 days at the latest.'] },
      { title: 'Complaints', text: ['Please tell us first. If our answer does not help, you can complain to the Data Protection Board of India. The Board works online. Its link will be here as soon as it takes complaints.'] },
      { title: 'Under 18', text: ['You must be 18 or older to open a shop.'] },
    ],
  };
}

export function termsText(service: ServiceNotice): Text {
  const { name } = service;
  return {
    title: `Terms of ${name}`,
    intro: `These terms are between ${name} and the owner of the shop. The second half says how we handle the personal data of your customers and staff for you, as section 8(2) of the Digital Personal Data Protection Act asks.`,
    sections: [
      { title: 'Using the service', list: [
        'You are 18 or older and may decide for the shop.',
        'Give each person their own login, and tell us at once if someone else may know a password.',
        'The free trial ends by itself. After a subscription ends you can still see and save your records, but not change them.',
        'You check your bills, tax rates and returns with your accountant. The software helps, but the shop is responsible for them.',
      ] },
      { title: 'Your data belongs to you', list: [
        'The records of your shop are yours. You can save them as files at any time.',
        'If you close the shop and ask us to erase it, we do so after one year, because the Rules of 2025 ask us to keep it that long. Backups are gone 30 days later.',
      ] },
      { title: 'What we do with your customers’ and staff’s data', list: [
        'You decide why and how it is used. We use it only to run this service for you, never for ourselves, and never sell it.',
        'We protect it: encrypted connections, a separate login for each person, permissions for each tab, a list of who opened personal data, and nightly backups. We keep these logs for one year.',
        'Our support team opens your records only to help you or to keep the service safe, and everything it opens or changes is written down.',
        'The companies that run our servers or send messages for us have to protect the data in the same way.',
        'If data is lost, stolen or seen by the wrong person, we tell you without delay, with what we know, so that you can tell the people affected and the Data Protection Board.',
        'We help you answer people who ask to see, correct or erase their data.',
        'You may ask us how we keep to this, and we show you.',
      ] },
      { title: 'What you do', list: [
        'Show people your privacy notice. We make it for you, and you check that it is true for your shop.',
        'Ask before you send offers or refill reminders, and stop when someone says so.',
        'Answer people who ask about their data within 90 days.',
        'Tell the people affected and the Board about a data breach without delay, and send the Board a full report within 72 hours.',
        'Enter only what you need. Never write down Aadhaar numbers, card numbers or passwords here.',
        'Take the login away from people who leave.',
      ] },
      { title: 'Law', text: ['Indian law applies to these terms.'] },
    ],
  };
}

// ---- Breaches ----

export interface Breach {
  title: string; found_at: string; happened: string; what: string; extent: string; consequences: string; measures: string;
  advice: string; cause: string; remedy: string; board_told_at: string | null; board_report_at: string | null;
  people_told_at: string | null; people_told_how: string; closed_at: string | null;
}
const or = (text: string, missing = '(not known yet)') => text.trim() || missing;
export const contactLine = (contact: Contact) => [contact.privacy_name, contact.privacy_phone, contact.privacy_email].filter(Boolean).join(', ');

/** What rule 7(2) asks for: the first message at once, the rest within 72 hours. */
export function boardText(breach: Breach, name: string, contact: Contact, when: (iso: string) => string, full: boolean): string {
  const first = [
    `To the Data Protection Board of India`, `${full ? 'Report' : 'First information'} about a personal data breach, under rule 7 of the Digital Personal Data Protection Rules, 2025`, '',
    `From: ${name}`, `Contact: ${or(contactLine(contact), '(add a contact)')}`, `We found out: ${when(breach.found_at)}`, '',
    `What happened, and which data: ${or(breach.what)}`, `When and where: ${or(breach.happened)}`, `How many people and records: ${or(breach.extent)}`,
    `Likely effect: ${or(breach.consequences)}`];
  return [...first, ...(full ? [
    `Facts that led to it: ${or(breach.cause)}`, `What we did to limit the harm: ${or(breach.measures)}`,
    `Who caused it, if known, and what we do so that it does not happen again: ${or(breach.remedy)}`,
    `Telling the people affected: ${breach.people_told_at ? `done on ${when(breach.people_told_at)}. ${breach.people_told_how}` : '(not done yet)'}`] : [])].join('\n');
}

/** What rule 7(1) asks to tell each person, in words that everyone understands. */
export const peopleText = (breach: Breach, name: string, contact: Contact) => [
  `${name}: a problem with your personal data`, '', `What happened: ${or(breach.what)} ${breach.happened}`.trim(),
  `What it can mean for you: ${or(breach.consequences)}`, `What we did: ${or(breach.measures)}`,
  `What you can do: ${or(breach.advice)}`, `Questions: ${or(contactLine(contact), '(add a contact)')}`].join('\n');
