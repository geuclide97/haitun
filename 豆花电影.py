# coding=utf-8
import sys
import re
import json
import hashlib
sys.path.append('..')
from base.spider import Spider

try:
    import requests
except ImportError:
    requests = None

# 全局缓存：attack_key 只解一次；线路选集跨实例复用
_ATTACK_KEY = None
_LINE_CACHE = {}
_PROXY_SESS = None
_PROXY_BASE = 'http://127.0.0.1:9978/proxy?do=py&url='


def _proxy_sess():
    global _PROXY_SESS
    if _PROXY_SESS is None:
        _PROXY_SESS = requests.Session()
        _PROXY_SESS.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36'})
    return _PROXY_SESS


class Spider(Spider):
    def __init__(self):
        self.host = 'https://dhvideo.cc'
        self.ua = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        self.session = None

    def getName(self):
        return '豆花电影'

    def getDependence(self):
        return ['requests']

    def setExtendInfo(self, info):
        pass

    def init(self, extend=''):
        if isinstance(extend, dict):
            host = extend.get('host') if extend else None
        else:
            try:
                host = json.loads(extend).get('host') if extend else None
            except Exception:
                host = extend if extend else None
        if host and str(host).startswith('http'):
            self.host = str(host).rstrip('/')

    def isVideoFormat(self, url):
        return '.m3u8' in url or '.mp4' in url

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        # 本地代理：1) 清洗 m3u8 中每个分片间多余的 EXT-X-DISCONTINUITY
        # 2) 分片也走本地代理，用长连接池复用到源站的连接，
        #    避免 IJK 每片新建 TCP+TLS（拖进度条慢的根源）
        try:
            url = param.get('url', '')
            if isinstance(param.get('header'), str):
                header = json.loads(param['header'])
            else:
                header = param.get('header') or {}
            if not header:
                header = {'User-Agent': self.ua}
            s = _proxy_sess()
            r = s.get(url, headers=header, timeout=20)
            ctype = r.headers.get('Content-Type', '')
            text = None
            if 'mpegurl' in ctype or b'#EXTM3U' in r.content[:200]:
                text = r.content.decode('utf-8', errors='replace')
            if text is not None:
                from urllib.parse import urlparse, quote
                pu = urlparse(url)
                origin = pu.scheme + '://' + pu.netloc
                out = []
                for ln in text.split('\n'):
                    st = ln.strip()
                    if st == '#EXT-X-DISCONTINUITY':
                        continue
                    if st and not st.startswith('#'):
                        full = st if st.startswith('http') else (origin + (st if st.startswith('/') else '/' + st))
                        ln = _PROXY_BASE + quote(full, safe='')
                    out.append(ln)
                return [200, 'application/vnd.apple.mpegurl', '\n'.join(out)]
            return [200, ctype or 'application/octet-stream', r.content]
        except Exception as e:
            self.log(str(e))
            return [500, 'text/plain', '']

    def destroy(self):
        pass

    # ---------- 网络层 ----------
    def _sess(self):
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({
                'User-Agent': self.ua,
                'Referer': self.host + '/',
            })
        return self.session

    def _solve(self, html):
        global _ATTACK_KEY
        m1 = re.search(r"var hash = '([0-9a-f]{40})'", html)
        m2 = re.search(r"var target = '([0-9a-f]{40})'", html)
        if not m1 or not m2:
            return None
        h = m1.group(1)
        t = m2.group(1)
        for i in range(10000000):
            if hashlib.sha1((h + str(i)).encode()).hexdigest() == t:
                _ATTACK_KEY = i
                return i
        return None

    def _get(self, url):
        s = self._sess()
        if _ATTACK_KEY is not None and 'attack_key' not in url:
            s.cookies.set('attack_key', str(_ATTACK_KEY), domain='dhvideo.cc')
        r = s.get(url, timeout=15)
        r.encoding = 'utf-8'
        if 'passChallenge' in r.text:
            key = self._solve(r.text)
            if key is None:
                return r.text
            s.cookies.set('attack_key', str(key), domain='dhvideo.cc')
            sep = '&' if '?' in url else '?'
            r = s.get(url + sep + 'attack_key=' + str(key), timeout=15)
            r.encoding = 'utf-8'
        return r.text

    # ---------- 列表解析 ----------
    def _parse_list(self, html):
        vods = []
        pat = re.compile(
            r'<a href="(/(?:movie|tv)/[^"]+?\.html)"[^>]*class="relative[^"]*"[^>]*>.*?'
            r'data-src="([^"]+)"[^>]*>.*?'
            r'<span class="bg-black/60[^"]*">\s*(.*?)\s*</span>',
            re.S)
        altpat = re.compile(r'alt="([^"]+)"')
        seen = set()
        for m in pat.finditer(html):
            href, pic, remark = m.group(1), m.group(2), m.group(3)
            if href in seen:
                continue
            seen.add(href)
            seg = html[m.start():m.end() + 200]
            am = altpat.search(html[m.start():m.start() + 500])
            name = am.group(1).strip() if am else ''
            if pic.startswith('/'):
                pic = self.host + pic
            vods.append({
                'vod_id': href,
                'vod_name': name,
                'vod_pic': pic,
                'vod_remarks': remark.strip(),
            })
        return vods

    def _unescape(self, t):
        # 模拟 JS 字符串转义：\\ -> \，\uXXXX -> 字符，\/ -> /
        t = t.replace('\\\\', '\x00')
        t = re.sub(r'\\u([0-9a-fA-F]{4})', lambda m: chr(int(m.group(1), 16)), t)
        t = t.replace('\\/', '/')
        return t.replace('\x00', '\\')

    def _api2play(self, apiurl):
        if apiurl.startswith('/'):
            em = re.search(r'[?&]url=([0-9a-f]+)', apiurl)
            if em:
                return 'https://box.dyrs.com.de/api/m3u8?id=' + em.group(1)
            return self.host + apiurl
        return apiurl

    def _line_urls(self, href):
        # 抓一次播放页，解析出该线路所有剧集的真实播放地址（aa=当前集, nexturl=后续集）
        if href in _LINE_CACHE:
            return _LINE_CACHE[href]
        out = []
        try:
            url = href
            if url.startswith('/'):
                url = self.host + url
            html = self._get(url)
            am = re.search(r"aa:\s*JSON\.parse\('(\{.*?\})'\)", html, re.S)
            if am:
                t = self._unescape(am.group(1))
                obj = json.loads(t)
                if obj.get('url'):
                    out.append((obj.get('title', ''), self._api2play(obj['url'])))
            nm = re.search(r"nexturl:\s*JSON\.parse\('(\[.*?\])'\)", html, re.S)
            if nm:
                t = self._unescape(nm.group(1))
                for obj in json.loads(t):
                    if obj.get('url'):
                        out.append((obj.get('title', ''), self._api2play(obj['url'])))
        except Exception as e:
            self.log(str(e))
        _LINE_CACHE[href] = out
        return out

    # ---------- TVBox 接口 ----------
    def homeContent(self, filter):
        result = {}
        classes = [
            {'type_name': '电影', 'type_id': 'dianying'},
            {'type_name': '电视剧', 'type_id': 'dianshiju'},
            {'type_name': '综艺', 'type_id': 'zongyi'},
            {'type_name': '动漫', 'type_id': 'dongman'},
            {'type_name': '短剧', 'type_id': 'duanju'},
        ]
        result['class'] = classes
        return result

    def homeVideoContent(self):
        try:
            html = self._get(self.host + '/')
            return {'list': self._parse_list(html)}
        except Exception as e:
            self.log(str(e))
            return {'list': []}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = int(pg) - 1
            if page < 0:
                page = 0
            url = self.host + '/' + tid + '.html?page=' + str(page) + '&sort_field=play_hot'
            html = self._get(url)
            vods = self._parse_list(html)
            pgcount = 9999 if len(vods) > 0 else int(pg)
            return {
                'list': vods,
                'page': int(pg),
                'pagecount': pgcount,
                'limit': 24,
                'total': 999999,
            }
        except Exception as e:
            self.log(str(e))
            return {'list': [], 'page': int(pg), 'pagecount': 1, 'limit': 24, 'total': 0}

    def detailContent(self, ids):
        try:
            path = ids[0]
            html = self._get(self.host + path)
            nm = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S)
            name = nm.group(1).strip() if nm else ''
            mid = re.search(r'/(?:movie|tv)/([0-9a-f]+)-', path)
            pic = ''
            if mid:
                pic = self.host + '/img/id/' + mid.group(1) + '.jpg'
            dm = re.search(r'<meta name="description" content="([^"]*)"', html)
            desc = dm.group(1).strip() if dm else ''
            ym = re.search(r'(19|20)\d{2}', desc)
            year = ym.group(0) if ym else ''
            rm = re.search(r'<title>[^_]*_([^_]+)_', html)
            remark = rm.group(1).strip() if rm else ''

            epat = re.compile(
                r'<a href="([^"]+?)"\s+class="[^"]*episode-button[^"]*"\s+data-origin="([^"]+)"\s+data-title="([^"]+)"',
                re.S)
            lines = {}
            order = []
            first_href = {}
            for m in epat.finditer(html):
                href, origin, title = m.group(1), m.group(2), m.group(3)
                href = href.replace('&amp;', '&')
                href = re.sub(r'([?&])attack_key=\d+&?', r'\1', href)
                href = re.sub(r'\?&', '?', href).rstrip('?&')
                if origin not in lines:
                    lines[origin] = []
                    order.append(origin)
                    first_href[origin] = href
                lines[origin].append((title, href))
            # 预取每条线路的真实播放地址，播放时无需再抓页面
            for origin in order:
                direct = self._line_urls(first_href[origin])
                if len(direct) >= len(lines[origin]):
                    eps = direct
                else:
                    eps = lines[origin]
                lines[origin] = [t + '$' + u for t, u in eps]
            play_from = '$$$'.join(order)
            play_url = '$$$'.join(['#'.join(lines[o]) for o in order])
            vod = {
                'vod_id': path,
                'vod_name': name,
                'vod_pic': pic,
                'vod_remarks': remark,
                'vod_year': year,
                'vod_content': desc,
                'vod_play_from': play_from,
                'vod_play_url': play_url,
                'type_name': '',
            }
            return {'list': [vod]}
        except Exception as e:
            self.log(str(e))
            return {'list': []}

    def searchContent(self, key, quick, pg='1'):
        try:
            from urllib.parse import quote
            url = self.host + '/s?q=' + quote(key)
            html = self._get(url)
            return {'list': self._parse_list(html)}
        except Exception as e:
            self.log(str(e))
            return {'list': []}

    def playerContent(self, flag, id, vipFlags):
        try:
            header = json.dumps({'User-Agent': self.ua, 'Referer': self.host + '/'})
            # 详情页已预取为真实播放地址，直接返回，起播零额外请求
            if id.startswith('http'):
                play = id
            else:
                url = id
                if url.startswith('/'):
                    url = self.host + url
                html = self._get(url)
                m = re.search(r"aa:\s*JSON\.parse\('(\{.*?\})'\)", html, re.S)
                play = ''
                if m:
                    jtxt = self._unescape(m.group(1))
                    try:
                        obj = json.loads(jtxt)
                        play = obj.get('url', '')
                    except Exception:
                        pass
                if play:
                    play = self._api2play(play)
                if not play:
                    play = url
            # box 中转线的 m3u8 走本地代理清洗 DISCONTINUITY，拖放更流畅
            if 'box.dyrs.com.de/api/m3u8' in play:
                from urllib.parse import quote
                play = 'http://127.0.0.1:9978/proxy?do=py&url=' + quote(play, safe='') + '&header=' + quote(header, safe='')
            return {
                'parse': 0,
                'playUrl': '',
                'url': play,
                'header': header,
            }
        except Exception as e:
            self.log(str(e))
            return {'parse': 0, 'playUrl': '', 'url': id}
