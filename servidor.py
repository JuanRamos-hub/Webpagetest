import csv
import io
import ipaddress
import json
import secrets
import socket
from pathlib import Path
import threading
import time
import webbrowser
from contextlib import closing
from datetime import datetime, date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

import datos as d

PORT = 8787
ACCESS = secrets.token_urlsafe(9)
SESSION = secrets.token_urlsafe(32)
ATTEMPTS = {}
LOCK = threading.Lock()
NETWORKS = [ipaddress.ip_network(n) for n in ('127.0.0.0/8','192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')]


def backup():
    name = d.DB + datetime.now().strftime('-%Y%m%d-%H%M%S-%f.bak')
    with closing(d.connect(autocommit=True)) as db:
        folder = db.execute("SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(4000))").fetchone()[0]
        path = Path(folder) / name
        for sql in [f'BACKUP DATABASE [{d.DB}] TO DISK=? WITH COPY_ONLY, CHECKSUM',
                    'RESTORE VERIFYONLY FROM DISK=? WITH CHECKSUM']:
            cursor = db.execute(sql, str(path))
            while cursor.nextset():
                pass
    return path


def export(data, params):
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    titles = {'clientes':'Clientes','productos':'Productos','inventario':'Inventario',
              'cobrar':'Cuentas por cobrar','pagar':'Cuentas por pagar','caja':'Caja'}
    book = openpyxl.Workbook()
    book.remove(book.active)
    group = params.get('grupo',[''])[0]
    start = params.get('desde',[''])[0]
    end = params.get('hasta',[''])[0]
    search = params.get('buscar',[''])[0].casefold()
    clients = {r['id']:r['nombre'] for r in data['clientes']}
    products = {r['id']:r['producto'] for r in data['productos']}
    stream = io.StringIO()
    writer = csv.writer(stream)
    for name, rows in data.items():
        if group and group != name:
            continue
        sheet = book.create_sheet(titles[name])
        fields = d.TABLES[name][1].split()
        headers = [f.capitalize() for f in fields]
        if name=='productos':
            headers[0]='SKU'
        sheet.append(headers)
        writer.writerow(headers)
        for row in rows:
            day = row.get('fecha','')
            if day and ((start and day < start) or (end and day > end)):
                continue
            terms = [str(v) for k,v in row.items() if k!='version']
            terms.extend([clients.get(row.get('cliente'),''), products.get(row.get('sku'),'')])
            if search not in ' '.join(terms).casefold():
                continue
            values = [row[f] for f in fields]
            writer.writerow(["'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v for v in values])
            sheet.append(values)
            for cell, field in zip(sheet[sheet.max_row],fields):
                if isinstance(cell.value,str):
                    cell.data_type='s'
                if field in d.MONEY:
                    cell.number_format='"RD$ " #,##0.00'
                if field in ('fecha','vence'):
                    cell.value=date.fromisoformat(cell.value)
                    cell.number_format='dd/mm/yyyy'
        for cell in sheet[1]:
            cell.font=Font(color='FFFFFF',bold=True)
            cell.fill=PatternFill('solid',fgColor='125946')
        sheet.freeze_panes='A2'
        sheet.auto_filter.ref=sheet.dimensions
        for i,col in enumerate(sheet.columns,1):
            sheet.column_dimensions[get_column_letter(i)].width=max(19,min(65,max(len(str(c.value)) for c in col)+5))
    if params.get('csv') and group in data:
        return stream.getvalue().encode('utf-8-sig'),'csv'
    d.check(book.sheetnames,'Tabla desconocida.')
    out=io.BytesIO()
    book.save(out)
    return out.getvalue(),'xlsx'


class Handler(BaseHTTPRequestHandler):
    def respond(self, code, body, mime='application/json', filename=None):
        if not isinstance(body,bytes):
            body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        if filename:
            self.send_header('Content-Disposition','attachment; filename="'+filename+'"')
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        url=urlsplit(self.path)
        host=self.client_address[0]
        local=ipaddress.ip_address(host).is_loopback
        requested=self.headers.get('Host','').split(':')[0].lower()
        allowed={self.connection.getsockname()[0]}
        if local:
            allowed.add('localhost')
        if requested not in allowed:
            return self.respond(403,{'error':'Utiliza la dirección IP del servidor.'})
        if self.command=='GET' and url.path in ('/','/app.js','/estilo.css'):
            name,mime={'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),
                       '/estilo.css':('estilo.css','text/css')}[url.path]
            return self.respond(200,(d.ROOT/name).read_bytes(),mime+'; charset=utf-8')
        if self.command=='POST':
            d.check(self.headers.get('X-Ferreteria')=='1','Solicitud no autorizada.')
            size=int(self.headers.get('Content-Length',0))
            d.check(0<size<=32000,'Solicitud inválida.')
            payload=json.loads(self.rfile.read(size))
            if url.path=='/entrar':
                with LOCK:
                    now=time.monotonic()
                    attempts=[t for t in ATTEMPTS.get(host,[]) if now-t<60]
                    d.check(len(attempts)<10,'Espera un minuto para volver a intentar.')
                    ATTEMPTS[host]=attempts+[now]
                    d.check(secrets.compare_digest(payload['clave'].encode(),ACCESS.encode()),'Clave incorrecta.')
                    ATTEMPTS.pop(host,None)
                return self.respond(200,{'token':SESSION})
        if not local and not secrets.compare_digest(self.headers.get('Authorization',''), 'Bearer '+SESSION):
            return self.respond(401,{'error':'Introduce la clave que aparece en la PC principal.'})
        with closing(d.connect()) as db:
            if self.command=='GET' and url.path=='/estado':
                return self.respond(200,dict(datos=d.snapshot(db),servidor=local,hoy=date.today().isoformat()))
            if self.command=='POST' and url.path=='/guardar':
                d.change(db,payload,host)
                return self.respond(200,{'ok':True})
            if self.command=='GET' and url.path=='/exportar':
                body,ext=export(d.snapshot(db),parse_qs(url.query))
                return self.respond(200,body,'application/octet-stream','Ferreteria.'+ext)
            if self.command=='POST' and url.path=='/respaldo' and local:
                return self.respond(200,{'archivo':str(backup())})
        self.respond(404,{'error':'Ruta desconocida.'})

    def do_GET(self):
        try:
            self.handle_request()
        except (ValueError,KeyError,TypeError,AttributeError) as e:
            self.respond(400,{'error':str(e)})
        except d.pyodbc.Error:
            self.respond(503,{'error':'Error de SQL Server. Actualiza los datos antes de reintentar.'})
        except Exception:
            self.log_error('Error interno en la operación')
            self.respond(500,{'error':'No se completó la operación. Revisa el servidor.'})

    do_POST=do_GET

    def log_request(self, code='-', size='-'):
        pass


class Server(ThreadingHTTPServer):
    def verify_request(self, request, client_address):
        return any(ipaddress.ip_address(client_address[0]) in network for network in NETWORKS)


if __name__=='__main__':
    with Server(('0.0.0.0',PORT),Handler) as server:
        with closing(d.connect()) as db:
            d.snapshot(db)
        print('Respaldo SQL Server verificado:', backup())
        print('Ferretería | Mantén esta ventana abierta. Ctrl+C para detener.')
        print('En las demás PC de la red local abre una de estas direcciones:')
        for ip in sorted(socket.gethostbyname_ex(socket.gethostname())[2]):
            if any(ipaddress.ip_address(ip) in net for net in NETWORKS[1:]):
                print(f'  http://{ip}:{PORT}')
        print('Clave temporal de red:',ACCESS,flush=True)
        webbrowser.open(f'http://127.0.0.1:{PORT}')
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass