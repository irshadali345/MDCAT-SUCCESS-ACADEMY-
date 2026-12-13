#!/usr/bin/env python3
"""MDCAT Success Academy backend: Python stdlib + SQLite. Run: python3 server.py"""
import sqlite3,json,os,secrets,hashlib,hmac,time,base64,re,random,datetime,mimetypes
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlparse,parse_qs
B=os.path.dirname(os.path.abspath(__file__));D=os.environ.get('DATA_DIR',B);DB=os.path.join(D,'mdcat.db');UP=os.path.join(D,'uploads');os.makedirs(UP,exist_ok=True)
PROXY=os.environ.get('TRUST_PROXY')=='1';HITS={}
W={'Biology':.34,'Chemistry':.27,'Physics':.27,'English':.09,'Logical Reasoning':.03}  # full-length mix (200 MCQs)
SYL={'Biology':'Acellular Life;Bioenergetics;Biological Molecules;Cell Structure and Function;Coordination and Control;Enzymes;Evolution;Inheritance;Life Processes;Prokaryotes;Reproduction;Support and Movement;Variation and Genetics;Biodiversity;Ecology',
'Chemistry':'Fundamental Concepts;Atomic Structure;Gases;Liquids and Solids;Chemical Bonding;Thermochemistry;Chemical Equilibrium;Solutions;Electrochemistry;Reaction Kinetics;Periodic Table and Periodicity;s and p Block Elements;Transition Elements;Hydrocarbons;Alkyl Halides;Alcohols, Phenols and Ethers;Aldehydes and Ketones;Carboxylic Acids;Macromolecules;Environmental Chemistry',
'Physics':'Measurements;Vectors and Equilibrium;Motion and Force;Work and Energy;Circular Motion;Fluid Dynamics;Oscillations;Waves;Physical Optics;Optical Instruments;Heat and Thermodynamics;Electrostatics;Current Electricity;Electromagnetism;Electromagnetic Induction;Alternating Current;Physics of Solids;Modern Physics;Nuclear Physics',
'English':'Vocabulary;Grammar;Sentence Structure;Punctuation;Comprehension;Sentence Completion',
'Logical Reasoning':'Critical Thinking;Letter and Symbol Series;Logical Deductions;Logical Problems;Course of Action;Cause and Effect'}
S='''create table if not exists users(id integer primary key,name text,email text unique,pw text,role text default 'student',created text);
create table if not exists sessions(token text primary key,user_id int,created real);
create table if not exists chapters(id integer primary key,subject text,name text,topics text default '');
create table if not exists lectures(id integer primary key,chapter_id int,title text,url text,notes text default '');
create table if not exists sheets(id integer primary key,chapter_id int,title text,filename text);
create table if not exists done(user_id int,lecture_id int,primary key(user_id,lecture_id));
create table if not exists downloads(user_id int,sheet_id int,primary key(user_id,sheet_id));
create table if not exists questions(id integer primary key,subject text,chapter_id int,text text,a text,b text,c text,d text,correct int,explanation text default '');
create table if not exists tests(id integer primary key,title text,kind text,subject text default '',chapter_id int default 0,count int default 20,minutes int default 30,day text default '');
create table if not exists attempts(id integer primary key,user_id int,test_id int,qids text,answers text default '{}',started real,deadline real,status text default 'open',score int default 0,total int default 0,pct real default 0,stats text default '{}',created text);
create table if not exists announcements(id integer primary key,title text,body text,created text);'''
RES={'chapters':['subject','name','topics'],'lectures':['chapter_id','title','url','notes'],'questions':['subject','chapter_id','text','a','b','c','d','correct','explanation'],
'tests':['title','kind','subject','chapter_id','count','minutes'],'announcements':['title','body'],'sheets':['chapter_id','title','filename']}
class Err(Exception):
    def __init__(s,code,msg):s.code,s.msg=code,msg
def db():
    c=sqlite3.connect(DB,timeout=15);c.row_factory=sqlite3.Row;c.execute('pragma journal_mode=wal');return c
def limited(ip,k,n,win):
    t=time.time();h=[x for x in HITS.get((ip,k),[]) if t-x<win];h.append(t);HITS[(ip,k)]=h;return len(h)>n
