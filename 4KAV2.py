# -*- coding: utf-8 -*-
# by @嗷呜  (stdlib-only + requests first; no pyquery/lxml dependency)
import sys
import re
import time
from html.parser import HTMLParser

sys.path.append('..')
from base.spider import Spider

_CACHE = {}
_LAST_REQUEST = [0.0]


def _throttle():
    wait = 0.35 - (time.time() - _LAST_REQUEST[0])
    if wait > 0:
        time.sleep(wait)
    _LAST_REQUEST[0] = time.time()


class _Node(object):
    __slots__ = ('tag', 'attrs', 'children', 'own_text')

    def __init__(self, tag, attrs=None):
        self.tag = tag
        self.attrs = attrs or {}
        self.children = []
        self.own_text = []


class _DomBuilder(HTMLParser):
    _VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input',
             'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.root = _Node('#document')
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, {k.lower(): (v if v is not None else '') for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in self._VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = _Node(tag, {k.lower(): (v if v is not None else '') for k, v in attrs})
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if data:
            self.stack[-1].own_text.append(data)


def _parse(html):
    b = _DomBuilder()
    try:
        b.feed(html or '')
        b.close()
    except Exception:
        pass
    return b.root


def _walk(node):
    for c in node.children:
        yield c
        for d in _walk(c):
            yield d


def _match(node, tag=None, cls=None, id_=None):
    if tag and node.tag != tag:
        return False
    if id_ and node.attrs.get('id') != id_:
        return False
    if cls and cls not in (node.attrs.get('class') or '').split():
        return False
    return True


def _find(node, tag=None, cls=None, id_=None):
    if node is None:
        return None
    for c in _walk(node):
        if _match(c, tag, cls, id_):
            return c
    return None


def _find_all(node, tag=None, cls=None, id_=None):
    if node is None:
        return []
    return [c for c in _walk(node) if _match(c, tag, cls, id_)]


def _text(node):
    if node is None:
        return ''
    parts = []

    def walk(n):
        if n.own_text:
            parts.append(''.join(n.own_text))
        for c in n.children:
            walk(c)

    walk(node)
    return re.sub(r'\s+', ' ', ' '.join(parts)).strip()


class Spider(Spider):

    def init(self, extend=""):
        pass

    def getName(self):
        pass

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    headers = {
        'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7',
        'accept-language': 'zh-CN,zh;q=0.9,en;q=0.8',
        'sec-ch-ua': '"Not/A)Brand";v="8", "Chromium";v="134", "Google Chrome";v="134"',
        'sec-ch-ua-platform': '"macOS"',
        'sec-fetch-dest': 'document',
        'user-agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.8 Mobile/15E148 Safari/604.1'
    }

    _HEADER_SETS = [
        headers,
        {
            'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
            'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
            'accept-language': 'zh-CN,zh;q=0.9,en;q=0.8',
        },
        {
            'user-agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.8 Mobile/15E148 Safari/604.1',
            'accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'accept-language': 'zh-CN,zh;q=0.9',
        },
    ]

    host = "https://4k-av.com"

    def _get_text(self, url, headers):
        _throttle()
        self._last_status = 0
        # 1) requests（与其它可用源一致）
        try:
            import requests
            r = requests.get(url, headers=headers, timeout=20)
            self._last_status = r.status_code
            return r.text or ''
        except Exception:
            pass
        # 2) TVBox self.fetch
        try:
            r = self.fetch(url, headers=headers)
            self._last_status = getattr(r, 'status_code', 200) or 200
            t = getattr(r, 'text', None)
            if t is None:
                c = getattr(r, 'content', None)
                if isinstance(c, (bytes, bytearray)):
                    t = c.decode('utf-8', 'replace')
                else:
                    t = str(r) if r else ''
            if t:
                return str(t)
        except Exception:
            pass
        # 3) urllib 兜底
        try:
            import urllib.request
            import urllib.error
            import ssl
            import gzip
            req = urllib.request.Request(url, headers=headers)
            ctx = ssl.create_default_context()
            r = urllib.request.urlopen(req, timeout=20, context=ctx)
            self._last_status = getattr(r, 'status', 200)
            data = r.read()
            if 'gzip' in (r.headers.get('Content-Encoding') or '').lower():
                data = gzip.decompress(data)
            return data.decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            self._last_status = e.code
        except Exception:
            pass
        return ''

    def _load(self, path=''):
        url = path if path.startswith('http') else self.host + path
        now = time.time()
        self._forbidden = False
        hit = _CACHE.get(url)
        if hit and hit[0] > now:
            return _parse(hit[1])
        fallback = ''
        for idx, hdrs in enumerate(self._HEADER_SETS):
            if idx:
                time.sleep(0.4)
            try:
                text = self._get_text(url, hdrs)
            except Exception:
                text = ''
            if getattr(self, '_last_status', 0) == 403:
                self._forbidden = True
            if not text:
                continue
            ok = ('MainContent' in text) or ('cate_list' in text)
            if ok and '403 Forbidden' not in text[:3000]:
                _CACHE[url] = (now + 60, text)
                return _parse(text)
            if len(text) > len(fallback):
                fallback = text
        if fallback and 'MainContent' in fallback:
            return _parse(fallback)
        return _parse('')

    def homeContent(self, filter):
        data = self._load()
        result = {}
        classes = []
        cat = _find(data, id_='category')
        if cat is not None:
            for li in _find_all(cat, tag='li'):
                a = _find(li, tag='a')
                href = a.attrs.get('href', '') if a is not None else ''
                name = _text(li)
                if href and name and '/av/' not in href:
                    classes.append({
                        'type_name': name,
                        'type_id': href
                    })
        if not classes:
            if getattr(self, '_forbidden', False):
                classes = [{'type_name': '4KAV 源站403限流·稍后重试', 'type_id': '__403__'}]
            else:
                classes = [{'type_name': '4KAV 加载失败·稍后重试', 'type_id': '__error__'}]
        result['class'] = classes
        box = _find(data, id_='MainContent_scrollul')
        ul = _find(box, tag='ul') if box is not None else None
        items = _find_all(ul, tag='li') if ul is not None else []
        result['list'] = self.getlist(items, 'poster_span')
        return result

    def homeVideoContent(self):
        pass

    def categoryContent(self, tid, pg, filter, extend):
        data = self._load("%spage-%s.html" % (tid, pg))
        box = _find(data, id_='MainContent_newestlist')
        items = self.getlist(_find_all(box, cls='NTMitem'))
        if not items:
            if getattr(self, '_forbidden', False):
                items = [{'vod_id': '', 'vod_name': '4KAV 源站403限流，请稍后重试', 'vod_pic': '', 'vod_remarks': '403'}]
            else:
                items = [{'vod_id': '', 'vod_name': '4KAV 分类加载失败，请稍后重试', 'vod_pic': '', 'vod_remarks': ''}]
        result = {}
        result['list'] = items
        result['page'] = pg
        result['pagecount'] = 9999
        result['limit'] = 90
        result['total'] = 999999
        return result

    def detailContent(self, ids):
        vid = ids[0]
        data = self._load(vid)
        v = _find(data, id_='videoinfo')
        head = _find(data, id_='tophead')
        h1 = _find(head, tag='h1') if head is not None else None
        vod_name = _text(h1).split(' ')[0] if _text(h1) else ''
        tags_box = _find(v, id_='MainContent_tags') if v is not None else None
        year_box = _find(v, id_='MainContent_videodetail') if v is not None else None
        title_box = _find(v, id_='MainContent_titleh12') if v is not None else None
        vod = {
            'vod_name': vod_name,
            'type_name': ' '.join(_text(a) for a in _find_all(tags_box, tag='a')),
            'vod_year': ' '.join(_text(a) for a in _find_all(year_box, tag='a')),
            'vod_remarks': _text(_find(title_box, tag='h2')) if title_box is not None else '',
            'vod_content': ' '.join(_text(p) for p in _find_all(v, tag='p', cls='cnline')),
            'vod_play_from': '4KAV',
            'vod_play_url': ''
        }
        rt = _find(data, id_='rtlist')
        lis = _find_all(rt, tag='li') if rt is not None else []
        if lis:
            first_label = _text(_find(lis[0], tag='span'))
            jn = (vod_name + '_') if 'EP0' in first_label else ''
            c = []
            for li in lis[1:]:
                sp = _find(li, tag='span')
                a = _find(li, tag='a')
                c.append("%s$%s" % (_text(sp), a.attrs.get('href', '') if a is not None else ''))
            c.insert(0, "%s%s$%s" % (jn, first_label, vid))
            vod['vod_play_url'] = '#'.join(c)
        else:
            vod['vod_play_url'] = "%s$%s" % (vod_name, vid)
        return {'list': [vod]}

    def _searchContent_raw(self, key, quick, pg="1"):
        try:
            from urllib.parse import quote
            q = quote(str(key or ''))
        except Exception:
            q = key
        data = self._load("/s?u=%s" % q)
        box = _find(data, id_='MainContent_newestlist')
        return {'list': self.getlist(_find_all(box, cls='NTMitem'))}

    def playerContent(self, flag, id, vipFlags):
        data = self._load(id)
        win = _find(data, id_='MainContent_videowindow')
        src = _find(win, tag='source') if win is not None else None
        url = src.attrs.get('src', '') if src is not None else ''
        if url:
            p = 0
        else:
            p = 1
            url = self.host + id
        headers = {
            'origin': self.host,
            'referer': '%s/' % self.host,
            'sec-ch-ua-platform': '"macOS"',
            'user-agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.8 Mobile/15E148 Safari/604.1',
        }
        return {'parse': p, 'url': url, 'header': headers}

    def localProxy(self, param):
        pass

    def liveContent(self, url):
        pass

    def getlist(self, items, y='resyear'):
        videos = []
        for i in items or []:
            title_box = _find(i, cls='title')
            h2 = _find(title_box, tag='h2') if title_box is not None else None
            a = _find(title_box, tag='a') if title_box is not None else None
            ns = _text(h2).split(' ') if h2 is not None else ['']
            poster = _find(i, cls='poster')
            img = _find(poster, tag='img') if poster is not None else None
            if y == 'poster_span':
                y_node = _find(poster, tag='span') if poster is not None else None
            else:
                resyear = _find(i, cls='resyear')
                y_node = None
                for lab in _find_all(resyear, tag='label'):
                    if (lab.attrs.get('title') or '') == '分辨率':
                        y_node = lab
                        break
            videos.append({
                'vod_id': a.attrs.get('href', '') if a is not None else '',
                'vod_name': ns[0] if ns else '',
                'vod_pic': img.attrs.get('src', '') if img is not None else '',
                'vod_remarks': ns[-1] if len(ns) > 1 else '',
                'vod_year': _text(y_node)
            })
        return videos

    def searchContent(self, key, quick, pg="1"):
        data = self._searchContent_raw(key, quick, pg)
        if not data.get('list') and getattr(self, '_forbidden', False):
            data['list'] = [{'vod_id': '', 'vod_name': '4KAV 源站403限流，请稍后重试', 'vod_pic': '', 'vod_remarks': '403'}]
        return self._normalize_page(data, pg)

    def _normalize_page(self, data, pg):
        if not isinstance(data, dict):
            data = {"list": data if isinstance(data, list) else []}
        if not isinstance(data.get("list"), list):
            data["list"] = []
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        if not data.get("page"):
            data["page"] = page
        if not data.get("limit"):
            data["limit"] = len(data["list"])
        if not data.get("pagecount"):
            data["pagecount"] = page + 1 if data["list"] else page
        return data
