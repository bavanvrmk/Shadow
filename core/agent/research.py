"""Public-web research with bounded transfers, DNS pinning and robots checks."""
import html
import http.client
import io
import ipaddress
import json
import os
import socket
import ssl
import time
import urllib.parse
import urllib.robotparser
from datetime import datetime, timezone
from html.parser import HTMLParser
from .registry import Result, ToolError
from .state import fingerprint

USER_AGENT = 'ShadowAutomatorResearch/1.0'
MAX_BYTES = 2 * 1024 * 1024


def public_address(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None,443):
        raise ToolError('Only public HTTPS URLs without credentials on port 443 are permitted.')
    addresses = socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ToolError('Private, loopback and special-use network addresses are blocked.')
    return parsed, addresses[0][4][0]


def fetch_public(url, headers=None):
    parsed, address = public_address(url)
    connection = http.client.HTTPSConnection(parsed.hostname, timeout=10)
    try:
        # Pin the validated IP while preserving certificate validation and SNI.
        raw = socket.create_connection((address,443),timeout=10)
        connection.sock = ssl.create_default_context().wrap_socket(raw,server_hostname=parsed.hostname)
        connection.request('GET',urllib.parse.urlunsplit(('', '', parsed.path or '/', parsed.query, '')),
                           headers={'User-Agent':USER_AGENT,'Accept-Encoding':'identity',**(headers or {})})
        response = connection.getresponse()
        body = response.read(MAX_BYTES + 1)
        if len(body)>MAX_BYTES:
            raise ToolError('Source exceeds the 2 MB extraction limit.')
        return response.status, dict(response.getheaders()), body
    except (OSError,http.client.HTTPException) as exc:
        raise ToolError('Network request failed or timed out.','transient') from exc
    finally:
        connection.close()


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.links, self.title = [], [], []
        self.skip, self.in_title = 0, False

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','nav','footer','noscript'):
            self.skip += 1
        if tag=='title': self.in_title=True
        if tag=='a':
            target=dict(attrs).get('href','')
            if target: self.links.append(target)
        if tag in ('p','div','h1','h2','h3','li','tr','br') and not self.skip:
            self.parts.append('\n')

    def handle_endtag(self,tag):
        if tag in ('script','style','nav','footer','noscript'):
            self.skip=max(0,self.skip-1)
        if tag=='title': self.in_title=False

    def handle_data(self,data):
        if not self.skip: self.parts.append(data)
        if self.in_title: self.title.append(data)


