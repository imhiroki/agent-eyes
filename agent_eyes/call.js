const phone = document.querySelector('#phone');
const reply = document.querySelector('#reply');
let context, stream, playing, epoch = 0, last = 0, queue = Promise.resolve();
let listening = false, speaking = false, recognizing = 0;
let recognition = Promise.resolve();
let stopGeneration = 0, activeDecision = null;
const pendingSpeech = new Map();
let spokenDecision = null, failedDecision = null, acknowledged = {};

async function post(path, body, signal) {
  const response = await fetch(path, {method:'POST', body, signal});
  if (!response.ok) throw Error(path);
  return response.json();
}
function interrupt(keepResults = false) {
  epoch++;
  playing?.stop();
  window.speechSynthesis?.cancel();
  playing = null;
  queue = Promise.resolve();
  for (const event of pendingSpeech.values()) {
    if (event.started && event.kind !== 'decision' && !(keepResults && event.kind === 'result')) pendingSpeech.delete(event.id);
    else event.started = event.queued = false;
  }
}
function record(text) {
  const row = document.createElement('div');
  row.textContent = text;
  document.querySelector('#history').prepend(row);
}
window.speechSynthesis?.getVoices();
function say(text, id) {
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
  text = text.replace(/https?:\/\/\S{33,}/g, labels.link).slice(0,200);
  const turn = epoch;
  queue = queue.then(async () => {
    if (turn !== epoch || !valid()) return;

    if (document.documentElement.lang === 'en') throw Error('OS speech');
    const result = await post('/say', JSON.stringify({text}));
    if (!result.audio) throw Error('Irodori');
    const data = await (await fetch(result.audio)).arrayBuffer();
    const buffer = await context.decodeAudioData(data);
    if (turn !== epoch || !valid()) return;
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
    record(text);
    reply.textContent = text;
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
const awaitingReply = new Set();
let clock = window.initialClock || {session:0, generation:0, barrier:0};
function observeGeneration(value) {
  if (value.generation <= clock.generation) return;
  if (value.session !== clock.session) last = 0;
  if (value.barrier > clock.barrier) {
    pendingSpeech.clear();
    for (const id of awaitingReply) {
      if (value.stop_origin?.[0] !== client || value.stop_origin[1] !== id) awaitingReply.delete(id);
    }
    recognition = Promise.resolve();
    recognizing = 0;
    stopGeneration++;
    interrupt();
  }
  clock = value;
}
async function command(text, capturedGeneration, decision = activeDecision, version = clock.generation, number = ++sequence) {
  if (!text.trim() || (capturedGeneration !== undefined && capturedGeneration !== stopGeneration)) return;
  interrupt();
  const turn = epoch;
  const caller = client;
  if (clock.stop_origin?.[0] === client && version >= clock.barrier) awaitingReply.delete(clock.stop_origin[1]);
  latestSent = Math.max(latestSent, number);
  awaitingReply.add(number);
  try {
    const payload = {text, defer:true, decision_id:decision, client, sequence:number};
    payload.generation = version;
    payload.manual = capturedGeneration === undefined;
    if (!payload.manual) payload.acknowledged = acknowledged;
    if (!payload.manual && decision !== activeDecision) payload.decision_id = null;
    const result = await post('/voice', JSON.stringify(payload), AbortSignal.timeout(10000));
    if (capturedGeneration === stopGeneration) Object.assign(acknowledged, result.applied);
    observeGeneration(result);
    const currentStop = result.stopped_all && caller === client && awaitingReply.has(number) &&
      result.session === clock.session && result.barrier === clock.barrier;
    if (!result.ok) {
      if (caller === client && number === latestSent && result.barrier === clock.barrier &&
          (turn === epoch || clock.stop_origin?.[0] !== client)) reply.textContent = labels.failed;
      return;
    }
    if (!currentStop && (turn !== epoch || result.generation < clock.generation)) return;
    if (result.stopped_all && turn !== epoch && !speaking) interrupt(true);
    reply.textContent = result.reply;
    if (speaking) return;
    const playback = epoch;
    if (!context) context = new AudioContext({sampleRate:16000});
    await context.resume();
    if (!speaking && playback === epoch) say(result.reply);
  } catch {
    if (caller !== client || !awaitingReply.has(number)) return;
    const stopped = clock.stop_origin?.[0] === caller && clock.stop_origin[1] === number;
    if (!stopped && number !== latestSent) return;
    reply.textContent = stopped ? labels.stopped : labels.failed;
    if (stopped && !speaking) say(labels.stopped);
  } finally {
    awaitingReply.delete(number);
  }
}
function showEvents(events) {
  document.querySelector('#log').replaceChildren(...events.slice(-40).reverse().map(event => {
    const row = document.createElement('div');
    row.className = 'ev-' + (event.kind === 'error' ? 'error' : event.slot);
    row.textContent = event.t + ' · ' + SLOTS[event.slot].name + ' · ' + event.text;
    return row;
  }));
  if (listening && (speaking || recognizing || awaitingReply.size)) return;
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
  awaitingReply.clear();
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
    let chunks = [], quiet = 0, generation, decision, version, number;
    const inputStream = stream;
    processor.onaudioprocess = async event => {
      if (!listening || inputStream !== stream) return;
      const samples = event.inputBuffer.getChannelData(0);
      const loud = samples.reduce((sum,x) => sum+x*x,0)/samples.length > .0004;
      if (!loud && !speaking) return;
      if (!speaking) {
        number = ++sequence;
        version = clock.generation;
        generation = stopGeneration;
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
      const session = stream, captured = generation, target = decision, stamp = version, order = number;
      if (captured !== stopGeneration) return;
      recognizing++;
      const response = post('/listen', audio).catch(() => null);
      const previous = recognition;
      const current = response.then(async result => {
        if (!result?.urgent) await previous;
        if (stream !== session || !listening || captured !== stopGeneration) return;
        if (!result) throw Error('Whisper');
        record("🎙 " + result.text);
        await command(result.text, captured, target, stamp, order);
      }).catch(() => { reply.textContent = labels.failed; })
        .finally(() => { if (stream === session && captured === stopGeneration) recognizing--; });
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
