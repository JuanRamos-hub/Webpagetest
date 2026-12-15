"""Aplicación web detrás de un proxy HTTPS. Ejecutar con Waitress."""
import os
import secrets
import threading
import time
from contextlib import closing
from datetime import date, timedelta
from functools import wraps
from urllib.parse import urlsplit

from flask import Flask, jsonify, request, session, send_file, Response
from werkzeug.security import check_password_hash, generate_password_hash
import datos as d
from servidor import export

attempts = {}
mutex = threading.Lock()
DUMMY = generate_password_hash(secrets.token_urlsafe(32))


def init_users():
    with closing(d.connect()) as db, db:
        db.execute("""
            IF OBJECT_ID('dbo.usuarios','U') IS NULL
            CREATE TABLE dbo.usuarios(
                nombre nvarchar(100) NOT NULL PRIMARY KEY,
                hash_password nvarchar(500) NOT NULL,
                rol nvarchar(20) NOT NULL CHECK(rol IN ('admin','operador','lectura')),
                activo bit NOT NULL DEFAULT 1,
                revision int NOT NULL DEFAULT 1)
        """)


def set_user(name, password, role):
    d.check(name and len(name)<=100 and role in ('admin','operador','lectura'), 'Usuario o rol inválido.')
    d.check(len(password)>=12, 'Usa una contraseña de al menos 12 caracteres.')
    hashed = generate_password_hash(password)
    with closing(d.connect()) as db, db:
        existing=db.execute('SELECT nombre FROM dbo.usuarios WITH (UPDLOCK,HOLDLOCK) WHERE nombre=?',name).fetchone()
        if existing:
            db.execute('UPDATE dbo.usuarios SET hash_password=?, rol=?, activo=1, revision=revision+1 WHERE nombre=?',
                       hashed,role,name)
        else:
            db.execute('INSERT INTO dbo.usuarios(nombre,hash_password,rol) VALUES(?,?,?)',name,hashed,role)


def user_record(name):
    with closing(d.connect()) as db:
        return db.execute('SELECT nombre,hash_password,rol,activo,revision FROM dbo.usuarios WHERE nombre=?',name).fetchone()


