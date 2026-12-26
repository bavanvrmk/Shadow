"""Deterministic action readiness and final evidence checks, independent of the model."""
from .registry import ToolError


def select_action(state):
    done={item['goal'] for item in state['completed']}
    candidates=[a for a in state['plan'] if a['goal'] not in done and set(a.get('requires',[]))<=done]
    def ready(action):
        tool=action['tool']
        if tool=='compose':
            return bool(state['options'].get('material') or any(s.get('inspected') and s.get('text') for s in state['sources']))
        if tool in ('export','prepare_delivery'): return bool(state['content'])
        if tool=='deliver': return bool(state['draft'])
        return True
    available=[a for a in candidates if ready(a)]
    # Prefer evidence gathering before independent irreversible work. Dependencies always win.
    priorities={'read_document':0,'research_read':1,'research_search':2,'compose':3,'export':4,'prepare_delivery':5,'deliver':6,'desktop':7}
    return min(available,key=lambda a:priorities.get(a['tool'],4)) if available else None


def verify_completion(state, artifacts=None):
    goals={g['id'] for g in state['goals']}
    evidenced={c['goal'] for c in state['completed'] if c.get('evidence')}
    if not goals or not goals<=evidenced: raise ToolError('Completion requires evidence for every declared criterion.','insufficient')
    options=state['options']
    if options.get('format') and not any(a['format']==options['format'] for a in state['artifacts']):
        raise ToolError('The requested export has not been verified.','insufficient')
    if options.get('channel') and not any(d['channel']==options['channel'] for d in state['deliveries']):
        raise ToolError('The requested delivery has no submission record.','insufficient')
    if artifacts:
        for artifact in state['artifacts']: artifacts.resolve(state,artifact)
