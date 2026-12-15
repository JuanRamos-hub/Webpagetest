import json
import pyodbc
import os
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
INSTANCE = os.environ.get('FERRETERIA_SQLSERVER', r'.\SQLEXPRESS')
DB = 'Ferreteria'
# El orden coincide con las tablas del libro original. Los saldos se recalculan.
TABLES = {
    'clientes': ('TClientes', 'id cedula nombre direccion ciudad telefono correo'),
    'productos': ('TProd', 'id producto unidad minimo existencias estado'),
    'inventario': ('TKardex', 'id fecha sku tipo cantidad costo referencia nota'),
    'cobrar': ('TCred', 'id cliente documento fecha vence importe abonado saldo estado nota'),
    'pagar': ('TPagar', 'id proveedor documento fecha vence importe abonado saldo estado nota'),
    'caja': ('TMov', 'id fecha tipo concepto categoria medio monto cliente credito referencia deuda')
}
REQUIRED = {
    'clientes': 'cedula nombre', 'productos': 'producto unidad minimo',
    'inventario': 'fecha sku tipo cantidad costo', 'cobrar': 'cliente documento fecha vence importe',
    'pagar': 'proveedor documento fecha vence importe', 'caja': 'fecha tipo concepto categoria medio monto'
}
MONEY = {'importe', 'costo', 'monto', 'saldo', 'abonado'}


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def connect(database=None, *, autocommit=False):
    driver = next((x for x in ('ODBC Driver 18 for SQL Server','ODBC Driver 17 for SQL Server')
                   if x in pyodbc.drivers()), None)
    check(driver, 'Instala Microsoft ODBC Driver 17 o 18 para SQL Server.')
    return pyodbc.connect(
        f'DRIVER={{{driver}}};SERVER={INSTANCE};DATABASE={database or DB};'
        'Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes;APP=Ferreteria;',
        timeout=8, autocommit=autocommit)


def create_database():
    from contextlib import closing
    check(re.fullmatch(r'Ferreteria(?:Test[a-f0-9]{12})?', DB), 'Nombre de base inválido.')
    with closing(connect('master',autocommit=True)) as master:
        if master.execute('SELECT DB_ID(?)', DB).fetchone()[0] is None:
            master.execute(f'CREATE DATABASE [{DB}]')
            return True
    return False


def init(db):
    with db:
        db.execute("""
        IF OBJECT_ID('dbo.registros','U') IS NULL
        CREATE TABLE dbo.registros(
            orden bigint IDENTITY PRIMARY KEY,
            modulo nvarchar(25) NOT NULL,
            clave nvarchar(500) COLLATE Latin1_General_100_BIN2 NOT NULL,
            version int NOT NULL,
            datos nvarchar(max) NOT NULL CHECK(ISJSON(datos)=1),
            UNIQUE NONCLUSTERED(modulo,clave));
        IF OBJECT_ID('dbo.historial','U') IS NULL
        CREATE TABLE dbo.historial(
            orden bigint IDENTITY PRIMARY KEY,
            fecha datetime2 NOT NULL DEFAULT SYSUTCDATETIME(),
            equipo nvarchar(100), accion nvarchar(100), modulo nvarchar(25),
            clave nvarchar(500), anterior nvarchar(max), nuevo nvarchar(max));
        """)


def lock_changes(db):
    # Las validaciones de saldos e inventario abarcan varias filas y módulos.
    db.execute('SELECT TOP (1) orden FROM dbo.registros WITH (TABLOCKX,HOLDLOCK)').fetchall()


def clean(group, raw):
    fields = TABLES[group][1].split()
    row = {}
    for field in fields:
        if field in ('estado','saldo','abonado','existencias'):
            continue
        value = raw.get(field)
        text = '' if value is None else str(value).strip()
        check(len(text) <= 500, 'Texto demasiado largo en ' + field)
        if field in REQUIRED[group].split() or field == 'id':
            check(text, 'Falta el campo ' + field)
        if field in ('fecha','vence'):
            if isinstance(value, datetime):
                value = value.date()
            try:
                text = date.fromisoformat(str(value)).isoformat()
            except ValueError:
                raise ValueError('Revisa la fecha.')
        if field in MONEY or field in ('cantidad','minimo'):
            try:
                number = Decimal(text)
                scale = 100 if field in MONEY else 1000
                check(number.is_finite() and 0 <= number <= 999999999 and
                      number*scale == int(number*scale), 'Revisa la precisión de ' + field)
                check(number > 0 or field in ('minimo','costo'), 'El importe o cantidad debe ser positivo.')
                text = int(number*scale)
            except InvalidOperation:
                raise ValueError('Número inválido en ' + field)
        row[field] = text
    if group == 'clientes' and row['correo']:
        check('@' in row['correo'] and '.' in row['correo'].split('@')[-1], 'Revisa el correo.')
    return row


def read(db):
    data = {group:{} for group in TABLES}
    for group, key, version, payload in db.execute('SELECT modulo,clave,version,datos FROM dbo.registros WITH (TABLOCK) ORDER BY orden'):
        data[group][key] = dict(json.loads(payload), version=version)
    return data


