// SPDX-License-Identifier: Apache-2.0
// Node 22+. Trust the device CA via NODE_EXTRA_CA_CERTS for self-signed HTTPS.
import {setTimeout as delay} from 'node:timers/promises';

async function main([origin, action, slot, ...args]) {
  const player = /^P([1-4])$/i.exec(slot)?.[1];
  const body = {player: Number(player), action};
  const usage = 'Usage: node tools/xbox-controller.mjs URL detach|attach P1, unplug P1 for 3000 ms, or status P1 ID';
  if (!player || !['detach', 'attach', 'unplug', 'status'].includes(action)) throw Error(usage);
  if (action === 'unplug') {
    if (args.length !== 3 || args[0] !== 'for' || args[2] !== 'ms' || !/^\d+$/.test(args[1])) throw Error(usage);
    body.ms = Number(args[1]);
    if (body.ms < 100 || body.ms > 60000) throw Error('Duration must be 100..60000 ms');
  } else if (action === 'status') {
    if (args.length !== 1 || !/^\d+$/.test(args[0])) throw Error(usage);
    body.id = Number(args[0]);
    if (body.id < 1 || body.id > 0xffffffff) throw Error(usage);
  } else if (args.length) throw Error(usage);

  const url = new URL('/api/v1/xbox/controller', origin);
  if (!['http:', 'https:'].includes(url.protocol)) throw Error(usage);
  const headers = {'Content-Type': 'application/json'};
  if (process.env.ESPKVM_SESSION) headers.Cookie = 'kvm_session=' + process.env.ESPKVM_SESSION;
  async function post(payload) {
    const r = await fetch(url, {method: 'POST', headers, body: JSON.stringify(payload),
      redirect: 'error', signal: AbortSignal.timeout(5000)});
    if (!r.ok) throw Error('HTTP ' + r.status + ' ' + await r.text());
    return r.json();
  }
  let status = await post(body);
  console.log(JSON.stringify(status));
  if (action === 'status') return;
  const query = {player: body.player, action: 'status', id: status.id};
  const start = Date.now();
  let previous = JSON.stringify(status);
  for (;;) {
    if (status.accepted && (action === 'detach' || status.xboxConfigured)) return;
    const deadline = status.accepted ? (body.ms ?? 0) + 15000 : 5000;
    if (Date.now() - start >= deadline) throw Error(status.accepted ?
      'Dongle accepted; Xbox configuration unconfirmed' : 'Dongle acceptance unconfirmed');
    await delay(250);
    status = await post(query);
    const line = JSON.stringify(status);
    if (previous !== line) console.log(line);
    previous = line;
  }
}
main(process.argv.slice(2)).catch(e => { console.error(e.message); process.exitCode = 1; });
