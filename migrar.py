"""Instalación inicial. Ejecutar con el servidor detenido."""
import socket
import sqlite3
from contextlib import closing
from datetime import datetime
import datos as d
import servidor


def copy_legacy(db, path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as source:
        source.execute('BEGIN')
        d.check(source.execute('PRAGMA integrity_check').fetchone()==('ok',),'Revisa la base de origen.')
        records = source.execute('SELECT modulo,clave,version,datos FROM registros ORDER BY rowid').fetchall()
        history = source.execute('SELECT fecha,equipo,accion,modulo,clave,anterior,nuevo FROM historial ORDER BY rowid').fetchall()
    with db:
        d.lock_changes(db)
        d.check(not db.execute('SELECT 1 FROM dbo.registros UNION ALL SELECT 1 FROM dbo.historial').fetchone(),
                'La base SQL Server ya tiene datos. Migración cancelada.')
        for record in records:
            db.execute('INSERT INTO dbo.registros(modulo,clave,version,datos) VALUES(?,?,?,?)', record)
        for item in history:
            db.execute('INSERT INTO dbo.historial(fecha,equipo,accion,modulo,clave,anterior,nuevo) VALUES(?,?,?,?,?,?,?)',
                       datetime.fromisoformat(item[0]), *item[1:])
        actual = db.execute('SELECT modulo,clave,version,datos FROM dbo.registros ORDER BY orden')
        d.check(records==[tuple(row) for row in actual],'La copia de registros difiere del origen.')
        audit = db.execute('SELECT fecha,equipo,accion,modulo,clave,anterior,nuevo FROM dbo.historial ORDER BY orden')
        d.check(history==[(r[0].isoformat(' '),*r[1:]) for r in audit],'El historial difiere del origen.')
        d.snapshot(db)
        print(f'Verificados {len(records)} registros y {len(history)} eventos.')


if __name__=='__main__':
    with socket.socket() as guard:
        guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        guard.bind(('0.0.0.0',servidor.PORT))
        legacy=d.ROOT/'datos'/'ferreteria.db'
        excel=d.ROOT.parent/'Sistema Empresarial.xlsm'
        d.check(legacy.is_file() or excel.is_file(),'Falta la base original o el libro de origen.')
        d.create_database()
        with closing(d.connect()) as db:
            d.init(db)
            if legacy.is_file():
                copy_legacy(db,legacy)
            else:
                d.migrate(db,excel)
        print('Respaldo SQL verificado:',servidor.backup())
