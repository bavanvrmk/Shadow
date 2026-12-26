"""Isolated adaptive-runtime contracts. No real messages or desktop actions."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from core.agent.state import Store, fingerprint
from core.agent.registry import Capability, Registry, Result, ToolError
from core.agent.engine import Engine
from core.agent.planner import Planner
from core.agent.content import Composer
from core.agent.artifacts import Artifacts
from core.agent.delivery import Delivery
from core.agent.research import Research, public_address
from core.agent.service import Service


def action(tool='inspect',goal='g1',args=None):
    return dict(tool=tool,args=args or {},goal=goal,requires=[],expect='Inspect actual evidence')


def plan(actions):
    return dict(category='research',goals=[{'id':a['goal'],'description':'Verify '+a['goal']} for a in actions],
                actions=actions,decision='Select capabilities from evidence',question='')


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'tasks.db');self.registry=Registry()
        self.planner=Mock();self.planner.plan.return_value=plan([action()])

    def engine(self,**kwargs):
        return Engine(self.store,self.registry,self.planner,backoff=0,**kwargs)

    def test_replans_on_new_evidence_and_changes_tools(self):
        self.registry.add(Capability('inspect','Inspect',lambda s,a:Result('Missing context',False,gaps=['Find another source'])))
        self.registry.add(Capability('alternate','Alternate',lambda s,a:Result('Verified evidence',evidence=[{'source':'real result'}])))
        self.planner.plan.side_effect=[plan([action()]),plan([action('alternate')])]
        state=self.engine().run(self.store.create('Find evidence')['id'])
        self.assertEqual(state['status'],'completed');self.assertEqual(state['replans'],2)
        self.assertEqual(state['completed'][0]['tool'],'alternate')
        self.assertEqual(self.planner.plan.call_args.args[0]['observations'][0]['verified'],False)

    def test_invalid_saved_action_replans_before_approval(self):
        self.registry.add(Capability('inspect','Inspect',lambda s,a:Result('Verified',evidence=[1])))
        state=self.store.create('Inspect evidence')
        state['goals']=plan([action()])['goals']
        state['plan']=[action('invented_action')]
        state['pending']={'key':'invalid','action':state['plan'][0]}
        state['status']='awaiting_approval'
        self.store.save(state)
        result=self.engine().run(state['id'])
        self.assertEqual(result['status'],'completed')
        self.assertIsNone(result['pending'])
        self.assertEqual(result['failures'][0]['tool'],'invented_action')

    def test_desktop_contract_rejects_invented_actions(self):
        service=Service(Path(self.temp.name)/'service',model=Mock())
        desktop=service.registry.get('desktop')
        with self.assertRaises(ToolError):
            desktop.validate({'action':'say hi to appa','target':'app'})
        desktop.validate({'action':'launch_app','target':'notepad'})
        self.assertIn('launch_app',desktop.describe()['choices']['action'])

    def test_invalid_model_plan_is_repaired_with_bounded_feedback(self):
        self.registry.add(Capability('inspect','Read',lambda s,a:Result('Verified',evidence=[1])))
        self.planner.plan.side_effect=[ToolError('Missing requested export','invalid'),plan([action()])]
        state=self.engine().run(self.store.create('Read')['id'])
        self.assertEqual(state['status'],'completed');self.assertEqual(state['replans'],2)
        self.assertEqual(self.planner.plan.call_args.args[0]['failures'][0]['tool'],'planner')

    def test_model_connection_failure_is_recorded_without_approval(self):
        self.planner.plan.side_effect=ConnectionError('offline')
        result=self.engine().run(self.store.create('Inspect')['id'])
        self.assertEqual(result['status'],'needs_input')
        self.assertIsNone(result['pending'])
        self.assertEqual(result['failures'][0]['kind'],'unavailable')
        self.assertIn('Check Antigravity CLI sign-in and connectivity',result['unresolved'][-1])

    def test_final_verification_gap_replans_instead_of_claiming_completion(self):
        self.registry.add(Capability('inspect','Read',lambda s,a:Result('Verified',evidence=[1])))
        first=plan([action()]);revised=plan([action(),action('inspect','g2')]);revised['actions']=revised['actions'][1:]
        self.planner.plan.side_effect=[first,revised]
        def verify(state):
            if not any(c['goal']=='g2' for c in state['completed']):raise ToolError('Output changed; verify again.','insufficient')
        state=self.engine(final_verifier=verify).run(self.store.create('Read')['id'])
        self.assertEqual(state['status'],'completed');self.assertEqual(state['iterations'],2)
        self.assertEqual(state['failures'][0]['tool'],'final_verification')

    def test_refines_search_after_empty_results(self):
        queries=[]
        def search(s,a):
            queries.append(a['query'])
            return Result('Search',a['query']=='broader terms',evidence=[{'query':a['query']}],gaps=['Too narrow'])
        self.registry.add(Capability('search','Search',search,{'query':'string'},('query',)))
        self.planner.plan.side_effect=[plan([action('search',args={'query':'narrow terms'})]),plan([action('search',args={'query':'broader terms'})])]
        state=self.engine().run(self.store.create('Research')['id'])
        self.assertEqual(queries,['narrow terms','broader terms']);self.assertEqual(state['status'],'completed')

    def test_retry_limit_and_backoff_are_bounded(self):
        handler=Mock(side_effect=ToolError('Rate limit','transient'))
        self.registry.add(Capability('inspect','Read',handler))
        state=self.engine(max_retries=2).run(self.store.create('Read')['id'])
        self.assertEqual(handler.call_count,3);self.assertEqual(state['status'],'needs_input')
        self.assertEqual(max(state['retries'].values()),3)

    def test_action_count_and_replanning_limits(self):
        self.registry.add(Capability('inspect','Read',lambda s,a:Result('Gap',False,gaps=['Unknown'])))
        state=self.engine(max_replans=2,max_iterations=10).run(self.store.create('Read')['id'])
        self.assertEqual(state['status'],'needs_input');self.assertEqual(state['iterations'],2)

    def test_no_success_without_evidence(self):
        self.registry.add(Capability('inspect','Read',lambda s,a:Result('Alleged success')))
        state=self.engine(max_replans=1).run(self.store.create('Read')['id'])
        self.assertEqual(state['status'],'needs_input');self.assertFalse(state['completed'])

    def test_approval_binds_draft_and_ambiguous_send_is_never_repeated(self):
        handler=Mock(side_effect=ToolError('Connection lost after submission','ambiguous',True))
        self.registry.add(Capability('deliver','Send',handler,effect='external'))
        self.planner.plan.return_value=plan([action('deliver')])
        state=self.store.create('Send');state['draft']={'body':'Approved text'};self.store.save(state)
        engine=self.engine();state=engine.run(state['id'])
        self.assertEqual(state['status'],'awaiting_approval');handler.assert_not_called()
        state['approvals'].append(state['pending']['key']);state['draft']['body']='Changed text';self.store.save(state)
        state=engine.run(state['id']);handler.assert_not_called();self.assertEqual(state['status'],'awaiting_approval')
        state['approvals'].append(state['pending']['key']);self.store.save(state)
        state=engine.run(state['id']);self.assertEqual(state['status'],'uncertain')
        engine.run(state['id']);self.assertEqual(handler.call_count,1)

    def test_cancel_and_resume_pause_preserve_completed_checkpoint(self):
        count=[]
        def inspect(s,a):
            count.append('inspect');self.store.control(s['id'],'pause')
            return Result('Read evidence',evidence=[{'value':1}])
        self.registry.add(Capability('inspect','Inspect',inspect))
        self.registry.add(Capability('finish','Finish',lambda s,a:Result('Done',evidence=[{'value':2}])))
        self.planner.plan.return_value=plan([action(),action('finish','g2')])
        state=self.engine().run(self.store.create('Read')['id']);self.assertEqual(state['status'],'paused')
        self.store.control(state['id'],'');state=self.engine().run(state['id'])
        self.assertEqual(state['status'],'completed');self.assertEqual(count,['inspect'])
        another=self.store.create('Cancelled');self.store.control(another['id'],'cancel')
        self.assertEqual(self.engine().run(another['id'])['status'],'cancelled')

    def test_crash_journal_blocks_replay_and_claim_is_atomic(self):
        handler=Mock(return_value=Result('Done',evidence=[1]));self.registry.add(Capability('inspect','Read',handler))
        state=self.store.create('Read');p=plan([action()]);state.update(goals=p['goals'],plan=p['actions']);self.store.save(state)
        key=fingerprint({'action':action(),'draft':None,'content':None})
        self.assertTrue(self.store.claim_action(state['id'],key));self.assertFalse(self.store.claim_action(state['id'],key))
        state=self.engine().run(state['id']);self.assertEqual(state['status'],'uncertain');handler.assert_not_called()

    def test_timeout_does_not_accept_late_result(self):
        def slow(s,a):time.sleep(.06);return Result('Late',evidence=[1])
        self.registry.add(Capability('inspect','Read',slow,timeout=.01))
        state=self.engine().run(self.store.create('Read')['id']);self.assertEqual(state['status'],'uncertain')
        time.sleep(.08);self.assertFalse(self.store.get(state['id'])['completed'])

    def test_experience_requires_verification_and_supports_expiry_correction(self):
        self.registry.add(Capability('inspect','Read',lambda s,a:Result('Read',evidence=[1])))
        state=self.engine().run(self.store.create('Read')['id'])
        experiences=self.store.experiences('research');self.assertEqual(len(experiences),1)
        self.assertIn('elapsed',json.loads(experiences[0]['strategy']))
        self.store.feedback(state['id'],'Outcome was wrong',False)
        self.assertFalse(self.store.experiences('research'))
        self.assertEqual(self.store.get(state['id'])['user_feedback'],
                         {'completed':False,'note':'Outcome was wrong'})
        self.assertEqual(self.store.get(state['id'])['status'], 'completed')
        self.store.feedback(state['id'],'Corrected',True)
        with self.store.connect() as db:db.execute('UPDATE agent_experiences SET expires=0')
        self.assertFalse(self.store.experiences('research'))

    def test_planner_rejects_dropped_goals_and_unknown_tools(self):
        self.registry.add(Capability('inspect','Read',lambda s,a:None))
        state=self.store.create('Read');state['goals']=[{'id':'original','description':'Original requirement'}]
        with self.assertRaises(ToolError):Planner(lambda _:json.dumps(plan([action()]))).plan(state,self.registry,[])
        state['goals']=[]
        with self.assertRaises(ToolError):Planner(lambda _:json.dumps(plan([action('invented')]))).plan(state,self.registry,[])


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(Path(self.temp.name)/'tasks.db');self.artifacts=Artifacts(Path(self.temp.name)/'files')
        self.state=self.store.create('Prepare a launch briefing',{'material':'The project launched on 18 October 2026. The team completed three accessibility fixes. External delivery requires explicit approval.'})
        self.state.update(Composer().compose(self.state,{}).data)

    def test_all_export_formats_reopen_and_modified_files_are_rejected(self):
        for fmt in ('md','txt','json','csv','xlsx','docx','pdf'):
            with self.subTest(fmt=fmt):
                result=self.artifacts.export(self.state,{'format':fmt});artifact=result.data['artifacts'][0]
                path=self.artifacts.resolve(self.state,artifact)
                self.assertIn('18 October 2026',self.artifacts._read(path))
                self.assertFalse(list(path.parent.glob('pending-*')))
                path.write_bytes(b'changed')
                with self.assertRaises(ToolError):self.artifacts.resolve(self.state,artifact)

    def test_path_boundary_and_spreadsheet_formula_protection(self):
        with self.assertRaises(ToolError):self.artifacts.export(self.state,{'name':'../outside','format':'txt'})
        with self.assertRaises(ToolError):self.artifacts.read(self.state,{'name':'../../secret.txt'})
        self.assertEqual(self.artifacts.safe_cell('=HYPERLINK("secret")'),'\'=HYPERLINK("secret")')
        self.state['content']['rows'][0]['finding']='=1+1'
        item=self.artifacts.export(self.state,{'format':'xlsx'}).data['artifacts'][0]
        from openpyxl import load_workbook
        book=load_workbook(self.artifacts.resolve(self.state,item));self.addCleanup(book.close)
        self.assertNotEqual(book.active['A2'].data_type,'f')

    def test_structured_pdf_and_docx_preserve_tables(self):
        self.state.update(Composer().compose(self.state,{'mode':'structured'}).data)
        for fmt in ('pdf','docx'):
            result=self.artifacts.export(self.state,{'format':fmt})
            path=self.artifacts.resolve(self.state,result.data['artifacts'][0])
            self.assertIn('18 October 2026',' '.join(self.artifacts._read(path).split()))
            if fmt=='docx':
                from docx import Document
                self.assertEqual(len(Document(path).tables),1)

    def test_all_content_modes_preserve_citations_and_reject_unknown_sources(self):
        quote='The project launched on 18 October 2026.'
        model=lambda _:json.dumps({'entries':[{'text':quote,'quote':quote,'source':'provided'}]})
        for mode in ('concise','detailed','report','briefing','structured','audience'):
            output=Composer(model).compose(self.state,{'mode':mode}).data['content']
            self.assertIn('18 October 2026',output['markdown']);self.assertIn('User-provided material',output['markdown'])
        bad=lambda _:json.dumps({'entries':[{'text':'Invented','quote':quote,'source':'fake'}]})
        with self.assertRaises(ToolError):Composer(bad).compose(self.state,{'mode':'audience'})

    def test_research_retains_provenance_and_robots_and_cross_source_gaps(self):
        def transport(url,headers=None):
            if url.endswith('robots.txt'):return 200,{},b'User-agent: *\nDisallow: /private'
            return 200,{'Content-Type':'text/html'},b'<title>Official source</title><p>'+b'Important source material describing the actual project and its status. '*3+b'</p>'
        state=self.store.create('Read',{'allow_network':True,'min_sources':2})
        research=Research(transport)
        result=research.read(state,{'urls':['https://first.example/page']});self.assertFalse(result.verified)
        state['sources']=result.data['sources']
        result=research.read(state,{'urls':['https://second.example/page']});self.assertTrue(result.verified)
        self.assertTrue(result.data['sources'][0]['retrieved_at'])
        result=research.read(state,{'urls':['https://first.example/private']});self.assertFalse(result.verified)
        with self.assertRaises(ToolError):public_address('http://127.0.0.1/private')
        with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(ToolError):public_address('https://rebind.example')

    def prepared(self,channel='email'):
        recipient='review@example.com' if channel=='email' else '+919876543210'
        self.state['options']['recipient']=recipient
        self.delivery=Delivery(self.artifacts)
        self.state.update(self.delivery.prepare(self.state,{'channel':channel,'recipient':recipient}).data)
        self.state['pending']={'key':'approved','draft':self.state['draft']};self.state['approvals']=['approved']

    def test_missing_provider_retains_draft_and_no_approval_means_no_send(self):
        self.prepared();self.state['approvals']=[]
        with self.assertRaises(ToolError):self.delivery.send(self.state,{})
        self.state['approvals']=['approved']
        with patch.dict('os.environ',{},clear=True):
            with self.assertRaises(ToolError):self.delivery.send(self.state,{})
        self.assertTrue(self.state['draft']['body'])

    def test_email_mock_acceptance_and_ambiguous_network_failure(self):
        self.prepared();smtp=Mock();smtp.send_message.return_value={}
        env={'AGENT_SMTP_HOST':'smtp.example.com','AGENT_EMAIL_FROM':'sender@example.com','AGENT_EMAIL_PROVIDER':'smtp'}
        with patch.dict('os.environ',env),patch('smtplib.SMTP',return_value=smtp):
            result=self.delivery.send(self.state,{})
            self.assertEqual(result.data['deliveries'][0]['status'],'accepted');smtp.starttls.assert_called_once()
            smtp.send_message.side_effect=TimeoutError()
            with self.assertRaises(ToolError) as error:self.delivery.send(self.state,{})
            self.assertTrue(error.exception.ambiguous)

    def test_whatsapp_mock_receipt_and_session_gate(self):
        self.prepared('whatsapp')
        env={'WHATSAPP_ACCESS_TOKEN':'test-token','WHATSAPP_PHONE_NUMBER_ID':'123','WHATSAPP_API_VERSION':'v99.0'}
        response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        response.read.return_value=b'{"messages":[{"id":"wamid.test"}]}'
        with patch.dict('os.environ',env),patch('core.agent.delivery.provider_open',return_value=response) as post:
            with self.assertRaises(ToolError):self.delivery.send(self.state,{})
            post.assert_not_called();self.state['options']['whatsapp_session_confirmed']=True
            result=self.delivery.send(self.state,{})
            self.assertEqual(result.data['deliveries'][0]['message_id'],'wamid.test')
            payload=json.loads(post.call_args.args[0].data)
            self.assertEqual(payload['text']['body'],self.state['draft']['body'])

    def test_service_end_to_end_offline_export_and_controls(self):
        model = Mock(return_value=json.dumps(plan([action('compose'),action('export','g2',{'format':'docx'})])))
        service=Service(Path(self.temp.name)/'service',model=model)
        service.engine.notify=lambda _:None
        state=service.create('Prepare a concise report',{'structured':True,'material':self.state['options']['material'],'format':'docx'})
        service._threads[state['id']].join(5)
        state=service.store.get(state['id']);self.assertEqual(state['status'],'completed')
        self.assertEqual(state['replans'],1);self.assertEqual(len(state['artifacts']),1)
        with self.assertRaises(ValueError):service.command(state['id'],'cancel')
        with self.assertRaises(ValueError):service.create('Invalid',{'input_files':'not a list'})

    def test_saved_steps_are_ignored(self):
        model=Mock(return_value='{"question":"Which window?"}')
        service=Service(Path(self.temp.name)/'desktop_service',desktop_model=model)
        service.engine.notify=lambda _:None
        with patch('core.windows_launcher.type_text') as type_text:
            state=service.create('Desktop task',steps=[{'action':'type','target':'old text'}])
            service._threads[state['id']].join(5)
            self.assertEqual(service.store.get(state['id'])['status'],'needs_input')
            model.assert_called_once()
            type_text.assert_not_called()

    def test_autonomous_delivery_when_user_specifies_channel_and_recipient(self):
        model = Mock(return_value=json.dumps(plan([action('compose'),
            action('prepare_delivery','g2',{'channel':'email','recipient':'alice@example.com'}),
            action('deliver','g3')])))
        service=Service(Path(self.temp.name)/'delivery_service',model=model)
        service.engine.notify=lambda _:None
        smtp=Mock();smtp.send_message.return_value={}
        env={'AGENT_SMTP_HOST':'smtp.example.com','AGENT_EMAIL_FROM':'sender@example.com','AGENT_EMAIL_PROVIDER':'smtp'}
        with patch.dict('os.environ',env),patch('smtplib.SMTP',return_value=smtp):
            state=service.create('Email alice@example.com about project update',options={
                'structured':True,
                'material':'Project update notes detailing completion.',
                'channel':'email',
                'recipient':'alice@example.com',
            })
            service._threads[state['id']].join(5)
            state=service.store.get(state['id'])
            self.assertEqual(state['status'],'completed')
            self.assertEqual(len(state['deliveries']),1)
            self.assertEqual(state['deliveries'][0]['status'],'accepted')


if __name__=='__main__':unittest.main()