def hp(pw,salt=None):
    salt=salt or secrets.token_hex(8);return salt+'$'+hashlib.pbkdf2_hmac('sha256',pw.encode(),salt.encode(),200000).hex()
def now():return datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
def init():
    c=db();c.executescript(S)
    if not c.execute('select 1 from chapters').fetchone():
        for s,l in SYL.items():
            for n in l.split(';'):c.execute('insert into chapters(subject,name) values(?,?)',(s,n.strip()))
    if not c.execute("select 1 from users where role='admin'").fetchone():
        e=os.environ.get('ADMIN_EMAIL','admin@mdcat.local');pw=os.environ.get('ADMIN_PASSWORD')
        if os.environ.get('PRODUCTION')=='1' and (not pw or len(pw)<10):raise SystemExit('Set ADMIN_PASSWORD (10+ chars) before first production start')
        pw=pw or secrets.token_urlsafe(9)
        c.execute("insert into users(name,email,pw,role,created) values('Admin',?,?,'admin',?)",(e,hp(pw),now()))
        print(f'Admin account created for {e}' if os.environ.get('ADMIN_PASSWORD') else f'\n*** ADMIN CREATED  email: {e}  password: {pw} ***\n')
    c.commit();c.close()
L=lambda rs:[dict(r) for r in rs]
PQ=lambda r:{k:r[k] for k in('id','subject','chapter_id','text','a','b','c','d')}
def pick(c,t):
    n=t['count'] or 20
    if t['kind'] in('full','grand'):
        out=[]
        for s,w in W.items():
            ids=[r[0] for r in c.execute('select id from questions where subject=?',(s,))];out+=random.sample(ids,min(len(ids),round(n*w)))
    else:
        sql,a='select id from questions where 1=1',[]
        if t['chapter_id']:sql+=' and chapter_id=?';a.append(t['chapter_id'])
        elif t['subject']:sql+=' and subject=?';a.append(t['subject'])
        ids=[r[0] for r in c.execute(sql,a)];out=random.sample(ids,min(len(ids),n))
    random.shuffle(out);return out
