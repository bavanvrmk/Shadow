"""Task-scoped artifacts with atomic writes, format reopening and content hashes."""
import csv
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape
from .registry import Result, ToolError

MAX_FILE=10*1024*1024


def blocks(text):
    """Parse only the headings, lists and tables emitted by Composer."""
    lines=text.splitlines();index=0
    while index<len(lines):
        line=lines[index]
        if line.startswith('| ') and index+1<len(lines) and lines[index+1].startswith('| ---'):
            rows=[]
            while index<len(lines) and lines[index].startswith('| '):
                if not lines[index].startswith('| ---'):
                    rows.append([cell.strip().replace('\\|','|') for cell in re.split(r'(?<!\\)\|',lines[index].strip('| '))])
                index+=1
            yield 'table',rows
            continue
        if line.startswith('# '): yield 'title',line[2:]
        elif line.startswith('## '): yield 'heading',line[3:]
        elif line.startswith('- '): yield 'bullet',line[2:]
        elif line: yield 'paragraph',line
        index+=1


class Artifacts:
    def __init__(self,root,import_root=None):
        self.root=Path(root).resolve()
        self.import_root=Path(import_root or self.root/'incoming').resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.import_root.mkdir(parents=True,exist_ok=True)

    def task_dir(self,task_id):
        if not re.fullmatch(r'[a-f0-9]{32}',task_id): raise ToolError('Invalid task identifier.')
        target=(self.root/task_id).resolve()
        if not target.is_relative_to(self.root): raise ToolError('Invalid artifact path.')
        target.mkdir(exist_ok=True)
        return target

    def resolve(self,state,artifact):
        path=(self.task_dir(state['id'])/artifact['name']).resolve()
        if not path.is_relative_to(self.task_dir(state['id'])) or not path.is_file():
            raise ToolError('Artifact not found within its task directory.')
        if path.stat().st_size>MAX_FILE or hashlib.sha256(path.read_bytes()).hexdigest()!=artifact['sha256']:
            raise ToolError('Artifact changed since preparation. Regenerate and review it.')
        return path

    def _read(self,path):
        if path.stat().st_size>MAX_FILE: raise ToolError('File exceeds the 10 MB limit.')
        ext=path.suffix.lower()
        if ext in ('.docx','.xlsx'):
            with zipfile.ZipFile(path) as archive:
                if sum(item.file_size for item in archive.infolist())>30*1024*1024:
                    raise ToolError('Expanded document exceeds extraction limits.')
        if ext in ('.md','.txt','.csv','.json'): return path.read_text(encoding='utf-8')
        if ext=='.docx':
            from docx import Document
            doc=Document(path)
            return '\n'.join([p.text for p in doc.paragraphs]+[' | '.join(c.text for c in row.cells) for table in doc.tables for row in table.rows])
        if ext=='.pdf':
            from pypdf import PdfReader
            return '\n'.join(p.extract_text() or '' for p in PdfReader(path).pages[:100])
        if ext=='.xlsx':
            from openpyxl import load_workbook
            workbook=load_workbook(path,read_only=True,data_only=True)
            try:
                return '\n'.join(' | '.join(str(v or '') for v in row) for sheet in workbook for row in sheet.iter_rows(max_row=500,values_only=True))
            finally: workbook.close()
        raise ToolError('Unsupported document format.')

    def read(self,state,args):
        name=args['name']
        if name not in state['options'].get('input_files',[]):
            raise ToolError('File is not explicitly authorized for this task.')
        path=(self.import_root/name).resolve()
        if not path.is_relative_to(self.import_root) or path.name.startswith('.') or not path.is_file():
            raise ToolError('Input must be an approved file in the import directory.')
        text=self._read(path)
        if not text.strip(): raise ToolError('Document has no extractable text; OCR is not configured.','insufficient')
        source={'id':'file-'+hashlib.sha256(name.encode()).hexdigest()[:12],'title':path.name,'url':'',
                'text':text[:40000],'inspected':True,'retrieved_at':'Local file supplied by user','truncated':len(text)>40000}
        return Result('Document reopened and text extracted.',True,{'sources':[source]},[{'file':path.name,'characters':len(text)}])

    def export(self,state,args):
        content=state.get('content')
        if not content: raise ToolError('Compose verified source-linked content before export.','insufficient')
        fmt=args.get('format','md').lower()
        if fmt not in ('md','txt','json','csv','xlsx','docx','pdf'): raise ToolError('Unsupported export format.')
        name=args.get('name','report')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',name): raise ToolError('Use a simple filename without directories or extension.')
        digest=hashlib.sha256(content['markdown'].encode()).hexdigest()[:10]
        target=self.task_dir(state['id'])/f'{name}-{digest}.{fmt}'
        temporary=target.with_name('pending-'+target.name)
        text=content['markdown'];rows=content['rows']
        try:
            if fmt in ('md','txt'): temporary.write_text(text,encoding='utf-8')
            elif fmt=='json': temporary.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
            elif fmt=='csv':
                with temporary.open('w',encoding='utf-8-sig',newline='') as out:
                    writer=csv.DictWriter(out,fieldnames=['finding','source','evidence']);writer.writeheader()
                    writer.writerows({k:self.safe_cell(v) for k,v in row.items()} for row in rows)
            elif fmt=='xlsx':
                from openpyxl import Workbook
                from openpyxl.styles import Font, PatternFill, Alignment
                workbook=Workbook();sheet=workbook.active;sheet.title='Findings'
                sheet.append(['Finding','Source','Evidence'])
                for row in rows: sheet.append([self.safe_cell(row[k]) for k in ('finding','source','evidence')])
                sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
                for cell in sheet[1]: cell.font=Font(bold=True,color='FFFFFF');cell.fill=PatternFill('solid',fgColor='263445')
                for column,width in [('A',70),('B',45),('C',70)]: sheet.column_dimensions[column].width=width
                for row in sheet:
                    for cell in row: cell.alignment=Alignment(wrap_text=True,vertical='top')
                workbook.save(temporary);workbook.close()
            elif fmt=='docx':
                from docx import Document
                from docx.shared import Pt
                document=Document();document.styles['Normal'].font.name='Calibri';document.styles['Normal'].font.size=Pt(11)
                for kind,value in blocks(text):
                    if kind=='table':
                        table=document.add_table(rows=0,cols=len(value[0]));table.style='Light Shading Accent 1'
                        for row in value:
                            for cell,entry in zip(table.add_row().cells,row): cell.text=entry
                    else:
                        style={'title':'Title','heading':'Heading 1','bullet':'List Bullet','paragraph':'Normal'}[kind]
                        document.add_paragraph(value,style=style)
                document.save(temporary)
            else:
                from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
                from reportlab.lib.styles import getSampleStyleSheet
                from reportlab.pdfbase import pdfmetrics
                from reportlab.pdfbase.ttfonts import TTFont
                font=os.environ.get('AGENT_PDF_FONT',r'C:\Windows\Fonts\arial.ttf')
                if not Path(font).is_file(): raise ToolError('Configure AGENT_PDF_FONT with a Unicode TrueType font.','unavailable')
                pdfmetrics.registerFont(TTFont('AgentBody',font))
                face=pdfmetrics.getFont('AgentBody').face
                if any(ord(char)>127 and ord(char) not in face.charToGlyph for char in text):
                    raise ToolError('PDF font lacks required characters. Configure a suitable font or export DOCX.','unavailable')
                styles=getSampleStyleSheet()
                for style in styles.byName.values(): style.fontName='AgentBody'
                story=[]
                for kind,value in blocks(text):
                    if kind=='table':
                        table=LongTable([[Paragraph(escape(cell),styles['BodyText']) for cell in row] for row in value],
                                        colWidths=[166]*len(value[0]),repeatRows=1,splitInRow=1)
                        table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),'#e9edf2'),('VALIGN',(0,0),(-1,-1),'TOP'),
                                                  ('LINEBELOW',(0,0),(-1,0),1,'#263445'),('BOTTOMPADDING',(0,0),(-1,-1),8)]))
                        story.extend([table,Spacer(1,10)])
                    else:
                        style=styles['Title'] if kind=='title' else styles['Heading2'] if kind=='heading' else styles['BodyText']
                        story.extend([Paragraph(escape(('- ' if kind=='bullet' else '')+value),style),Spacer(1,7)])
                SimpleDocTemplate(str(temporary),title=state['objective'][:100],leftMargin=48,rightMargin=48,topMargin=48,bottomMargin=48).build(story)
            extracted=self._read(temporary)
            if not extracted.strip(): raise ToolError('Generated output failed its reopen check.')
            if temporary.stat().st_size>MAX_FILE: raise ToolError('Generated artifact exceeds delivery limits.')
            temporary.replace(target)
        except ImportError as exc:
            raise ToolError(f'Install the optional dependency for {fmt} export.','unavailable') from exc
        finally:
            temporary.unlink(missing_ok=True)
        artifact={'name':target.name,'format':fmt,'size':target.stat().st_size,'sha256':hashlib.sha256(target.read_bytes()).hexdigest()}
        return Result(f'Created and reopened {target.name}.',True,{'artifacts':[artifact]},[artifact])

    @staticmethod
    def safe_cell(value):
        value=str(value)
        return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value
