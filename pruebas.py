"""Pruebas aisladas de la base, las operaciones simultáneas y los informes."""
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO

import openpyxl
import datos as d
import servidor


def save(group, key, version=0, delete=False, **fields):
    with closing(d.connect()) as db:
        d.change(db,{'grupo':group,'datos':dict(fields,id=key),'version':version,'eliminar':delete},'prueba')


def race(group, **fields):
    def attempt(key):
        try:
            save(group,key,**fields)
            return True
        except ValueError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(attempt,['primero','segundo']))==1


def test():
    with closing(d.connect()) as db:
        d.init(db)
        save('productos','001',producto='Tornillo',unidad='Unidad',minimo='3')
        save('inventario','entrada',sku='001',tipo='Entrada',cantidad=10,costo=2,fecha='2026-10-01')
        race('inventario',sku='001',tipo='Salida',cantidad=7,costo=2,fecha='2026-10-02')
        assert d.snapshot(db)['productos'][0]['existencias']==3
        save('clientes','cli',cedula='0001',nombre='Cliente')
        save('clientes','cli',1,cedula='0001',nombre='Cliente editado')
        try:
            save('clientes','cli',1,cedula='0001',nombre='Edición antigua')
            raise AssertionError('Se permitió sobrescribir una edición.')
        except ValueError:
            pass
        doc=dict(documento='A01',fecha='2026-10-01',vence='2026-10-10',importe='100.20')
        save('cobrar','c',cliente='cli',**doc)
        save('pagar','p',proveedor='Proveedor',**doc)
        movement=dict(fecha='2026-10-03',medio='Efectivo',categoria='Prueba',concepto='Movimiento')
        race('caja',credito='c',cliente='cli',tipo='Ingreso',monto=75,**movement)
        save('caja','pago',deuda='p',tipo='Egreso',monto=30,**movement)
        state=d.snapshot(db)
        assert state['cobrar'][0]['saldo']==25.2 and state['pagar'][0]['saldo']==70.2
        save('caja','pago',1,True)
        assert d.snapshot(db)['pagar'][0]['saldo']==100.2
        for group,key,version in [('inventario','entrada',1),('cobrar','c',1),('clientes','cli',2)]:
            try:
                save(group,key,version,True)
                raise AssertionError('Se permitió borrar un registro vinculado.')
            except ValueError:
                pass
        book=openpyxl.load_workbook(BytesIO(servidor.export(state,{})[0]))
        assert len(book.sheetnames)==6 and book['Productos']['A2'].value=='001'
        assert book['Cuentas por cobrar']['H2'].value==25.2
        csv=servidor.export(state,{'grupo':['caja'],'csv':['1'],'hasta':['2026-09-30']})[0]
        assert len(csv.splitlines())==1
        db.commit()
        assert servidor.backup().suffix=='.bak'
        print('OK: simultaneidad, saldos, edición, eliminación, Excel, CSV y respaldo verificado.')


if __name__=='__main__':
    d.pyodbc.pooling=False
    d.DB='FerreteriaTest'+uuid4().hex[:12]
    if not d.create_database():
        raise RuntimeError('El destino de prueba ya existe.')
    try:
        test()
    finally:
        with closing(d.connect('master',autocommit=True)) as master:
            master.execute(f'DROP DATABASE [{d.DB}]')
