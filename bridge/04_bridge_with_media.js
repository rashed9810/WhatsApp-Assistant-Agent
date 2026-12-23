// 04_bridge_with_media.js — STEPS 7 + 8
// New compared with Step 3:
//   1. Voice notes and photos are downloaded and passed to the brain.
//   2. EVERY reply (automatic or approved by you) is sent from the brain's outbox. Before, a slow
//      automatic reply was lost when the brain needed longer than 15 seconds.
//   3. A reply is never sent twice, even if the brain is restarted at the wrong moment.
//
// Run the brain FIRST:  python run_step8.py
// Then:                 node 04_bridge_with_media.js
// Stop any earlier bridge file before running this one (they share one WhatsApp login).

const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcode = require('qrcode-terminal');
const { ALLOWED_NUMBERS, BRAIN_URL, BRAIN_TIMEOUT_MS } = require('./config');

const BRAIN_BASE = BRAIN_URL.replace(/\/incoming$/, ''); // http://127.0.0.1:8000
const OUTBOX_EVERY_MS = 3000;
const THINKING_TIMEOUT_MS = 5 * 60 * 1000; // voice notes can take a while on a slow computer
const DOWNLOAD_TIMEOUT_MS = 60 * 1000;
const MEDIA_TYPES = ['ptt', 'audio', 'image']; // ptt = voice note
const MAX_MEDIA_BYTES = 16 * 1024 * 1024;

const client = new Client({
  authStrategy: new LocalAuth({ clientId: 'stanley-agent' }),
  puppeteer: { headless: true },
});

const botSentIds = new Set();       // ids of messages the BOT sent (so we don't label them as yours)
const handledOutbox = new Set();    // outbox items already sent, in case the brain missed our "sent"
const warnedNotAllowed = new Set(); // outbox items we refused, so we only warn once

// ---------- talking to the brain ----------

async function callBrain(path, method = 'GET', body = undefined, timeoutMs = BRAIN_TIMEOUT_MS) {
  try {
    const res = await fetch(BRAIN_BASE + path, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (!res.ok) {
      console.error(`   brain error ${res.status} on ${path}: ${await res.text()}`);
      return null;
    }
    return await res.json();
  } catch (err) {
    console.error(`   brain not reachable (${path}):`, err.name === 'TimeoutError' ? 'timed out' : err.message);
    return null;
  }
}

// Only one-to-one chats: no groups, status updates, channels or broadcast lists.
function isPrivateChat(id) {
  return id.endsWith('@c.us') || id.endsWith('@lid');
}

// Returns the voice note or photo as base64 text, or null if that fails (the brain then holds it).
async function downloadMedia(msg) {
  if (!msg.hasMedia || !MEDIA_TYPES.includes(msg.type)) return null;
  let timer;
  try {
    const tooSlow = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error('download timed out')), DOWNLOAD_TIMEOUT_MS);
    });
    const media = await Promise.race([msg.downloadMedia(), tooSlow]);
    if (!media || !media.data) throw new Error('file is no longer available');
    if (media.data.length * 0.75 > MAX_MEDIA_BYTES) throw new Error('file is too big');
    return media.data;
  } catch (err) {
    console.error(`   could not download the ${msg.type}: ${err.message}`);
    return null;
  } finally {
    clearTimeout(timer);
  }
}

// ---------- WhatsApp events ----------

client.on('qr', (qr) => {
  console.log('\nScan this with your phone: WhatsApp > Linked devices > Link a device\n');
  qrcode.generate(qr, { small: true });
});
client.on('auth_failure', (m) => console.error('Login failed:', m));
client.on('disconnected', (reason) => console.log('Disconnected:', reason));

let outboxTimer = null;
client.on('ready', () => {
  console.log(`Bridge (Step 8) connected. Dashboard: ${BRAIN_BASE}\n`);
  if (!outboxTimer) outboxTimer = setInterval(checkOutbox, OUTBOX_EVERY_MS); // 'ready' can fire twice
});

