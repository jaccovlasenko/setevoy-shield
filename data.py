# data layer: Pi-hole database -> numbers for the screen
import os, sys, time, sqlite3, subprocess, datetime, re, collections

DB = '/etc/pihole/pihole-FTL.db'

GDB = '/etc/pihole/gravity.db'

BL = '(1,4,5,6,7,8,9,10,11,15,16)'

LOC = "('127.0.0.1','::1')"

STATE = '/var/lib/setevoy-shield/state.json'

DUMP = '--dump' in sys.argv

def fmt(n):
    return f"{int(n):,}".replace(',', '.')

def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ''

class LiveLog:
    """Follows Pi-hole's query log, so the screen does not wait for the database (which runs about half a minute behind)."""
    PATH = '/var/log/pihole/pihole.log'
    LINE = re.compile(r'^(\w{3} +\d+ [\d:]{8}) dnsmasq\[\d+\]: (?:query\[\w+\] (\S+) from (\S+)|(?:gravity blocked|exactly denied|regex denied) (\S+) is )')
    TECHNICAL = ('mask.icloud.com', 'mask-h2.icloud.com', '_dns.resolver.arpa')

    def __init__(s):
        s.f = None
        s.ino = 0
        s.asked = {}
        s.queries = collections.deque(maxlen=20000)       # (time, client)
        s.blocks = collections.deque(maxlen=5000)         # (time, domain, client)
        s.serial = 0

    def read(s):
        try:
            st = os.stat(s.PATH)
            if s.f is None or st.st_ino != s.ino or st.st_size < s.f.tell():
                s.f = open(s.PATH, 'rb')
                s.ino = st.st_ino
                s.f.seek(max(0, st.st_size - 200000))
                s.f.readline()
            year = datetime.datetime.now().year
            while True:
                pos = s.f.tell()
                raw = s.f.readline()
                if not raw.endswith(b'\n'):
                    s.f.seek(pos)
                    break
                m = s.LINE.match(raw.decode('utf-8', 'replace'))
                if not m:
                    continue
                stamp = datetime.datetime.strptime(f'{year} {m[1]}', '%Y %b %d %H:%M:%S').timestamp()
                if m[2]:
                    s.asked[m[2]] = m[3]
                    s.queries.append((stamp, m[3]))
                    if len(s.asked) > 3000:
                        s.asked.clear()
                elif m[4] not in s.TECHNICAL:
                    s.blocks.append((stamp, m[4], s.asked.get(m[4], '')))
                    s.serial += 1
        except Exception:
            pass

    def newer_than(s, t):
        """Queries and blocks the database has not stored yet."""
        return (sum(1 for q in s.queries if q[0] > t),
                [b for b in s.blocks if b[0] > t])


LIVE = LiveLog()


