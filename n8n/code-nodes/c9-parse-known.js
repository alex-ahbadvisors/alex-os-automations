// [C9] Parse Known Formats: Amex Travel and Chase Travel flights, Delta "Trip Details",
// Marriott and Soho House stays are read by code. Promotions and other senders' mail from
// these domains are dropped here. Only when no parser matches does the AI read the email.
const inp = c9First('Build Extraction Input');
if (inp.senderOk === false) return [{ json: { parsed: true, email_kind: 'other', flights: [], stays: [], readBy: 'ignored sender' } }];
// Handled before (the rule read it, and the daily catch-up found it again): nothing to do.
if (inp.alreadyDone) return [{ json: { parsed: true, email_kind: 'other', flights: [], stays: [], readBy: 'already handled' } }];
const got = c9ParseKnown(inp.text, inp.subject, inp.from, inp.sentIso);
return [{ json: got ? { parsed: true, email_kind: got.email_kind, flights: got.flights || [], stays: got.stays || [], modified: !!got.modified, readBy: got.readBy }
  : { parsed: false, readBy: 'AI' } }];