// A) Someone writes to you
client.on('message', async (msg) => {
  try {
    if (msg.isStatus || msg.fromMe || !isPrivateChat(msg.from)) return;

    const contact = await msg.getContact();
    const name = contact.name || contact.pushname || 'Unknown';
    const number = contact.number || msg.from.split('@')[0];
    console.log(`IN  ${name} (${number}) [${msg.type}]: ${msg.body || '(no text)'}`);

    const result = await callBrain('/incoming', 'POST', {
      message_id: msg.id._serialized,
      chat_id: msg.from,
      sender_name: name,
      sender_number: number,
      type: msg.type,
      text: msg.body || '',
      has_media: msg.hasMedia,
      media_base64: await downloadMedia(msg),
      timestamp: msg.timestamp,
    }, THINKING_TIMEOUT_MS);

    if (!result) return console.log('   -> no answer from the brain; look at the dashboard');
    if (result.action === 'hold') {
      const urgent = result.urgency === 'high' ? '*** URGENT *** ' : '';
      console.log(`   -> ${urgent}HELD: ${result.reason}. Decide at ${BRAIN_BASE}`);
    } else if (result.action === 'ignore') {
      console.log(`   -> no reply: ${result.reason}`);
    }
    // 'queued' = an automatic reply; checkOutbox() sends it within a few seconds.
  } catch (err) {
    console.error('   could not handle this message:', err.message);
  }
});

// B) A message LEAVES your account (you typed it on your phone, or the bot sent it)
client.on('message_create', async (msg) => {
  try {
    if (!msg.fromMe || !isPrivateChat(msg.to)) return;

    // Wait a moment: if the bot sent this, checkOutbox() will have registered its id by then.
    await new Promise((r) => setTimeout(r, 1500));
    if (botSentIds.has(msg.id._serialized)) return;

    const chat = await msg.getChat();
    const contact = await chat.getContact();
    const number = contact.number || msg.to.split('@')[0];

    await callBrain('/outgoing', 'POST', {
      message_id: msg.id._serialized,
      chat_id: msg.to,
      number,
      text: msg.body || '',
      type: msg.type,
      timestamp: msg.timestamp,
      source: 'owner_phone',
    });
    console.log(`YOU -> ${contact.name || contact.pushname || number}: ${msg.body || `(${msg.type})`}`);
  } catch (err) {
    console.error('   could not record your message:', err.message);
  }
});

// C) Every 3 seconds: send what is in the outbox
let checking = false;
async function checkOutbox() {
  if (checking) return; // don't start a second check while one is running
  checking = true;
  try {
    for (const item of (await callBrain('/outbox')) || []) {
      if (!ALLOWED_NUMBERS.includes(item.number)) {
        if (!warnedNotAllowed.has(item.id)) {
          console.log(`   reply #${item.id} is for ${item.number}, which is not in ALLOWED_NUMBERS. Not sent.`);
          warnedNotAllowed.add(item.id);
        }
        continue;
      }
      if (!handledOutbox.has(item.id)) {
        handledOutbox.add(item.id); // before sending: rather miss one reply than send it twice
        try {
          const sent = await client.sendMessage(item.chat_id, item.final_text);
          botSentIds.add(sent.id._serialized);
          console.log(`OUT ${item.display_name || item.number} (${item.auto ? 'auto' : 'approved'} #${item.id}): ${item.final_text}`);
          await callBrain('/outgoing', 'POST', {
            message_id: sent.id._serialized,
            chat_id: item.chat_id,
            number: item.number,
            text: item.final_text,
            type: 'chat',
            timestamp: Math.floor(Date.now() / 1000),
            source: 'bot',
          });
        } catch (err) {
          // Don't retry by itself (it may have gone out after all): put it back in the dashboard.
          console.error(`   sending #${item.id} failed: ${err.message}. It is back in the dashboard.`);
          if (await callBrain(`/outbox/${item.id}/failed`, 'POST')) handledOutbox.delete(item.id);
          continue;
        }
      }
      await callBrain(`/outbox/${item.id}/sent`, 'POST');
    }
  } finally {
    checking = false;
  }
}

client.initialize();