def create_app(origin=None, secret=None, secure=True):
    origin=(origin or os.environ.get('FERRETERIA_ORIGIN','')).rstrip('/')
    secret=secret or os.environ.get('FERRETERIA_SECRET','')
    parsed=urlsplit(origin)
    if not parsed.hostname or parsed.path or parsed.query or parsed.fragment or (secure and parsed.scheme!='https'):
        raise RuntimeError('Configura FERRETERIA_ORIGIN con el origen HTTPS público.')
    if len(secret)<32:
        raise RuntimeError('Configura FERRETERIA_SECRET con al menos 32 caracteres aleatorios.')
    app=Flask(__name__,static_folder=None)
    app.config.update(SECRET_KEY=secret, SESSION_COOKIE_SECURE=secure,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_NAME='__Host-ferreteria' if secure else 'ferreteria-test',
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
                      SESSION_REFRESH_EACH_REQUEST=False, MAX_CONTENT_LENGTH=32000,
                      TRUSTED_HOSTS=[parsed.hostname] + [
                          host.strip() for host in os.getenv('FERRETERIA_PROXY_HOSTS','').split(',')
                          if host.strip()
                      ])

    @app.before_request
    def authorize():
        if request.method=='POST':
            if request.headers.get('Origin')!=origin or request.headers.get('X-Ferreteria')!='1':
                return jsonify(error='Origen no autorizado.'),403
            token=session.get('csrf','')
            if not token or not secrets.compare_digest(token,request.headers.get('X-CSRF-Token','')):
                return jsonify(error='Sesión vencida. Recarga la página.'),403
        if request.endpoint in ('asset','config','login'):
            return
        if request.endpoint is None:
            return jsonify(error='Ruta desconocida.'),404
        user=user_record(session['user']) if session.get('user') else None
        if not user or not user[3] or user[4]!=session.get('revision'):
            session.pop('user',None)
            return jsonify(error='Inicia sesión.'),401
        if request.method=='POST' and user[2]=='lectura' and request.endpoint=='save':
            return jsonify(error='Tu cuenta es de solo lectura.'),403

    @app.after_request
    def headers(response):
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['X-Frame-Options']='DENY'
        response.headers['Referrer-Policy']='same-origin'
        response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        if secure:
            response.headers['Strict-Transport-Security']='max-age=31536000'
        return response

    @app.get('/',defaults={'name':'index.html'},endpoint='asset')
    @app.get('/<name>',endpoint='asset')
    def asset(name):
        if name not in ('index.html','app.js','estilo.css'):
            return jsonify(error='Ruta desconocida.'),404
        return send_file(d.ROOT/name)

    @app.get('/config')
    def config():
        if 'csrf' not in session:
            session['csrf']=secrets.token_urlsafe(32)
        return jsonify(web=True,csrf=session['csrf'])

    @app.post('/entrar')
    def login():
        host=request.remote_addr or 'unknown'
        now=time.monotonic()
        with mutex:
            for key in list(attempts):
                if now-attempts[key]>=60:
                    del attempts[key]
            recent=[t for t in attempts.get(host,[]) if now-t<60]
            if len(recent)>=8 or len(attempts)>=10000:
                return jsonify(error='Espera un minuto antes de intentar de nuevo.'),429
            attempts[host]=recent+[now]
            # Conservar solo la marca más reciente para el límite global.
        payload=request.get_json(silent=True) or {}
        name=str(payload.get('usuario',''))[:100].strip()
        password=str(payload.get('clave',''))[:1024]
        user=user_record(name) if name else None
        valid=check_password_hash(user[1] if user else DUMMY,password)
        if not valid or not user or not user[3]:
            return jsonify(error='Usuario o contraseña incorrectos.'),401
        session.clear()
        session.permanent=True
        session['user']=user[0]
        session['revision']=user[4]
        session['csrf']=secrets.token_urlsafe(32)
        with mutex:
            attempts.pop(host,None)
        return jsonify(ok=True,csrf=session['csrf'])

    @app.post('/salir')
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get('/estado')
    def state():
        with closing(d.connect()) as db:
            return jsonify(datos=d.snapshot(db),servidor=False,hoy=date.today().isoformat(),
                           rol=user_record(session['user'])[2])

    @app.post('/guardar')
    def save():
        payload=request.get_json()
        if payload.get('eliminar') and user_record(session['user'])[2]!='admin':
            return jsonify(error='Solo un administrador puede eliminar registros.'),403
        with closing(d.connect()) as db:
            d.change(db,payload,'Web: '+session['user'])
        return jsonify(ok=True)

    @app.get('/exportar')
    def download():
        from werkzeug.datastructures import MultiDict
        with closing(d.connect()) as db:
            body,ext=export(d.snapshot(db),request.args.to_dict(flat=False))
        return Response(body,mimetype='application/octet-stream',
                        headers={'Content-Disposition':'attachment; filename=Ferreteria.'+ext})

    @app.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)),400

    @app.errorhandler(d.pyodbc.Error)
    def database_error(exc):
        app.logger.error('Error de SQL Server: %s',type(exc).__name__)
        return jsonify(error='No se pudo completar la operación en SQL Server.'),503

    return app


if __name__=='__main__':
    import argparse
    from waitress import serve
    from getpass import getpass
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['usuario','servir'])
    parser.add_argument('--nombre')
    parser.add_argument('--rol',choices=['admin','operador','lectura'],default='operador')
    args=parser.parse_args()
    os.environ['FERRETERIA_WEB']='1'
    if args.action=='usuario':
        init_users()
        password=getpass('Contraseña nueva: ')
        d.check(password==getpass('Repite la contraseña: '),'Las contraseñas no coinciden.')
        set_user(args.nombre or '',password,args.rol)
        print('Usuario guardado.')
    else:
        app=create_app()
        with closing(d.connect()) as db:
            d.snapshot(db)
        serve(app,host='127.0.0.1',port=8080,threads=8,
              trusted_proxy='127.0.0.1',trusted_proxy_headers='x-forwarded-for x-forwarded-proto')
