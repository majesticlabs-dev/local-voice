import { LocalTTSClient } from './api.js';
import { loadSettings, setSetting } from './store.js';
import { MSG, JOB_STATUS } from './constants.js';

const $ = (s) => document.querySelector(s);

let settings;
let voices = [];
let api;
let serviceReady = false;
let selectedVoiceAvailable = true;
let setupNeeded = false;
let currentJob = {
  status: JOB_STATUS.IDLE,
  chunksTotal: 0,
  chunksDone: 0,
  errorMessage: '',
};

function blockingDependencies(dependencies = []) {
  return dependencies.filter((dependency) => dependency?.required && !dependency?.available && dependency.name === 'ffmpeg');
}

function syncTransportButtons() {
  const btnSpeak = $('#btn-speak');
  const btnPause = $('#btn-pause');
  const btnStop = $('#btn-stop');
  const active = [JOB_STATUS.SYNTHESIZING, JOB_STATUS.PLAYING, JOB_STATUS.PAUSED].includes(currentJob.status);

  btnSpeak.style.display = active ? 'none' : 'flex';
  btnSpeak.disabled = !serviceReady || !selectedVoiceAvailable;
  btnPause.disabled = !active;
  btnStop.disabled = !active;
}

async function init() {
  settings = await loadSettings();
  api = new LocalTTSClient(settings.serverUrl);

  $('#rate-slider').value = settings.rate;
  $('#rate-value').textContent = `${settings.rate}x`;
  $('#mode-select').value = settings.mode;

  $('#version').textContent = `v${chrome.runtime.getManifest().version}`;

  checkHealth().then((ready) => {
    if (ready) return loadVoices();
    $('#voice-select').innerHTML = '<option value="">Service unavailable</option>';
    return null;
  });

  chrome.runtime.sendMessage({ type: MSG.GET_STATE }, (res) => {
    if (chrome.runtime.lastError) return;
    if (res && res.job) updateUI(res.job);
  });
}

async function checkHealth() {
  const dot = $('#health-dot');
  const label = $('#health-label');
  try {
    const data = await api.health();
    const engineLabel = data.engine || 'Local Voice';
    const blocking = blockingDependencies(data.dependencies);
    setupNeeded = data.status === 'setup_needed' && blocking.length === 0;
    serviceReady = (Boolean(data.ready) || setupNeeded) && blocking.length === 0;
    if (blocking.length) {
      dot.className = 'health-dot error';
      label.textContent = blocking[0].name === 'ffmpeg' ? 'ffmpeg missing' : 'Service issue';
      label.title = blocking[0].detail || '';
    } else {
      dot.className = data.status === 'setup_needed' ? 'health-dot unknown' : serviceReady ? 'health-dot ok' : 'health-dot error';
      label.textContent = data.status === 'setup_needed' ? 'Model setup needed' : serviceReady ? engineLabel : 'Service unavailable';
      label.title = data.status === 'setup_needed' ? 'Open Model Manager in the Local Voice desktop app to download a language.' : '';
      if (data.status === 'setup_needed' && currentJob.status === JOB_STATUS.IDLE) {
        $('#status-text').textContent = 'Open desktop Model Manager to download a language';
      }
    }
  } catch (_) {
    serviceReady = false;
    setupNeeded = false;
    dot.className = 'health-dot error';
    label.textContent = 'Service unavailable';
    label.title = '';
  }
  syncTransportButtons();
  return serviceReady;
}

function syncToneOptions() {
  const tones = voices.find((voice) => voice.id === settings.voice)?.tones ?? [];
  $('#tone-row').hidden = !tones.length || !selectedVoiceAvailable;
  const select = $('#tone-select');
  select.innerHTML = '';
  for (const tone of tones) {
    const option = document.createElement('option');
    option.value = tone;
    option.textContent = tone[0].toUpperCase() + tone.slice(1);
    select.appendChild(option);
  }
  if (tones.includes(settings.tone)) select.value = settings.tone;
}

async function loadVoices() {
  const select = $('#voice-select');
  try {
    const data = await api.voices();
    voices = data.voices;
    select.innerHTML = '';
    for (const v of data.voices) {
      const opt = document.createElement('option');
      opt.value = v.id;
      opt.disabled = v.available === false;
      opt.textContent = v.available === false ? `${v.label} (not installed)` : v.label;
      select.appendChild(opt);
    }
    const selected = data.voices.find((v) => v.id === settings.voice);
    if (!selected) {
      const opt = document.createElement('option');
      opt.value = settings.voice;
      opt.disabled = true;
      opt.textContent = `${settings.voice} (unavailable)`;
      select.appendChild(opt);
    }
    select.value = settings.voice;
    selectedVoiceAvailable = Boolean(selected) && selected.available !== false;
    syncToneOptions();
    if (!selectedVoiceAvailable && currentJob.status === JOB_STATUS.IDLE) {
      $('#status-text').textContent = 'Open desktop Model Manager to download this voice';
    }
    syncTransportButtons();
  } catch (_) {
    select.innerHTML = '<option value="">Voices unavailable</option>';
    selectedVoiceAvailable = false;
    syncToneOptions();
    syncTransportButtons();
  }
}

