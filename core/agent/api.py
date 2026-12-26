"""Local workspace API: reviewable state, controls, downloads and signed receipts."""
import hashlib
import hmac
import json
import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from .service import get_service
from .registry import ToolError

router=APIRouter()


def require_local_action(request):
    origin=request.headers.get('origin')
    expected=str(request.base_url).rstrip('/')
    if request.headers.get('x-shadow-action')!='1' or (origin and origin!=expected):
        raise HTTPException(403,'Use the local workspace to perform this action.')


@router.get('/api/agent/tasks')
def tasks():
    return get_service().store.summaries()


@router.get('/api/agent/capabilities')
def capabilities():
    return get_service().registry.describe()


@router.post('/api/agent/tasks')
def create(request:Request,payload:dict):
    require_local_action(request)
    try: return get_service().create(payload.get('objective',''),payload.get('options',{}))
    except (ValueError,ToolError) as exc: raise HTTPException(400,str(exc)) from exc


@router.get('/api/agent/tasks/{task_id}')
def task(task_id:str):
    try: return get_service().store.get(task_id)
    except KeyError as exc: raise HTTPException(404,'Task not found') from exc


@router.post('/api/agent/tasks/{task_id}/{command}')
def control(task_id:str,command:str,request:Request,payload:dict):
    require_local_action(request)
    try:
        if command=='feedback':
            get_service().store.get(task_id)
            get_service().store.feedback(task_id,str(payload.get('text','')),bool(payload.get('valid',False)))
            return {'ok':True}
        return get_service().command(task_id,command,payload)
    except KeyError as exc: raise HTTPException(404,'Task not found') from exc
    except (ValueError,ToolError) as exc: raise HTTPException(409,str(exc)) from exc


@router.get('/api/agent/tasks/{task_id}/artifacts/{name}')
def download(task_id:str,name:str):
    state=task(task_id)
    artifact=next((a for a in state['artifacts'] if a['name']==name),None)
    if not artifact: raise HTTPException(404,'Artifact not found')
    try: path=get_service().artifacts.resolve(state,artifact)
    except ToolError as exc: raise HTTPException(409,str(exc)) from exc
    return FileResponse(path,filename=path.name,headers={'X-Content-Type-Options':'nosniff'})


@router.get('/api/agent/whatsapp/webhook')
def verify_webhook(request:Request):
    token=os.environ.get('WHATSAPP_VERIFY_TOKEN')
    if token and hmac.compare_digest(request.query_params.get('hub.verify_token',''),token):
        return PlainTextResponse(request.query_params.get('hub.challenge',''))
    raise HTTPException(403,'Verification failed')


@router.post('/api/agent/whatsapp/webhook')
async def receive_webhook(request:Request):
    secret=os.environ.get('WHATSAPP_APP_SECRET','')
    body=await request.body()
    if len(body)>1024*1024: raise HTTPException(413,'Payload too large')
    expected='sha256='+hmac.new(secret.encode(),body,hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(expected,request.headers.get('x-hub-signature-256','')):
        raise HTTPException(403,'Invalid signature')
    try: payload=json.loads(body)
    except ValueError as exc: raise HTTPException(400,'Invalid receipt') from exc
    receipts=[]
    for entry in payload.get('entry',[]):
        for change in entry.get('changes',[]): receipts.extend(change.get('value',{}).get('statuses',[]))
    # Completed tasks are immutable to the worker; receipts only update their delivery records.
    service=get_service()
    for state in service.store.list():
        if state['status'] not in ('completed','uncertain'): continue
        changed=False
        for delivery in state['deliveries']:
            for receipt in receipts:
                if delivery['message_id']==receipt.get('id') and receipt.get('status') in ('sent','delivered','read','failed'):
                    previous=int(delivery.get('receipt_timestamp','0'))
                    timestamp=int(receipt.get('timestamp','0'))
                    if timestamp>=previous:
                        delivery.update(status=receipt['status'],receipt_timestamp=timestamp);changed=True
        if changed: service.store.save(state)
    return {'ok':True}