def calculate(data):
    unique = set()
    def distinct(*parts):
        key = tuple(s.casefold() for s in parts)
        check(key not in unique, 'Ya existe ese documento o código.')
        unique.add(key)

    for client in data['clientes'].values():
        distinct('cliente', client['cedula'])
    for product in data['productos'].values():
        distinct('producto', product['id'])
        product['existencias'] = 0
    changes = defaultdict(int)
    for move in data['inventario'].values():
        check(move['sku'] in data['productos'], 'Producto inexistente o vinculado a movimientos.')
        check(move['tipo'] in ('Entrada','Salida'), 'Indica entrada o salida.')
        changes[move['fecha'],move['sku']] += move['cantidad'] * (1 if move['tipo']=='Entrada' else -1)
    for (day, sku), amount in sorted(changes.items()):
        product = data['productos'][sku]
        product['existencias'] += amount
        check(product['existencias'] >= 0, f'Existencias insuficientes para {sku} al {day}.')
    for product in data['productos'].values():
        product['estado'] = 'Reponer' if product['existencias'] <= product['minimo'] else 'Disponible'
    accounts = list(data['cobrar'].values()) + list(data['pagar'].values())
    for account in accounts:
        if 'cliente' in account:
            check(account['cliente'] in data['clientes'], 'Cliente inexistente o con créditos vinculados.')
        distinct('documento',account.get('proveedor',''),account['documento'])
        check(account['vence'] >= account['fecha'], 'Vencimiento anterior a la emisión.')
        account['abonado'] = 0
    for move in data['caja'].values():
        check(move['tipo'] in ('Ingreso','Egreso'), 'Tipo de caja inválido.')
        check(not (move['credito'] and move['deuda']), 'Movimiento con dos cuentas.')
        check(not move['cliente'] or move['cliente'] in data['clientes'], 'Cliente inexistente o con movimientos.')
        for link, group, direction in [('credito','cobrar','Ingreso'), ('deuda','pagar','Egreso')]:
            if not move[link]:
                continue
            account = data[group].get(move[link])
            check(account, 'Cuenta inexistente o con pagos vinculados.')
            check(move['tipo']==direction and move['fecha'] >= account['fecha'], 'Revisa el tipo y la fecha del pago.')
            check(move['cliente']==account.get('cliente',''), 'El cliente del cobro debe coincidir con el crédito.')
            account['abonado'] += move['monto']
    for account in accounts:
        balance = account['importe'] - account['abonado']
        check(balance >= 0, 'El pago supera el saldo disponible.')
        account['saldo'] = balance
        account['estado'] = 'Pagado' if not balance else ('Vencido' if account['vence'] < date.today().isoformat() else 'Pendiente')
    return data


def display(row):
    result = row.copy()
    for key in row:
        if key in MONEY:
            result[key] = row[key]/100
        if key in ('minimo','cantidad','existencias'):
            result[key] = row[key]/1000
    return result


def snapshot(db):
    return {k:[display(r) for r in v.values()] for k,v in calculate(read(db)).items()}


def change(db, request, host):
    group = request['grupo']
    check(group in TABLES, 'Módulo desconocido.')
    raw = request['datos']
    key = raw.get('id','').strip() or ('' if group=='productos' else uuid4().hex[:14])
    with db:
        lock_changes(db)
        previous = db.execute('SELECT version,datos FROM dbo.registros WHERE modulo=? AND clave=?',(group,key)).fetchone()
        check((previous[0] if previous else 0)==request['version'], 'El registro cambió en otra PC o ya existe. Actualiza y vuelve a abrirlo.')
        payload = None
        if request.get('eliminar'):
            check(previous, 'Registro inexistente.')
            db.execute('DELETE FROM dbo.registros WHERE modulo=? AND clave=?',(group,key))
        else:
            row = clean(group,dict(raw,id=key))
            if previous:
                old = json.loads(previous[1])
                if group in ('cobrar','pagar'):
                    who = 'cliente' if group=='cobrar' else 'proveedor'
                    link = 'credito' if group=='cobrar' else 'deuda'
                    if old[who]!=row[who]:
                        check(not any(m[link]==key for m in read(db)['caja'].values()),'La cuenta ya tiene pagos.')
                if group=='caja':
                    check(all(old[k]==row[k] for k in ('credito','deuda')), 'Conserva la cuenta del movimiento.')
            payload = json.dumps(row,ensure_ascii=False)
            if previous:
                db.execute('UPDATE dbo.registros SET version=version+1, datos=? WHERE modulo=? AND clave=?',
                           (payload,group,key))
            else:
                db.execute('INSERT INTO dbo.registros(modulo,clave,version,datos) VALUES(?,?,1,?)',
                           (group,key,payload))
        calculate(read(db))
        action = 'Eliminar' if not payload else ('Editar' if previous else 'Crear')
        db.execute('INSERT INTO dbo.historial(equipo,accion,modulo,clave,anterior,nuevo) VALUES(?,?,?,?,?,?)',
                   (host,action,group,key,previous[1] if previous else None,payload))


def migrate(db, path):
    import openpyxl
    from io import BytesIO
    book = openpyxl.load_workbook(BytesIO(path.read_bytes()),data_only=True)
    tables = {t.name:s[t.ref] for s in book for t in s.tables.values()}
    with db:
        lock_changes(db)
        check(not db.execute('SELECT 1 FROM dbo.registros UNION ALL SELECT 1 FROM dbo.historial').fetchone(), 'La base ya está en uso.')
        for group,(name,fields) in TABLES.items():
            for cells in tables[name][1:]:
                if cells[0].value in (None,''):
                    continue
                raw = dict(zip(fields.split(),[cell.value for cell in cells]))
                row = clean(group,raw)
                db.execute('INSERT INTO dbo.registros(modulo,clave,version,datos) VALUES(?,?,1,?)',(group,row['id'],json.dumps(row)))
        calculate(read(db))
        db.execute("INSERT INTO dbo.historial(equipo,accion) VALUES('Servidor','Importación Excel')")

