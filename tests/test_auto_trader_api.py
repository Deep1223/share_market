import unittest
import asyncio
import json
from unittest.mock import patch
from fastapi import FastAPI
from urllib.parse import urlencode
from app import auto_trader_api as api


class ApiTests(unittest.TestCase):
    def setUp(self):
        app=FastAPI()
        app.include_router(api.router)
        self.app=app

    def request(self, method, path, body=None, params=None):
        """Exercise the ASGI HTTP boundary without an optional HTTP client package."""
        async def run():
            output=[]
            async def receive():
                return {'type':'http.request','body':json.dumps(body).encode() if body is not None else b'', 'more_body':False}
            async def send(message): output.append(message)
            scope={'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':method,'scheme':'http',
                   'path':path,'raw_path':path.encode(),'query_string':urlencode(params or {}).encode(),
                   'headers':[(b'content-type',b'application/json')],'client':('127.0.0.1',1),'server':('test',80)}
            await self.app(scope,receive,send)
            status=next(m['status'] for m in output if m['type']=='http.response.start')
            data=b''.join(m.get('body',b'') for m in output if m['type']=='http.response.body')
            return status,json.loads(data) if data else None
        return asyncio.run(run())

    def test_viewer_cannot_mutate_any_auto_trading_state(self):
        bodies={'start':{'capital':10000,'strategies':['intraday']},'stop':{},'scan':{},'catalog/sync':{},
                'training':{'date':'2026-11-20','strategy':'intraday','capital':10000},
                'evaluation':{'date':'2026-11-16','end_date':'2026-11-20','strategy':'intraday'},
                'costs':{},'calendar/refresh':{},'calendar/import':{'format':'csv','content':'x'}}
        with patch.object(api.auth,'status',return_value={'user':{'role':'viewer'}}), patch.object(api.auto_trader,'launch') as launch:
            for path,body in bodies.items():
                with self.subTest(path=path):
                    self.assertEqual(self.request('POST','/api/auto-trader/'+path,body)[0],403)
            launch.assert_not_called()

    def test_unknown_live_execution_field_is_rejected(self):
        with patch.object(api.auth,'status',return_value={'user':{'role':'owner'}}), patch.object(api.auto_trader,'start_session') as start:
            r=self.request('POST','/api/auto-trader/start',{'capital':10000,'strategies':['intraday'],'live':True})
            self.assertEqual(r[0],422)
            start.assert_not_called()

    def test_owner_start_passes_only_valid_paper_configuration(self):
        with patch.object(api.auth,'status',return_value={'user':{'role':'owner'}}), patch.object(api.auto_trader,'start_session',return_value={'mode':'paper','live_orders_enabled':False}) as start:
            r=self.request('POST','/api/auto-trader/start',{'capital':10000,'strategies':['intraday'],'use_claude':False})
            self.assertEqual(r[0],200)
            start.assert_called_once_with(10000.,['intraday'],False)
            self.assertFalse(r[1]['live_orders_enabled'])

    def test_invalid_search_is_rejected_before_provider_access(self):
        with patch.object(api.auto_market,'search') as search:
            self.assertEqual(self.request('GET','/api/auto-trader/stocks',params={'kind':'offshore'})[0],400)
            search.assert_not_called()
