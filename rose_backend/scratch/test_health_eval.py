import asyncio
import json
import base64
import websockets

async def test_health():
    uri = 'ws://127.0.0.1:64435/tgFcAd2dExo=/ws'
    async with websockets.connect(uri) as ws:
        await ws.send(json.dumps({'jsonrpc': '2.0', 'id': '1', 'method': 'streamListen', 'params': {'streamId': 'Stdout'}}))
        await ws.recv()

        # Get isolate
        await ws.send(json.dumps({'jsonrpc': '2.0', 'id': 'vm', 'method': 'getVM'}))
        vm = json.loads(await ws.recv())
        iso_id = vm['result']['isolates'][0]['id']

        # Get LoginScreenState instance
        await ws.send(json.dumps({'jsonrpc': '2.0', 'id': 'iso', 'method': 'getIsolate', 'params': {'isolateId': iso_id}}))
        iso_data = json.loads(await ws.recv())
        login_lib = next(l for l in iso_data['result']['libraries'] if 'login_screen.dart' in l['uri'])

        await ws.send(json.dumps({'jsonrpc': '2.0', 'id': 'lib', 'method': 'getObject', 'params': {'isolateId': iso_id, 'objectId': login_lib['id']}}))
        lib_data = json.loads(await ws.recv())
        state_cls = next(c for c in lib_data['result']['classes'] if '_LoginScreenState' in c['name'])

        await ws.send(json.dumps({'jsonrpc': '2.0', 'id': 'cls', 'method': 'getInstances', 'params': {'isolateId': iso_id, 'objectId': state_cls['id'], 'limit': 1}}))
        inst_data = json.loads(await ws.recv())
        target_id = inst_data['result']['instances'][0]['id']

        expr = 'ApiService.instance.get("/health").then((r) => print("HEALTH_OK: " + r.data.toString())).catchError((e) => print("HEALTH_ERR: " + e.toString()))'
        req2 = {
            'jsonrpc': '2.0',
            'id': '2',
            'method': 'evaluate',
            'params': {
                'isolateId': iso_id,
                'targetId': target_id,
                'expression': expr
            }
        }
        await ws.send(json.dumps(req2))
        resp2 = json.loads(await ws.recv())
        print('Eval response:', resp2)

        try:
            for _ in range(15):
                raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
                msg = json.loads(raw)
                if msg.get('method') == 'streamNotify':
                    b64 = msg['params']['event']['bytes']
                    text = base64.b64decode(b64).decode('utf-8', errors='ignore')
                    safe_text = text.encode('ascii', errors='replace').decode('ascii')
                    print('App stdout:', safe_text.strip())
                    if 'HEALTH_' in safe_text:
                        break
        except asyncio.TimeoutError:
            print('Timeout waiting for stdout')

asyncio.run(test_health())