function updateUI(job) {
  currentJob = {
    ...currentJob,
    ...job,
  };
  const statusText = $('#status-text');
  const progress = $('#progress');
  const btnPause = $('#btn-pause');

  const labels = {
    [JOB_STATUS.IDLE]: 'Ready',
    [JOB_STATUS.QUEUED]: 'Queued...',
    [JOB_STATUS.SYNTHESIZING]: 'Synthesizing...',
    [JOB_STATUS.PLAYING]: 'Playing',
    [JOB_STATUS.PAUSED]: 'Paused',
    [JOB_STATUS.ERROR]: job.errorMessage || 'No readable text found',
  };

  statusText.textContent = job.status === JOB_STATUS.IDLE && !selectedVoiceAvailable
    ? 'Open desktop Model Manager to download this voice'
    : job.status === JOB_STATUS.IDLE && setupNeeded
      ? 'Open desktop Model Manager to download a language'
      : labels[job.status] || 'Ready';
  statusText.title = job.errorMessage || '';
  statusText.className = '';
  if ([JOB_STATUS.SYNTHESIZING, JOB_STATUS.PLAYING].includes(job.status)) {
    statusText.classList.add('active');
  } else if (job.status === JOB_STATUS.ERROR) {
    statusText.classList.add('error');
  }

  if (job.chunksTotal > 1) {
    progress.textContent = `${job.chunksDone}/${job.chunksTotal}`;
  } else {
    progress.textContent = '';
  }

  syncTransportButtons();

  if (job.status === JOB_STATUS.PAUSED) {
    btnPause.innerHTML = '&#9654;';
    btnPause.title = 'Resume';
    btnPause.classList.add('btn-primary', 'resuming');
    btnPause.classList.remove('btn-secondary');
  } else {
    btnPause.innerHTML = '&#10074;&#10074;';
    btnPause.title = 'Pause';
    btnPause.classList.add('btn-secondary');
    btnPause.classList.remove('btn-primary', 'resuming');
  }
}

$('#btn-speak').addEventListener('click', async () => {
  const ready = await checkHealth();
  if (!ready) {
    $('#status-text').textContent = $('#health-label').textContent || 'Service unavailable';
    $('#status-text').className = 'error';
    return;
  }

  $('#status-text').textContent = 'Getting text...';
  $('#status-text').className = 'active';
  chrome.runtime.sendMessage({ type: MSG.SPEAK }, () => {
    if (chrome.runtime.lastError) {
      $('#status-text').textContent = 'Extension error';
      $('#status-text').className = 'error';
    }
  });
});

$('#btn-pause').addEventListener('click', () => {
  chrome.runtime.sendMessage({ type: MSG.GET_STATE }, (res) => {
    if (chrome.runtime.lastError) return;
    if (res?.job?.status === JOB_STATUS.PAUSED) {
      chrome.runtime.sendMessage({ type: MSG.RESUME }).catch(() => {});
    } else {
      chrome.runtime.sendMessage({ type: MSG.PAUSE }).catch(() => {});
    }
  });
});

$('#btn-stop').addEventListener('click', () => {
  chrome.runtime.sendMessage({ type: MSG.STOP }).catch(() => {});
});

$('#voice-select').addEventListener('change', async (e) => {
  if (!e.target.value || e.target.selectedOptions[0]?.disabled) return;
  settings = await setSetting('voice', e.target.value);
  selectedVoiceAvailable = true;
  syncToneOptions();
  syncTransportButtons();
});

$('#tone-select').addEventListener('change', async (e) => {
  settings = await setSetting('tone', e.target.value);
});

$('#rate-slider').addEventListener('input', async (e) => {
  const val = parseFloat(e.target.value);
  $('#rate-value').textContent = `${val}x`;
  settings = await setSetting('rate', val);
});

$('#mode-select').addEventListener('change', async (e) => {
  settings = await setSetting('mode', e.target.value);
});

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === MSG.STATE_CHANGED && msg.job) {
    updateUI(msg.job);
    if (msg.job.status === JOB_STATUS.ERROR) {
      checkHealth().catch(() => {});
    }
  }
});

init();