class Research:
    def __init__(self, transport=fetch_public):
        self.transport=transport
        self.last_access={}

    def search(self,state,args):
        if not state['options'].get('allow_network'):
            raise ToolError('Internet research is disabled for this task. Enable it explicitly.','unavailable')
        key=os.environ.get('BRAVE_SEARCH_API_KEY','')
        if not key:
            raise ToolError('Configure BRAVE_SEARCH_API_KEY for web search, or supply public source URLs/material.','unavailable')
        query=args['query'].strip()
        if len(query)>500: raise ToolError('Search query exceeds 500 characters.')
        url='https://api.search.brave.com/res/v1/web/search?'+urllib.parse.urlencode({'q':query,'count':5})
        status, _, body=self.transport(url,{'X-Subscription-Token':key})
        if status in (429,502,503): raise ToolError('Search provider is temporarily unavailable.','transient')
        if status!=200: raise ToolError('Search provider rejected the request. Check its configuration.','unavailable')
        results=json.loads(body).get('web',{}).get('results',[])
        sources=[dict(id=fingerprint(item['url'])[:16],title=html.unescape(item.get('title','Untitled')),
                      url=item['url'],retrieved_at=datetime.now(timezone.utc).isoformat(),
                      excerpt=html.unescape(item.get('description',''))[:1200], inspected=False)
                 for item in results[:5] if item.get('url','').startswith('https://')]
        return Result(f'Found {len(sources)} candidate sources; inspect before using.',bool(sources),
                      {'sources':sources},[{'query':query,'results':len(sources)}],
                      [] if sources else ['No relevant results. Refine the query or supply a source.'])

    def _page(self,url,depth=0):
        if depth>3: raise ToolError('Too many redirects.')
        parsed=urllib.parse.urlsplit(url)
        robots_url=urllib.parse.urlunsplit((parsed.scheme,parsed.netloc,'/robots.txt','',''))
        status,_,body=self.transport(robots_url)
        delay=1
        if status==200:
            robot=urllib.robotparser.RobotFileParser()
            robot.parse(body.decode('utf-8','replace').splitlines())
            if not robot.can_fetch(USER_AGENT,url): raise ToolError('Source robots policy disallows retrieval.','unavailable')
            delay=max(delay,robot.crawl_delay(USER_AGENT) or 0)
        elif status!=404:
            raise ToolError('Unable to verify source robots policy. Use another source.','unavailable')
        if delay>10: raise ToolError('Source crawl delay exceeds this task budget.','unavailable')
        wait=delay-(time.monotonic()-self.last_access.get(parsed.netloc,0))
        if wait>0: time.sleep(wait)
        status,headers,body=self.transport(url)
        self.last_access[parsed.netloc]=time.monotonic()
        headers={k.lower():v for k,v in headers.items()}
        if status in (301,302,303,307,308):
            return self._page(urllib.parse.urljoin(url,headers.get('location','')),depth+1)
        if status in (429,502,503): raise ToolError('Source is rate limited or temporarily unavailable.','transient')
        if status!=200: raise ToolError('Source is unavailable or requires authentication.','unavailable')
        return url,headers,body

    def read(self,state,args):
        if not state['options'].get('allow_network'):
            raise ToolError('Internet access has not been enabled for this task.','unavailable')
        urls=args.get('urls') or [s['url'] for s in state['sources'] if not s.get('inspected')][:3]
        if not urls or len(urls)>3: raise ToolError('Supply between one and three source URLs.')
        if any(not isinstance(url,str) for url in urls): raise ToolError('Source URLs must be strings.')
        sources,failures=[],[]
        for url in urls:
            try:
                final,headers,body=self._page(url)
                content_type=headers.get('content-type','').lower()
                links=[]
                if 'application/pdf' in content_type:
                    from pypdf import PdfReader
                    reader=PdfReader(io.BytesIO(body))
                    text='\n'.join(page.extract_text() or '' for page in reader.pages[:20])
                    title=final.rsplit('/',1)[-1]
                elif 'text/html' in content_type:
                    parser=TextExtractor();parser.feed(body.decode('utf-8','replace'))
                    text=' '.join(parser.parts).strip();title=''.join(parser.title).strip() or final
                    links=[urllib.parse.urljoin(final,link) for link in parser.links][:20]
                elif 'text/plain' in content_type:
                    text=body.decode('utf-8','replace');title=final
                else: raise ToolError('Unsupported source format. Supply HTML, text, or PDF.','unavailable')
                if len(text.strip())<100: raise ToolError('Source contains insufficient accessible text.','insufficient')
                sources.append(dict(id=fingerprint(final)[:16],title=title[:300],url=final,
                                    retrieved_at=datetime.now(timezone.utc).isoformat(),text=text[:24000],
                                    links=links,inspected=True,truncated=len(text)>24000))
            except (ToolError,ImportError) as exc:
                failures.append(str(exc))
        domains={urllib.parse.urlsplit(s['url']).hostname for s in sources+state['sources'] if s.get('inspected') and s.get('url')}
        minimum=max(1,min(3,int(state['options'].get('min_sources',1))))
        enough=len(domains)>=minimum
        return Result(f'Inspected {len(sources)} sources from {len(domains)} hosts.',enough,{'sources':sources},
                      [{'source':s['id'],'url':s['url'],'retrieved_at':s['retrieved_at']} for s in sources],
                      failures+([] if enough else [f'Need {minimum} distinct source hosts; refine search or inspect other links.']))
