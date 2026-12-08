// Lodge feedback helper for wolt site pages.
//
//   <script src="/static/wolt-feedback.js"></script>
//   WoltFeedback.mount(element, { questionId: 'q1', inputs: ['choice', 'text', 'photo'],
//                                 choices: [{ label: 'Yes', value: 'yes' }] });
//
// Text and choices alone go through POST /wolts/{name}/message. An attachment goes
// through the media route with the question ID and one answer field. Devices start only
// from a tap on a live control, and every track stops on Stop, cancel, error, removal
// and pagehide. The on-screen indicator is advisory: page code can use devices itself.
(() => {
  if (window.WoltFeedback) return;

  const INPUTS = ['text', 'choice', 'photo', 'video', 'voice'];
  const QUESTION = /^[A-Za-z0-9_-]{1,64}$/;
  const ANSWER_BYTES = 4096;
  const LIMITS = {
    photo: { bytes: 15_000_000, text: 'JPEG, PNG, HEIC or WebP · 15 MB · about 40 MP' },
    voice: { bytes: 20_000_000, liveBytes: 19_000_000, seconds: 120,
      text: 'Live up to 2 min · files M4A, WebM, Ogg or MP3 up to 20 MB and 10 min' },
    video: { bytes: 20_000_000, liveBytes: 19_000_000, seconds: 58,  // the Lodge refuses anything over 60 s
      text: 'MOV or MP4, H.264 or HEVC with AAC · 20 MB · 60 s' },
  };
  const LIVE = { photo: 'Take photo', video: 'Record video', voice: 'Record voice' };
  const PICK = { photo: 'Choose existing photo…', video: 'Choose existing video…', voice: 'Choose existing audio…' };
  const ACCEPT = { photo: 'image/*', video: 'video/*', voice: 'audio/*' };
  const DEVICE = { photo: 'Camera', video: 'Camera and microphone', voice: 'Microphone' };
  const RECORD_TYPES = {
    // A container alone can select a codec the server does not accept.
    video: ['video/mp4;codecs=avc1.42E01E,mp4a.40.2', 'video/mp4;codecs=avc1,mp4a'],
    voice: ['audio/mp4;codecs=mp4a.40.2', 'audio/webm;codecs=opus', 'audio/ogg;codecs=opus'],
  };
  const STYLE = `
.wf{font:inherit;color:inherit;display:grid;gap:.75em}
.wf fieldset{border:1px solid currentColor;border-radius:.4em;padding:.5em .75em;margin:0}
.wf label{display:grid;gap:.25em}
.wf .wf-choice{display:flex;gap:.5em;align-items:center}
.wf textarea{font:inherit;min-height:4em}
.wf button{font:inherit;min-height:2.75em;padding:.4em .9em;cursor:pointer}
.wf button:focus-visible,.wf input:focus-visible,.wf textarea:focus-visible{outline:3px solid currentColor;outline-offset:2px}
.wf .wf-row{display:flex;flex-wrap:wrap;gap:.5em;align-items:center}
.wf small{opacity:.8}
.wf video,.wf img{max-width:100%;max-height:60vh;border-radius:.4em;background:#000}
.wf audio{width:100%}
.wf-indicator{position:fixed;z-index:2147483647;top:calc(env(safe-area-inset-top,0px) + .5em);left:50%;transform:translateX(-50%);
  background:#b00020;color:#fff;font:600 14px/1.3 system-ui,sans-serif;padding:.45em .9em;border-radius:999px;box-shadow:0 2px 8px #0006;max-width:92vw}
`;

  function recipientFromPath() {
    const match = /^\/wolt\/([A-Za-z][A-Za-z0-9_-]*)\/site(?:\/|$)/.exec(location.pathname);
    return match ? match[1] : null;
  }

  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    Object.assign(node, props);
    node.append(...children);
    return node;
  }

  function newID() {
    return Array.from(crypto.getRandomValues(new Uint8Array(16)),
      byte => byte.toString(16).padStart(2, '0')).join('');
  }

  function base64(text) {
    let binary = '';
    for (const byte of new TextEncoder().encode(text)) binary += String.fromCharCode(byte);
    return btoa(binary);
  }

  function mount(element, options = {}) {
    if (!(element instanceof Element)) throw new TypeError('mountFeedback needs an element');
    const questionId = String(options.questionId || '');
    if (!QUESTION.test(questionId)) throw new TypeError('questionId must match [A-Za-z0-9_-]{1,64}');
    const inputs = [...new Set(options.inputs || ['text'])];
    if (!inputs.length || inputs.some(input => !INPUTS.includes(input))) {
      throw new TypeError(`inputs must be some of ${INPUTS.join(', ')}`);
    }
    const choices = inputs.includes('choice') ? (options.choices || []).map(choice => (
      typeof choice === 'string' ? { label: choice, value: choice } : { label: String(choice.label), value: String(choice.value ?? choice.label) }
    )) : [];
    if (inputs.includes('choice') && !choices.length) throw new TypeError('choice needs choices');

    if (!document.getElementById('wolt-feedback-style')) {
      document.head.append(el('style', { id: 'wolt-feedback-style', textContent: STYLE }));
    }

    const name = recipientFromPath();
    let display = name;
    let destroyed = false;
    let attempt = 0;
    let stream = null;
    let recorder = null;
    let ticker = null;
    let liveKind = null;
    let encoding = false;      // a taken photo still being encoded: Send waits
    let media = null;          // { blob, kind, label } awaiting Send
    let previewURL = null;
    let pending = null;        // frozen Send: { kind, id|key, blob?, answer, text? }
    let sending = false;
    let state = '';
    const requests = new AbortController();  // aborted by destroy()
    const signal = ms => (AbortSignal.any ? AbortSignal.any([requests.signal, AbortSignal.timeout(ms)])
      : requests.signal);

    const root = el('div', { className: 'wf' });
    const recipientLine = el('p', { className: 'wf-recipient' });
    const announce = el('p', { className: 'wf-status' });
    announce.setAttribute('role', 'status');
    announce.setAttribute('aria-live', 'polite');
    const sendButton = el('button', { type: 'button', className: 'wf-send' });
    const checkButton = el('button', { type: 'button', className: 'wf-check', textContent: 'Check status', hidden: true });
    const resendButton = el('button', { type: 'button', className: 'wf-resend', textContent: 'Send again', hidden: true });
    const retryButton = el('button', { type: 'button', className: 'wf-retry', textContent: 'Retry transcription', hidden: true });
    const controls = [];       // everything frozen during a Send

    let textArea = null;
    if (inputs.includes('text')) {
      textArea = el('textarea', { className: 'wf-text', name: `wf-${questionId}-text` });
      root.append(el('label', { className: 'wf-text-label' }, options.textLabel || 'Your answer', textArea));
      controls.push(textArea);
    }

    const choiceInputs = [];
    if (choices.length) {
      const fieldset = el('fieldset', { className: 'wf-choices' }, el('legend', { textContent: options.legend || 'Choose' }));
      for (const choice of choices) {
        const input = el('input', { type: options.multiple ? 'checkbox' : 'radio', name: `wf-${questionId}-choice`, value: choice.value });
        choiceInputs.push(input);
        controls.push(input);
        fieldset.append(el('label', { className: 'wf-choice' }, input, choice.label));
      }
      root.append(fieldset);
    }

    const kinds = ['photo', 'video', 'voice'].filter(kind => inputs.includes(kind));
    const liveButtons = {};
    const pickers = {};
    for (const kind of kinds) {
      const picker = el('input', { type: 'file', accept: ACCEPT[kind], hidden: true, className: `wf-picker wf-picker-${kind}` });
      const live = el('button', { type: 'button', className: `wf-live wf-live-${kind}`, textContent: LIVE[kind] });
      const choose = el('button', { type: 'button', className: `wf-choose wf-choose-${kind}`, textContent: PICK[kind] });
      // Only a real tap or key press starts a device; page script clicks do not.
      live.addEventListener('click', event => { if (event.isTrusted) startLive(kind); });
      choose.addEventListener('click', () => picker.click());
      picker.addEventListener('change', () => pickFile(kind, picker));
      liveButtons[kind] = live;
      pickers[kind] = picker;
      controls.push(live, choose);
      root.append(el('div', { className: `wf-row wf-kind wf-kind-${kind}` }, live, choose, picker,
        el('small', { textContent: LIMITS[kind].text })));
    }

    const capture = el('div', { className: 'wf-capture', hidden: true });
    const captureStatus = el('p', { className: 'wf-capture-status' });
    const liveVideo = el('video', { className: 'wf-viewfinder', muted: true, playsInline: true, autoplay: true, hidden: true });
    const elapsed = el('span', { className: 'wf-elapsed', hidden: true });
    elapsed.setAttribute('aria-live', 'off');
    const shutter = el('button', { type: 'button', className: 'wf-shutter', textContent: 'Take photo', hidden: true });
    const stopButton = el('button', { type: 'button', className: 'wf-stop', textContent: 'Stop', hidden: true });
    const cancelButton = el('button', { type: 'button', className: 'wf-cancel', textContent: 'Cancel' });
    capture.append(captureStatus, liveVideo, el('div', { className: 'wf-row' }, shutter, stopButton, cancelButton, elapsed));

    const review = el('div', { className: 'wf-review', hidden: true });
    const preview = el('div', { className: 'wf-preview' });
    const summary = el('p', { className: 'wf-summary' });
    const disclosure = el('p', { className: 'wf-disclosure' });
    const removeButton = el('button', { type: 'button', className: 'wf-remove', textContent: 'Remove' });
    review.append(preview, summary, disclosure, el('div', { className: 'wf-row' }, removeButton));
    controls.push(removeButton);

    root.append(capture, review, recipientLine, el('div', { className: 'wf-row' }, sendButton, checkButton, resendButton, retryButton), announce);
    const indicator = el('div', { className: 'wf-indicator' });
    indicator.setAttribute('role', 'status');

    function say(message) { announce.textContent = message; }

    function setRecipient() {
      if (!name) {
        recipientLine.textContent = 'Sending is off: this page is not on a Lodge wolt site, so it has no recipient.';
        sendButton.textContent = 'Send';
      } else {
        recipientLine.textContent = display === name ? `Answers go to ${name}.` : `Answers go to ${display} (${name}).`;
        sendButton.textContent = `Send to ${display}`;
      }
      refresh();
    }

    function refresh() {
      const frozen = sending || !!pending;
      controls.forEach(control => { control.disabled = frozen; });
      kinds.forEach(kind => { liveButtons[kind].disabled = frozen || !capture.hidden; });
      sendButton.disabled = !name || sending || !!pending || !capture.hidden || encoding;
      removeButton.disabled = sending || !!pending || encoding;   // a photo encode in flight replaces the draft
      checkButton.hidden = !pending || !['unknown', 'busy', 'processing', 'unavailable'].includes(state);
      resendButton.hidden = !pending || state !== 'missing';
      retryButton.hidden = !pending || state !== 'retryable';
      retryButton.disabled = sending;
      checkButton.textContent = pending?.kind === 'text' ? 'Send again (same message)' : 'Check status';
      checkButton.disabled = resendButton.disabled = sending;
    }

    // Devices --------------------------------------------------------------
    function releaseDevices() {
      attempt += 1;               // a grant or photo encode still in flight now belongs to nobody
      encoding = false;
      if (recorder) {
        recorder.ondataavailable = null;
        recorder.onstop = null;
        if (recorder.state !== 'inactive') { try { recorder.stop(); } catch { /* already stopped */ } }
        recorder = null;
      }
      if (stream) stream.getTracks().forEach(track => track.stop());
      stream = null;
      clearInterval(ticker);
      ticker = null;
      liveVideo.srcObject = null;
      liveVideo.hidden = shutter.hidden = stopButton.hidden = elapsed.hidden = true;
      indicator.remove();
      capture.hidden = true;
      refresh();
    }

    function chooseRecordType(kind) {
      if (typeof MediaRecorder === 'undefined') return null;
      return RECORD_TYPES[kind].find(type => MediaRecorder.isTypeSupported?.(type)) || null;
    }

    async function startLive(kind) {
      if (destroyed || sending || pending) return;
      releaseDevices();
      if (kind !== 'photo' && !chooseRecordType(kind)) {
        say(`This browser cannot record a supported ${kind === 'video' ? 'MP4 video' : 'audio'} format here. Choose an existing file instead.`);
        pickers[kind].previousElementSibling?.focus();
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia) {
        say(`${DEVICE[kind]} is unavailable in this browser. Choose an existing file instead.`);
        return;
      }
      const mine = attempt;
      liveKind = kind;
      say('');
      capture.hidden = false;
      captureStatus.textContent = `Waiting for permission to use the ${DEVICE[kind].toLowerCase()}…`;
      refresh();
      cancelButton.focus();
      const constraints = kind === 'photo' ? { video: { facingMode: 'environment' } }
        : kind === 'voice' ? { audio: true } : { video: { facingMode: 'environment' }, audio: true };
      let granted;
      try {
        granted = await navigator.mediaDevices.getUserMedia(constraints);
      } catch (error) {
        if (mine !== attempt) return;
        releaseDevices();
        say(error?.name === 'NotAllowedError'
          ? `${DEVICE[kind]} permission was not given. Your other answers are kept; you can choose an existing file instead.`
          : `${DEVICE[kind]} is unavailable. Your other answers are kept; you can choose an existing file instead.`);
        liveButtons[kind].focus();
        return;
      }
      if (mine !== attempt || destroyed || !root.isConnected) {   // cancelled, removed or left before the grant
        granted.getTracks().forEach(track => track.stop());
        return;
      }
      stream = granted;
      // A device that goes away (unplugged, revoked, interrupted) ends the capture.
      stream.getTracks().forEach(track => track.addEventListener('ended', () => {
        if (mine !== attempt) return;
        releaseDevices();
        say(`${DEVICE[kind]} stopped. Your other answers are kept; try again or choose a file.`);
        liveButtons[kind]?.focus();
      }, { once: true }));
      indicator.textContent = `● ${DEVICE[kind]} on · for ${display || 'this page'}`;
      document.body.append(indicator);
      if (kind === 'photo') {
        captureStatus.textContent = 'Camera on. Take the photo when ready.';
        liveVideo.srcObject = stream;
        liveVideo.hidden = shutter.hidden = false;
        shutter.focus();
      } else {
        record(kind, mine);
      }
    }

    function record(kind, mine) {
      const type = chooseRecordType(kind);
      const limit = LIMITS[kind];
      const chunks = [];
      let bytes = 0;
      let started = Date.now();
      try {
        recorder = new MediaRecorder(stream, { mimeType: type });
      } catch {
        releaseDevices();
        say('Recording could not start. Choose an existing file instead.');
        return;
      }
      if (kind === 'video') { liveVideo.srcObject = stream; liveVideo.hidden = false; }
      captureStatus.textContent = `Recording ${kind}. Stop when done; it stops by itself at ${limit.seconds} seconds.`;
      stopButton.hidden = elapsed.hidden = false;
      stopButton.focus();
      recorder.ondataavailable = event => {
        if (!event.data?.size) return;
        chunks.push(event.data);
        bytes += event.data.size;
        if (bytes >= limit.liveBytes && recorder?.state === 'recording') recorder.stop();
      };
      recorder.onstop = () => {
        if (mine !== attempt) return;
        const blobType = (recorder.mimeType || type).split(';')[0];
        const blob = new Blob(chunks, { type: blobType });
        releaseDevices();
        if (!blob.size || blob.size > limit.bytes) {
          say(`The recording is empty or over ${limit.bytes / 1_000_000} MB. Record a shorter one or choose a file.`);
          liveButtons[kind].focus();
          return;
        }
        select(blob, kind, `Recorded ${kind}`);
      };
      recorder.onerror = () => {
        if (mine !== attempt) return;
        releaseDevices();
        say('Recording failed. Your other answers are kept; try again or choose a file.');
        liveButtons[kind].focus();
      };
      ticker = setInterval(() => {
        const seconds = Math.floor((Date.now() - started) / 1000);
        elapsed.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
        if (seconds >= limit.seconds && recorder?.state === 'recording') recorder.stop();
      }, 250);
      started = Date.now();
      try {
        recorder.start(1000);
      } catch {
        releaseDevices();
        say('Recording could not start. Choose an existing file instead.');
        liveButtons[kind].focus();
      }
    }

    shutter.addEventListener('click', () => {
      if (!stream) return;
      const width = liveVideo.videoWidth;
      const height = liveVideo.videoHeight;
      if (!width || !height) { say('The camera is not ready yet.'); return; }
      const scale = Math.min(1, Math.sqrt(40_000_000 / (width * height)));
      const canvas = el('canvas', { width: Math.round(width * scale), height: Math.round(height * scale) });
      const kept = () => { say('The photo could not be kept. Your earlier draft is unchanged; try again.'); };
      try {
        canvas.getContext('2d').drawImage(liveVideo, 0, 0, canvas.width, canvas.height);
      } catch {
        releaseDevices();
        kept();
        return;
      }
      releaseDevices();
      const mine = attempt;
      encoding = true;
      refresh();
      try {
        canvas.toBlob(blob => {
          if (mine !== attempt) return;          // a newer capture, cancel or removal won
          encoding = false;
          refresh();
          if (!blob || !blob.size || blob.size > LIMITS.photo.bytes) { kept(); return; }
          select(blob, 'photo', 'Photo taken');
        }, 'image/jpeg', 0.9);
      } catch {
        encoding = false;
        refresh();
        kept();
      }
    });
    stopButton.addEventListener('click', () => { if (recorder?.state === 'recording') recorder.stop(); });
    cancelButton.addEventListener('click', () => {
      const kind = liveKind;
      releaseDevices();
      say('Cancelled. Nothing was sent.');
      liveButtons[kind]?.focus();
    });

    // Review ---------------------------------------------------------------
    function clearMedia() {
      if (previewURL) URL.revokeObjectURL(previewURL);
      previewURL = null;
      media = null;
      preview.replaceChildren();
      review.hidden = true;
    }

    function select(blob, kind, label) {
      clearMedia();
      media = { blob, kind, label };
      previewURL = URL.createObjectURL(blob);
      const node = el({ photo: 'img', voice: 'audio', video: 'video' }[kind]);
      if (kind === 'photo') node.alt = 'Photo to send';
      else { node.controls = true; node.playsInline = true; }
      node.src = previewURL;
      preview.append(node);
      summary.textContent = `${label} · ${Math.ceil(blob.size / 1000)} KB · not sent yet`;
      disclosure.textContent = kind === 'voice'
        ? `The configured transcription service receives the recording, and ${display || 'the wolt'} receives the transcript.`
        : kind === 'video'
          ? `${display || 'The wolt'} receives a private copy of the video with its container and stream metadata removed, kept for 30 days.`
          : `${display || 'The wolt'} receives a private photo with its metadata removed, kept for 30 days.`;
      review.hidden = false;
      say(`${label} ready to review. Nothing is sent until you press Send.`);
      refresh();
    }

    function pickFile(kind, picker) {
      const file = picker.files[0];
      picker.value = '';
      if (!file) return;                      // a cancelled picker keeps the draft
      if (!file.size || file.size > LIMITS[kind].bytes) {
        say(`Choose a file up to ${LIMITS[kind].bytes / 1_000_000} MB. Your other answers are kept.`);
        return;
      }
      releaseDevices();
      select(file, kind, file.name || `Chosen ${kind}`);
    }

    removeButton.addEventListener('click', () => {
      if (encoding || sending || pending) return;
      const kind = media?.kind;
      clearMedia();
      say('Attachment removed.');
      refresh();
      (liveButtons[kind] || sendButton).focus();
    });

    // Send -----------------------------------------------------------------
    function answerText() {
      const parts = [];
      const picked = choiceInputs.filter(input => input.checked)
        .map(input => choices[choiceInputs.indexOf(input)])
        .map(choice => (choice.label === choice.value ? choice.label : `${choice.label} (value: ${choice.value})`));
      if (picked.length) parts.push(`Choice: ${picked.join(', ')}`);
      const text = textArea?.value.trim();
      if (text) parts.push(text);
      return parts.join('\n');
    }

    function finish(message, clear) {
      say(message);
      if (clear) {
        clearMedia();
        if (textArea) textArea.value = '';
        choiceInputs.forEach(input => { input.checked = false; });
      }
      pending = null;
      state = '';
    }

    function settle(next) {
      state = next;
      switch (next) {
        case 'delivered': finish(`Queued for ${display}.`, true); break;
        case 'received': case 'stored': case 'ready': state = 'processing'; say('Processing…'); break;
        case 'transcribing': state = 'processing'; say('Transcribing…'); break;
        case 'busy': say('Still being handled. Check status before sending again.'); break;
        case 'failed_retryable': case 'uncertain_retryable':
          state = 'retryable';  // same receipt: Retry transcribes the stored recording again
          say('Voice transcription did not finish. Use Retry transcription when ready.'); break;
        case 'rejected': finish('The attachment did not pass the format, size or duration checks. Choose another.', false); break;
        case 'interrupted': case 'expired': case 'undeliverable': finish('The attachment could not be queued.', false); break;
        case 'missing': say('No receipt was found. Use Send again to resend the same answer.'); break;
        case 'rate_limited': state = 'missing'; say('Too many sends this minute. Wait a minute, then use Send again.'); break;
        case 'storage_full': state = 'missing'; say('Lodge storage for page media is full. Nothing was queued.'); break;
        case 'unavailable': say('Processing is unavailable right now. Nothing new was queued; check status later.'); break;
        default: state = 'unknown'; say('Delivery is unknown. Check status before sending again.');
      }
    }

    async function post(action) {
      const url = `/wolts/${encodeURIComponent(name)}/media/${pending.id}/${action}`;
      const init = { method: 'POST', mode: 'same-origin', redirect: 'error', referrerPolicy: 'same-origin',
        signal: signal(120_000) };
      if (action === pending.kind) {
        init.body = pending.blob;
        init.headers = { 'Content-Type': 'application/octet-stream', 'X-Wolt-Question': questionId };
        if (pending.answer) init.headers['X-Wolt-Answer'] = base64(pending.answer);
      }
      const response = await fetch(url, init);
      if (destroyed) return;
      if (response.status === 403) return finish('Sending is not allowed from here.', false);
      if (response.status === 404) return finish('The recipient is unavailable.', false);
      if ([400, 413].includes(response.status)) return settle('rejected');
      settle((await response.json()).state);
    }

    async function postText() {
      // The Lodge writes the inbox envelope; the page sends only its question ID and answer.
      const response = await fetch(`/wolts/${encodeURIComponent(name)}/message`, {
        method: 'POST', mode: 'same-origin', redirect: 'error', referrerPolicy: 'same-origin',
        signal: signal(30_000),
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key: pending.key, page_question: questionId, page_answer: pending.answer }),
      });
      const result = await response.json().catch(() => ({}));
      if (destroyed) return;
      if (response.ok && result.ok === true && Number.isInteger(result.seq)) {
        finish(`Queued for ${display}.`, true);
      } else if (response.status === 400 || response.status === 403 || response.status === 404) {
        finish('The answer could not be queued. Your draft is kept.', false);
      } else {
        // Not confirmed: keep the answer and its key; Send again cannot queue it twice.
        state = 'unknown';
        say(response.status === 429 ? 'Too many sends this minute. Wait a minute, then use Send again.'
          : 'Delivery is unknown. Use Send again; the same answer is never queued twice.');
      }
    }

    async function run(action) {
      if (sending || !pending || destroyed) return;
      sending = true;
      refresh();
      try {
        if (pending.kind === 'text') await postText();
        else await post(action);
      } catch {
        if (!destroyed) settle('unknown');
      } finally {
        sending = false;
        if (!destroyed) refresh();
      }
    }

    // Every action that uploads or calls the provider needs the owner's own tap or key.
    sendButton.addEventListener('click', event => {
      if (!event.isTrusted || !name || sending || pending || destroyed) return;
      const answer = answerText();
      if (new TextEncoder().encode(answer).length > ANSWER_BYTES) {
        say('The answer is over 4 KB. Shorten it before sending.');
        textArea?.focus();
        return;
      }
      if (!media && !answer) { say('Add an answer before sending.'); return; }
      if (media) {
        pending = { kind: media.kind, id: newID(), blob: media.blob, answer };
      } else {
        pending = { kind: 'text', key: `page-${newID()}`, answer };
      }
      say('Sending…');
      run(pending.kind);
    });
    checkButton.addEventListener('click', event => {
      if (!event.isTrusted) return;
      if (pending?.kind === 'text') run('text'); else run('status');
    });
    resendButton.addEventListener('click', event => { if (event.isTrusted) run(pending.kind); });
    retryButton.addEventListener('click', event => { if (event.isTrusted) run('retry'); });

    function onPageHide() { releaseDevices(); }
    window.addEventListener('pagehide', onPageHide);
    // An author script that removes the mount without destroy() still ends any capture.
    const detached = new MutationObserver(() => {
      if (!root.isConnected && (stream || capture.hidden === false)) releaseDevices();
    });
    detached.observe(document, { childList: true, subtree: true });

    element.append(root);
    setRecipient();
    if (name) {
      fetch(`/wolt/${encodeURIComponent(name)}/_/manifest.json`, { mode: 'same-origin' })
        .then(response => (response.ok ? response.json() : {}))
        .then(manifest => {
          const label = manifest?.wolt?.display_name;
          if (!destroyed && typeof label === 'string' && label.trim() && !pending) {
            display = label.trim();
            setRecipient();
          }
        })
        .catch(() => {});
    }

    return {
      destroy() {
        if (destroyed) return;
        releaseDevices();
        destroyed = true;
        requests.abort();
        clearMedia();
        window.removeEventListener('pagehide', onPageHide);
        detached.disconnect();
        root.remove();
      },
    };
  }

  window.WoltFeedback = Object.freeze({ mount });
  window.mountFeedback = mount;
})();
