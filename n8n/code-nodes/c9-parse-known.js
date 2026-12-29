// [C9] Parse Known Formats: Amex Travel itineraries and Delta "Trip Details" emails are
// read by code. Only when neither matches does the email go to the AI extractor.
const inp = c9First('Build Extraction Input');
const got = c9ParseKnown(inp.text, inp.subject, inp.from, inp.sentIso);
return [{ json: got ? { parsed: true, email_kind: got.email_kind, flights: got.flights, readBy: got.readBy } : { parsed: false, readBy: 'AI' } }];
