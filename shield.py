#!/usr/bin/env python3
# СЕТЕВОЙ ЩИТ - pixel renderer: draws straight into /dev/fb0 (1920x1080) with PIL
import multiprocessing, os, re, sys, time, math, mmap, fcntl, signal, datetime, hashlib
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import data as S

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 1920, 1080

BG = (1, 10, 3)
FG = (96, 255, 70)
DIM = (36, 120, 30)
FAINT = (16, 56, 18)
HI = (214, 255, 190)
RED = (255, 76, 48)

FDIR = '/usr/share/fonts/truetype/dejavu/'
_fc = {}


def font(sz, bold=False):
    key = (sz, bold)
    if key not in _fc:
        _fc[key] = ImageFont.truetype(FDIR + ('DejaVuSansMono-Bold.ttf' if bold else 'DejaVuSansMono.ttf'), sz)
    return _fc[key]


def text(d, xy, s, sz, col=FG, bold=False, anchor='la'):
    d.text(xy, s, font=font(sz, bold), fill=col, anchor=anchor)


def fit(s, sz, width, bold=False):
    f = font(sz, bold)
    if f.getlength(s) <= width:
        return s
    while s and f.getlength(s + '…') > width:
        s = s[:-1]
    return s + '…'


def label(ip, names):
    n = names.get(ip, '')
    if n and not re.match(r'[0-9a-f]{1,4}[-:][0-9a-f]', n.lower()):
        return n.split('.')[0][:14]
    if ':' in ip:
        return 'IPv6 …' + ip[-9:]
    return '.' + '.'.join(ip.split('.')[-2:])


# ---------------------------------------------------------------- extras: names, enemies, intercepts, quotes
import socket, sqlite3, random

COMPANIES = (
    ('GOOGLE', ('google', 'doubleclick', 'gstatic', 'youtube', 'ytimg', 'app-measurement', 'crashlytics', '2mdn')),
    ('META', ('facebook', 'fbcdn', 'instagram', 'whatsapp', 'meta.com', 'messenger')),
    ('TIKTOK', ('tiktok', 'byteoversea', 'bytedance', 'ibytedtos', 'ibyteimg', 'musical.ly')),
    ('AMAZON', ('amazon', 'a2z.com')),
    ('MICROSOFT', ('microsoft', 'msn.com', 'bing.', 'clarity.ms', 'live.com', 'office.', 'skype')),
    ('APPLE', ('apple.', 'icloud', 'mzstatic')),
    ('SAMSUNG', ('samsung',)),
    ('ADOBE', ('adobe', 'omtrdc', 'demdex')),
    ('NETFLIX', ('netflix', 'nflx')),
    ('SPOTIFY', ('spotify', 'scdn.co')),
    ('X / TWITTER', ('twitter', 'ads-twitter', 'twimg')),
)


def company(domain):
    dm = domain.lower()
    for name, keys in COMPANIES:
        if any(k in dm for k in keys):
            return name
    parts = dm.split('.')
    if len(parts) >= 3 and parts[-2] in ('co', 'com', 'org', 'net'):
        return parts[-3].upper()
    return (parts[-2] if len(parts) >= 2 else dm).upper()


def db():
    return sqlite3.connect(f'file:{S.DB}?mode=ro', uri=True, timeout=2)


class Names:
    """Device names from the router; IPv6 addresses are matched to a device through its MAC."""

    def __init__(s):
        s.cache = {}
        s.t = 0

    def reverse(s, ip):
        try:
            n = socket.gethostbyaddr(ip)[0]
        except Exception:
            return ''
        n = n.split('.')[0]
        return '' if re.match(r'[0-9a-f]{1,4}[-:][0-9a-f]|localhost', n.lower()) or n == ip else n

    def get(s, ip):
        if time.time() - s.t > 600:
            s.cache, s.t = {}, time.time()
        if ip not in s.cache:
            name = s.reverse(ip)
            if not name:
                try:
                    c = db()
                    sib = [r[0] for r in c.execute(
                        'select a.ip from network_addresses a where a.network_id in '
                        '(select network_id from network_addresses where ip=?) and a.ip like "%.%.%.%"', (ip,))]
                    c.close()
                    for other in sib:
                        name = s.reverse(other)
                        if name:
                            break
                except Exception:
                    pass
            s.cache[ip] = name or label(ip, {})
        return s.cache[ip]


NAMES = Names()


def enemies():
    start = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    tally = {}
    try:
        c = db()
        for dom, n in c.execute(f'select coalesce(d.domain,q.domain), count(*) from query_storage q left join domain_by_id d '
                                f'on q.domain=d.id where q.timestamp>=? and q.status in {S.BL} group by q.domain', (start,)):
            if technical(dom):
                continue
            k = company(dom)
            tally[k] = tally.get(k, 0) + n
        c.close()
    except Exception:
        pass
    return sorted(tally.items(), key=lambda x: -x[1])[:5]


class Watch:
    """Reports the newest block that appeared in the live log since the last look."""

    def __init__(s):
        s.seen = None

    def poll(s):
        S.LIVE.read()
        hit = None
        if s.seen is not None and S.LIVE.serial > s.seen and S.LIVE.blocks:
            _, dom, client = S.LIVE.blocks[-1]
            hit = (dom, client or '?')
        s.seen = S.LIVE.serial
        return hit


QUOTES = {
    0: (('Тишина на фронте, товарищи.', 'All quiet on the ad front.'),
        ('Капитал спит. Мы не спим.', 'Capital sleeps. We do not.'),
        ('Призрак бродит по сети: тишина.', 'A spectre haunts the LAN: silence.'),
        ('От каждого по запросу...', 'From each according to their queries.')),
    1: (('Буржуазия зашевелилась!', 'The bourgeoisie is stirring!'),
        ('Бдительность, товарищи!', 'Vigilance, comrades!'),
        ('Они хотят ваши данные.', 'They want the means of your data.')),
    2: (('Реклама атакует! Держать щит!', 'Ads attack! Hold the shield!'),
        ('Это классовая борьба!', 'This is class struggle!')),
    3: (('РЕВОЛЮЦИЯ! Все на защиту DNS!', 'REVOLUTION! All hands to DNS!'),
        ('Пролетарии, отключайте трекеры!', 'Proletarians, unplug the trackers!')),
}


