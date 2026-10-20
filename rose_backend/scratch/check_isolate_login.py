import asyncio
import json
import websockets

async def find_login_state():
    uri = 'ws://127.0.0.1:64435/tgFcAd2dExo=/ws'
    async with websockets.connect(uri) as ws:
        req = {'jsonrpc': '2.0', 'id': '1', 'method': 'getIsolate', 'params': {'isolateId': 'isolates/2527552331533087'}}
        await ws.send(json.dumps(req))
        resp = json.loads(await ws.recv())
        libs = resp['result']['libraries']
        login_lib = next(l for l in libs if 'login_screen.dart' in l['uri'])

        req2 = {'jsonrpc': '2.0', 'id': '2', 'method': 'getObject', 'params': {'isolateId': 'isolates/2527552331533087', 'objectId': login_lib['id']}}
        await ws.send(json.dumps(req2))
        resp2 = json.loads(await ws.recv())
        classes = resp2['result']['classes']
        state_cls = next(c for c in classes if '_LoginScreenState' in c['name'])

        req3 = {'jsonrpc': '2.0', 'id': '3', 'method': 'getInstances', 'params': {'isolateId': 'isolates/2527552331533087', 'classId': state_cls['id'], 'limit': 10}}
        await ws.send(json.dumps(req3))
        resp3 = json.loads(await ws.recv())
        instances = resp3['result']['instances']
        print('LoginScreenState instances count:', len(instances))
        for inst in instances:
            req4 = {
                'jsonrpc': '2.0',
                'id': '4',
                'method': 'evaluate',
                'params': {
                    'isolateId': 'isolates/2527552331533087',
                    'targetId': inst['id'],
                    'expression': '_identifierController.text'
                }
            }
            await ws.send(json.dumps(req4))
            resp4 = json.loads(await ws.recv())
            user_text = resp4.get('result', {}).get('valueAsString')

            req5 = {
                'jsonrpc': '2.0',
                'id': '5',
                'method': 'evaluate',
                'params': {
                    'isolateId': 'isolates/2527552331533087',
                    'targetId': inst['id'],
                    'expression': '_passwordController.text'
                }
            }
            await ws.send(json.dumps(req5))
            resp5 = json.loads(await ws.recv())
            pass_text = resp5.get('result', {}).get('valueAsString')

            print(f'User: {user_text!r}, Pass length: {len(pass_text) if pass_text else 0}')

asyncio.run(find_login_state())
