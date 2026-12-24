// Hindi for the menu and the screens that shops use every day. Someone who speaks Hindi in a
// shop should read these before many people use them.
import '@fontsource/ibm-plex-sans-devanagari/devanagari-400.css';
import '@fontsource/ibm-plex-sans-devanagari/devanagari-600.css';

export const WORDS: Record<string, string> = {
  // The menu
  Today: 'आज', 'Ask about your shop': 'दुकान के बारे में पूछिए', Billing: 'बिलिंग', 'Make bills': 'बिल बनाइए', Bills: 'बिल', 'Quotations and orders': 'कोटेशन और ऑर्डर',
  'Home deliveries': 'होम डिलीवरी', 'Online orders': 'ऑनलाइन ऑर्डर', 'Returns and notes': 'वापसी और नोट', 'Credit and vouchers': 'स्टोर क्रेडिट और वाउचर', 'Refill reminders': 'दवा की याद',
  Offers: 'ऑफ़र', Distribution: 'डिस्ट्रीब्यूशन', 'Take orders': 'ऑर्डर लीजिए', 'Beats and visits': 'बीट और विज़िट', Collections: 'वसूली', 'Loading sheets': 'लोडिंग शीट', 'Price lists': 'रेट लिस्ट',
  'Crates and bottles': 'क्रेट और बोतलें', Services: 'सेवाएँ', 'Repairs and alterations': 'मरम्मत और फ़िटिंग', 'Daily deliveries': 'रोज़ की डिलीवरी', Goods: 'सामान', Items: 'आइटम',
  'Sizes and colours': 'साइज़ और रंग', 'Barcode labels': 'बारकोड लेबल', 'Stock on hand': 'मौजूद स्टॉक', 'Stock movements': 'स्टॉक की आवाजाही', Repacking: 'पैकिंग', 'Stock counts': 'स्टॉक की गिनती',
  'Batches and expiry': 'बैच और एक्सपायरी', 'Serials and warranty': 'सीरियल और वारंटी', Transfers: 'ट्रांसफ़र', 'Purchase orders': 'ख़रीद ऑर्डर', Purchases: 'ख़रीद', 'Claims to suppliers': 'सप्लायर से क्लेम',
  People: 'लोग', Customers: 'ग्राहक', Instalments: 'किस्तें', 'Keep in touch': 'संपर्क में रहिए', Suppliers: 'सप्लायर', Payroll: 'वेतन', Attendance: 'हाज़िरी', Advances: 'एडवांस', Salaries: 'वेतन',
  Employees: 'कर्मचारी', 'PF, ESI and tax returns': 'PF, ESI और टैक्स रिटर्न', 'My pay': 'मेरा वेतन', Money: 'पैसा', Expenses: 'ख़र्च', 'Cash closing': 'गल्ला बंद', 'Day book': 'रोज़नामचा', Accounts: 'खाते',
  'Journal entries': 'जर्नल एंट्री', 'Bank matching': 'बैंक मिलान', Reports: 'रिपोर्ट', Sales: 'बिक्री', 'Dues by age': 'पुराना बकाया', 'Medicine register': 'दवा रजिस्टर', 'Gross profit': 'सकल मुनाफ़ा',
  'Profit and balance': 'मुनाफ़ा और बैलेंस शीट', 'Slow stock': 'धीमा स्टॉक', 'Supplier prices': 'सप्लायर के रेट', 'Tally export': 'Tally फ़ाइल', 'GST summary': 'GST सारांश', 'GST returns': 'GST रिटर्न',
  'Match with GST portal': 'GST पोर्टल से मिलान', 'E-invoices': 'ई-इनवॉइस', Commission: 'कमीशन', 'Sales targets': 'बिक्री लक्ष्य', Admin: 'एडमिन', Overview: 'एक नज़र में', 'Business details': 'कारोबार की जानकारी',
  Connections: 'कनेक्शन', Stores: 'दुकानें', Staff: 'स्टाफ़', 'Roles and permissions': 'भूमिका और अनुमति', Salespeople: 'सेल्समैन', 'Sign-ins and devices': 'साइन-इन और डिवाइस', 'Change history': 'बदलाव का इतिहास',
  Subscription: 'सदस्यता', Privacy: 'निजता', 'People’s requests': 'लोगों के अनुरोध', 'Data breaches': 'डेटा लीक', 'Who opened data': 'डेटा किसने देखा', Settings: 'सेटिंग', Printing: 'प्रिंटिंग', 'My account': 'मेरा खाता',
  Help: 'मदद', 'Sign out': 'साइन आउट', Menu: 'मेन्यू', 'All stores': 'सभी दुकानें',
  // Signing in
  'Sign in': 'साइन इन कीजिए', 'Shop code': 'दुकान कोड', Username: 'यूज़रनेम', Password: 'पासवर्ड', 'Forgot your password?': 'पासवर्ड भूल गए?', 'Continue with Google': 'Google से साइन इन', Language: 'भाषा',
  // Buttons everywhere
  Save: 'सेव कीजिए', 'Saving…': 'सेव हो रहा है…', Cancel: 'रद्द कीजिए', Close: 'बंद कीजिए', Change: 'बदलिए', Edit: 'बदलिए', Delete: 'हटाइए', Remove: 'हटाइए', Add: 'जोड़िए', Open: 'खोलिए', Print: 'प्रिंट', 'Print again': 'फिर प्रिंट',
  Refresh: 'ताज़ा कीजिए', 'Try again': 'फिर कोशिश कीजिए', 'Save as CSV': 'CSV में सेव', 'Import from Excel': 'Excel से लाइए', Clear: 'साफ़ कीजिए', Stop: 'रोकिए', Remind: 'याद दिलाइए', 'Remind on WhatsApp': 'WhatsApp पर याद दिलाइए',
  'Edit details': 'जानकारी बदलिए', 'Show older': 'पुराना दिखाइए', 'Scan with the camera': 'कैमरे से स्कैन', 'Loading…': 'खुल रहा है…', Search: 'खोजिए', 'Show numbers': 'आँकड़े दिखाइए', 'Show chart': 'चार्ट दिखाइए', Total: 'कुल',
  'This month': 'इस महीने', 'Last month': 'पिछले महीने', to: 'से', From: 'से', To: 'तक', Show: 'दिखाइए', 'Group by': 'किस हिसाब से', 'Nothing here yet.': 'यहाँ अभी कुछ नहीं है।',
  // Columns
  Date: 'तारीख़', Time: 'समय', Number: 'नंबर', Customer: 'ग्राहक', Supplier: 'सप्लायर', Phone: 'फ़ोन', Name: 'नाम', Item: 'आइटम', Unit: 'यूनिट', Barcode: 'बारकोड', Price: 'दाम', Quantity: 'मात्रा', Discount: 'छूट', Free: 'फ़्री',
  Amount: 'रक़म', Balance: 'बकाया', Note: 'नोट', By: 'किसने', Store: 'दुकान', Stock: 'स्टॉक', State: 'स्थिति', 'Paid by': 'भुगतान का तरीक़ा', 'Entered by': 'किसने लिखा', For: 'किसलिए', Address: 'पता', Entry: 'एंट्री', In: 'आया', Out: 'गया',
  'Selling price': 'बिक्री दाम', 'Last cost': 'पिछली लागत', 'Average cost': 'औसत लागत', 'Value at cost': 'लागत के हिसाब से क़ीमत', 'Warn at': 'कम होने की सीमा', Category: 'श्रेणी', Brand: 'ब्रांड', Rack: 'रैक', Cashier: 'कैशियर', Day: 'दिन',
  Batch: 'बैच', Expires: 'एक्सपायरी', 'Owes the shop': 'दुकान को देना है', 'Shop owes': 'दुकान को चुकाना है', Points: 'पॉइंट', 'Net sales': 'शुद्ध बिक्री', Returns: 'वापसी', Cost: 'लागत', 'Last sold': 'आख़िरी बिक्री', Due: 'देय', Overdue: 'समय बीत गया', Paid: 'चुकाया',
  // Tags
  Low: 'कम', Cancelled: 'रद्द', Expired: 'एक्सपायर', Soon: 'जल्द', 'Not on sale': 'बिक्री बंद', New: 'नया', Taken: 'लिया', Declined: 'मना किया', Packed: 'पैक हो गया', 'On the way': 'रास्ते में', Delivered: 'पहुँच गया', Ready: 'तैयार', Received: 'मिला', 'In work': 'काम चल रहा है', 'Waiting for parts': 'पार्ट का इंतज़ार', 'Given back': 'वापस दिया', Late: 'देर हुई', Waiting: 'इंतज़ार में', Accepted: 'मान लिया', Refused: 'मना किया',
  'All bills sent': 'सभी बिल भेज दिए', 'No internet, billing works': 'इंटरनेट नहीं है, बिलिंग चालू है',
  // Today
  'Sales today': 'आज की बिक्री', 'Returned today': 'आज की वापसी', 'Customers owe': 'ग्राहकों पर बकाया', 'Shop owes suppliers': 'सप्लायर को देना है', 'Items running low': 'कम हो रहे आइटम', "Today's bills to check": 'आज के जाँचने वाले बिल',
  'Money received today': 'आज मिला पैसा', 'How sales are going': 'बिक्री कैसी चल रही है', 'This month so far': 'इस महीने अब तक', 'Same days last month': 'पिछले महीने के वही दिन', 'Same days last year': 'पिछले साल के वही दिन',
  'Sales by day, last 30 days': 'रोज़ की बिक्री, पिछले 30 दिन', 'Sales by month': 'महीने की बिक्री', 'Best sellers this month': 'इस महीने सबसे ज़्यादा बिके', 'Licences to renew': 'लाइसेंस नए कराइए', 'Nothing yet.': 'अभी कुछ नहीं।',
  Cash: 'नक़द', Card: 'कार्ड', Bank: 'बैंक', 'Store credit': 'स्टोर क्रेडिट',
  // The counter
  'Set up this counter': 'यह काउंटर तैयार कीजिए', 'Counter name': 'काउंटर का नाम', 'Start billing': 'बिलिंग शुरू कीजिए', 'Scan a barcode, or type an item name (F2)': 'बारकोड स्कैन कीजिए या आइटम का नाम लिखिए (F2)',
  'Scan a barcode, or type a medicine or its salt (F2)': 'बारकोड स्कैन कीजिए, या दवा या उसका सॉल्ट लिखिए (F2)', 'Customer name or phone (optional)': 'ग्राहक का नाम या फ़ोन (ज़रूरी नहीं)', 'New customer': 'नया ग्राहक', Salesperson: 'सेल्समैन', Nobody: 'कोई नहीं',
  'Discount on the whole bill': 'पूरे बिल पर छूट', 'GST included': 'GST शामिल', 'Round off': 'राउंड ऑफ़', 'Split or credit': 'बाँटकर या उधार', 'Cash received (empty means exact)': 'मिला नक़द (ख़ाली मतलब पूरा)', 'To pay': 'देना है',
  'Hold (F4)': 'रोकिए (F4)', 'Save and print (F9)': 'सेव और प्रिंट (F9)', 'Save (F9)': 'सेव (F9)', Replacement: 'बदली', 'Use store credit': 'स्टोर क्रेडिट लगाइए', 'Quotation or order': 'कोटेशन या ऑर्डर', 'Home delivery': 'होम डिलीवरी', 'Held bills': 'रोके हुए बिल',
  'Scan an item to start a bill.': 'बिल शुरू करने के लिए आइटम स्कैन कीजिए।', 'Check the quantities and discounts.': 'मात्रा और छूट जाँचिए।', 'Choose a customer to give credit.': 'उधार देने के लिए ग्राहक चुनिए।', 'Paid in advance': 'एडवांस दिया हुआ', 'Doctor and patient': 'डॉक्टर और मरीज़',
  'Take it through Razorpay instead': 'इसके बजाय Razorpay से लीजिए', 'Sold to another state': 'दूसरे राज्य में बिक्री', 'Place of supply': 'सप्लाई का राज्य',
  // Items and stock
  'Add item': 'आइटम जोड़िए', 'Edit item': 'आइटम बदलिए', 'Selling price (GST included)': 'बिक्री दाम (GST सहित)', 'HSN code': 'HSN कोड', 'Cost price': 'लागत दाम', 'Warn when stock falls to': 'स्टॉक इतना होने पर बताइए', 'Stock now': 'अभी का स्टॉक',
  'On sale': 'बिक्री चालू', 'Show items not on sale': 'बंद आइटम भी दिखाइए', 'Show on the online page': 'ऑनलाइन पेज पर दिखाइए', 'Add a photo': 'फ़ोटो जोड़िए', 'Change the photo': 'फ़ोटो बदलिए', 'No photo': 'फ़ोटो नहीं है', 'Print barcode labels': 'बारकोड लेबल प्रिंट कीजिए', 'Create missing barcodes': 'बाक़ी बारकोड बनाइए',
  'Count or correct stock': 'स्टॉक गिनिए या ठीक कीजिए', 'Only low stock': 'केवल कम स्टॉक', 'Scan or type a name': 'स्कैन कीजिए या नाम लिखिए', 'Scan or type an item': 'आइटम स्कैन कीजिए या लिखिए', Reason: 'कारण', 'Not sold for': 'इतने दिन से नहीं बिका',
  // Purchases
  'Add supplier bill': 'सप्लायर का बिल जोड़िए', 'Read from a photo or PDF': 'फ़ोटो या PDF से पढ़िए', "Supplier's bill number": 'सप्लायर का बिल नंबर', 'Date on the bill': 'बिल की तारीख़', 'From another state (IGST)': 'दूसरे राज्य से (IGST)', 'Rate before tax': 'टैक्स से पहले का रेट',
  'New selling price': 'नया बिक्री दाम', 'New MRP': 'नई MRP', 'Before tax': 'टैक्स से पहले', 'Lines add up to': 'लाइनों का जोड़', 'Total printed on the bill': 'बिल पर छपा कुल', 'Paid now': 'अभी चुकाया', 'Save purchase': 'ख़रीद सेव कीजिए', 'New supplier': 'नया सप्लायर', 'Back to purchases': 'ख़रीद पर वापस', 'Which items are these?': 'ये कौन-से आइटम हैं?',
  // People
  'Add customer': 'ग्राहक जोड़िए', 'Add supplier': 'सप्लायर जोड़िए', 'Search name or phone': 'नाम या फ़ोन खोजिए', 'Only with dues': 'केवल बकाया वाले', 'Receive payment': 'भुगतान लीजिए', 'Record payment': 'भुगतान लिखिए', 'Credit limit': 'उधार की सीमा', 'Pays within (days)': 'कितने दिन में चुकाएगा', Town: 'शहर', 'PIN code': 'पिन कोड',
  'Wholesale customer: gets wholesale prices': 'थोक ग्राहक: थोक के दाम मिलेंगे', 'Already owes the shop': 'पहले से बकाया', 'Save statement': 'स्टेटमेंट सेव', 'Member level': 'सदस्य स्तर', 'Birthday: month': 'जन्मदिन: महीना', 'Make a plan': 'किस्त बनाइए', 'Birthdays this week': 'इस हफ़्ते के जन्मदिन', 'Customers who stay away': 'जो ग्राहक नहीं आ रहे', Message: 'संदेश',
  // Money
  'Add expense': 'ख़र्च जोड़िए', 'Every month': 'हर महीने', 'There is a GST bill for this': 'इसका GST बिल है', "Supplier's GSTIN": 'सप्लायर का GSTIN', 'Bill number': 'बिल नंबर', 'Bill date': 'बिल की तारीख़', 'Claim this GST back': 'यह GST वापस लीजिए', 'Count and close': 'गिनिए और बंद कीजिए', 'Cash that should be in the drawer': 'गल्ले में इतना नक़द होना चाहिए', Expected: 'होना चाहिए', Counted: 'गिना', Difference: 'फ़र्क़',
  'Cash counted': 'गिना हुआ नक़द', 'Count the cash': 'नक़द गिनिए', 'Earlier closings': 'पिछले गल्ले', Rent: 'किराया', Electricity: 'बिजली',
  // Services and deliveries
  'Take something in': 'सामान लीजिए', 'What they leave': 'क्या दे रहे हैं', 'Promised for': 'कब देना है', Estimate: 'अनुमान', 'Print slip': 'पर्ची प्रिंट', 'Give back and make the bill': 'वापस देकर बिल बनाइए', 'Deliveries of a day': 'दिन की डिलीवरी', 'Who gets what': 'किसे क्या मिलता है', 'Add a customer': 'ग्राहक जोड़िए', 'Make the bill': 'बिल बनाइए', 'Pack goods': 'पैक कीजिए',
  // The assistant
  Ask: 'पूछिए', 'Looking…': 'देख रहे हैं…', 'Your question': 'आपका सवाल',
};