class Data:
    def __init__(s):
        s.d = {}
        s.last = 0
        s.grav = 0
        s.gravt = 0
        s.sysT = 0
        s.sys = {}
        s.saved = time.time()
        s.state = None
        try:
            import json
            s.state = json.load(open(STATE))
        except Exception:
            s.state = None

    def save(s):
        s.saved = time.time()
        if s.state is None or DUMP:
            return
        try:
            import json
            os.makedirs(os.path.dirname(STATE), exist_ok=True)
            tmp = STATE + '.tmp'
            json.dump(s.state, open(tmp, 'w'))
            os.replace(tmp, STATE)
        except Exception:
            pass

    def refresh(s, force=False):
        now = time.time()
        if not force and now - s.last < 1.5:
            return s.d
        s.last = now
        try:
            s.d = s.query(now)
        except Exception as e:
            s.d['err'] = str(e)
        return s.d

    def query(s, now):
        c = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=2)
        # count only real ads and trackers: leave out Pi-hole's own technical blocks (iCloud Private Relay, resolver discovery)
        c.execute("create temp view query_storage as select * from main.query_storage where domain not in "
                  "(select id from main.domain_by_id where domain in ('mask.icloud.com','mask-h2.icloud.com','_dns.resolver.arpa'))")
        d = {}
        lt = datetime.datetime.now()
        start = lt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        r = c.execute(f'select count(*), coalesce(sum(status in {BL}),0) from query_storage where timestamp>=?', (start,)).fetchone()
        d['tot'], d['blk'] = r
        base = now - 48 * 1800
        hist = [[0, 0] for _ in range(48)]
        for b, t, k in c.execute(f'select cast((timestamp-?)/1800 as int), count(*), sum(status in {BL}) from query_storage where timestamp>=? group by 1', (base, base)):
            if 0 <= b < 48:
                hist[b] = [t, k or 0]
        d['hist'] = hist
        blk24 = sum(h[1] for h in hist)
        d['avg'] = blk24 / 1440.0
        d['r1'] = c.execute(f'select count(*) from query_storage where timestamp>=? and status in {BL}', (now - 60,)).fetchone()[0]
        d['r5'] = c.execute(f'select count(*) from query_storage where timestamp>=? and status in {BL}', (now - 300,)).fetchone()[0] / 5.0
        d['topcli'] = c.execute(f'select coalesce(c.ip,q.client), count(*), coalesce(sum(q.status in {BL}),0) from query_storage q left join client_by_id c on q.client=c.id where q.timestamp>=? and coalesce(c.ip,q.client) not in {LOC} group by q.client order by 2 desc limit 5', (start,)).fetchall()
        d['radar'] = c.execute(f'select coalesce(c.ip,q.client), count(*), coalesce(sum(q.status in {BL}),0), coalesce(max(case when q.status in {BL} then q.timestamp end),0) from query_storage q left join client_by_id c on q.client=c.id where q.timestamp>=? and coalesce(c.ip,q.client) not in {LOC} group by q.client order by max(q.timestamp) desc limit 9', (now - 86400,)).fetchall()
        d['recent'] = []
        for (dom,) in c.execute(f'select coalesce(d.domain,q.domain) from query_storage q left join domain_by_id d on q.domain=d.id where q.status in {BL} order by q.id desc limit 200'):
            if dom not in d['recent']:
                d['recent'].append(dom)
            if len(d['recent']) == 12:
                break
        # all-time counter, tied to query ids so it survives restarts and DB retention purges
        maxid = c.execute('select coalesce(max(id),0) from query_storage').fetchone()[0]
        st = s.state
        if st is None:
            t, k = c.execute(f'select count(*), coalesce(sum(status in {BL}),0) from query_storage where id<=?', (maxid,)).fetchone()
            st = s.state = {'tot': t, 'blk': k, 'id': maxid}
        else:
            if maxid < st['id']:
                st['id'] = 0
            t, k = c.execute(f'select count(*), coalesce(sum(status in {BL}),0) from query_storage where id>? and id<=?', (st['id'], maxid)).fetchone()
            st['tot'] += t
            st['blk'] += k
            st['id'] = maxid
        d['allblk'] = st['blk']
        # add what has happened since the database was last written
        LIVE.read()
        stored = int(c.execute('select coalesce(max(timestamp),0) from main.query_storage').fetchone()[0])
        asked, blocked = LIVE.newer_than(stored)
        d['tot'] += asked
        d['blk'] += len(blocked)
        d['allblk'] += len(blocked)
        for _, dom, _cl in blocked:
            if dom in d['recent']:
                d['recent'].remove(dom)
            d['recent'].insert(0, dom)
        del d['recent'][12:]
        if now - s.saved > 300:
            s.save()
        c.close()
        if now - s.gravt > 300:
            try:
                g = sqlite3.connect(f'file:{GDB}?mode=ro', uri=True, timeout=2)
                s.grav = g.execute('select count(*) from gravity').fetchone()[0]
                g.close()
            except Exception:
                pass
            s.gravt = now
        d['grav'] = s.grav
        if now - s.sysT > 10:
            s.sysT = now
            s.sys = {'ftl': sh(['systemctl', 'is-active', 'pihole-FTL']) == 'active',
                     'unb': sh(['systemctl', 'is-active', 'unbound']) == 'active'}
            try:
                s.sys['temp'] = int(open('/sys/class/thermal/thermal_zone0/temp').read()) / 1000.0
            except Exception:
                s.sys['temp'] = 0
        d.update(s.sys)
        try:
            up = float(open('/proc/uptime').read().split()[0])
        except Exception:
            up = 0
        d['up'] = up
        return d

def level(d):
    r = max(d.get('r5', 0), d.get('r1', 0) * 0.5)
    avg = max(d.get('avg', 0), 1.0)
    ratio = r / avg
    if ratio < 1.5:
        return 0, ratio
    if ratio < 3:
        return 1, ratio
    if ratio < 6:
        return 2, ratio
    return 3, ratio

LV = ['СПОКОЙНО / CALM', 'ПОВЫШЕННЫЙ / ELEVATED', 'ВЫСОКИЙ / HIGH', 'КРИТИЧЕСКИЙ / CRITICAL']
