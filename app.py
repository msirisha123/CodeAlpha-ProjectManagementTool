import os, sqlite3, secrets
from flask import Flask, render_template, request, session, redirect, url_for, abort, g, flash
from werkzeug.security import generate_password_hash, check_password_hash
from flask_socketio import SocketIO, join_room
app=Flask(__name__)
keyfile=os.path.join(app.root_path,'.secret')
if not os.path.exists(keyfile):
    with open(keyfile,'w') as f: f.write(secrets.token_hex(32))
app.secret_key=os.environ.get('SECRET_KEY') or open(keyfile).read()
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax')
socketio=SocketIO(app,async_mode='threading')
def db():
    if 'db' not in g:
        g.db=sqlite3.connect(os.path.join(app.root_path,'taskflow.db')); g.db.row_factory=sqlite3.Row; g.db.execute('PRAGMA foreign_keys=ON')
    return g.db
@app.teardown_appcontext
def close(e):
    if 'db' in g: g.db.close()
def rows(q,a=()): return db().execute(q,a).fetchall()
def one(q,a=()): return db().execute(q,a).fetchone()
def run(q,a=()):
    c=db().execute(q,a); db().commit(); return c.lastrowid
with app.app_context():
    db().executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT UNIQUE COLLATE NOCASE,password TEXT);
    CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY,title TEXT,description TEXT,owner INTEGER REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS members(project INTEGER REFERENCES projects(id),user INTEGER REFERENCES users(id),PRIMARY KEY(project,user));
    CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,project INTEGER REFERENCES projects(id),title TEXT,description TEXT,assignee INTEGER REFERENCES users(id),status TEXT,priority TEXT,due TEXT);
    CREATE TABLE IF NOT EXISTS comments(id INTEGER PRIMARY KEY,task INTEGER REFERENCES tasks(id) ON DELETE CASCADE,user INTEGER REFERENCES users(id),body TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS notices(id INTEGER PRIMARY KEY,user INTEGER REFERENCES users(id),body TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);''')
@app.before_request
def guard():
    if 'csrf' not in session: session['csrf']=secrets.token_hex(24)
    if request.method=='POST' and not secrets.compare_digest(request.form.get('csrf',''),session['csrf']): abort(400)
    if request.endpoint not in ('auth','static') and not session.get('uid'): return redirect(url_for('auth'))
def member(p):
    if not one('SELECT 1 FROM members WHERE project=? AND user=?',(p,session.get('uid'))): abort(403)
def notify(p,msg):
    for m in rows('SELECT user FROM members WHERE project=? AND user!=?',(p,session['uid'])):
        run('INSERT INTO notices(user,body) VALUES (?,?)',(m['user'],msg)); socketio.emit('changed',{'message':msg},to='user'+str(m['user']))
    socketio.emit('changed',{'message':msg},to='project'+str(p))
@app.route('/auth',methods=['GET','POST'])
def auth():
    if request.method=='POST':
        n=request.form['name'].strip(); pw=request.form['password']
        if request.form.get('mode')=='register':
            if not n or len(n)>60 or len(pw)<8: flash('Use a username and at least 8 password characters.')
            else:
                try: run('INSERT INTO users(name,password) VALUES (?,?)',(n,generate_password_hash(pw))); flash('Account created. Please sign in.')
                except sqlite3.IntegrityError: flash('Username already exists.')
        else:
            u=one('SELECT * FROM users WHERE name=?',(n,))
            if u and check_password_hash(u['password'],pw):
                session.clear(); session['uid']=u['id']; session['name']=u['name']; return redirect('/')
            flash('Invalid username or password.')
    return render_template('auth.html')
@app.post('/logout')
def logout(): session.clear(); return redirect('/auth')
@app.route('/')
def home():
    return render_template('home.html',projects=rows('SELECT p.* FROM projects p JOIN members m ON p.id=m.project WHERE m.user=?',(session['uid'],)),notices=rows('SELECT * FROM notices WHERE user=? ORDER BY id DESC LIMIT 20',(session['uid'],)))
@app.post('/project')
def create():
    title=request.form['title'].strip()
    if not title: abort(400)
    p=run('INSERT INTO projects(title,description,owner) VALUES (?,?,?)',(title,request.form['description'],session['uid'])); run('INSERT INTO members VALUES (?,?)',(p,session['uid'])); return redirect(url_for('board',p=p))
@app.route('/project/<int:p>')
def board(p):
    member(p); tasks=rows('SELECT t.*,u.name assignee_name FROM tasks t LEFT JOIN users u ON t.assignee=u.id WHERE project=? ORDER BY t.id DESC',(p,)); comments={t['id']:rows('SELECT c.*,u.name FROM comments c JOIN users u ON c.user=u.id WHERE task=? ORDER BY c.id',(t['id'],)) for t in tasks}
    return render_template('board.html',project=one('SELECT * FROM projects WHERE id=?',(p,)),tasks=tasks,comments=comments,members=rows('SELECT u.id,u.name FROM users u JOIN members m ON u.id=m.user WHERE m.project=?',(p,)))
@app.post('/project/<int:p>/member')
def add_member(p):
    member(p)
    if one('SELECT owner FROM projects WHERE id=?',(p,))['owner']!=session['uid']: abort(403)
    u=one('SELECT id FROM users WHERE name=?',(request.form['name'].strip(),))
    if u: run('INSERT OR IGNORE INTO members VALUES (?,?)',(p,u['id'])); notify(p,'Team membership updated')
    else: flash('User not found. Ask them to register first.')
    return redirect(url_for('board',p=p))
@app.post('/project/<int:p>/task')
def task(p):
    member(p); f=request.form; a=f.get('assignee') or None
    if a and not one('SELECT 1 FROM members WHERE project=? AND user=?',(p,a)): abort(400)
    if f['status'] not in ('To Do','In Progress','Completed') or f['priority'] not in ('Low','Medium','High') or not f['title'].strip(): abort(400)
    vals=(f['title'],f['description'],a,f['status'],f['priority'],f['due'])
    if f.get('id'): run('UPDATE tasks SET title=?,description=?,assignee=?,status=?,priority=?,due=? WHERE id=? AND project=?',vals+(f['id'],p))
    else: run('INSERT INTO tasks(title,description,assignee,status,priority,due,project) VALUES (?,?,?,?,?,?,?)',vals+(p,))
    notify(p,'Task updated: '+f['title']); return redirect(url_for('board',p=p))
@app.post('/task/<int:t>/<action>')
def task_action(t,action):
    item=one('SELECT * FROM tasks WHERE id=?',(t,))
    if not item: abort(404)
    p=item['project']; member(p)
    if action=='delete': run('DELETE FROM tasks WHERE id=?',(t,))
    elif action=='comment' and request.form['body'].strip(): run('INSERT INTO comments(task,user,body) VALUES (?,?,?)',(t,session['uid'],request.form['body'].strip()))
    else: abort(400)
    notify(p,'Task '+action+': '+item['title']); return redirect(url_for('board',p=p))
@socketio.on('connect')
def connect():
    if not session.get('uid'): return False
    join_room('user'+str(session['uid']))
    for m in rows('SELECT project FROM members WHERE user=?',(session['uid'],)): join_room('project'+str(m['project']))
if __name__=='__main__': socketio.run(app,host='127.0.0.1',port=5000,allow_unsafe_werkzeug=True)