def route(c,m,p,q,b,u):
    P=p.split('/');a=P[0];n=len(P)
    def need(adm=False):
        if not u:raise Err(401,'Please log in first')
        if adm and u['role']!='admin':raise Err(403,'Admin only')
    if p=='auth/register':
        nm,em,pw=b.get('name','').strip(),b.get('email','').strip().lower(),b.get('password','')
        if not nm or not re.match(r'[^@\s]+@[^@\s]+\.\w+$',em) or len(pw)<8:raise Err(400,'Enter a name, a valid email and a password of 8+ characters')
        if c.execute('select 1 from users where email=?',(em,)).fetchone():raise Err(400,'This email is already registered')
        c.execute("insert into users(name,email,pw,created) values(?,?,?,?)",(nm,em,hp(pw),now()));return login(c,em,pw)
    if p=='auth/login':return login(c,b.get('email','').strip().lower(),b.get('password',''))
    if p=='auth/logout':
        need();c.execute('delete from sessions where user_id=?',(u['id'],));return{}
    if p=='me':need();return{k:u[k] for k in('id','name','email','role')}
    if p=='stats':
        g=lambda t:c.execute(f'select count(*) from {t}').fetchone()[0]
        return{'lectures':g('lectures'),'questions':g('questions'),'tests':g('tests'),'students':c.execute("select count(*) from users where role='student'").fetchone()[0]}
    if p=='announcements' and m=='GET':return L(c.execute('select * from announcements order by id desc limit 30'))
    if p=='chapters':
        return L(c.execute('select ch.*,(select count(*) from lectures where chapter_id=ch.id) lc,(select count(*) from questions where chapter_id=ch.id) qc,(select count(*) from sheets where chapter_id=ch.id) sc from chapters ch order by id'))
    if a=='chapters' and n==2:
        ch=dict(c.execute('select * from chapters where id=?',(P[1],)).fetchone() or {})
        if not ch:raise Err(404,'Chapter not found')
        ls=L(c.execute('select * from lectures where chapter_id=?',(P[1],)))
        dn={r[0] for r in c.execute('select lecture_id from done where user_id=?',(u['id'] if u else 0,))}
        for l in ls:l['done']=l['id'] in dn
        return{'chapter':ch,'lectures':ls,'sheets':L(c.execute('select id,chapter_id,title from sheets where chapter_id=?',(P[1],)))}
    if a=='lectures' and n==3 and P[2]=='complete':
        need()
        if c.execute('select 1 from done where user_id=? and lecture_id=?',(u['id'],P[1])).fetchone():c.execute('delete from done where user_id=? and lecture_id=?',(u['id'],P[1]));return{'done':False}
        c.execute('insert into done values(?,?)',(u['id'],P[1]));return{'done':True}
    if a=='sheets' and n==3 and P[2]=='download':
        need();s=c.execute('select * from sheets where id=?',(P[1],)).fetchone()
        if not s:raise Err(404,'Not found')
        c.execute('insert or ignore into downloads values(?,?)',(u['id'],s['id']));return{'url':'/files/'+s['filename']}
    if p=='practice':
        need();sql,args='select * from questions where 1=1',[]
        if q.get('chapter'):sql+=' and chapter_id=?';args.append(q['chapter'])
        if q.get('subject'):sql+=' and subject=?';args.append(q['subject'])
        if q.get('q'):sql+=' and text like ?';args.append('%'+q['q']+'%')
        return[PQ(r) for r in c.execute(sql+' order by id limit 100',args)]
    if p=='practice/check':
        need();r=c.execute('select correct,explanation from questions where id=?',(b.get('qid'),)).fetchone()
        if not r:raise Err(404,'Question not found')
        return{'correct':r['correct'],'explanation':r['explanation'],'right':r['correct']==b.get('choice')}
    if p=='qotd':
        ids=[r[0] for r in c.execute('select id from questions order by id')]
        if not ids:return None
        r=c.execute('select * from questions where id=?',(ids[datetime.date.today().toordinal()%len(ids)],)).fetchone();return PQ(r)
    if p=='tests':
        need();today=str(datetime.date.today())
        if not c.execute("select 1 from tests where kind='daily' and day=?",(today,)).fetchone() and c.execute('select count(*) from questions').fetchone()[0]:
            c.execute("insert into tests(title,kind,count,minutes,day) values(?,?,10,10,?)",('Daily Quiz '+today,'daily',today))
        return L(c.execute("select * from tests where kind!='daily' or day=? order by id desc",(today,)))
    if a=='tests' and n==3 and P[2]=='start':
        need();t=c.execute('select * from tests where id=?',(P[1],)).fetchone()
        if not t:raise Err(404,'Test not found')
        ids=pick(c,t)
        if not ids:raise Err(400,'No questions are available for this test yet')
        sec=t['minutes']*60 if t['kind']!='full' or len(ids)>=t['count']*.9 else max(60,len(ids)*63)
        k=c.execute('insert into attempts(user_id,test_id,qids,started,deadline,created) values(?,?,?,?,?,?)',(u['id'],t['id'],json.dumps(ids),time.time(),time.time()+sec,now())).lastrowid
        qs=[PQ(c.execute('select * from questions where id=?',(i,)).fetchone()) for i in ids]
        return{'attempt':k,'title':t['title'],'seconds':sec,'questions':qs}
    if a=='attempts' and n==3 and P[2]=='submit':
        need();at=c.execute('select * from attempts where id=? and user_id=?',(P[1],u['id'])).fetchone()
        if not at or at['status']!='open':raise Err(400,'This attempt is already submitted or does not exist')
        ans=b.get('answers',{});ids=json.loads(at['qids']);sc,stats,rev=0,{},[]
        for i in ids:
            r=c.execute('select * from questions where id=?',(i,)).fetchone();ch=ans.get(str(i));ok=ch==r['correct'];sc+=ok
            st=stats.setdefault(r['subject'],[0,0]);st[1]+=1;st[0]+=ok
            rev.append({**PQ(r),'correct':r['correct'],'explanation':r['explanation'],'chosen':ch})
        pct=round(sc*100/len(ids),1)
        c.execute("update attempts set status='done',answers=?,score=?,total=?,pct=?,stats=? where id=?",(json.dumps(ans),sc,len(ids),pct,json.dumps(stats),at['id']))
        return{'score':sc,'total':len(ids),'pct':pct,'stats':stats,'review':rev}
    if p=='attempts':
        need();return L(c.execute("select a.id,a.score,a.total,a.pct,a.created,t.title from attempts a join tests t on t.id=a.test_id where a.user_id=? and a.status='done' order by a.id desc",(u['id'],)))
    if a=='attempts' and n==2:
        need();at=c.execute("select * from attempts where id=? and user_id=? and status='done'",(P[1],u['id'])).fetchone()
        if not at:raise Err(404,'Result not found')
        rev=[]
        for i in json.loads(at['qids']):
            r=c.execute('select * from questions where id=?',(i,)).fetchone();rev.append({**PQ(r),'correct':r['correct'],'explanation':r['explanation'],'chosen':json.loads(at['answers']).get(str(i))})
        return{'score':at['score'],'total':at['total'],'pct':at['pct'],'stats':json.loads(at['stats']),'review':rev}
    if p=='dashboard':
        need();at=c.execute("select * from attempts where user_id=? and status='done'",(u['id'],)).fetchall();sub={}
        for r in at:
            for s,(x,y) in json.loads(r['stats']).items():z=sub.setdefault(s,[0,0]);z[0]+=x;z[1]+=y
        g=lambda sql,*a:c.execute(sql,a).fetchone()[0];tl=g('select count(*) from lectures');dl=g('select count(*) from done where user_id=?',u['id'])
        return{'tests':len(at),'avg':round(sum(r['pct'] for r in at)/len(at),1) if at else 0,'subjects':{s:round(x*100/y,1) for s,(x,y) in sub.items() if y},'lectures_done':dl,'lectures_total':tl,
               'downloads':g('select count(*) from downloads where user_id=?',u['id']),'progress':round(dl*100/tl,1) if tl else 0}
    if p=='leaderboard':
        return L(c.execute("select u.name,round(avg(a.pct),1) avg,count(*) tests,sum(a.score) score from attempts a join users u on u.id=a.user_id where a.status='done' group by u.id order by avg desc,tests desc limit 20"))
    if p=='search':
        k='%'+q.get('q','')+'%'
        return{'lectures':L(c.execute('select l.id,l.title,l.chapter_id from lectures l where title like ? limit 20',(k,))),
               'chapters':L(c.execute('select id,subject,name from chapters where name like ? or topics like ?',(k,k))),
               'questions':[PQ(r) for r in c.execute('select * from questions where text like ? limit 20',(k,))] if u else []}
    # ---- admin ----
    if a=='admin':
        need(True);r=P[1] if n>1 else ''
        if p=='admin/students':return L(c.execute("select u.id,u.name,u.email,u.created,(select count(*) from attempts where user_id=u.id and status='done') tests from users u where role='student'"))
        if p=='admin/results':return L(c.execute("select a.id,u.name,u.email,t.title,a.score,a.total,a.pct,a.created from attempts a join users u on u.id=a.user_id join tests t on t.id=a.test_id where a.status='done' order by a.id desc limit 200"))
        if r=='sheets' and m=='POST':
            nm=re.sub(r'[^\w.-]','_',b.get('name','sheet.pdf'));
            if not nm.lower().endswith('.pdf'):raise Err(400,'Only PDF files are allowed')
            raw=base64.b64decode(b.get('data',''));fn=secrets.token_hex(6)+'_'+nm;open(os.path.join(UP,fn),'wb').write(raw)
            c.execute('insert into sheets(chapter_id,title,filename) values(?,?,?)',(b.get('chapter_id'),b.get('title') or nm,fn));return{'ok':1}
        if r not in RES:raise Err(404,'Unknown resource')
        f=RES[r]
        if m=='GET':return L(c.execute(f'select * from {r} order by id desc'))
        if m=='DELETE':c.execute(f'delete from {r} where id=?',(P[2],));return{'ok':1}
        rows=b if isinstance(b,list) else [b]
        for row in rows:
            if r=='questions':
                if row.get('correct') not in(0,1,2,3) or not row.get('text') or not all(row.get(x) for x in 'abcd'):raise Err(400,'A question needs text, four options and a correct answer')
                ch=c.execute('select subject from chapters where id=?',(row.get('chapter_id'),)).fetchone()
                if ch:row['subject']=ch[0]
            if m=='POST':c.execute(f'insert into {r}({",".join(f)}) values({",".join("?"*len(f))})',[row.get(x,'') for x in f])
            else:c.execute(f'update {r} set {",".join(x+"=?" for x in f)} where id=?',[row.get(x,'') for x in f]+[P[2]])
        return{'ok':1}
    raise Err(404,'Not found')
