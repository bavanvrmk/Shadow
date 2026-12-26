"""Local API approval, download and signed provider receipt boundaries."""
import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from core.agent.service import Service
from core.agent.content import Composer
from src.architecture.roi_dashboard import app


class AgentAPI(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.service=Service(Path(self.temp.name),model=Mock(side_effect=RuntimeError('offline')))
        self.service.engine.notify=lambda _:None
        patcher=patch('core.agent.api.get_service',return_value=self.service);patcher.start();self.addCleanup(patcher.stop)
        self.client=TestClient(app);self.addCleanup(self.client.close)
        self.headers={'X-Shadow-Action':'1'}

    def test_requires_local_action_header_and_same_origin(self):
        self.service.model.return_value = json.dumps(dict(category="document",
            goals=[dict(id="g1",description="Compose")], decision="Use supplied text", question="",
            actions=[dict(tool="compose",args={},goal="g1",requires=[],expect="Summary")]))
        self.service.model.side_effect = None
        payload={'objective':'Prepare report','options':{'structured':True,'material':'User supplied material provides enough text for a useful summary.'}}
        self.assertEqual(self.client.post('/api/agent/tasks',json=payload).status_code,403)
        self.assertEqual(self.client.post('/api/agent/tasks',json=payload,headers={**self.headers,'Origin':'https://evil.example'}).status_code,403)
        self.assertEqual(self.client.get('/api/agent/tasks',headers={'Host':'evil.example'}).status_code,400)
        response=self.client.post('/api/agent/tasks',json=payload,headers=self.headers)
        self.assertEqual(response.status_code,200);task_id=response.json()['id'];self.service._threads[task_id].join(3)
        self.assertEqual(self.client.get('/api/agent/tasks/'+task_id).json()['status'],'completed')
        self.assertEqual(self.client.get('/api/agent/tasks/missing').status_code,404)

    def test_download_is_task_scoped_and_hash_checked(self):
        state=self.service.store.create('Prepare report',{'material':'A complete source sentence containing facts supplied by the user.'})
        state.update(Composer().compose(state,{}).data)
        state.update(self.service.artifacts.export(state,{'format':'txt'}).data);self.service.store.save(state)
        name=state['artifacts'][0]['name'];url=f"/api/agent/tasks/{state['id']}/artifacts/{name}"
        self.assertEqual(self.client.get(url).status_code,200)
        self.service.artifacts.resolve(state,state['artifacts'][0]).write_text('changed')
        self.assertEqual(self.client.get(url).status_code,409)

    def test_wrong_approval_is_rejected_and_webhook_authenticates_receipt(self):
        state=self.service.store.create('Send report');state['status']='awaiting_approval';state['pending']={'key':'exact','draft':{'body':'review'}};self.service.store.save(state)
        response=self.client.post(f"/api/agent/tasks/{state['id']}/approve",headers=self.headers,json={'key':'stale'})
        self.assertEqual(response.status_code,409)
        state['status']='completed';state['deliveries']=[{'message_id':'wamid.test','status':'accepted'}];self.service.store.save(state)
        body=json.dumps({'entry':[{'changes':[{'value':{'statuses':[{'id':'wamid.test','status':'delivered','timestamp':'100'}]}}]}]}).encode()
        url='/api/agent/whatsapp/webhook'
        self.assertEqual(self.client.post(url,content=body).status_code,403)
        with patch.dict('os.environ',{'WHATSAPP_APP_SECRET':'test-secret'}):
            signature='sha256='+hmac.new(b'test-secret',body,hashlib.sha256).hexdigest()
            self.assertEqual(self.client.post(url,content=body,headers={'X-Hub-Signature-256':signature}).status_code,200)
        self.assertEqual(self.service.store.get(state['id'])['deliveries'][0]['status'],'delivered')


if __name__=='__main__':unittest.main()
