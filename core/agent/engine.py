"""Observe/select/act/evaluate/replan loop with checkpoints and approval-bound actions."""
import copy
import queue
import threading
import time
from dataclasses import asdict
from .registry import Capability, Result, ToolError
from .state import fingerprint
from .evaluation import select_action, verify_completion


class Engine:
    def __init__(self, store, registry, planner, notify=None, max_iterations=30, max_replans=4,
                 max_retries=2, deadline=300, backoff=0.5, final_verifier=verify_completion, visual_verifier=None,
                 video=None):
        self.store, self.registry, self.planner = store, registry, planner
        self.notify = notify or (lambda state: None)
        self.max_iterations, self.max_replans, self.max_retries = max_iterations, max_replans, max_retries
        self.deadline, self.backoff = deadline, backoff
        self.final_verifier=final_verifier
        self.visual_verifier=visual_verifier
        self.video = video
        self._locks, self._guard = {}, threading.Lock()

    def checkpoint(self, state, *, final=False):
        state['remaining'] = [g for g in state['goals'] if g['id'] not in {s['goal'] for s in state['completed']}]
        self.store.save(state)
        if final and state['status'] in ('completed','failed','cancelled'):
            # Create the feedback record before a completion event reaches Spotlight.
            self.store.remember(state)
        try:
            self.notify(copy.deepcopy(state))
        except Exception:
            # Telemetry must not interrupt a checkpoint or leave the execution lock held.
            state['decisions'].append('Progress notification unavailable; durable task state remains available.')
            self.store.save(state)

    def _voice_send_window(self, state, draft):
        from core.voice import speaking
        self.notify(dict(state, voice_preview=draft))
        start = time.monotonic()
        until = start + 3
        while True:
            if self.store.control(state["id"]):
                return False
            now = time.monotonic()
            if speaking.is_set():
                if now - start > 30:
                    raise ToolError("Voice input still active. Message held.", "unavailable")
                until = max(until, now + .4)
            if now >= until:
                return True
            time.sleep(.05)

    def _invoke(self, tool, state, args):
        # Worker gets a snapshot; a late timeout result cannot mutate the checkpoint.
        outcomes = queue.Queue(maxsize=1)
        def work():
            try:
                outcomes.put(tool.handler(copy.deepcopy(state),copy.deepcopy(args)))
            except Exception as exc:
                outcomes.put(exc)
        threading.Thread(target=work,daemon=True).start()
        try:
            result = outcomes.get(timeout=min(tool.timeout, max(0.1,self.deadline-state['elapsed'])))
        except queue.Empty:
            raise ToolError('Tool timed out; its outcome is not known.', 'ambiguous', ambiguous=True)
        if isinstance(result,Exception):
            raise result
        if not isinstance(result,Result):
            raise ToolError('Tool did not return structured evidence')
        if result.verified and not result.evidence:
            raise ToolError('Tool reported success without evidence.', 'insufficient')
        return result

    def _replan(self, state):
        planning_started=time.monotonic()
        prior_elapsed=state['elapsed']
        while True:
            state['elapsed']=prior_elapsed+time.monotonic()-planning_started
            if state['elapsed']>=self.deadline:
                raise ToolError('Task time budget exhausted while planning.')
            if state['replans'] - state.get("replan_start", 0) >= self.max_replans:
                raise ToolError('Replanning limit reached; inspect failures before starting another task.')
            state['replans'] += 1
            if state.get('guided'):
                if not state.get('repair'):
                    state['current'] = None
                state['decisions'].append('Correcting the failed control.' if state.get('repair')
                                          else 'Antigravity is choosing the next desktop actions.')
                self.checkpoint(state)
            try:
                capability=Capability('planner','Revise the task hypothesis',
                    lambda snapshot,args:Result('Plan validated',data={'plan':self.planner.plan(snapshot,self.registry,[])},
                                                evidence=[{'check':'Plan contract validated'}]),timeout=45)
                plan=self._invoke(capability,state,{}).data['plan']
                if plan.get('workspace'):
                    state['guided'] = False
                    continue
                break
            except Exception as exc:
                if self.store.control(state['id']) in ('pause','cancel'):
                    return
                error = exc if isinstance(exc,ToolError) else ToolError(
                    'Planner unavailable. Check Antigravity CLI sign-in and connectivity and retry.', 'unavailable')
                if (state.get('guided') and error.kind == 'invalid' and
                        state['unresolved'] and state['unresolved'][-1] == str(error)):
                    raise error
                state['failures'].append(dict(tool='planner',kind=error.kind,message=str(error),attempt=state['replans']))
                state['unresolved'].append(str(error))
                self.checkpoint(state)
                if error.kind!='invalid': raise error from exc
                if self.store.control(state['id']): return
        if state.pop('repair', None) and not plan.get('question'):
            original = state['current']
            replacement = plan['actions'][0]
            # Keep the goal id and dependencies so every following step stays intact.
            for action in state['plan']:
                if action['goal'] == original['goal']:
                    action.update({k: replacement[k] for k in ('tool','args','expect')})
                    break
            for goal in state['goals']:
                if goal['id'] == original['goal']:
                    goal['description'] = replacement['expect']
            state['decisions'].append('Corrected target. Continuing the remaining steps.')
            state.update(current=None, pending=None)
            self.checkpoint(state)
            return
        if plan.get('message'):
            state['message'] = plan['message']
            state['message_revision'] = state.get('message_revision',0)+1
        state['goals'] = plan['goals']
        state['plan'] = plan['actions']
        state['category'] = plan.get('category','general')
        state['decisions'].append(plan.get('decision','Revised plan from current evidence')[:500])
        state['question'] = plan.get('question') or ''
        if plan.get('question'):
            state['unresolved'].append(plan['question'])
            state['status'] = 'needs_input'
        self.checkpoint(state)

    def _review(self, state):
        """A pending review survives pause/restart. Resuming opens a fresh stream."""
        reviews = state.setdefault('reviews', [])
        started = time.monotonic()
        for attempt in range(3):
            if state['elapsed'] + time.monotonic() - started >= self.deadline:
                break
            if self.store.control(state['id']):
                return
            try:
                verdict = self.visual_verifier(state)
            except Exception as exc:
                state['failures'].append(dict(tool='vision', kind='observation',
                                              message=str(exc) if isinstance(exc,ToolError) else type(exc).__name__, attempt=attempt+1))
                if isinstance(exc, ToolError) and exc.kind == 'sensitive':
                    break
                continue
            reviews.append(dict(goal=state['frame_pending'], **verdict))
            if self.store.control(state['id']):
                return
            status = verdict['status']
            if status == 'wait' or (status == 'continue' and not state['remaining']):
                continue
            if status in ('continue','satisfied'):
                # A premature positive verdict cannot discard pending requirements.
                state.pop('frame_pending')
                self.checkpoint(state)
                return
            if state.get('screen',{}).get('app') == 'WhatsApp' or (state.get('current') or {}).get('tool') == 'review_input':
                # Only retry observation of a sensitive action, never the action.
                continue
            state['unresolved'].append('Visual mismatch (untrusted observation): ' + verdict['evidence'])
            self._replan(state)
            if not self.store.control(state['id']):
                state.pop('frame_pending')
            self.checkpoint(state)
            return
        raise ToolError('Screen outcome unconfirmed. Resume to verify without repeating the action.')

    def run(self, task_id):
        with self._guard:
            lock = self._locks.setdefault(task_id,threading.Lock())
        if not lock.acquire(blocking=False):
            return self.store.get(task_id)
        started = time.monotonic()
        state = self.store.get(task_id)
        initial_elapsed = state['elapsed']
        try:
            if state['status'] in ('completed','cancelled','failed','uncertain'):
                return state
            state['status'] = 'running'
            if not state['goals'] and not self.store.control(task_id):
                self._replan(state)
            while state['status'] == 'running':
                state['elapsed'] = initial_elapsed + time.monotonic()-started
                control = self.store.control(task_id)
                if control in ('pause','cancel'):
                    state['status'] = 'paused' if control=='pause' else 'cancelled'
                    break
                if state['elapsed'] > self.deadline or state['iterations'] >= self.max_iterations:
                    raise ToolError('Task budget exhausted. Review checkpoints and unresolved requirements.')
                if state.get('frame_pending'):
                    self._review(state)
                    continue
                done = {s['goal'] for s in state['completed']}
                remaining = [g for g in state['goals'] if g['id'] not in done]
                if not remaining:
                    # Final completion requires evidence for every original and revised goal.
                    try:
                        self.final_verifier(state)
                    except ToolError as error:
                        state['unresolved'].append(str(error))
                        state['failures'].append(dict(tool='final_verification',kind=error.kind,message=str(error),attempt=1))
                        self._replan(state)
                        continue
                    state['status'] = 'completed'
                    state['current'] = None
                    state['pending'] = None
                    state['decisions'].append('All declared success criteria have verified tool evidence.')
                    break
                action=select_action(state)
                if not action:
                    state['unresolved'].append('No executable action advances remaining goals.')
                    self._replan(state)
                    continue
                try:
                    tool = self.registry.get(action['tool'])
                    args = action.get('args',{})
                    tool.validate(args)
                except ToolError as error:
                    # Old checkpoints and saved workflows also need preflight validation.
                    state['pending'] = None
                    state['current'] = None
                    state['failures'].append(dict(tool=action['tool'],kind=error.kind,message=str(error),attempt=1))
                    state['unresolved'].append(str(error))
                    self._replan(state)
                    continue
                if tool.name == 'open_attachment':
                    action['args']['name'] = state['screen']['chat']
                    args = action['args']
                # Bind approval to the resolved draft, not merely to a generic deliver action.
                draft = state['draft'] if tool.name in ('deliver','send_chat') else None
                binding = {'action': action, 'draft': draft,
                           'content': state['content'] if tool.name in ('export','prepare_delivery') else None}
                if 'message_revision' in state:
                    binding['revision'] = state['message_revision']
                key = fingerprint(binding)
                journal = self.store.action(task_id,key)
                if state['retries'].get(key,0)>self.max_retries:
                    raise ToolError('Repeated strategy reached its retry limit. A different approach or user input is required.')
                if journal and journal['status'] in ('started','uncertain'):
                    state['status'] = 'uncertain'
                    state['unresolved'].append('Previous action may have run. Inspect the provider or desktop before creating a new task; automatic retry is disabled.')
                    break
                if journal and journal['status']=='verified':
                    result = Result(**journal['result'])
                else:
                    requires_approval = False
                    if tool.name == 'deliver':
                        has_channel = bool(state['options'].get('channel'))
                        has_recipient = bool(state.get('draft') and state['draft'].get('recipient') and state['draft']['recipient'] in (state['objective'] + ' ' + str(state['options'].get('recipient', ''))))
                        if not (has_channel or has_recipient) and key not in state['approvals']:
                            requires_approval = True
                    elif tool.name in ('send_chat','open_attachment'):
                        # These can only originate from a newly validated, explicit request.
                        if not state.get('guided'):
                            raise ToolError('Start a new explicit desktop command.', 'unavailable')
                    elif tool.effect == 'external' and key not in state['approvals']:
                        requires_approval = True

                    if (state.get("voice") and tool.name in ("send_chat","deliver")
                            and not requires_approval and key not in state["approvals"]):
                        if not self._voice_send_window(state, draft):
                            continue
                    if requires_approval:
                        state['current']=action
                        state['pending'] = dict(key=key,action=action,draft=draft)
                        state['status'] = 'awaiting_approval'
                        break
                    else:
                        if key not in state['approvals']:
                            state['approvals'].append(key)
                        state['pending'] = dict(key=key,action=action,draft=draft)
                    state['current'] = action
                    state['iterations'] += 1
                    if not self.store.claim_action(task_id,key):
                        state['status']='uncertain'
                        state['unresolved'].append('Another worker claimed this action. Automatic replay is disabled.')
                        break
                    self.checkpoint(state)
                    try:
                        result = self._invoke(tool,state,args)
                    except Exception as exc:
                        error = exc if isinstance(exc,ToolError) else ToolError('Tool execution failed; inspect configuration.', 'unavailable', tool.effect in ('external','desktop'))
                        count = state['retries'].get(key,0)+1
                        state['retries'][key] = count
                        state['failures'].append(dict(tool=tool.name,kind=error.kind,message=str(error),attempt=count))
                        state['decisions'].append(f'{tool.name}: {error.kind} failure. '+('Hold for inspection; no automatic repetition.' if error.ambiguous else 'Use bounded retry only for transient reads; otherwise revise the strategy.'))
                        self.store.action(task_id,key,'uncertain' if error.ambiguous else 'failed')
                        if error.ambiguous:
                            state['status'] = 'uncertain'
                            state['unresolved'].append(str(error) + ' Automatic repetition is disabled to prevent duplicate side effects.')
                            break
                        if error.kind=='transient' and tool.effect=='read' and count<=self.max_retries:
                            self.checkpoint(state)
                            until = time.monotonic()+min(4,self.backoff*2**(count-1))
                            while time.monotonic()<until and not self.store.control(task_id):
                                time.sleep(0.05)
                            continue
                        state['unresolved'].append(str(error))
                        if hasattr(error, "contact_prompt") and tool.name in ("find_chat","search_chat"):
                            state['contact_prompt'] = error.contact_prompt
                            state['status'] = 'needs_input'
                            break
                        if state.get('guided') and error.kind == 'match' and tool.name in ('input','search_chat','open_attachment'):
                            tried = state.setdefault('match_attempts', {}).setdefault(action['goal'], [])
                            tried.append(args.get('target') or args.get('filename') or args.get('name'))
                            options = [name for name in error.choices if name not in tried]
                            if not options or self.store.control(task_id):
                                state['status'] = 'needs_input'
                                break
                            state['repair'] = dict(op='match', scope=error.scope, requested=args,
                                                   candidates=options, tried=tried)
                            self._replan(state)
                            continue
                        if (self.visual_verifier and state.get('video_enabled',True) and state.get('guided') and tool.name == 'input'
                                and state.get('screen', {}).get('handle')
                                and (error.kind == 'observe' or args.get('op') == 'check')
                                and args.get('op') in ('key','click','invoke','right_click','double_click','move','check')
                                and not self.store.control(task_id)):
                            # A missing target can be a view transition. Send a fresh observation
                            # to the same constrained repair path, without certifying the action.
                            try:
                                observed = self.visual_verifier(state)
                                state.setdefault('reviews', []).append(dict(goal=action['goal'], **observed))
                                state['unresolved'][-1] += ' Screen observation: ' + observed['evidence']
                            except Exception:
                                state['decisions'].append('Using local accessibility feedback for recovery.')
                            if self.store.control(task_id):
                                continue
                            if args['op'] == 'check':
                                self._replan(state)
                                continue
                        if (state.get('guided') and tool.name == 'input'
                                and args.get('op') in ('open','focus','restore','taskbar')
                                and (error.kind == 'window_recovery' or (error.kind == 'observe'
                                     and action['goal'] in state.get('window_attempts', {})))):
                            attempts = state.setdefault('window_attempts', {}).setdefault(action['goal'], [])
                            attempts.append(args['op'])
                            if set(attempts) >= {'focus','restore','taskbar'} or self.store.control(task_id):
                                state['status'] = 'needs_input'
                                break
                            state['repair'] = {'op':'window_recovery', 'target':args['target'], 'tried':attempts}
                            self._replan(state)
                        elif state.get('guided') and error.kind == 'chat_recovery':
                            tried = state.setdefault('chat_attempts', {}).setdefault(action['goal'], [])
                            if args.get('recovery'):
                                tried.append(args['recovery'])
                            if len(tried) >= 2 or self.store.control(task_id):
                                state['status'] = 'needs_input'
                                break
                            state['repair'] = {'op':'chat_recovery', 'tried':tried}
                            self._replan(state)
                        elif (state.get('guided') and error.kind == 'observe' and tool.name == 'input'
                                and args.get('op') in ('focus','key','click','invoke','double_click','right_click','move')):
                            state['repair'] = args
                            self._replan(state)
                        elif (state.get('guided') and error.kind != 'observe') or tool.name in ('find_chat','send_chat') or (tool.effect == 'external' and error.kind == 'unavailable'):
                            state['status']='needs_input'
                        else:
                            self._replan(state)
                        continue
                    self.store.action(task_id,key,'verified' if result.verified else 'unverified',asdict(result))
                state['observations'].append(dict(tool=tool.name,goal=action['goal'],summary=result.summary,verified=result.verified))
                state['evidence'].extend(result.evidence)
                for field,value in result.data.items():
                    if field in ('sources','artifacts','deliveries'):
                        identity={'sources':'id','artifacts':'name','deliveries':'message_id'}[field]
                        existing={item[identity]:item for item in state[field]}
                        for item in value:
                            previous=existing.get(item[identity])
                            if field=='sources' and previous and previous.get('inspected') and not item.get('inspected'):
                                continue
                            existing[item[identity]]=item
                        state[field]=list(existing.values())
                    elif field in ('content','draft','screen'):
                        state[field] = value
                if result.verified:
                    state['completed'].append(dict(goal=action['goal'],tool=tool.name,key=key,evidence=result.evidence))
                    state['pending'] = None
                    # Historical failures remain auditable; only current gaps are unresolved.
                    state['unresolved'] = list(result.gaps)
                    state['decisions'].append(f"Verified {tool.name} for {action['goal']}. Re-evaluate remaining dependencies and available evidence.")
                else:
                    state['unresolved'].extend(result.gaps or [result.summary])
                    if tool.effect == 'external' and not result.verified:
                        state['status']='needs_input'
                    else:
                        self._replan(state)
                # Only replace the frame review when Windows verified the exact native step.
                screen = result.data.get("screen") or {}
                native_verified = (tool.name == "input" and args in state.get("native_steps", [])
                                   and screen.get("handle") and state["replans"] == 1
                                   and ((args["op"] in ("open", "focus") and screen.get("pid"))
                                        or (args["op"] == "click" and screen.get("folder") == args["target"])))
                if (state.get('guided') and result.verified and self.visual_verifier and not native_verified
                        and state.get('video_enabled',True) and tool.name not in ('answer','arrange_windows','adjust_device')):
                    from .vision import boundary, writing_evidence
                    following = select_action(state)
                    # Keep the stream running through read-only checks and short pointer moves.
                    read_next = (following and following['tool'] == 'input'
                                 and following['args'].get('op') in ('check','inspect'))
                    direct = (args.get('op') in ('focus','open') and result.data.get('screen',{}).get('existing')
                              and following and following['tool']=='input'
                              and following['args'].get('op') in ('move','click','scroll'))
                    if not (direct or read_next or writing_evidence(state, action, result)) and boundary(action, not following, state.get("screen",{}).get("app","")):
                        state['frame_pending'] = action['goal']
                    elif self.video and state.get("screen",{}).get("handle"):
                        # Bind immediately so intermediate changes are observed
                        # while the next input executes, including short batches.
                        try:
                            self.video.follow(state)
                        except Exception:
                            state['frame_pending'] = action['goal']
                self.checkpoint(state)
                if (state.get('guided') and result.verified and args.get('op')=='inspect'
                        and (not self.visual_verifier or not state.get('video_enabled',True)) and not self.store.control(task_id)):
                    self._replan(state)
        except Exception as exc:
            state['status']='needs_input'
            state['unresolved'].append(str(exc) if isinstance(exc,ToolError) else 'Planning failed. Check the model connection and inspect task history.')
        finally:
            control = self.store.control(task_id)
            if control in ('pause','cancel') and state['status'] not in ('uncertain','completed'):
                state['status'] = 'paused' if control == 'pause' else 'cancelled'
            state['elapsed']=initial_elapsed+time.monotonic()-started
            try:
                if self.video:
                    self.video.close()
                self.checkpoint(state, final=True)
            finally:
                lock.release()
        return state