def quote(d_, now):
    lv = S.level(d_)[0] if 'r5' in d_ else 0
    slot = int(now // 20)
    rows = d_.get('topcli') or []
    if rows and slot % 3 == 2:
        who = NAMES.get(rows[0][0])[:14]
        return (f'Товарищ {who} трудится на капитал.', f'Comrade {who} works for capital.')
    q = QUOTES[lv]
    return q[slot % len(q)]


def technical(domain):
    return domain.endswith('.arpa') or domain.startswith(('mask.icloud', 'mask-h2.icloud'))





def merged_hosts(d_):
    out = {}
    for ip, ct, ck in d_.get('topcli', []):
        r = out.setdefault(NAMES.get(ip), [0, 0])
        r[0] += ct
        r[1] += ck or 0
    return sorted(((n, a, b) for n, (a, b) in out.items()), key=lambda x: -x[1])


def radar_hosts(d_):
    out = {}
    for ip, ct, ck, last in d_.get('radar', []):
        name = NAMES.get(ip)
        if name not in out or last > out[name][3]:
            out[name] = (ip, ct, ck, last)
    return list(out.values())


def goal(n):
    g = 1000
    while n >= g:
        g *= 10
    return g


def is_night():
    h = datetime.datetime.now().hour
    return h >= 23 or h < 7

# ---------------------------------------------------------------- CRT effects






def crt(img, glow=True):
    if glow:
        small = img.resize((img.width // 4, img.height // 4), Image.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(2))
        halo = small.resize(img.size, Image.BILINEAR).point(lambda v: v * 6 // 10)
        img = ImageChops.add(img, halo)
    return img


KX, KY = 0.020, 0.034          # how far the glass bulges, sideways and up/down
_screen = _beam = None


def to_glass(x, y):
    """Where a point of the flat picture ends up on the curved screen."""
    nx, ny = (x - W / 2) / (W / 2), (y - H / 2) / (H / 2)
    return x - nx * (W / 2) * KX * ny * ny, y - ny * (H / 2) * KY * nx * nx


def from_glass(x, y):
    nx, ny = (x - W / 2) / (W / 2), (y - H / 2) / (H / 2)
    return W / 2 + nx * (W / 2) * (1 + KX * ny * ny), H / 2 + ny * (H / 2) * (1 + KY * nx * nx)


def bend(scene, rect):
    x0, y0, x1, y1 = rect
    mesh = []
    for ty in range(y0, y1, 48):
        for tx in range(x0, x1, 48):
            r, b = min(tx + 48, x1), min(ty + 48, y1)
            quad = from_glass(tx, ty) + from_glass(tx, b) + from_glass(r, b) + from_glass(r, ty)
            mesh.append(((tx - x0, ty - y0, r - x0, b - y0), quad))
    return scene.transform((x1 - x0, y1 - y0), Image.MESH, mesh, Image.BILINEAR, fillcolor=(0, 0, 0))


def screen_mask():
    """Only what belongs to the glass: darker towards the edges, rounded corners."""
    global _screen
    if _screen is None:
        vig = Image.radial_gradient('L').resize((W, H), Image.BILINEAR).point(lambda v: max(110, 255 - max(0, v - 70) * 100 // 120))
        tube = Image.new('L', (W, H), 0)
        ImageDraw.Draw(tube).rounded_rectangle([20, 14, W - 21, H - 15], 130, fill=255)
        m = ImageChops.multiply(vig, tube.filter(ImageFilter.GaussianBlur(11)))
        _screen = Image.merge('RGB', (m, m, m))
    return _screen


def beam_rows():
    global _beam
    if _beam is None:
        col = Image.new('L', (1, H))
        col.putdata([(255, 228, 132, 104)[y % 4] for y in range(H)])
        col = col.resize((W, H), Image.NEAREST)
        _beam = Image.merge('RGB', (col, col, col))
    return _beam


def phosphor(img, rect):
    """Turn flat pixels into light on a tube: the beam smears sideways, bright parts bloom and close the line gaps."""
    smear = Image.blend(img, ImageChops.offset(img, 1, 0), 0.4)
    smear = ImageChops.lighter(smear, ImageChops.offset(img, 5, 0).point(_TRAIL))
    glow = smear.reduce(3).filter(ImageFilter.BoxBlur(2)).resize(img.size, Image.BILINEAR).point(_BLOOM)
    lines = ImageChops.multiply(smear, beam_rows().crop(rect))
    lit = ImageChops.screen(lines, glow).point(_GAIN)
    return ImageChops.multiply(lit, screen_mask().crop(rect))


def through_tube(scene, img, x, y):
    """Put flat pixels in the scene and return the part of the curved screen they light up, with its position."""
    scene.paste(img, (x, y))
    pts = [to_glass(px, py) for px in (x, x + img.width / 2, x + img.width) for py in (y, y + img.height / 2, y + img.height)]
    rect = (max(0, int(min(p[0] for p in pts)) - 2), max(0, int(min(p[1] for p in pts)) - 2),
            min(W, int(max(p[0] for p in pts)) + 3), min(H, int(max(p[1] for p in pts)) + 3))
    return phosphor(bend(scene, rect), rect), rect


def vgrad(w, h, top, bottom):
    g = Image.linear_gradient('L').resize((w, h))
    return Image.composite(Image.new('RGB', (w, h), bottom), Image.new('RGB', (w, h), top), g)


def star(d, cx, cy, r, col):
    pts = []
    for i in range(10):
        a = math.radians(-90 + i * 36)
        rr = r if i % 2 == 0 else r * 0.42
        pts.append((cx + math.cos(a) * rr, cy + math.sin(a) * rr))
    d.polygon(pts, fill=col)


def screw(d, x, y):
    d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(8, 30, 10), outline=(70, 150, 60))
    d.line([(x - 3, y + 2), (x + 3, y - 2)], fill=(150, 230, 130), width=1)


_chrome = {}


def panel(w, h, title=None):
    key = (w, h, title)
    if key not in _chrome:
        im = vgrad(w, h, (5, 26, 9), (0, 6, 2))
        d = ImageDraw.Draw(im)
        # raised metal frame: lit from the top left
        for i, (lit, dark) in enumerate((((120, 205, 100), (6, 26, 8)), ((78, 160, 66), (10, 38, 12)),
                                         ((48, 112, 42), (14, 50, 16)), ((30, 78, 28), (20, 66, 20)),
                                         ((0, 4, 1), (0, 4, 1)), ((0, 10, 3), (30, 80, 28)))):
            d.line([(i, h - 1 - i), (i, i), (w - 1 - i, i)], fill=lit)
            d.line([(w - 1 - i, i), (w - 1 - i, h - 1 - i), (i, h - 1 - i)], fill=dark)
        if title:
            im.paste(vgrad(w - 12, 34, (44, 112, 36), (8, 34, 10)), (6, 6))
            d.line([(6, 6), (w - 7, 6)], fill=(140, 225, 115))
            d.line([(6, 40), (w - 7, 40)], fill=(0, 0, 0), width=2)
            star(d, 24, 23, 11, HI)
            text(d, (45, 11), title, 21, (0, 20, 4), True)
            text(d, (44, 10), title, 21, HI, True)
            screw(d, w - 22, 23)
        _chrome[key] = im
    im = _chrome[key].copy()
    return im, ImageDraw.Draw(im)


# ---------------------------------------------------------------- artwork
def hammer_sickle(size, col=FG):
    """Official emblem outline (Wikimedia Commons, public domain), extruded and bevelled."""
    # the file is gold on red, so the green channel is the outline
    a = Image.open(os.path.join(HERE, 'emblem.png')).convert('RGB').getchannel('G').point(lambda v: min(255, v * 255 // 215))
    a = a.crop(a.getbbox())
    n = int(size * 0.93)
    a.thumbnail((n, n), Image.LANCZOS)
    m = Image.new('L', (size, size), 0)
    m.paste(a, (0, 0))

    out = Image.new('RGB', (size, size), BG)
    depth = max(3, size // 45)
    full = m.copy()
    for i in range(depth, 0, -1):
        side = ImageChops.offset(m, i, i)
        v = 1 - i / (depth + 1.0)
        out.paste((int(8 + 22 * v), int(40 + 70 * v), int(8 + 20 * v)), (0, 0), side)
        full = ImageChops.lighter(full, side)
    out.paste(vgrad(size, size, (205, 255, 180), (48, 175, 36)), (0, 0), m)
    e = max(2, size // 90)
    out.paste((242, 255, 232), (0, 0), ImageChops.subtract(m, ImageChops.offset(m, e, e)))
    out.paste((30, 112, 26), (0, 0), ImageChops.subtract(m, ImageChops.offset(m, -e, -e)))
    return out, full


def marx(w, h):
    src = Image.open(os.path.join(HERE, 'marx.jpg')).convert('L')
    sw, sh = src.size
    # head, hair and beard region of the Mayall portrait
    bw = int(sw * 0.63)
    bh = int(bw * h / w)
    left = int(sw * 0.597) - bw // 2     # horizontal centre of the head in the portrait
    top = int(sh * 0.132)
    im = src.crop((left, top, left + bw, min(sh, top + bh))).resize((w, h), Image.LANCZOS)
    im = ImageOps.autocontrast(im, cutoff=1)
    im = im.filter(ImageFilter.UnsharpMask(radius=3, percent=110))
    vig = Image.new('L', (w, h), 0)
    ImageDraw.Draw(vig).ellipse([-w * 0.04, -h * 0.02, w * 1.04, h * 1.12], fill=255)
    vig = vig.filter(ImageFilter.GaussianBlur(w // 14))
    im = ImageChops.multiply(im, vig)
    return ImageOps.colorize(im, black=BG, mid=(52, 170, 42), white=(224, 255, 205), midpoint=125)


# ---------------------------------------------------------------- framebuffer
_NIGHT = [v * 38 // 100 for v in range(256)]
_TRAIL = [v * 24 // 100 for v in range(256)] * 3
_BLOOM = [v * 55 // 100 for v in range(256)] * 3
_GAIN = [min(255, v * 112 // 100) for v in range(256)] * 3
_LIFT = [min(255, v * 13 // 10) for v in range(256)] * 3
_R = [v & 0xF8 for v in range(256)]
_Gh = [v >> 5 for v in range(256)]
_Gl = [(v & 0x1C) << 3 for v in range(256)]
_B = [v >> 3 for v in range(256)]


def to565(img):
    r, g, b = img.split()
    lo = ImageChops.add(g.point(_Gl), b.point(_B))
    hi = ImageChops.add(r.point(_R), g.point(_Gh))
    return Image.merge('LA', (lo, hi)).tobytes()


_OR = []          # per strength: translate tables that OR some extra green into RGB565 pixels
for _lv in range(8):
    _m = _lv << 5
    _OR.append((bytes(i | (_m & 0xFF) for i in range(256)), bytes(i | (_m >> 8) for i in range(256))))
def _noise_rows(n=48):
    """Ready-made rows of green snow, OR-ed into the picture."""
    rnd = random.Random(3)
    rows = []
    for k in range(n):
        dense = 0.02 + 0.1 * rnd.random() ** 3
        row = bytearray(W * 2)
        x = 0
        while x < W:
            x += int(rnd.expovariate(dense / 3)) + 1
            ln = rnd.randint(1, 5)
            g = rnd.choice((8, 10, 16, 22))
            px = ((g >> 2) << 11 | g << 5 | (g >> 2)).to_bytes(2, 'little')
            row[x * 2:(x + ln) * 2] = px * max(0, min(ln, W - x))
            x += ln
        rows.append(bytes(row[:W * 2]))
    return rows


_HALF = {}


def _half_mask(n):
    if n not in _HALF:
        _HALF[n] = int.from_bytes(b'\xef\x7b' * (n // 2), 'little')
    return _HALF[n]


class Tube:
    """Decides which rows misbehave right now. Effects per row: [sideways, source offset, glow, noise, ghost, dim]."""
    KINDS = (('tear', 30), ('snow', 20), ('ghost', 20), ('wobble', 20), ('surge', 10))

    def __init__(s):
        s.rnd = random.Random()
        s.events = []
        s.next = time.monotonic() + 2
        s.hum = [s.rnd.random() * H, 60.0]

    def add(s, kind, now):
        r = s.rnd
        dur = {'tear': r.uniform(.08, .2), 'snow': r.uniform(.1, .3), 'ghost': r.uniform(.5, 1.8), 'wobble': r.uniform(.6, 1.6),
               'surge': r.uniform(.6, 1.6)}[kind]
        size = {'tear': r.randint(3, 14), 'snow': r.randint(1, 6), 'ghost': r.randint(60, 220), 'wobble': r.randint(50, 160),
                'surge': r.randint(40, 160)}[kind]
        s.events.append((kind, now, dur, r.randint(0, max(0, H - size)), size, r.uniform(-1, 1)))

    def kick(s):
        """Something was intercepted or the picture changed: the set takes a hit."""
        s.add('tear', time.monotonic())

    def rows(s):
        now, r = time.monotonic(), s.rnd
        if now >= s.next:
            names, weights = zip(*s.KINDS)
            s.add(r.choices(names, weights)[0], now)
            s.next = now + min(25.0, 3.0 + r.expovariate(1 / 6.0))        # irregular on purpose: bursts and silences
        fx = {}

        def row(y):
            if y not in fx:
                fx[y] = [0, 0, 0, None, 0, False]
            return fx[y]

        # a hum bar that drifts, hesitates, reverses and never repeats itself
        y, v = s.hum
        v = max(-140.0, min(170.0, v + r.uniform(-40, 40)))
        y = (y + v * 0.066 + 80) % (H + 160) - 80
        s.hum = [y, v]
        for yy in range(max(0, int(y) - 46), min(H, int(y) + 46)):
            row(yy)[2] = int(2 * (1 - abs(yy - y) / 46.0) + 0.5)
        for _ in range(r.random() < .12):                                # a rare stray spark
            row(r.randrange(H))[3] = r.randrange(48)

        alive = []
        for ev in s.events:
            kind, t0, dur, top, size, seed = ev
            p = (now - t0) / dur
            if p >= 1:
                continue
            alive.append(ev)
            fade = 1 - p
            end = min(H, top + size)
            if kind == 'tear':
                base = seed * 7 * fade
                for yy in range(top, end):
                    row(yy)[0] += int(base + r.uniform(-2, 2) * fade)
            elif kind == 'snow':
                for yy in range(top, end):
                    if r.random() < .75 * fade + .15:
                        row(yy)[3] = r.randrange(48)
            elif kind == 'ghost':
                off = int(5 + 5 * abs(seed)) * (1 if seed > 0 else -1)
                for yy in range(top, end):
                    row(yy)[4] = off
            elif kind == 'wobble':
                for yy in range(top, end):
                    env = math.sin(math.pi * (yy - top) / size)
                    row(yy)[0] += int(2.5 * env * math.sin(math.pi * p) * math.sin(yy * (.05 + .04 * abs(seed)) + now * 13))
            elif kind == 'dip':
                for yy in range(top, end):
                    row(yy)[5] = True
            elif kind == 'surge':
                for yy in range(top, end):
                    row(yy)[2] = min(7, row(yy)[2] + int(2.5 * math.sin(math.pi * p)))
            elif kind == 'roll':
                jump = int((180 + 200 * abs(seed)) * fade * fade)
                if jump:
                    for yy in range(H):
                        row(yy)[1] = jump
                    for yy in range(max(0, H - jump - 14), H - jump):
                        row(yy)[3] = r.randrange(48)
            elif kind == 'degauss':
                amp = 34 * fade * fade
                for yy in range(0, H):
                    row(yy)[0] += int(amp * math.sin(yy * .021 + now * 27))
        s.events = alive
        return {y: tuple(v) for y, v in fx.items() if v != [0, 0, 0, None, 0, False]}


class FB:
    def __init__(s, path):
        base = '/sys/class/graphics/fb0/'
        s.w, s.h = map(int, open(base + 'virtual_size').read().split(','))
        s.stride = int(open(base + 'stride').read())
        assert open(base + 'bits_per_pixel').read().strip() == '16'
        s.f = open(path, 'r+b', buffering=0)
        s.m = mmap.mmap(s.f.fileno(), s.stride * s.h)
        s.clean = mmap.mmap(-1, s.stride * s.h)      # shared with the animator after fork
        s.ox, s.oy = max(0, (s.w - W) // 2), max(0, (s.h - H) // 2)
        s.dim = False
        s.shift = (0, 0)
        s.scene = Image.new('RGB', (W, H), (0, 0, 0))
        s.shown = {}
        s.snow = _noise_rows()
        s.tube = Tube()

    def emit(s, y, x, row):
        fx = s.shown.get(y)
        if fx:
            dx, dy, glow, noise, ghost, dim = fx
            n = len(row)
            if dy:                                   # the picture slips: take the pixels from another line
                src = ((y + dy) % s.h) * s.stride + x * 2
                row = s.clean[src:src + n]
            if ghost or noise is not None or dim:
                v = int.from_bytes(row, 'little')
                if ghost:
                    v |= (v >> (ghost * 16) if ghost > 0 else v << (-ghost * 16)) & _half_mask(n) >> 1 & int.from_bytes(b'\xe0\x03' * (n // 2), 'little')
                if noise is not None:
                    v |= int.from_bytes(s.snow[noise][x * 2:x * 2 + n], 'little')
                if dim:
                    v = (v >> 1) & _half_mask(n)
                row = (v & ((1 << (n * 8)) - 1)).to_bytes(n, 'little')
            if glow:
                lo, hi = _OR[glow]
                out = bytearray(row)
                out[0::2] = row[0::2].translate(lo)
                out[1::2] = row[1::2].translate(hi)
                row = out
            if dx:
                x = max(0, min(s.w - n // 2, x + dx))
        off = y * s.stride + x * 2
        s.m[off:off + len(row)] = row

    def put_raw(s, data, w, h, x, y):
        """Write w*h ready-made RGB565 pixels."""
        x += s.ox + s.shift[0]
        y += s.oy + s.shift[1]
        x0, y0 = max(0, -x), max(0, -y)
        x1, y1 = min(w, s.w - x), min(h, s.h - y)
        view = memoryview(data)
        n = (x1 - x0) * 2
        if n <= 0:
            return
        m, clean, shown = s.m, s.clean, s.shown
        off = (y + y0) * s.stride + (x + x0) * 2
        src = (y0 * w + x0) * 2
        for yy in range(y + y0, y + y1):
            piece = view[src:src + n]
            clean[off:off + n] = piece
            if yy in shown:
                s.emit(yy, x + x0, bytes(piece))
            else:
                m[off:off + n] = piece
            off += s.stride
            src += w * 2

    def blit(s, img, x, y):
        img, rect = through_tube(s.scene, img, x, y)
        if s.dim:
            img = img.point(_NIGHT * 3)
        s.put_raw(to565(img), img.width, img.height, rect[0], rect[1])

    def animate_tube(s):
        """Repaint only the rows that misbehave now, or did a moment ago."""
        n = s.w * 2
        old, s.shown = s.shown, s.tube.rows()
        for y in set(s.shown) | set(old):
            fx = s.shown.get(y)
            if fx != old.get(y) or (fx and fx[3] is not None):
                s.emit(y, 0, s.clean[y * s.stride:y * s.stride + n])


class PNGOut:
    dim = False
    shift = (0, 0)

    def put_raw(s, data, w, h, x, y):
        s.img.paste(Image.frombytes('RGB', (w, h), bytes(data), 'raw', 'BGR;16'), (x, y))

    def __init__(s):
        s.img = Image.new('RGB', (W, H), (0, 0, 0))
        s.scene = Image.new('RGB', (W, H), (0, 0, 0))

    def blit(s, img, x, y):
        img, rect = through_tube(s.scene, img, x, y)
        s.img.paste(img, rect[:2])


# ---------------------------------------------------------------- panels
X1, X2, X3 = 96, 684, 1272
RCX, RCY, RX, RY = 276, 296, 230, 204
BOX = (RCX - RX, RCY - RY, RCX + RX, RCY + RY)
STEPS = 120          # radar frames per revolution
FPS = 30             # teletype frame rate; the radar runs at half of it
PW = 552


class Dash:
    def __init__(s, out, ip):
        s.out, s.ip = out, ip
        s.emb, s.embm = hammer_sickle(146)
        s.face = marx(PW - 24, 468)
        s.radar_base = s.make_radar()
        s.poster_base = None
        s.stamp = None
        s.fresh_stamp = False
        s.stamp_until = 0

    # -- header
    def header(s):
        im = Image.new('RGB', (1728, 84), BG)
        d = ImageDraw.Draw(im)
        d.rectangle([1, 1, 1726, 82], outline=DIM, width=2)
        im.paste(vgrad(1724, 80, (10, 44, 14), (0, 8, 2)), (2, 2))
        for sx in (650, 1078):
            star(d, sx + 3, 37, 25, (8, 44, 10))
            star(d, sx, 34, 25, HI)
        text(d, (867, 9), 'СЕТЕВОЙ ЩИТ', 46, (20, 92, 18), True, 'ma')
        text(d, (864, 6), 'СЕТЕВОЙ ЩИТ', 46, HI, True, 'ma')
        text(d, (864, 57), 'N E T W O R K   S H I E L D', 18, FG, False, 'ma')
        text(d, (20, 15), 'ПОСТ УПРАВЛЕНИЯ / COMMAND POST', 21, FG)
        text(d, (20, 48), 'УЗЕЛ / NODE ' + s.ip, 21, DIM)
        s.head = crt(im, False)
        s.out.blit(s.head, 96, 54)

    def clock(s, d_):
        im = s.head.crop((1378, 2, 1720, 80))
        d = ImageDraw.Draw(im)
        up = int(d_.get('up', 0))
        now = datetime.datetime.now()
        text(d, (330, 8), now.strftime('%H:%M:%S'), 36, HI, True, 'ra')
        text(d, (330, 51), f'{now:%d.%m.%Y}   Т+ {up // 86400:02d}д {up % 86400 // 3600:02d}:{up % 3600 // 60:02d}', 20, DIM, False, 'ra')
        s.out.blit(im, 96 + 1378, 56)


    # -- counter
    def counter(s, d_):
        im, d = panel(PW, 318, 'ЗАБЛОКИРОВАНО / BLOCKED TODAY')
        im.paste(s.emb, (26, 52), s.embm)
        num = S.fmt(d_.get('blk', 0))
        sz = 150
        while font(sz, True).getlength(num) > PW - 220 and sz > 40:
            sz -= 6
        ghost = re.sub(r'\d', '8', num).rjust(4, '8')
        while (font(sz, True).getlength(ghost) > PW - 210 or sz > 132) and sz > 40:
            sz -= 6
        d.rounded_rectangle([196, 52, PW - 14, 194], 10, fill=(0, 8, 2), outline=(36, 96, 30), width=2)
        text(d, (PW - 26, 123), ghost, sz, (5, 26, 9), True, 'rm')
        text(d, (PW - 23, 126), num, sz, (26, 110, 22), True, 'rm')
        text(d, (PW - 26, 123), num, sz, HI, True, 'rm')
        euro = f'€ {d_.get('allblk', 0) * EURO_PER_BLOCK:,.2f}'.translate(str.maketrans(',.', '.,'))
        text(d, (20, 204), 'УЩЕРБ КАПИТАЛУ / DAMAGE TO CAPITALISM', 17, RED, True)
        text(d, (PW - 18, 199), euro, 27, RED, True, 'ra')
        d.line([(16, 236), (PW - 16, 236)], fill=DIM, width=2)
        text(d, (20, 248), 'ЗАПРОСОВ / QUERIES', 20, DIM)
        text(d, (PW - 20, 248), S.fmt(d_.get('tot', 0)), 22, FG, True, 'ra')
        text(d, (20, 281), 'ЗА ВСЁ ВРЕМЯ / ALL-TIME', 20, DIM)
        text(d, (PW - 20, 278), S.fmt(d_.get('allblk', 0)), 27, HI, True, 'ra')
        s.out.blit(crt(im), X1, 150)

    # -- radar
    def make_radar(s):
        im, d = panel(PW, 600, 'РАДАР СЕТИ / NETWORK RADAR')
        cx, cy, rx, ry = RCX, RCY, RX, RY
        sh = Image.new('L', (PW, 600), 0)
        ImageDraw.Draw(sh).ellipse([cx - rx - 20, cy - ry + 20, cx + rx + 20, cy + ry + 56], fill=215)
        im.paste((0, 0, 0), (0, 0), sh.filter(ImageFilter.GaussianBlur(13)))
        d = ImageDraw.Draw(im)
        ox, oy = rx + 24, ry + 22
        for i in range(22, 0, -1):
            v = 1 - i / 22.0
            d.ellipse([cx - ox, cy - oy + i, cx + ox, cy + oy + i], fill=(int(3 + 18 * v), int(14 + 62 * v), int(4 + 18 * v)))
        ring = Image.new('L', (PW, 600), 0)
        ImageDraw.Draw(ring).ellipse([cx - ox, cy - oy, cx + ox, cy + oy], fill=255)
        ImageDraw.Draw(ring).ellipse([cx - rx - 3, cy - ry - 3, cx + rx + 3, cy + ry + 3], fill=0)
        metal = vgrad(PW, 600, (10, 30, 10), (10, 30, 10))
        md = ImageDraw.Draw(metal)
        for i in range(240):                                  # brushed metal, lit from the top left
            a = i * 1.5
            v = 0.5 + 0.5 * math.cos(math.radians(a - 232))
            v2 = 0.5 + 0.5 * math.cos(math.radians((a - 232) * 3))
            lum = v ** 2 * 0.75 + v2 * 0.25
            md.pieslice([cx - 400, cy - 400, cx + 400, cy + 400], a, a + 2,
                        fill=(int(14 + 130 * lum), int(42 + 190 * lum), int(14 + 112 * lum)))
        im.paste(metal, (0, 0), ring)
        d.ellipse([cx - ox, cy - oy, cx + ox, cy + oy], outline=(150, 235, 125), width=1)
        d.ellipse([cx - rx - 5, cy - ry - 5, cx + rx + 5, cy + ry + 5], outline=(0, 6, 2), width=5)
        for a in range(22, 360, 45):                          # rivets
            x = cx + math.cos(math.radians(a)) * (rx + 13)
            y = cy + math.sin(math.radians(a)) * (ry + 11)
            d.ellipse([x - 6, y - 6, x + 6, y + 6], fill=(6, 28, 8))
            d.ellipse([x - 5, y - 6, x + 3, y + 2], fill=(120, 205, 100))
            d.ellipse([x - 3, y - 4, x, y - 1], fill=(235, 255, 225))
        for i in range(56):                                   # deep concave glass
            f = 1 - i / 56.0
            v = (i / 55.0) ** 1.4
            d.ellipse([cx - rx * f, cy - ry * f, cx + rx * f, cy + ry * f],
                      fill=(int(0 + 5 * v), int(7 + 40 * v), int(2 + 11 * v)))
        for i, f in enumerate((0.2, 0.4, 0.6, 0.8, 1.0)):
            d.ellipse([cx - rx * f, cy - ry * f, cx + rx * f, cy + ry * f], outline=(30, 104, 28), width=1)
        for a in range(0, 360, 30):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            d.line([(cx + ca * rx * 0.2, cy + sa * ry * 0.2), (cx + ca * rx, cy + sa * ry)], fill=(22, 76, 23), width=1)
            text(d, (cx + ca * rx * 0.87, cy + sa * ry * 0.87), f'{(a + 90) % 360:03d}', 13, (56, 150, 46), False, 'mm')
        for a in range(0, 360, 3):
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            ln = 13 if a % 30 == 0 else (9 if a % 15 == 0 else 4)
            d.line([(cx + ca * (rx - ln), cy + sa * (ry - ln)), (cx + ca * rx, cy + sa * ry)], fill=(74, 184, 62), width=1)
        glare = Image.new('L', (PW, 600), 0)
        ImageDraw.Draw(glare).chord([cx - rx * 0.86, cy - ry * 0.95, cx + rx * 0.62, cy + ry * 0.1], 180, 330, fill=30)
        im.paste((180, 255, 200), (0, 0), glare.filter(ImageFilter.GaussianBlur(10)))
        text(d, (20, 556), 'КОНТАКТЫ / CONTACTS', 21, FG)
        text(d, (PW - 20, 556), '● БЛОК / BLOCK', 19, RED, False, 'ra')
        return crt(im, False)

    def intercept(s, dom, ip, now):
        im = Image.new('RGBA', (420, 180), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([4, 4, 415, 175], fill=(30, 0, 0, 235), outline=RED, width=7)
        d.rectangle([15, 15, 404, 164], outline=RED, width=2)
        text(d, (210, 22), 'ПЕРЕХВАТ!', 42, RED, True, 'ma')
        text(d, (210, 74), 'INTERCEPTED: ' + company(dom)[:12], 24, (255, 214, 200), True, 'ma')
        text(d, (210, 110), fit(dom, 18, 370), 18, RED, False, 'ma')
        text(d, (210, 137), fit('цель / target: ' + NAMES.get(ip), 18, 370), 18, (255, 214, 200), False, 'ma')
        s.stamp = im.rotate(5, resample=Image.BICUBIC, expand=True)
        s.stamp_until = now + 7
        s.fresh_stamp = True

    # -- portrait
    def portrait(s, d_, now):
        im, d = panel(PW, 600)
        im.paste(s.face, (12, 12))
        d.rectangle([3, 482, PW - 4, 596], fill=BG)
        text(d, (PW // 2, 486), 'КАРЛ МАРКС · KARL MARX', 25, HI, True, 'ma')
        d.line([(40, 522), (PW - 40, 522)], fill=DIM, width=1)
        ru, en = quote(d_, now)
        text(d, (PW // 2, 532), fit('«' + ru + '»', 21, PW - 24), 21, FG, True, 'ma')
        text(d, (PW // 2, 566), fit(en, 18, PW - 24), 18, DIM, False, 'ma')
        s.out.blit(crt(im, False), X3, 150)

    # -- graph + metrics
    def graph(s, d_):
        im, d = panel(PW, 250, 'СУТОЧНЫЙ ГРАФИК / 24H ACTIVITY')
        hist = d_.get('hist', [[0, 0]] * 48)
        mx = max([h[0] for h in hist] + [1])
        base, top = 150, 54
        for g in range(5):
            y = base - g * (base - top) / 4
            d.line([(20, y), (PW - 20, y)], fill=FAINT, width=1)
        for i, (t, k) in enumerate(hist):
            x = 22 + i * 10.6
            if t:
                y = base - max(3, t / mx * (base - top))
                d.polygon([(x + 7, y), (x + 11, y - 4), (x + 11, base - 4), (x + 7, base)], fill=(16, 62, 16))
                d.rectangle([x, y, x + 7, base], fill=(44, 140, 36))
                d.line([(x, y), (x + 7, y)], fill=FG, width=2)
            if k:
                d.rectangle([x, base - max(3, k / mx * (base - top)), x + 7, base], fill=HI)
        text(d, (20, 154), '-24ч', 17, DIM)
        text(d, (PW // 2, 154), '-12', 17, DIM, False, 'ma')
        text(d, (PW - 20, 154), 'NOW', 17, DIM, False, 'ra')
        text(d, (22, 44), f'МАКС {mx}', 17, DIM)
        total = d_.get('allblk', 0)
        gl = S_goal = goal(total)
        d.line([(12, 178), (PW - 12, 178)], fill=DIM, width=1)
        text(d, (20, 184), 'ПЯТИЛЕТКА / FIVE-YEAR PLAN', 19, HI, True)
        text(d, (PW - 20, 184), f'{S.fmt(total)} / {S.fmt(gl)}', 19, FG, False, 'ra')
        d.rectangle([20, 213, PW - 20, 236], outline=DIM, width=2)
        d.rectangle([23, 216, 23 + (PW - 46) * min(1.0, total / gl), 233], fill=FG)
        text(d, (PW // 2, 225), f'{100.0 * total / gl:.1f}%', 17, HI, True, 'mm')
        s.out.blit(crt(im), X1, 484)

    def targets(s, d_):
        im, d = panel(PW, 216, 'ВРАГИ НАРОДА / ENEMIES')
        rows = enemies()
        mx = max([x[1] for x in rows] + [1])
        for i, (nm, ct) in enumerate(rows):
            y = 46 + i * 33
            d.rectangle([12, y + 2, 12 + (PW - 24) * ct / mx, y + 29], fill=FAINT)
            text(d, (20, y + 3), f'{i + 1}. ' + nm[:24], 21, HI if i == 0 else FG, i == 0)
            text(d, (PW - 20, y + 4), S.fmt(ct), 21, HI, True, 'ra')
        if not rows:
            text(d, (PW // 2, 120), 'ВРАГ НЕ ОБНАРУЖЕН / NO ENEMY', 21, DIM, False, 'mm')
        s.out.blit(crt(im), X1, 750)

    def hosts(s, d_):
        im, d = panel(PW, 216, 'УЗЛЫ / TOP HOSTS')
        rows = merged_hosts(d_)[:5]
        mx = max([x[1] for x in rows] + [1])
        text(d, (PW - 44, 12), 'ВСЕГО  БЛОК', 17, HI, False, 'ra')
        for i, (ip, ct, ck) in enumerate(rows):
            y = 46 + i * 33
            d.rectangle([12, y + 2, 12 + (PW - 24) * ct / mx, y + 29], fill=FAINT)
            text(d, (20, y + 4), ip[:20], 20, FG)
            text(d, (PW - 110, y + 4), S.fmt(ct), 21, FG, False, 'ra')
            text(d, (PW - 20, y + 4), S.fmt(ck), 21, HI, True, 'ra')
        s.out.blit(crt(im), X2, 750)

    def threat(s, d_, now):
        im, d = panel(PW, 216, 'УРОВЕНЬ УГРОЗЫ / THREAT LEVEL')
        lv, ratio = S.level(d_) if 'r5' in d_ else (0, 0)
        col = RED if lv >= 2 else HI
        cx, cy, r = 148, 190, 130
        d.pieslice([cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8], 180, 360, fill=(0, 10, 3), outline=(60, 140, 50), width=3)
        for i in range(24):
            c = RED if i >= 16 else (FG if i >= 8 else (44, 140, 36))
            d.arc([cx - r + 8, cy - r + 8, cx + r - 8, cy + r - 8], 182 + i * 7.33, 187.5 + i * 7.33, fill=c, width=14)
        for i in range(9):
            a = math.radians(180 + i * 22.5)
            d.line([(cx + math.cos(a) * (r - 36), cy + math.sin(a) * (r - 36)),
                    (cx + math.cos(a) * (r - 24), cy + math.sin(a) * (r - 24))], fill=HI, width=2)
        a = math.radians(184 + 172 * min(1.0, ratio / 8.0))
        tip = (cx + math.cos(a) * (r - 16), cy + math.sin(a) * (r - 16))
        side = (math.cos(a + 1.5708) * 7, math.sin(a + 1.5708) * 7)
        d.polygon([(tip[0] + 4, tip[1] + 5), (cx + side[0] + 4, cy + side[1] + 5), (cx - side[0] + 4, cy - side[1] + 5)], fill=(0, 0, 0))
        d.polygon([tip, (cx + side[0], cy + side[1]), (cx - side[0], cy - side[1])], fill=col)
        d.ellipse([cx - 15, cy - 15, cx + 15, cy + 15], fill=(46, 112, 40), outline=HI, width=2)
        d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=(0, 10, 3))
        x = 302
        ru, _, en = S.LV[lv].partition(' / ')
        text(d, (x, 52), ru, 27, col, True)
        text(d, (x, 86), en, 20, col)
        total = d_.get('tot', 0)
        pct = 100.0 * d_.get('blk', 0) / total if total else 0
        text(d, (x, 115), f'{pct:.1f}%', 38, HI, True)
        text(d, (x, 160), 'БЛОК / BLOCK RATE', 17, FG)
        last = [t for t in d_.get('recent', []) if not technical(t)]
        text(d, (x, 186), fit(last[0] if last else '-', 16, PW - x - 14), 16, DIM)
        s.out.blit(crt(im), X3, 750)

    # -- ticker + status
    def status(s, d_):
        im = Image.new('RGB', (1728, 26), BG)
        d = ImageDraw.Draw(im)
        x = 8
        for name, ok in (('ЯДРО/FTL', d_.get('ftl')), ('UNBOUND', d_.get('unb'))):
            d.ellipse([x, 7, x + 13, 20], fill=HI if ok else RED)
            msg = f'{name} {"ОК" if ok else "ОТКАЗ/FAIL"}'
            text(d, (x + 22, 2), msg, 20, FG if ok else RED)
            x += 22 + font(20).getlength(msg) + 36
        text(d, (x, 2), f'ДОМЕНОВ/DOMAINS {S.fmt(d_.get("grav", 0))}     ЦП/CPU {d_.get("temp", 0):.0f}°C', 20, FG)
        text(d, (1720, 2), 'ЩИТ АКТИВЕН / SHIELD ON', 20, HI, True, 'ra')
        s.out.blit(im, 96, 1004)

    # -- poster
    def make_poster(s):
        im = Image.new('RGB', (W, H), BG)
        d = ImageDraw.Draw(im)
        cx, cy = 1330, 530
        for a in range(0, 360, 15):
            d.pieslice([cx - 1600, cy - 1600, cx + 1600, cy + 1600], a, a + 7.5, fill=(5, 38, 10))
        face = marx(690, 790)
        mask = Image.new('L', face.size, 0)
        ImageDraw.Draw(mask).ellipse([6, 6, 684, 784], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(10))
        im.paste(face, (170, 150), mask)
        d.ellipse([170, 150, 860, 940], outline=FG, width=6)
        emb, m = hammer_sickle(720)
        im.paste(emb, (980, 145), m)
        d.rectangle([0, 40, W, 130], fill=FG)
        text(d, (960, 85), 'РАБОЧИЕ ВСЕХ СТРАН, БЛОКИРУЙТЕ РЕКЛАМУ!', 54, BG, True, 'mm')
        d.rectangle([0, 950, W, 1040], fill=FG)
        text(d, (960, 995), 'WORKERS OF THE WORLD, BLOCK ADS!', 54, BG, True, 'mm')
        return crt(im)

    def poster(s, d_, won=0):
        if s.poster_base is None:
            s.poster_base = s.make_poster()
        im = s.poster_base.copy()
        d = ImageDraw.Draw(im)
        d.rectangle([1140, 878, 1810, 936], fill=BG, outline=FG, width=3)
        text(d, (1475, 907), f'ЗАБЛОКИРОВАНО / BLOCKED  {S.fmt(d_.get("allblk", 0))}', 25, HI, True, 'mm')
        if won:
            d.rectangle([0, 950, W, 1040], fill=HI)
            text(d, (960, 995), f'ПЛАН ВЫПОЛНЕН! / PLAN FULFILLED: {S.fmt(won)}', 50, BG, True, 'mm')
        s.out.blit(im, 0, 0)

    def update(s, d_, now):
        hosts = merged_hosts(d_)[:5]
        n = len(radar_hosts(d_)[:9])
        if s.seen.get('contacts') != n:
            s.seen['contacts'] = n
            im = s.radar_base.crop((270, 555, 330, 583))
            text(ImageDraw.Draw(im), (2, 2), str(n), 21, HI, True)
            s.out.blit(im, X2 + 270, 150 + 555)
        for draw, key in ((s.counter, (d_.get('blk'), d_.get('tot'), d_.get('allblk'))),
                          (s.graph, (d_.get('hist'), d_.get('allblk'))),
                          (s.targets, d_.get('blk')),
                          (s.hosts, hosts),
                          (lambda x: s.threat(x, now), (S.level(d_) if 'r5' in d_ else 0, d_.get('tot'), d_.get('blk'))),
                          (s.status, (d_.get('ftl'), d_.get('unb'), d_.get('grav'), round(d_.get('temp', 0))))):
            name = getattr(draw, '__name__', 'threat')
            if s.seen.get(name) != repr(key):
                s.seen[name] = repr(key)
                draw(d_)

    def full(s, d_, now):
        s.seen = {}
        n_contacts = len(radar_hosts(d_)[:9])
        s.header()
        s.clock(d_)
        s.counter(d_)
        s.out.blit(s.radar_base, X2, 150)
        head = Image.new('RGB', (268, 30), FG)
        text(ImageDraw.Draw(head), (10, 3), 'ТЕЛЕТАЙП/TELETYPE', 21, BG, True)
        s.out.blit(head, 96, 972)
        s.portrait(d_, now)
        s.graph(d_)
        s.targets(d_)
        s.hosts(d_)
        s.threat(d_, now)
        s.status(d_)


def clear(out):
    im = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(im)
    for x in range(0, W, 48):
        d.line([(x, 0), (x, H)], fill=(4, 24, 8))
    for y in range(12, H, 48):
        d.line([(0, y), (W, y)], fill=(4, 24, 8))
    out.blit(im, 0, 0)


def glow_sprite(col, core, size=34):
    g = Image.new('L', (size, size), 0)
    c = size // 2
    ImageDraw.Draw(g).ellipse([c - 7, c - 7, c + 7, c + 7], fill=230)
    g = g.filter(ImageFilter.GaussianBlur(4))
    ImageDraw.Draw(g).ellipse([c - core, c - core, c + core, c + core], fill=255)
    return Image.new('RGB', (size, size), col), g


class Animator:
    def __init__(s, out, base):
        s.out = out
        s.run = False
        s.hosts, s.blips = [], []
        s.period = 1
        s.stamp, s.until = None, 0
        s.tape, s.next_tape = None, ['...']
        s.pos = 0
        s.base, s.lit, s.labels = base, None, {}
        s.frames = s.make_frames(base)
        s.prepare_raw()
        lv = ((225, 255, 215), (150, 255, 120), (90, 225, 66), (60, 170, 44), (44, 128, 34))
        s.sprites = [glow_sprite(c, 5) for c in lv]
        s.hot = glow_sprite((255, 92, 60), 6)

    def make_frames(s, base):
        r = RX
        flat = Image.new('RGB', (2 * r, 2 * r), (0, 0, 0))
        d = ImageDraw.Draw(flat)
        for k in range(130, -1, -1):
            v = (1 - k / 131.0) ** 2.6
            d.pieslice([0, 0, 2 * r, 2 * r], -k - 1.6, -k, fill=(int(40 * v), int(190 * v), int(44 * v)))
        halo = Image.new('RGB', flat.size, (0, 0, 0))
        ImageDraw.Draw(halo).line([(r, r), (2 * r - 3, r)], fill=(90, 220, 80), width=9)
        flat = ImageChops.add(flat, halo.filter(ImageFilter.GaussianBlur(5)))
        ImageDraw.Draw(flat).line([(r, r), (2 * r - 2, r)], fill=(232, 255, 220), width=2)
        # faint echoes that only light up while the beam passes over them
        rnd = random.Random(7)
        echo = Image.new('L', (2 * RX, 2 * RY), 0)
        e = ImageDraw.Draw(echo)
        for _ in range(16):
            a, rad = rnd.random() * 6.283, 0.25 + rnd.random() * 0.68
            mx, my = RX + math.cos(a) * RX * rad, RY + math.sin(a) * RY * rad
            for _ in range(rnd.randint(8, 34)):
                x, y = rnd.gauss(mx, 9), rnd.gauss(my, 6)
                if ((x - RX) / RX) ** 2 + ((y - RY) / RY) ** 2 < 0.94:
                    e.ellipse([x, y, x + rnd.randint(1, 4), y + rnd.randint(1, 3)], fill=rnd.randint(110, 255))
        echo = Image.merge('RGB', (echo, echo, echo))
        disc = base.crop(BOX)
        mask = screen_mask().crop((X2 + BOX[0], 150 + BOX[1], X2 + BOX[2], 150 + BOX[3]))
        frames = []
        for i in range(STEPS):
            sw = flat.rotate(-i * 360.0 / STEPS, resample=Image.BILINEAR).resize((2 * RX, 2 * RY), Image.BILINEAR)
            lit = ImageChops.multiply(echo, sw).point(lambda v: min(255, v * 2))
            frames.append(ImageChops.add(ImageChops.add(disc, sw), lit))
        return frames

    def layout(s):
        s.blips = []
        used = []
        for name, ct, last in s.hosts:
            hh = int(hashlib.md5(name.encode()).hexdigest()[:8], 16)
            ang = (hh % 3600) / 10.0
            rad = 0.28 + 0.56 * (((hh >> 12) % 1000) / 1000.0)
            x = RX + math.cos(math.radians(ang)) * RX * rad
            y = RY + math.sin(math.radians(ang)) * RY * rad
            sx, sy = X2 + BOX[0] + x, 150 + BOX[1] + y
            gx, gy = to_glass(sx, sy)
            x, y = x + gx - sx, y + gy - sy
            label = name[:14]
            wd = font(17).getlength(label)
            left = x + 30 + wd > 2 * RX - 6
            tx = x - 24 - wd if left else x + 24
            ty = y - 24
            while any(tx - 8 < b and tx + wd + 8 > a and ty < c + 21 and ty + 21 > c for a, b, c in used):
                ty += 22
            used.append((tx, tx + wd, ty))
            s.blips.append((x, y, ang, last, label, tx, ty, left, wd))

    def prepare_raw(s):
        """Send every radar frame through the tube once; playing them back is then a plain copy."""
        s.raw_dim = s.out.dim
        if s.lit is None:
            scene = s.out.scene.copy()
            scene.paste(s.base, (X2, 150))
            rect = (X2 + BOX[0], 150 + BOX[1], X2 + BOX[2], 150 + BOX[3])
            s.lit = []
            for f in s.frames:
                scene.paste(f, rect[:2])
                s.lit.append(phosphor(bend(scene, rect), rect))
            s.frames = None
        s.raw = [to565(f.point(_NIGHT * 3) if s.raw_dim else f) for f in s.lit]

    def label_image(s, label, col, wd):
        key = (label, col)
        if key not in s.labels:
            im = Image.new('RGB', (int(wd) + 14, 30), (0, 0, 0))
            ImageDraw.Draw(im).text((5, 4), label, font=font(17), fill=col)
            soft = Image.blend(im, ImageChops.offset(im, 2, 0), 0.38)
            glow = soft.filter(ImageFilter.BoxBlur(3)).point(_BLOOM)
            s.labels[key] = ImageChops.screen(soft, glow).point(_GAIN)
        return s.labels[key]

    def blip_rect(s, blip):
        x, y, ang, last, label, tx, ty, left, wd = blip
        return [max(0, int(min(x - 42, tx - 8))), max(0, int(min(y - 38, ty - 5))),
                min(2 * RX, int(max(x + 42, tx + wd + 8))), min(2 * RY, int(max(y + 38, ty + 25)))]

    def draw_blip(s, im, d, blip, th, now, ox, oy):
        x, y, ang, last, label, tx, ty, left, wd = blip
        x, y, tx, ty = x - ox, y - oy, tx - ox, ty - oy
        age = (th - ang) % 360
        if now - last < 20:
            spr, col = s.hot, (255, 110, 80)
            p = (now * 1.3) % 1.0
            d.ellipse([x - 8 - 30 * p, y - 7 - 26 * p, x + 8 + 30 * p, y + 7 + 26 * p], outline=(int(255 - 180 * p), int(80 - 50 * p), 30), width=2)
        else:
            lv = 0 if age < 12 else 1 if age < 45 else 2 if age < 110 else 3 if age < 220 else 4
            spr = s.sprites[lv]
            col = ((225, 255, 215), (170, 255, 140), (110, 235, 85), (80, 200, 62), (62, 165, 48))[lv]
            if age < 36:
                g = 9 + age * 0.55
                f = 1 - age / 36.0
                d.ellipse([x - g, y - g * 0.89, x + g, y + g * 0.89], outline=(int(60 * f), int(30 + 190 * f), int(40 * f)), width=1)
        im.paste(spr[0], (int(x) - 17, int(y) - 17), spr[1])
        ex = tx + wd + 4 if left else tx - 4
        d.line([(x + (-6 if left else 6), y - 5), (ex, ty + 11)], fill=col, width=1)
        li = s.label_image(label, col, wd)
        box = (int(tx) - 5, int(ty) - 4, int(tx) - 5 + li.width, int(ty) - 4 + li.height)
        im.paste(ImageChops.lighter(im.crop(box), li), box)

    def set_stamp(s, stamp, until):
        """Curve it, let it glow and give it the same scanlines, so it sits inside the picture."""
        px, py = RX - stamp.width // 2, RY - stamp.height // 2
        sx, sy = X2 + BOX[0] + px, 150 + BOX[1] + py
        rect = (sx, sy, sx + stamp.width, sy + stamp.height)
        flat = Image.new('RGB', (W, H), (0, 0, 0))
        flat.paste(stamp, (sx, sy), stamp)
        shape = Image.new('RGB', (W, H), (0, 0, 0))
        shape.paste((255, 255, 255), (sx, sy), stamp.getchannel('A'))
        s.stamp = phosphor(bend(flat, rect), rect)
        s.stamp_a = bend(shape, rect).convert('L').filter(ImageFilter.GaussianBlur(1.2))
        s.until = until

    def radar(s, i, now):
        if s.raw_dim != s.out.dim:
            s.prepare_raw()
        th = i * 360.0 / STEPS
        stamp = s.stamp if s.stamp is not None and now < s.until else None
        areas = [s.blip_rect(b) for b in s.blips]
        if stamp is not None:
            px, py = RX - stamp.width // 2, RY - stamp.height // 2
            areas.append([max(0, px), max(0, py), min(2 * RX, px + stamp.width), min(2 * RY, py + stamp.height)])
        merged = []
        for a in areas:                      # overlapping areas must be drawn as one
            again = True
            while again:
                again = False
                for m in merged:
                    if a[0] < m[2] and a[2] > m[0] and a[1] < m[3] and a[3] > m[1]:
                        a = [min(a[0], m[0]), min(a[1], m[1]), max(a[2], m[2]), max(a[3], m[3])]
                        merged.remove(m)
                        again = True
                        break
            merged.append(a)
        buf = bytearray(s.raw[i])
        row = 4 * RX
        for x0, y0, x1, y1 in merged:
            patch = s.lit[i].crop((x0, y0, x1, y1))
            d = ImageDraw.Draw(patch)
            for blip in s.blips:
                if x0 <= blip[0] < x1 and y0 <= blip[1] < y1:
                    s.draw_blip(patch, d, blip, th, now, x0, y0)
            if stamp is not None:
                patch.paste(stamp, (px - x0, py - y0), s.stamp_a)
            if s.raw_dim:
                patch = patch.point(_NIGHT * 3)
            data = to565(patch)
            n = (x1 - x0) * 2
            for r in range(y1 - y0):
                off = (y0 + r) * row + x0 * 2
                buf[off:off + n] = data[r * n:(r + 1) * n]
        s.out.put_raw(buf, 2 * RX, 2 * RY, X2 + BOX[0], 150 + BOX[1])

    def make_tape(s):
        msg = '   ///   '.join(s.next_tape) + '   ///   '
        wd = int(font(21).getlength(msg))
        reps = 1460 // max(1, wd) + 2
        strip = Image.new('RGB', (wd * reps, 30), FAINT)
        text(ImageDraw.Draw(strip), (0, 3), msg * reps, 21, FG)
        # the scanlines only depend on the screen row, so they can be baked into the moving strip
        soft = Image.blend(strip, ImageChops.offset(strip, 2, 0), 0.38)
        glow = soft.filter(ImageFilter.BoxBlur(3)).point(_BLOOM)
        rows = beam_rows().crop((0, 972, 1, 1002)).resize((strip.width, 30), Image.NEAREST)
        strip = ImageChops.screen(ImageChops.multiply(soft, rows), glow)
        s.tape_dim = s.out.dim
        if s.tape_dim:
            strip = strip.point(_NIGHT * 3)
        s.tape, s.tape_w, s.period, s.words, s.next_tape = to565(strip), strip.width, wd, s.next_tape, None

    def ticker(s):
        if s.tape is not None and s.tape_dim != s.out.dim:
            s.next_tape = s.next_tape or s.words
            s.tape = None
        if s.tape is None or (s.next_tape is not None and s.pos >= s.period):
            s.make_tape()
            s.pos = 0
        s.pos %= s.period
        row, a, n = s.tape_w * 2, s.pos * 2, 1460 * 2
        view = memoryview(s.tape)
        buf = b''.join(view[r * row + a:r * row + a + n] for r in range(30))
        for k in range(0, 1460, 73):
            w = min(73, 1460 - k)
            gx, gy = to_glass(96 + 268 + k + w / 2, 987)
            part = b''.join(buf[r * n + k * 2:r * n + (k + w) * 2] for r in range(30))
            s.out.put_raw(part, w, 30, int(round(gx - w / 2)), int(round(gy - 15)))
        s.pos += 3

    def apply(s, msg):
        s.out.dim, s.out.shift = msg['dim'], msg['shift']
        if msg.get('stamp') is not None:
            s.set_stamp(msg['stamp'], msg['until'])
            s.out.tube.kick()
        if msg['hosts'] is not None:
            changed = [h[0] for h in msg['hosts']] != [h[0] for h in s.hosts] or msg['hosts'] != s.hosts
            s.hosts = msg['hosts']
            if changed:
                s.layout()
        if msg['ticker'] is not None and msg['ticker'] != getattr(s, 'last_list', None):
            s.last_list = s.next_tape = msg['ticker']
        starting = msg['run'] and not s.run
        if msg['run'] != s.run:
            s.out.tube.kick()
        s.run = msg['run']


def animate(conn, out, base):
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    t0 = time.monotonic()
    a = Animator(out, base)
    print(f'radar ready in {time.monotonic() - t0:.0f} s', flush=True)
    conn.send('ready')
    tick, step = 0, 0
    nxt = time.monotonic()
    while True:
        while conn.poll(0):
            a.apply(conn.recv())
            conn.send(True)
        if a.run:
            a.ticker()
        if tick % 2 == 0 and a.run:
            a.radar(step, time.time())
            step = (step + 1) % STEPS
        if tick % 2 == 1:          # faults move at 15 pictures a second, between two radar pictures
            a.out.animate_tube()
        tick += 1
        nxt += 1.0 / FPS
        delay = nxt - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        elif delay < -0.5:
            nxt = time.monotonic()


def boot(out):
    im = Image.new('RGB', (W, H), BG)
    y = 300
    for i, t in enumerate(('СЕТЕВОЙ ЩИТ  v2.0', 'ИНИЦИАЛИЗАЦИЯ ЯДРА / INITIALIZING CORE ....', 'ПРОВЕРКА UNBOUND / UNBOUND CHECK ..........',
                           'ЗАГРУЗКА СПИСКОВ / LOADING BLOCKLISTS .....', 'ВЫЗОВ ТОВАРИЩА МАРКСА / SUMMONING MARX ....')):
        text(ImageDraw.Draw(im), (440, y), t, 34, HI if i == 0 else FG, i == 0)
        out.blit(im, 0, 0)
        y += 80
        time.sleep(0.4)


POSTER_EVERY, POSTER_FOR = 60, 10
EURO_PER_BLOCK = 0.003     # rough value of one ad or tracker request to the advertiser side


def main():
    ip = (S.sh(['hostname', '-I']).split() or ['?'])[0]
    data = S.Data()
    if '--png' in sys.argv:
        out = PNGOut()
        dash = Dash(out, ip)
        d = data.refresh(True)
        if '--poster' in sys.argv:
            dash.poster(d, 1000 if '--demo' in sys.argv else 0)
        else:
            if '--demo' in sys.argv:
                dash.intercept('ads.tiktok.com', '192.0.2.11', time.time())
            clear(out)
            dash.full(d, time.time())
            a = Animator(out, dash.radar_base)
            a.hosts = [(NAMES.get(ip), ct, last) for ip, ct, ck, last in radar_hosts(d)[:9]]
            a.layout()
            a.next_tape = [x for x in d.get('recent', []) if not technical(x)] or ['-']
            if '--demo' in sys.argv:
                a.set_stamp(dash.stamp, time.time() + 9)
            a.radar(38, time.time())
            a.ticker()
        out.img.save(sys.stdout.buffer, 'PNG')
        return

    out = FB('/dev/fb0')
    tty = os.open('/dev/tty1', os.O_RDWR)
    KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0, 1

    def bye(*a):
        data.save()
        fcntl.ioctl(tty, KDSETMODE, KD_TEXT)
        sys.exit(0)

    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    fcntl.ioctl(tty, KDSETMODE, KD_GRAPHICS)
    try:
        clear(out)
        boot(out)
        dash = Dash(out, ip)
        d = data.refresh(True)
        clear(out)
        watch = Watch()
        watch.poll()
        mode = None
        t_data = t_clock = t_radar = t_quote = t_shift = 0
        party_until, won, last_goal, last_stamp = 0, 0, goal(d.get('allblk', 0)), 0
        start = t_shift = time.time()
        ctx = multiprocessing.get_context('fork')
        screen_mask()
        conn, child = ctx.Pipe()
        proc = ctx.Process(target=animate, args=(child, out, dash.radar_base), daemon=True)
        proc.start()
        if not conn.poll(300):          # the radar pictures take a while to develop
            raise RuntimeError('animator did not start')
        conn.recv()

        def tell(run, stamp=False):
            if not proc.is_alive():
                raise RuntimeError('animator stopped')
            conn.send({'run': run, 'dim': out.dim, 'shift': out.shift,
                       'hosts': [(NAMES.get(ip), ct, last) for ip, ct, ck, last in radar_hosts(d)[:9]],
                       'ticker': [x for x in d.get('recent', []) if not technical(x)] or ['НЕТ ДАННЫХ / NO DATA'],
                       'stamp': dash.stamp if stamp else None, 'until': dash.stamp_until})
            if not conn.poll(30):
                raise RuntimeError('animator not answering')
            conn.recv()

        while True:
            now = time.time()
            night = is_night()
            if night != out.dim:
                out.dim, mode = night, None
            if now - t_shift >= 300:       # burn-in protection: move the picture a few pixels
                t_shift = now
                tell(False)
                out.shift = (random.randint(-8, 8), random.randint(-5, 5))
                clear(out)
                mode = None
            if now < party_until:
                want = 'party'
            elif not night and (now - start) % POSTER_EVERY > POSTER_EVERY - POSTER_FOR:
                want = 'poster'
            else:
                want = 'dash'
            if want != mode:
                mode = want
                tell(False)
                if mode == 'party':
                    dash.poster(d, won)
                elif mode == 'poster':
                    dash.poster(d)
                else:
                    clear(out)
                    dash.full(d, now)
                    t_data = t_clock = t_quote = now
                    tell(True)
            if now - t_data >= 2:
                d = data.refresh()
                hit = watch.poll()
                if hit and not technical(hit[0]) and now - last_stamp > 20 and mode == 'dash':
                    dash.intercept(hit[0], hit[1], now)
                    last_stamp = now
                g = goal(d.get('allblk', 0))
                if g > last_goal:
                    won, last_goal, party_until = last_goal, g, now + 30
                if mode == 'dash':
                    dash.update(d, now)
                    tell(True, dash.fresh_stamp)
                    dash.fresh_stamp = False
                t_data = now
            if mode == 'dash':
                if now - t_quote >= 20:
                    dash.portrait(d, now)
                    t_quote = now
                if now - t_clock >= 1:
                    dash.clock(d)
                    t_clock = now
            time.sleep(0.1)
    finally:
        fcntl.ioctl(tty, KDSETMODE, KD_TEXT)


if __name__ == '__main__':
    main()