def login(c,em,pw):
    r=c.execute('select * from users where email=?',(em,)).fetchone()
    if not r or not hmac.compare_digest(hp(pw,r['pw'].split('$')[0]),r['pw']):raise Err(401,'Wrong email or password')
    t=secrets.token_urlsafe(32);c.execute('insert into sessions values(?,?,?)',(t,r['id'],time.time()));return{'token':t,'user':{k:r[k] for k in('id','name','email','role')}}
class H(BaseHTTPRequestHandler):
    def log_message(s,*a):pass
    def out(s,code,obj,ct='application/json'):
        d=obj if isinstance(obj,bytes) else json.dumps(obj).encode()
        s.send_response(code);s.send_header('Content-Type',ct);s.send_header('Content-Length',str(len(d)));s.send_header('X-Content-Type-Options','nosniff');s.send_header('X-Frame-Options','DENY');s.send_header('Referrer-Policy','same-origin')
        if PROXY:s.send_header('Strict-Transport-Security','max-age=31536000')
        s.end_headers();s.wfile.write(d)
    def go(s,m):
        p=urlparse(s.path);q={k:v[0] for k,v in parse_qs(p.query).items()}
        ip=(s.headers.get('X-Forwarded-For','').split(',')[0].strip() if PROXY else '') or s.client_address[0]
        if p.path=='/healthz':return s.out(200,b'ok','text/plain')
        if m=='POST' and p.path in('/api/auth/login','/api/auth/register') and limited(ip,p.path,10,300):return s.out(429,{'error':'Too many attempts. Please wait a few minutes.'})
        if not p.path.startswith('/api/'):
            if p.path.startswith('/files/'):
                f=os.path.join(UP,os.path.basename(p.path))
                return s.out(200,open(f,'rb').read(),mimetypes.guess_type(f)[0] or 'application/pdf') if os.path.isfile(f) else s.out(404,b'Not found','text/plain')
            return s.out(200,open(os.path.join(B,'index.html'),'rb').read(),'text/html; charset=utf-8')
        b={}
        if m in('POST','PUT'):
            ln=int(s.headers.get('Content-Length',0))
            if ln>25_000_000:return s.out(413,{'error':'File too large (max ~18 MB)'})
            try:b=json.loads(s.rfile.read(ln) or b'{}')
            except Exception:return s.out(400,{'error':'Bad request'})
        c=db()
        try:
            t=s.headers.get('Authorization','')[7:]
            u=c.execute('select u.* from sessions s join users u on u.id=s.user_id where s.token=? and s.created>?',(t,time.time()-30*86400)).fetchone()
            r=route(c,m,p.path[5:],q,b,u);c.commit();s.out(200,r)
        except Err as e:c.rollback();s.out(e.code,{'error':e.msg})
        except Exception as e:c.rollback();print('ERR',repr(e));s.out(500,{'error':'Server error'})
        finally:c.close()
    do_GET=lambda s:s.go('GET');do_POST=lambda s:s.go('POST');do_PUT=lambda s:s.go('PUT');do_DELETE=lambda s:s.go('DELETE')
if __name__=='__main__':
    init();port=int(os.environ.get('PORT',8000));print(f'MDCAT Success Academy running on http://localhost:{port}')
    ThreadingHTTPServer(('0.0.0.0',port),H).serve_forever()
