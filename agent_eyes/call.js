const phone = document.querySelector('#phone');
const reply = document.querySelector('#reply');
let context, stream, playing, epoch = 0, last = 0, queue = Promise.resolve();
let listening = false, speaking = false, recognizing = 0;
let recognition = Promise.resolve();
let stopGeneration = 0, fullStops = 0, activeDecision = null;
const pendingSpeech = new Map();
let spokenDecision = null, failedDecision = null, acknowledged = {};

async function post(path, body, signal) {
  const response = await fetch(path, {method:'POST', body, signal});
  if (!response.ok) throw Error(path);
  return response.json();
}
function interrupt() {
  epoch++;
  playing?.stop();
  window.speechSynthesis?.cancel();
  playing = null;
  queue = Promise.resolve();
  for (const event of pendingSpeech.values()) {
    if (event.started && event.kind !== 'decision') pendingSpeech.delete(event.id);
    else event.started = event.queued = false;
  }
}
function record(text) {
  const row = document.createElement('div');
  row.textContent = text;
  document.querySelector('#history').prepend(row);
}
window.speechSynthesis?.getVoices();
function say(text, id, fresh = () => text) {
  const valid = () => {
    const event = pendingSpeech.get(id);
    return !id || (event && (event.kind !== 'decision' || event.decision_id === activeDecision));
  };
  const failed = () => {
    if (turn !== epoch) return;
    if (pendingSpeech.get(id)?.kind === 'decision') failedDecision = activeDecision;
    pendingSpeech.delete(id);
    reply.textContent += ' ' + labels.silent;
  };
  const finished = resolve => () => {
    if (turn === epoch && valid()) {
      const event = pendingSpeech.get(id);
      if (event?.kind === 'decision') spokenDecision = event.decision_id;
      pendingSpeech.delete(id);
    }
    resolve();
  };
  // Stop results can go stale while speech is synthesized, so the wording is read again before playback.
  const wording = () => fresh().replace(/https?:\/\/\S{33,}/g, labels.link).slice(0,200);
  const turn = epoch;
  queue = queue.then(async function play() {
    if (turn !== epoch || !valid()) return;
    text = wording();
    if (document.documentElement.lang === 'en') throw Error('OS speech');
    const result = await post('/say', JSON.stringify({text}));
    if (!result.audio) throw Error('Irodori');
    const data = await (await fetch(result.audio)).arrayBuffer();
    const buffer = await context.decodeAudioData(data);
    if (turn !== epoch || !valid()) return;
    if (wording() !== text) return play();
    if (id) pendingSpeech.get(id).started = true;
    playing = context.createBufferSource();
    playing.buffer = buffer;
    const gain = context.createGain();
    gain.gain.value = 10 ** (gainDb / 20);
    playing.connect(gain).connect(context.destination);
    await new Promise(resolve => {
      playing.onended = finished(resolve);
      record(text);
      playing.start();
    });
  }).catch(async () => {
    if (turn !== epoch || !valid()) return;
    text = wording();
    record(text);
    if (id) reply.textContent = text;
    const local = window.speechSynthesis?.getVoices().find(voice =>
      voice.localService && voice.lang.startsWith(document.documentElement.lang));
    if (!local) {
      failed();
      return;
    }
    await new Promise(resolve => {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.voice = local;
      utterance.lang = document.documentElement.lang;
      utterance.onend = finished(resolve);
      utterance.onerror = () => {
        failed();
        resolve();
      };
      if (id) pendingSpeech.get(id).started = true;
      window.speechSynthesis.speak(utterance);
    });
  });
}
const newClient = () => window.crypto?.randomUUID?.() || String(Math.random());
let client = newClient();
let sequence = 0, latestSent = 0;
let awaitingReply = null, confirmedStop = 0;
const stopNotices = [];
const pendingStops = new Set();
let clock = window.initialClock || {session:0, generation:0, barrier:0};
function stopText(text, slot, generation, started = clock.started) {
  // Its per-agent status is out of date once a later stop all has been observed.
  if (!slot && generation < clock.barrier) return labels.later_stop;
  const restarted = slot ? started?.[slot] > generation : Object.values(started || {}).some(start => start > generation);
  return restarted ? labels.earlier_stop.replace('{text}', () => text) : text;
}
function sayStop(text, slot, generation, started) {
  say(stopText(text, slot, generation, started), undefined, () => stopText(text, slot, generation));
}
function announceStop(text, number, slot, generation, started) {
  if (number) confirmedStop = Math.max(confirmedStop, number);
  const current = stopText(text, slot, generation, started);
  // A historical result must not replace the reply to a newer command.
  if (current === text || number === latestSent) reply.textContent = current;
  if (speaking) stopNotices.push({text, slot, generation});
  else sayStop(text, slot, generation, started);
}
function observeGeneration(value) {
  if (value.generation <= clock.generation) return;
  if (value.session !== clock.session) last = 0;
  if (value.barrier > clock.barrier) {
    pendingSpeech.clear();
    pendingStops.clear();
    awaitingReply = null;
    recognition = Promise.resolve();
    recognizing = 0;
    stopGeneration++;
    if (!value.stop_reply) fullStops++;
    interrupt();
    stopNotices.length = 0;
    if (value.stop_origin?.[0] === client && value.stop_origin[1] <= sequence) {
      announceStop(value.stop_reply || labels.stopped, value.stop_origin[1], null, value.barrier, value.started);
    }
  }
  clock = value;
}
async function command(text, capturedGeneration, decision = activeDecision, version = clock.generation, number = ++sequence, urgent = false, onset) {
  if (!text.trim() || (!urgent && capturedGeneration !== undefined && capturedGeneration !== stopGeneration)) return;
  if (capturedGeneration === undefined && number > latestSent) interrupt();
  const turn = epoch;
  const caller = client;
  try { context ||= new AudioContext({sampleRate:16000}); } catch { reply.textContent = labels.silent; }
  latestSent = Math.max(latestSent, number);
  if (number === latestSent) awaitingReply = number;
  if (urgent || /stop|停止|止めて|とめて|ストップ/i.test(text)) pendingStops.add(number);
  try {
    const payload = {text, defer:true, decision_id:decision, client, sequence:number};
    payload.generation = version;
    payload.manual = capturedGeneration === undefined;
    if (!payload.manual) Object.assign(payload, {acknowledged, onset});
    if (!payload.manual && decision !== activeDecision) payload.decision_id = null;
    const result = await post('/voice', JSON.stringify(payload), AbortSignal.timeout(10000));
    if (capturedGeneration === stopGeneration) Object.assign(acknowledged, result.applied);
    observeGeneration(result);
    if (caller !== client) return;
    if (result.stopped_all) {
      if (number > confirmedStop) announceStop(result.stop_reply || labels.stopped, number, null, result.barrier);
      return;
    }
    if (!result.ok) {
      if (result.barrier !== clock.barrier) return;
      if (result.reply && number > confirmedStop) {
        if (result.reply === labels.nothing_to_stop) announceStop(result.reply, number, null, result.barrier);
        else announceStop(result.reply);
      }
      else if (!result.reply && number === latestSent && (capturedGeneration === undefined || capturedGeneration === stopGeneration)) reply.textContent = labels.failed;
      return;
    }
    const slot = result.stopped_slot;
    const stillStopped = slot && result.barrier === clock.barrier && clock.started?.[slot] <= result.generation;
    if (stillStopped) return announceStop(result.reply, null, slot, result.generation);
    if (turn !== epoch || number !== latestSent || result.generation < clock.generation) return;
    reply.textContent = result.reply;
    if (speaking) return;
    const playback = epoch;
    try { await context?.resume(); } catch { /* say handles audio fallback. */ }
    if (!speaking && playback === epoch) say(result.reply);
  } catch {
    if (caller === client && awaitingReply === number && number === latestSent) reply.textContent = labels.failed;
  } finally {
    pendingStops.delete(number);
    if (awaitingReply === number) awaitingReply = null;
  }
}
function showEvents(events) {
  document.querySelector('#log').replaceChildren(...events.slice(-40).reverse().map(event => {
    const row = document.createElement('div');
    row.className = 'ev-' + (event.kind === 'error' ? 'error' : event.slot);
    row.textContent = event.t + ' · ' + SLOTS[event.slot].name + ' · ' + event.text;
    return row;
  }));
  if (listening && (speaking || recognizing || pendingStops.size || awaitingReply !== null)) return;
  const pending = events.filter(event => event.id > last);
  last = pending.at(-1)?.id ?? last;
  const priority = {decision: 0, result: 1, summary: 2, view: 3, error: 4};
  for (const event of pending.sort((a,b) => priority[a.kind] - priority[b.kind])) {
    if (!listening || event.kind === 'error' || event.kind === 'decision') continue;
    if (event.kind === 'view' && events.some(other =>
      other.slot === event.slot && other.id > event.id)) continue;
    pendingSpeech.set(event.id, event);
  }
  if (listening && activeDecision && spokenDecision !== activeDecision && failedDecision !== activeDecision && !pendingSpeech.has(activeDecision)) {
    pendingSpeech.set(activeDecision, {kind:'decision', slot:'c', text:labels.decision,
      id:activeDecision, decision_id:activeDecision});
  }
  for (const event of [...pendingSpeech.values()].sort((a,b) => priority[a.kind] - priority[b.kind])) {
    if (event.kind === 'view' && events.some(other => other.slot === event.slot && other.id > event.id)) {
      pendingSpeech.delete(event.id);
      continue;
    }
    if (event.kind === 'decision' && event.decision_id !== activeDecision) {
      pendingSpeech.delete(event.id);
      continue;
    }
    if (event.queued) break;
    event.queued = true;
    say(event.slot.toUpperCase() + '. ' + event.text, event.id);
    break;
  }
}
function hangup() {
  pendingStops.clear();
  stopNotices.length = 0;
  awaitingReply = null;
  acknowledged = {};
  failedDecision = spokenDecision = null;
  client = newClient();
  listening = speaking = false;
  recognition = Promise.resolve();
  recognizing = 0;
  stopGeneration++;
  pendingSpeech.clear();
  interrupt();
  stream?.getTracks().forEach(track => track.stop());
  stream = null;
  context?.close();
  context = null;
  phone.textContent = labels.call;
}
phone.onclick = async () => {
  if (listening) return hangup();
  phone.disabled = true;
  try {
    context ||= new AudioContext({sampleRate:16000});
    await context.resume();
    stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}});
    const input = context.createMediaStreamSource(stream);
    const processor = context.createScriptProcessor(1024, 1, 1);
    let chunks = [], quiet = 0, generation, full, decision, version, number, onset;
    const inputStream = stream;
    processor.onaudioprocess = async event => {
      if (!listening || inputStream !== stream) return;
      const samples = event.inputBuffer.getChannelData(0);
      const loud = samples.reduce((sum,x) => sum+x*x,0)/samples.length > .0004;
      if (!loud && !speaking) return;
      if (!speaking) {
        const timer = window.performance;
        onset = timer?.timeOrigin ? timer.timeOrigin + timer.now() : Date.now();
        number = ++sequence;
        version = clock.generation;
        generation = stopGeneration;
        full = fullStops;
        decision = spokenDecision;
        interrupt();
      }
      speaking = true;
      quiet = loud ? 0 : quiet + 1;
      chunks.push(Int16Array.from(samples, x => Math.max(-1,Math.min(1,x))*32767));
      if (quiet < 11 && chunks.length < 230) return;
      const audio = new Blob(chunks);
      chunks = [];
      speaking = false;
      for (const notice of stopNotices.splice(0)) {
        if (!notice.slot || clock.started?.[notice.slot] <= notice.generation) sayStop(notice.text, notice.slot, notice.generation);
      }
      const session = stream, captured = generation, target = decision, stamp = version, order = number;
      const capturedFull = full, started = stopGeneration, capturedOnset = onset;
      // A manual stop seen late but made before speech began must not cancel this utterance; without its time, assume after.
      const stoppedSince = () => capturedFull !== fullStops && !(clock.manual_stop > 0 && clock.manual_stop < capturedOnset);
      if (stoppedSince()) return;
      recognizing++;
      const response = post('/listen', audio).catch(() => null);
      const previous = recognition;
      const current = response.then(async result => {
        if (!result?.urgent) await previous;
        if (stream !== session || !listening) return;
        if (started === stopGeneration) recognizing--;
        // Another spoken stop can leave work running that this one still covers.
        if (stoppedSince() || (captured !== stopGeneration && !result?.urgent)) return;
        if (!result) throw Error('Whisper');
        record("🎙 " + result.text);
        await command(result.text, captured, target, stamp, order, result.urgent, capturedOnset);
      }).catch(() => { reply.textContent = labels.failed; });
      recognition = Promise.all([previous, current]).then(() => undefined);
    };
    input.connect(processor);
    processor.connect(context.destination);
    phone.textContent = labels.end;
    client = newClient();
    listening = true;
  } catch {
    hangup();
    reply.textContent = labels.failed;
  } finally { phone.disabled = false; }
};
window.addEventListener('pagehide', hangup);
