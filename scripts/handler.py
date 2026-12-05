"""Runpod Hub load-balancer entrypoint: health routes and an HTTP/WebSocket proxy to Open WebUI.

Runs only when PORT_HEALTH is set (Hub deploys). Pod templates reach Open WebUI on 8080 directly.
"""
import asyncio
import os
import signal
import sys

from aiohttp import ClientError, ClientSession, ClientTimeout, WSMsgType, web

UPSTREAM = 'http://127.0.0.1:8080'
HOP_HEADERS = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization',
               'te', 'trailer', 'transfer-encoding', 'upgrade', 'content-length'}


async def responds(client, url, headers=None):
    try:
        async with client.get(url, headers=headers, timeout=ClientTimeout(total=5)) as response:
            return response.status == 200
    except (ClientError, OSError, asyncio.TimeoutError):
        return False


async def inference_ready(client):
    path = os.path.join(os.environ.get('OWUI_STATE_DIR') or os.environ.get('OWUI_ROOT', '/workspace'), 'secrets/vllm-api-key')
    try:
        with open(path) as f:
            key = f.read().strip()
    except OSError:
        return False
    return await responds(client, 'http://127.0.0.1:8000/v1/models', {'Authorization': 'Bearer ' + key})


async def readiness(request):
    """Ready once Open WebUI answers, or the model server does.

    The Hub's automated test has no administrator account, so Open WebUI stays down there.
    """
    client = request.app['client']
    if await responds(client, UPSTREAM + '/health') or await inference_ready(client):
        return web.json_response({'status': 'ready'})
    return web.json_response({'status': 'initializing'}, status=503)


async def smoke_test(request):
    payload = await request.json()
    payload = payload.get('input', payload)
    if payload != {'healthcheck': True}:
        raise web.HTTPBadRequest(text='Only {"healthcheck": true} is supported; use Open WebUI to chat.')
    if not await inference_ready(request.app['client']):
        return web.json_response({'status': 'initializing'}, status=503)
    return web.json_response({'status': 'COMPLETED', 'output': {'inference': 'ready'}})


async def relay(source, target):
    async for message in source:
        if message.type == WSMsgType.TEXT:
            await target.send_str(message.data)
        elif message.type == WSMsgType.BINARY:
            await target.send_bytes(message.data)
        elif message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.ERROR):
            break


async def proxy(request):
    client = request.app['client']
    url = UPSTREAM + request.raw_path
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_HEADERS}
    if request.headers.get('Upgrade', '').lower() == 'websocket':
        async with client.ws_connect(url, headers=headers, autoping=True) as upstream:
            socket = web.WebSocketResponse()
            await socket.prepare(request)
            tasks = [asyncio.create_task(relay(socket, upstream)), asyncio.create_task(relay(upstream, socket))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await socket.close()
            return socket
    try:
        async with client.request(request.method, url, headers=headers, data=request.content,
                                  allow_redirects=False) as upstream:
            response = web.StreamResponse(status=upstream.status, headers={
                k: v for k, v in upstream.headers.items() if k.lower() not in HOP_HEADERS})
            await response.prepare(request)
            async for chunk in upstream.content.iter_chunked(1024 * 1024):
                await response.write(chunk)
            await response.write_eof()
            return response
    except (ClientError, OSError, asyncio.TimeoutError):
        raise web.HTTPServiceUnavailable(text='Open WebUI is starting; the first start downloads the model.')


def create_app(client):
    app = web.Application(client_max_size=1024 ** 3)
    app['client'] = client
    app.router.add_get('/ping', readiness)
    app.router.add_post('/runsync', smoke_test)
    app.router.add_route('*', '/{path:.*}', proxy)
    return app


async def main():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    async with ClientSession(timeout=ClientTimeout(total=None, sock_connect=10), auto_decompress=False) as client:
        runner = web.AppRunner(create_app(client))
        await runner.setup()
        for port in {int(os.environ.get('PORT', '8081')), int(os.environ.get('PORT_HEALTH', '8082'))}:
            await web.TCPSite(runner, '0.0.0.0', port).start()
        await stop.wait()
        await runner.cleanup()
    return 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
