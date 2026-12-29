"""Application integration, registry construction and user control boundaries."""
import os
import re
import threading
from pathlib import Path
from .artifacts import Artifacts
from .antigravity import standby
from .content import Composer
from .delivery import Delivery
from .engine import Engine
from .planner import Planner
from .registry import Capability, Registry, Result, ToolError
from .research import Research
from .state import Store
from .evaluation import verify_completion

ROOT=Path(__file__).resolve().parents[2]
DESKTOP_ACTIONS=('launch_app','open_url','open_file','close_app','type','hotkey','wait','scroll','click','summarize_screen')


class Service:
    def __init__(self,root=None,model=None,desktop_model=None,visual_verifier=None):
        try:
            from dotenv import load_dotenv
            load_dotenv(ROOT/'.env',override=False)
        except ImportError:
            pass  # Process environment configuration remains fully supported.
        data=Path(root or ROOT/'logs'/'agent')
        self.store=Store(data/'tasks.db')
        self.artifacts=Artifacts(data/'artifacts',os.environ.get('AGENT_IMPORT_DIR',str(data/'incoming')))
        self.model=model or self._model
        self.registry=Registry()
        research=Research();composer=Composer(self.model);delivery=Delivery(self.artifacts)
        for capability in [
            Capability('research_search','Find candidate public webpages for a query.',research.search,{'query':'string'},('query',),timeout=20,preconditions=('Task internet access enabled','BRAVE_SEARCH_API_KEY configured')),
            Capability('research_read','Inspect candidate sources or supplied public URLs; retain evidence and links.',research.read,{'urls':'array'},timeout=90,preconditions=('Task internet access enabled',)),
            Capability('read_document','Extract an explicitly user-authorized file from the import directory.',self.artifacts.read,{'name':'string'},('name',)),
            Capability('compose','Compose concise, detailed, report, briefing, structured or audience-specific content from evidence.',composer.compose,
                       {'mode':'string','audience':'string','language':'string','tone':'string'},timeout=65,verification='Exact source IDs and supporting excerpts; synthesis is labeled, not asserted as independent fact'),
            Capability('export','Create and reopen PDF, DOCX, TXT, MD, JSON, CSV or XLSX from current content.',self.artifacts.export,
                       {'format':'string','name':'string'},effect='artifact',timeout=60,verification='File reopened, nonempty, size checked, SHA-256 recorded'),
            Capability('prepare_delivery','Prepare email or WhatsApp draft with explicit recipient, source links and optional artifacts.',delivery.prepare,
                       {'channel':'string','recipient':'string','subject':'string','attach':'boolean'},('channel','recipient'),effect='artifact'),
            Capability('deliver','Submit the exact approved draft. Accepted does not mean delivered.',delivery.send,{},effect='external',timeout=90,
                       verification='Provider acceptance and message identifier; ambiguous failures never retried'),
            Capability('answer','Respond conversationally or answer from a requested keyword or WhatsApp updates.',self._answer,
                       {'op':'string','target':'string'},('op','target'),timeout=125),
            Capability('search_chat','Look up a saved WhatsApp chat.',self._search_chat,
                       {'name':'string','recovery':'string'},('name',),effect='desktop',timeout=22),
            Capability('open_attachment','Open the named visible WhatsApp document.',self._open_attachment,
                       {'name':'string','filename':'string'},('name','filename'),effect='external',timeout=28),
            Capability('find_chat','Find the requested saved WhatsApp chat locally.',self._find_chat, {'recovery':'string'},
                       effect='desktop',timeout=22),
            Capability('send_chat','Submit an explicitly requested message after verifying the chat.',self._send_chat, {'recovery':'string'},
                       effect='external',timeout=45),
            Capability('input','Execute a validated model-selected input on the bound window.', self._input,
                       {'op':'string','target':'string'},('op','target'),effect='desktop',timeout=35),
            Capability('adjust_device','Adjust Windows audio volume or display brightness.', self._adjust_device,
                       {'device':'string','mode':'string','amount':'integer'},('device','mode','amount'),effect='desktop',timeout=6),
            Capability('arrange_windows','Arrange named windows and verify visible bounds.', self._arrange_windows,
                       {'layout':'string','apps':'array'},('layout','apps'),effect='desktop',timeout=60),
            Capability('review_input','Review an input before executing it.', self._input,
                       {'op':'string','target':'string'},('op','target'),effect='external',timeout=35),
            Capability('desktop','Execute a desktop action autonomously with evidence logging.',self._desktop,
                       {'action':'string','target':'string'},('action','target'),effect='desktop',timeout=90,
                       verification='Handler execution output and logged evidence',
                       choices={'action':DESKTOP_ACTIONS}),
        ]: self.registry.add(capability)
        from .vision import VideoReviewer
        self.live = model is None and desktop_model is None
        video = VideoReviewer(self.store) if self.live and visual_verifier is None else None
        self.engine=Engine(self.store,self.registry,Planner(self.model,desktop_model or model or standby,self.store),self._notify,
                           visual_verifier=visual_verifier or video, video=video,
                           max_iterations=int(os.environ.get('AGENT_MAX_STEPS','30')),
                           max_replans=int(os.environ.get('AGENT_MAX_REPLANS','4')),
                           max_retries=int(os.environ.get('AGENT_MAX_RETRIES','2')),
                           deadline=float(os.environ.get('AGENT_TASK_TIMEOUT','300')),
                           final_verifier=lambda state:verify_completion(state,self.artifacts))
        self._threads={};self._guard=threading.RLock();self._desktop_lock=threading.Lock()
        for state in self.store.list():
            if state['status']=='running':
                state['status']='paused';state['unresolved'].append('Process restarted. Resume to inspect the action journal before continuing.')
                self.store.save(state)

    @staticmethod
    def _model(messages):
        from core.llm_client import LLMClient
        from .schemas import PLAN, CONTENT
        schema=PLAN if messages[0]['content'].startswith('Plan a local desktop assistant task.') else CONTENT
        output_format={'type':'json_object','schema':schema} if os.environ.get('AGENT_STRUCTURED_OUTPUT','1')!='0' else None
        result=LLMClient().chat_completion(
            messages,temperature=0.0,max_tokens=1800,timeout=45,response_format=output_format)
        return result['choices'][0]['message']['content']

    @staticmethod
    def _notify(state):
        from core.event_bus import event_bus, EVENT_PROGRESS, EVENT_TASK_FAILED, EVENT_TASK_SUCCESS, EVENT_TASK_STATUS
        summary=f"Agent task {state['id'][:8]}: {state['status'].replace('_',' ')}"
        chat = state.get('category') == 'whatsapp_desktop'
        if state.get('guided'):
            summary = ((state.get('current') or {}).get('expect') or
                       (state.get('observations') or [{}])[-1].get('summary','Antigravity is planning…'))
        if chat and state['status']=='completed':
            summary = state['observations'][-1]['summary'] if state.get('message',{}).get('send') else 'Draft ready'
        preview = None
        if state.get('frame_pending'):
            summary = 'Checking live video…'
            last = (state.get('observations') or [{}])[-1]
            if last.get('tool') == 'search_chat' and last.get('verified') and not state.get('remaining'):
                preview = last['summary']
                summary = preview
        if state.get('repair'):
            summary = 'Adjusting the next step…'
        if state.get('voice_preview'):
            draft = state['voice_preview']
            summary = preview = f"Sending to {draft.get('recipient')} · {draft.get('body','')[:100]}"
        current = state.get('current') or {}
        last = (state.get('observations') or [{}])[-1]
        event_bus.emit(EVENT_PROGRESS,{'task_id':state['id'],'objective':state['objective'],'step':summary,
            'plan': current.get('expect') or ('Planning with Antigravity' if state.get('guided') else state['objective']),
            'tool': current.get('tool') or last.get('tool',''),
            'desktop':bool(state.get('guided')),'preview':preview,'progress':len(state['completed'])/max(1,len(state['goals']))})
        if state['status']=='completed':
            event_bus.emit(EVENT_TASK_SUCCESS, {
                'task_id':state['id'], 'summary':summary, 'spoken':state.get('category')=='answer',
                'explorer_handle': (state.get("screen", {}).get("handle") if state.get("voice") and
                                    state.get("screen", {}).get("app") == "file explorer" else None),
                'results':[item['summary'] for item in state.get('observations', [])],
                'roi_msg':'Execution finished.'})
        elif state['status'] in ('awaiting_approval','needs_input','uncertain','paused','cancelled'):
            observations = state.get('observations') or []
            last = observations[-1] if observations else {}
            current = state.get('current') or {}
            diagnostic = (state.get('unresolved') or [''])[-1]
            question = state.get('question','')
            contact_prompt = state.get('contact_prompt')
            if (state['status']=='needs_input' and not contact_prompt and state.get('guided')
                    and re.search(r'\b(?:whatsapp|chat)\b', state['objective']+' '+question, re.I)
                    and re.search(r'\b(?:who|whom|recipient|which chat|contact|saved name)\b', question or diagnostic, re.I)):
                contact_prompt = {'query':'', 'choices':[]}
                question = question or diagnostic
            if not question and diagnostic.startswith(('Several chats','No matching chat')):
                question = 'What is the full saved name of the WhatsApp chat?'
            if diagnostic.startswith('Sign in directly'):
                question = 'Sign in directly in the app, then continue.'
            hint = {'uncertain':'Could not confirm the outcome. No automatic retry.',
                    'paused':'Paused', 'cancelled':'Cancelled',
                    'needs_input':'Task incomplete'}.get(state['status'],'')
            if chat and state['status']=='uncertain':
                hint = 'Send unconfirmed. Check WhatsApp before retrying.'
            if state.get('category')=='answer' and diagnostic:
                hint = diagnostic
            if diagnostic == 'Existing draft protected.':
                hint = 'Existing WhatsApp draft left untouched.'
            event_bus.emit(EVENT_TASK_STATUS, {
                'task_id':state['id'], 'status':state['status'], 'summary':summary, 'answer_error':state.get('category')=='answer',
                'contact_prompt':contact_prompt,
                'pending':state.get('pending') if state['status']=='awaiting_approval' else None,
                'app':state.get('screen', {}).get('app', ''),
                'can_verify':current.get('tool')=='desktop' and last.get('tool')=='desktop'
                             and not last.get('verified') and last.get('goal')==current.get('goal'),
                'question':question, 'hint':hint})
        elif state['status']=='failed':
            event_bus.emit(EVENT_TASK_FAILED,{'task_id':state['id'],'error':'Task incomplete'})

    def _adjust_device(self, state, args):
        from .device import adjust
        with self._desktop_lock:
            return adjust(state, args, lambda: self.store.control(state["id"]) in ("cancel", "pause"))

    def _arrange_windows(self, state, args):
        from .window_layout import arrange
        if not state.get('guided'):
            raise ToolError('Use the desktop command palette for window layouts.', 'unavailable')
        with self._desktop_lock:
            return arrange(state["objective"], args["layout"], args["apps"],
                           lambda: bool(self.store.control(state["id"])))

    def _input(self, state, args):
        from .windows_input import execute
        if not state.get('guided'):
            raise ToolError('Use the desktop command palette for these actions.', 'unavailable')
        with self._desktop_lock:
            return execute(state, args, lambda: self.store.control(state['id']) in ('cancel','pause'))

    def command_task(self, command, origin=None, *, voice=False, reply_to=None):
        return self.create(command, origin=origin, voice=voice, reply_to=reply_to)

    def _answer(self, state, args):
        from .answers import answer
        return answer(state, args, standby.primary if self.live else self.engine.planner.desktop_model,
                      lambda: bool(self.store.control(state['id'])), self._desktop_lock)

    def _search_chat(self, state, args):
        recipient = self._lookup(state, args['name'], args)
        if recipient is None and args['name'] == '@active':
            return Result('No WhatsApp chat is open', data={'screen':{'app':'WhatsApp','welcome':True}},
                          evidence=[{'check':'Visible WhatsApp welcome panel'}])
        label = 'Active chat: ' if args['name'] == '@active' else 'Found '
        return Result(label+recipient, data={'screen':{'app':'WhatsApp', 'chat':recipient}},
                      evidence=[{'matched_chat':recipient}])

    def _open_attachment(self, state, args):
        from core.whatsapp_desktop import open_attachment
        recipient = state.get('screen', {}).get('chat')
        if not recipient or recipient != args['name']:
            raise ToolError('Check the saved chat name before opening a file.', 'unavailable')
        with self._desktop_lock:
            try:
                open_attachment(recipient, args['filename'],
                                lambda: self.store.control(state['id']) in ('cancel','pause'))
            except ValueError as exc:
                raise ToolError(str(exc), 'unavailable') from None
        return Result('Invoked '+args['filename']+'. Viewer state unverified.',
                      evidence=[{'chat':recipient, 'invoked':args['filename']}])

    def _restore_chat(self, state, args):
        if args.get('recovery'):
            from core.whatsapp_desktop import recover_chat
            recover_chat(args['recovery'], lambda: bool(self.store.control(state['id'])))

    def _lookup(self, state, query, args):
        from core.whatsapp_desktop import resolve_contact
        try:
            with self._desktop_lock:
                if self.store.control(state['id']) in ('cancel','pause'):
                    raise ToolError('Stopped before WhatsApp lookup.', 'unavailable')
                from core.whatsapp_desktop import ensure_chat, normalized, read_current_chat
                if query == '@active':
                    return read_current_chat(lambda: self.store.control(state['id']) in ('cancel','pause'))
                context = state.get('origin', {})
                active = context.get('active_chat')
                if active and normalized(active) == normalized(query):
                    if args.get('recovery') in ('refocus','wait_ready'):
                        self._restore_chat(state, args)
                    ensure_chat(active, lambda: self.store.control(state['id']) in ('cancel','pause'),
                                active_only=True, handle=context['chat_handle'])
                    return active
                self._restore_chat(state, args)
                try:
                    name = resolve_contact(query)
                except ValueError as exc:
                    choices = getattr(exc, "choices", [])
                    if self.live and str(exc).startswith("No matching chat"):
                        from core.whatsapp_desktop import suggest_contact
                        from core.whatsapp_desktop import closest_contacts
                        try:
                            more = suggest_contact(query, lambda: bool(self.store.control(state["id"])))
                            choices = closest_contacts(query, choices + more)
                        except (ValueError, OSError):
                            pass  # A failed secondary search must not restart the original lookup.
                    if str(exc).startswith(("Several chats", "No matching chat")):
                        error = ToolError(str(exc), "unavailable")
                        error.contact_prompt = {"query":query, "choices":choices}
                        raise error from None
                    raise
                if self.live:
                    ensure_chat(name, lambda: self.store.control(state['id']) in ('cancel','pause'))
                return name
        except ToolError:
            raise
        except ValueError as exc:
            reason = str(exc)
            needs_name = reason.startswith(('Several chats', 'No matching chat', 'The active chat changed',
                                           'No open WhatsApp', 'No active WhatsApp'))
            raise ToolError(reason, 'unavailable' if needs_name else 'chat_recovery') from None
        except Exception:
            raise ToolError('The WhatsApp search tree is unavailable.', 'chat_recovery') from None

    def _find_chat(self, state, args):
        message = state.get('message')
        if not message:
            raise ToolError('Start a direct WhatsApp command with a name and message.', 'unavailable')
        recipient = self._lookup(state, message['recipient'], args)
        draft = dict(channel='whatsapp_desktop', recipient=recipient, body=message['body'], subject='', attachments=[])
        return Result('Found '+recipient, data={'draft':draft,'screen':{'app':'WhatsApp','chat':recipient}}, evidence=[{'matched_chat':recipient}])

    def _send_chat(self, state, args):
        from core.whatsapp_desktop import submit_message, ChatNotReady
        draft = state.get('draft') or {}
        pending = state.get('pending') or {}
        if (not state.get('message', {}).get('send') or draft.get('channel') != 'whatsapp_desktop' or pending.get('draft') != draft or
                pending.get('key') not in state['approvals'] or not state.get('message')):
            raise ToolError('A direct WhatsApp send request is required.', 'unavailable')
        try:
            with self._desktop_lock:
                self._restore_chat(state, args)
                active = state.get('origin', {}).get('active_chat') == draft['recipient']
                receipt = submit_message(draft['recipient'], draft['body'],
                               lambda: self.store.control(state['id']) in ('cancel','pause'),
                               **({'active_only':True, 'handle':state['origin']['chat_handle']} if active else {}))
        except ChatNotReady as exc:
            raise ToolError(str(exc), 'chat_recovery') from None
        except ValueError as exc:
            raise ToolError(str(exc), 'unavailable') from None
        if receipt not in ('sent','delivered','read'):
            raise ToolError('No verified WhatsApp status.', 'ambiguous', ambiguous=True)
        return Result(f"WhatsApp · {receipt.capitalize()} · {draft['recipient']}",
                      evidence=[{'recipient':draft['recipient'], 'status':receipt,
                                 'check':'New outgoing message matched the exact body and recipient'}])

    def _desktop(self,state,args):
        self.registry.get('desktop').validate(args)
        if len(state.get('plan', [])) == 1 and args['action']=='launch_app':
            from core.windows_launcher import launch_app
            with self._desktop_lock:
                if self.store.control(state['id']) in ('cancel','pause'):
                    raise ToolError('Stopped before launching.')
                app = launch_app(args['target'], wait=False)
            return Result('Launched '+app, evidence=[{'launch_requested':app}])
        if args['action']=='open_file':
            artifact=next((a for a in state['artifacts'] if a['name']==args['target']),None)
            if artifact:
                args['target']=str(self.artifacts.resolve(state,artifact))
            else:
                target=args['target']
                path=(ROOT/target).resolve()
                target_stem = Path(target).stem.casefold()
                target_cf = target.casefold()
                obj_cf = state['objective'].casefold()
                name_in_obj = target_cf in obj_cf or (len(target_stem) >= 3 and target_stem in obj_cf)
                if (not name_in_obj or not path.is_relative_to(ROOT)
                    or any(part.startswith('.') for part in path.relative_to(ROOT).parts)
                    or path.suffix.lower() not in ('.txt','.md','.pdf','.docx','.xlsx','.csv','.json') or not path.is_file()):
                    raise ToolError('Open only an explicitly named project document or this task\'s generated artifact.')
                args['target']=str(path)
        if args['action']=='open_url':
            import urllib.parse
            parsed = urllib.parse.urlsplit(args['target'])
            hostname = (parsed.hostname or '').lower()
            is_local = hostname in ('127.0.0.1', 'localhost', '::1')
            if not is_local:
                from .research import public_address
                public_address(args['target'])
        with self._desktop_lock:
            if self.store.control(state['id']) in ('cancel','pause'): raise ToolError('Task stopped before desktop action.')
            from core.orchestrator import orchestrator
            # Avoid the legacy placeholder-expansion path: type exactly the approved text.
            if args['action']=='type':
                from core.windows_launcher import type_text
                type_text(args['target']);detail=f"Typed text: {args['target'][:100]}"
            else: detail=orchestrator._get_handlers()[args['action']](args['target'])
        return Result(f"Desktop action '{args['action']}' completed: {str(detail)[:300]}", True,
                      evidence=[{'action':args['action'],'result':str(detail)[:2000]}])

    def create(self,objective,options=None,steps=None,workflow_id=None, *, origin=None, voice=False, reply_to=None):
        if not isinstance(objective,str) or not objective.strip() or len(objective)>8000:
            raise ValueError('Supply a task objective of 1 to 8000 characters.')
        options=options or {}
        if not isinstance(options,dict): raise ValueError('Task options must be an object.')
        allowed={'allow_network','material','input_files','mode','audience','language','tone','format','recipient','channel','min_sources','whatsapp_session_confirmed','structured'}
        if set(options)-allowed: raise ValueError('Unknown task option.')
        if len(str(options.get('material','')))>40000: raise ValueError('Material exceeds 40000 characters.')
        for key in ('allow_network','whatsapp_session_confirmed','structured'):
            if key in options and not isinstance(options[key],bool): raise ValueError(f'{key} must be boolean.')
        for key in ('material','mode','audience','language','tone','format','recipient','channel'):
            if key in options and not isinstance(options[key],str): raise ValueError(f'{key} must be text.')
        files=options.get('input_files',[])
        if not isinstance(files,list) or len(files)>8 or any(not isinstance(name,str) or len(name)>200 for name in files):
            raise ValueError('Supply at most eight import filenames.')
        if options.get('min_sources',1) not in (1,2,3): raise ValueError('min_sources must be 1, 2 or 3.')
        from .content import MODES
        if options.get('mode','concise') not in MODES: raise ValueError('Unsupported content mode.')
        if options.get('format','') not in ('','md','txt','json','csv','xlsx','docx','pdf'): raise ValueError('Unsupported export format.')
        if options.get('channel','') not in ('','email','whatsapp'): raise ValueError('Unsupported delivery channel.')
        conversation = None
        if reply_to:
            prior = self.store.get(reply_to)
            if (prior["status"] != "completed" or prior["category"] != "answer" or
                    prior["plan"][-1]["tool"] != "answer" or not prior["observations"]):
                raise ValueError("The previous answer is unavailable.")
            context = prior.get("conversation", {})
            conversation = {
                "source": prior["plan"][-1]["args"],
                "request": context.get("request", prior["objective"]),
                "turns": context.get("turns", [])[-2:] + [
                    {"question":prior["objective"][:800], "answer":prior["observations"][-1]["summary"]}]
            }
        state=self.store.create(objective.strip(),options)
        if voice:
            state['voice'] = True
        # Compatibility parameters steps/workflow_id never supply executable actions.
        if not (options.get('channel') or options.get('material') or options.get('format')
                or files or options.get('allow_network')):
            state.update(guided=True, category='desktop')
            from .conversation import context_for, requested_app
            from .window_layout import requested
            from .device import parse
            device = parse(state["objective"])
            layout = requested(state["objective"])
            from .navigation import direct_steps
            if self.live and not layout:
                steps = direct_steps(objective, origin)
                if steps:
                    state["native_steps"] = steps
                    if steps[0]["op"] == "focus" and len(steps) > 1:
                        state["folder_origin"] = origin
            if not layout and not state.get("native_steps") and conversation and (app := requested_app(state["objective"])):
                # A follow-up launch only grants authority over the named app.
                # Never send a preceding answer or source excerpt to the action planner.
                state["launch_only"] = app
            conversation = None if device or layout or state.get("native_steps") else context_for(state["objective"], conversation)
            if conversation:
                state["conversation"] = conversation
            if self.live and not conversation:
                from core.config_manager import load_settings
                from .answers import direct_source
                state["video_enabled"] = load_settings()["visual_thinking_enabled"]
                if not device and not layout and not state.get("native_steps") and not state.get("launch_only") and not direct_source(state["objective"]):
                    from .vision import context
                    from .antigravity import video_reviewer
                    threading.Thread(target=video_reviewer.warm,daemon=True).start()
                    try:
                        state['origin'] = context(objective, origin)
                    except Exception:
                        state['origin'] = {}
        else:
            state['category'] = 'research' if options.get('allow_network') else 'document'
        self.store.save(state)
        self.start(state['id'])
        return self.store.get(state['id'])

    def start(self,task_id):
        with self._guard:
            if task_id in self._threads and self._threads[task_id].is_alive(): return
            thread=threading.Thread(target=self.engine.run,args=(task_id,),daemon=True)
            self._threads[task_id]=thread;thread.start()

    def steer(self, task_id, objective):
        """Replace unfinished work at a settled checkpoint, retaining the live desktop."""
        if not isinstance(objective, str) or not 0 < len(objective.strip()) <= 8000:
            raise ValueError("Invalid steering instruction.")
        with self._guard:
            state = self.store.get(task_id)
            worker = self._threads.get(task_id)
            if state["status"] != "paused" or (worker and worker.is_alive()):
                raise ValueError("Wait for the current input to settle.")
            if (state.get("deliveries") or any(a["tool"] in ("send_chat","deliver") for a in state["completed"])
                    or any(e.get("kind") == "ambiguous" or e.get("tool") in ("send_chat","deliver")
                           for e in state["failures"])):
                raise ValueError("Check the last delivery before continuing.")
            done = {item["goal"] for item in state["completed"]}
            history = state.setdefault("steering", [])
            history.append(dict(objective=state["objective"], completed=state["completed"],
                                actions=[a for a in state["plan"] if a["goal"] in done]))
            for key in ("native_steps","folder_origin","frame_pending","conversation","launch_only","repair","contact_prompt","message","reviews",
                        "match_attempts","chat_attempts","window_attempts"):
                state.pop(key, None)
            state.update(objective=objective.strip(), voice=True, guided=True, category="desktop",
                         goals=[], plan=[], completed=[], remaining=[], current=None, question="",
                         draft=None, pending=None, approvals=[], unresolved=[], status="running",
                         message_revision=state.get("message_revision",0)+1,
                         replan_start=state["replans"])
            self.store.save(state)
            self.store.control(task_id,"")
            self.start(task_id)

    def interrupt(self, task_id, command):
        """Wait off the UI thread for the old worker before a replacement starts."""
        if command not in ("pause","cancel"):
            raise ValueError("Unknown interruption.")
        with self._guard:
            worker = self._threads.get(task_id)
            try:
                self.command(task_id,command)
            except ValueError:
                return self.store.get(task_id)
        if worker:
            worker.join()
        return self.store.get(task_id)

    def command(self,task_id,command,payload=None):
        payload=payload or {}
        with self._guard:
            state=self.store.get(task_id)
            if state['status'] in ('completed','cancelled','failed','uncertain'):
                raise ValueError('This task is terminal. Inspect its evidence before creating a separate task.')
            if command in ('pause','cancel'):
                self.store.control(task_id,command)
                state['status']='paused' if command=='pause' else 'cancelled'
                self.store.save(state)
                self._notify(state)
                return self.store.get(task_id)
            if task_id in self._threads and self._threads[task_id].is_alive():
                raise ValueError('Task is still active; wait for its current action checkpoint.')
            if command=='approve':
                pending=state.get('pending')
                if state['status']!='awaiting_approval' or not pending or payload.get('key')!=pending['key']:
                    raise ValueError('Approval is stale or does not match the pending action.')
                state['approvals'].append(pending['key'])
            elif command=='verify':
                if state['status']!='needs_input' or not state['current'] or state['current']['tool']!='desktop':
                    raise ValueError('Only a completed desktop attempt can receive user observation confirmation.')
                if not state['observations'] or state['observations'][-1]['tool']!='desktop' or state['observations'][-1]['verified'] or state['observations'][-1].get('goal')!=state['current']['goal']:
                    raise ValueError('No unverified desktop result is available to confirm.')
                if not payload.get('evidence','').strip(): raise ValueError('Describe the observed outcome.')
                state['completed'].append({'goal':state['current']['goal'],'tool':'desktop','key':'user-observed',
                                           'evidence':[{'user_observation':payload['evidence'][:2000]}]})
                state['pending']=None
                state['unresolved']=[]
            elif command=='resume':
                if state.get('frame_pending') and state['status'] == 'needs_input':
                    self.store.control(task_id,'')
                    state.update(status='queued', unresolved=[])
                    self.store.save(state)
                    self.start(task_id)
                    return state
                if state.get('guided') and state['status']=='needs_input':
                    clarification = str(payload.get('feedback','')).strip()[:2000]
                    if not clarification:
                        raise ValueError('Describe what needs to change.')
                    prompt = state.get('contact_prompt')
                    if prompt:
                        from core.voice import contact_reply, correction
                        name = contact_reply(clarification, prompt["choices"])
                        if not name or name.casefold() == prompt["query"].casefold():
                            raise ValueError('Say a different name or a listed number.')
                        current = state['current']
                        action = next(a for a in state['plan'] if a['goal']==current['goal'])
                        if action['tool']=='find_chat':
                            state['message']['recipient'] = name
                            action['args'] = {}
                        elif action['tool']=='search_chat':
                            action['args'] = {'name':name}
                        else:
                            raise ValueError('The chat lookup has ended.')
                        action['expect'] = 'Find the WhatsApp chat for '+name
                        updated = correction(state["objective"], prompt["query"], name)
                        if updated:
                            state["objective"] = updated
                        state['message_revision'] = state.get('message_revision',0)+1
                        state.pop('contact_prompt')
                        state.pop('repair',None)
                        state.pop('chat_attempts',None)
                        state.update(status='queued', current=None, pending=None, draft=None,
                                     question='', unresolved=[])
                        self.store.control(task_id,'')
                        self.store.save(state)
                        self.start(task_id)
                        return state
                    state.pop('repair', None)
                    question = state.pop('question', None)
                    state['unresolved'] = (['Asked: '+question] if question else []) + ['User clarification: '+clarification]
                    state.update(status='queued',goals=[],plan=[],pending=None,current=None,draft=None)
                    self.store.control(task_id,'')
                    self.store.save(state)
                    self.start(task_id)
                    return state
                if state['status'] not in ('paused','needs_input'): raise ValueError('Task cannot be resumed in its current state.')
                if payload.get('feedback'):
                    feedback=payload['feedback'][:2000]
                    state['options']['material']=(state['options'].get('material','')+'\nUser clarification: '+feedback)[-40000:]
                    state['objective']+='\nUser clarification: '+feedback
                    state['plan']=[]
                if state['status']=='needs_input' and not payload.get('feedback'):
                    raise ValueError('Provide corrective feedback before retrying this task.')
            else: raise ValueError('Unknown control action.')
            self.store.control(task_id,'');state['status']='queued';self.store.save(state);self.start(task_id)
            return state


_service=None
_service_lock=threading.Lock()


def get_service():
    global _service
    with _service_lock:
        if _service is None: _service=Service()
    return _service
