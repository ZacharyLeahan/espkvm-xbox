// SPDX-License-Identifier: Apache-2.0
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
import {test} from 'node:test';

test('CLI sends one mutation and polls acceptance and configuration separately', async t => {
  const calls = [];
  const server = createServer(async (req, res) => {
    assert.equal(req.url,'/api/v1/xbox/controller');
    assert.equal(req.headers.cookie,'kvm_session=test');
    let raw = '';
    for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    calls.push(body);
    if (body.player === 4) {
      res.writeHead(501).end('unsupported dongle firmware');
      return;
    }
    res.writeHead(body.action === 'status' ? 200 : 202, {'Content-Type':'application/json'});
    res.end(JSON.stringify({id:42, accepted:calls.length > 1 || null,
      xboxConfigured:calls.length === 1 ? null : calls.length >= 3}));
  });
  await new Promise(resolve => server.listen(0,'127.0.0.1',resolve));
  t.after(() => server.close());
  const cli = (...args) => promisify(execFile)(process.execPath, [
    fileURLToPath(new URL('./xbox-controller.mjs',import.meta.url)),
    'http://127.0.0.1:' + server.address().port, ...args
  ], {env:{...process.env,ESPKVM_SESSION:'test'}});
  const {stdout} = await cli('unplug','P2','for','3000','ms');
  assert.deepEqual(calls,[{player:2,action:'unplug',ms:3000},
    {player:2,action:'status',id:42},{player:2,action:'status',id:42}]);
  assert.deepEqual(stdout.trim().split(/\r?\n/).map(JSON.parse).map(s => s.xboxConfigured),
    [null,false,true]);
  await assert.rejects(cli('detach','P4'), /501 unsupported dongle firmware/);
  await assert.rejects(cli('unplug','P1','for','0','ms'), /Duration/);
  assert.equal(calls.length,4);
});
