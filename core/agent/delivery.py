"""Prepared, approval-bound delivery. Provider acceptance is not delivery confirmation."""
import json
import mimetypes
import os
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from .registry import Result, ToolError
from .state import fingerprint


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def provider_open(request, timeout):
    # Never forward bearer credentials to a redirected origin.
    return urllib.request.build_opener(NoRedirect()).open(request,timeout=timeout)


def validate_recipient(channel,value):
    pattern=r'[^\s@<>\r\n]+@[^\s@<>\r\n]+\.[A-Za-z]{2,}' if channel=='email' else r'\+[1-9][0-9]{7,14}'
    if not re.fullmatch(pattern,value): raise ToolError('Supply a complete email address or E.164 phone number.')


class Delivery:
    def __init__(self,artifacts): self.artifacts=artifacts

    def prepare(self,state,args):
        channel=args['channel']
        if channel not in ('email','whatsapp'): raise ToolError('Unsupported delivery channel.')
        recipient=args['recipient'].strip();validate_recipient(channel,recipient)
        # Recipients must originate in explicit user inputs, not retrieved pages or planner inventions.
        user_text=state['objective']+' '+json.dumps(state['options'],ensure_ascii=False)
        if recipient not in user_text: raise ToolError('Recipient must be explicitly supplied by the user.','insufficient')
        content=state.get('content')
        if not content: raise ToolError('Prepare content before delivery.','insufficient')
        subject=args.get('subject',state['objective'].splitlines()[0][:120])
        if '\r' in subject or '\n' in subject: raise ToolError('Invalid subject.')
        body='\n\n'.join(e['text'] for e in content['entries'][:5])
        urls=list(dict.fromkeys(row['source'] for row in content['rows'] if row['source'].startswith('https://')))
        body+='\n\nSources:\n'+'\n'.join(urls)+'\n\n'+content['limitations']
        if channel=='whatsapp' and len(body)>4000:
            body=body[:3000]+'\n[Summary shortened; see the prepared report.]\n'+'\n'.join(urls)[:800]
        attachments=state['artifacts'] if args.get('attach',True) else []
        for artifact in attachments: self.artifacts.resolve(state,artifact)
        if sum(a['size'] for a in attachments)>10*1024*1024: raise ToolError('Attachments exceed the 10 MB total limit.')
        draft=dict(channel=channel,recipient=recipient,subject=subject,body=body,attachments=attachments)
        if channel=='whatsapp' and attachments:
            draft['body']=body[:1000]
        draft['id']=fingerprint(draft)
        return Result('Draft prepared for exact-content approval; nothing has been sent.',True,{'draft':draft},
                      [{'draft_id':draft['id'],'attachments':len(attachments)}])

    def send(self,state,args):
        draft=state.get('draft')
        if not draft: raise ToolError('No prepared delivery.')
        # Defense in depth: engine authorization is bound to the full draft in pending state.
        pending=state.get('pending') or {}
        if pending.get('key') not in state['approvals'] or pending.get('draft')!=draft:
            raise ToolError('Exact draft approval is required.')
        paths=[self.artifacts.resolve(state,a) for a in draft['attachments']]
        validate_recipient(draft['channel'],draft['recipient'])
        receipt=self.email(state,draft,paths) if draft['channel']=='email' else self.whatsapp(state,draft,paths)
        return Result('Submission recorded; recipient delivery is not yet confirmed.',True,
                      {'deliveries':[receipt]},[receipt])

    def email(self,state,draft,paths):
        if os.environ.get('AGENT_EMAIL_PROVIDER','smtp')=='outlook':
            return self.outlook(state,draft,paths)
        host=os.environ.get('AGENT_SMTP_HOST');sender=os.environ.get('AGENT_EMAIL_FROM')
        if not host or not sender: raise ToolError('Configure AGENT_SMTP_HOST and AGENT_EMAIL_FROM. Draft retained.','unavailable')
        validate_recipient('email',sender)
        message=EmailMessage();message['From']=sender;message['To']=draft['recipient'];message['Subject']=draft['subject']
        message['Message-ID']=f"<{state['id']}.{draft['id'][:20]}@shadow-automator.local>"
        message.set_content(draft['body'])
        for path in paths:
            mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            major,minor=mime.split('/',1)
            message.add_attachment(path.read_bytes(),maintype=major,subtype=minor,filename=path.name)
        port=int(os.environ.get('AGENT_SMTP_PORT','587'))
        smtp=None;submitted=False
        try:
            smtp=smtplib.SMTP_SSL(host,port,timeout=15,context=ssl.create_default_context()) if port==465 else smtplib.SMTP(host,port,timeout=15)
            if port!=465: smtp.starttls(context=ssl.create_default_context())
            user=os.environ.get('AGENT_SMTP_USER')
            if user: smtp.login(user,os.environ.get('AGENT_SMTP_PASSWORD',''))
            submitted=True
            refused=smtp.send_message(message)
            if refused: raise ToolError('SMTP rejected the recipient. Draft retained.','unavailable')
            return dict(channel='email',status='accepted',message_id=message['Message-ID'],draft_id=draft['id'])
        except ToolError: raise
        except Exception as exc:
            raise ToolError('SMTP submission failed. Check provider records before any resend.' if submitted else 'SMTP connection or authentication failed. Draft retained.',
                            'ambiguous' if submitted else 'unavailable',ambiguous=submitted) from exc
        finally:
            if smtp:
                try: smtp.close()
                except OSError: pass

    def outlook(self,state,draft,paths):
        """Existing Windows integration, with one submission and no automatic fallback."""
        try:
            import pythoncom
            import win32com.client
        except ImportError as exc:
            raise ToolError('Outlook requires Windows, pywin32 and a configured classic Outlook profile.','unavailable') from exc
        pythoncom.CoInitialize();submitted=False
        try:
            mail=win32com.client.Dispatch('Outlook.Application').CreateItem(0)
            mail.To=draft['recipient'];mail.Subject=draft['subject'];mail.Body=draft['body']
            for path in paths: mail.Attachments.Add(str(path))
            mail.Save()
            draft_id=mail.EntryID
            submitted=True;mail.Send()
            return dict(channel='email',status='submitted_to_outlook',message_id=draft_id,
                        draft_id=draft['id'],note='Outlook accepted Send; server delivery is unconfirmed.')
        except Exception as exc:
            raise ToolError('Outlook submission outcome is uncertain; inspect Outbox and Sent Items before resending.' if submitted else
                            'Outlook preparation failed; no send attempted.', 'ambiguous' if submitted else 'unavailable',submitted) from exc
        finally: pythoncom.CoUninitialize()

    def whatsapp(self,state,draft,paths):
        token=os.environ.get('WHATSAPP_ACCESS_TOKEN','');phone=os.environ.get('WHATSAPP_PHONE_NUMBER_ID','')
        version=os.environ.get('WHATSAPP_API_VERSION','')
        if not token or not phone.isdigit() or not re.fullmatch(r'v\d+\.\d+',version):
            raise ToolError('Configure WhatsApp Business token, phone-number ID and API version. Draft retained.','unavailable')
        if not state['options'].get('whatsapp_session_confirmed'):
            raise ToolError('Confirm recipient consent and an active customer-service messaging window, or use an approved template through your provider.','unavailable')
        if len(paths)>1: raise ToolError('WhatsApp adapter accepts one document per approved message. Choose a single export.','unavailable')
        endpoint=f'https://graph.facebook.com/{version}/{phone}'
        def request(path,body,content_type):
            req=urllib.request.Request(endpoint+path,data=body,headers={'Authorization':'Bearer '+token,'Content-Type':content_type},method='POST')
            # Never retry submission or fall back to another provider after a network error.
            try:
                with provider_open(req,timeout=20) as response:
                    return json.loads(response.read(1024*1024))
            except urllib.error.HTTPError as exc:
                uncertain=exc.code>=500
                raise ToolError(f'WhatsApp returned HTTP {exc.code}; draft retained.',
                                'ambiguous' if uncertain else 'unavailable',uncertain) from exc
            except Exception as exc:
                raise ToolError('WhatsApp response is ambiguous. Inspect provider logs before resending.','ambiguous',True) from exc
        payload={'messaging_product':'whatsapp','to':draft['recipient'].lstrip('+'),'type':'text','text':{'body':draft['body']}}
        if paths:
            path=paths[0];boundary='Shadow'+draft['id'][:24]
            mime=mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            body=(f'--{boundary}\r\nContent-Disposition: form-data; name="messaging_product"\r\n\r\nwhatsapp\r\n'
                  f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\nContent-Type: {mime}\r\n\r\n').encode()+path.read_bytes()+f'\r\n--{boundary}--\r\n'.encode()
            media=request('/media',body,'multipart/form-data; boundary='+boundary)
            if not media.get('id'): raise ToolError('WhatsApp media upload returned no identifier.','ambiguous',True)
            payload={'messaging_product':'whatsapp','to':draft['recipient'].lstrip('+'),'type':'document',
                     'document':{'id':media['id'],'filename':path.name,'caption':draft['body'][:1000]}}
        response=request('/messages',json.dumps(payload).encode(),'application/json')
        messages=response.get('messages',[])
        if not messages or not messages[0].get('id'): raise ToolError('No WhatsApp message identifier returned.','ambiguous',True)
        return dict(channel='whatsapp',status='accepted',message_id=messages[0]['id'],draft_id=draft['id'])
