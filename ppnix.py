# -*- coding: utf-8 -*-

import sys
import re
import html
import time
import base64
import threading
from collections import OrderedDict
from urllib.parse import quote, urljoin

import requests
import urllib3
from lxml import etree

sys.path.append('..')
from base.spider import Spider

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class Spider(Spider):

    HOST = 'https://www.ppnix.com'
    LANG = '/cn'
    PAGE_SIZE = 36

    # ipfs.ppnix.com 是随机 302 跳板（每次落到不同公共网关，速度抖动 800~2300ms/片）。
    # 固定走某个数字子域会命中同一个稳定网关且连接可复用（实测 ~300ms/片）。
    # 取最快的 2 个子域交替分配分片，双网关并行带宽。
    SEG_HOST_CANDIDATES = ('13', '3', '11', '1', '20', '5', '7', '9', '15', '17')
    SEG_HOST_TTL = 600          # 测速结果缓存 15 分钟
    SEG_HOST_COUNT = 3          # 取最快的几个子域
    M3U8_CACHE_MAX = 16         # 代理 m3u8 LRU 上限（单片 m3u8 约 400KB）
    # 默认快子域（历史实测最快且稳定），首屏立即可用，后台再精测，避免起播等待
    DEFAULT_SEG_HOSTS = ('https://15.ppnix.com', 'https://13.ppnix.com', 'https://5.ppnix.com')

    CLASSES = (
        ('电影', 'movie'),
        ('电视剧', 'tv'),
    )

    GENRES_MOVIE = (
        ('动作', '动作'), ('喜剧', '喜剧'), ('剧情', '剧情'), ('惊悚', '惊悚'),
        ('爱情', '爱情'), ('犯罪', '犯罪'), ('冒险', '冒险'), ('恐怖', '恐怖'),
        ('悬疑', '悬疑'), ('奇幻', '奇幻'), ('科幻', '科幻'), ('家庭', '家庭'),
        ('动画', '动画'), ('传记', '传记'), ('历史', '历史'), ('战争', '战争'),
        ('音乐', '音乐'), ('运动', '运动'), ('歌舞', '歌舞'), ('纪录', '纪录'),
        ('西部', '西部'), ('短片', '短片'),
    )

    GENRES_TV = (
        ('剧情', '剧情'), ('惊悚', '惊悚'), ('悬疑', '悬疑'), ('犯罪', '犯罪'),
        ('动作', '动作'), ('喜剧', '喜剧'), ('爱情', '爱情'), ('奇幻', '奇幻'),
        ('科幻', '科幻'), ('冒险', '冒险'), ('恐怖', '恐怖'), ('动画', '动画'),
        ('历史', '历史'), ('战争', '战争'), ('家庭', '家庭'), ('传记', '传记'),
        ('西部', '西部'), ('短片', '短片'), ('运动', '运动'), ('真人秀', '真人秀'),
        ('音乐', '音乐'), ('纪录', '纪录'),
    )

    SORT_MAP = {
        'default': '',
        'time': 'newstime',
        'hits': 'onclick',
        'score': 'rating',
    }

    def init(self, extend=''):
        self.host = self.HOST
        self.ext = extend or ''
        self.session = requests.Session()
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
        }
        self.classes = [
            {'type_name': name, 'type_id': tid}
            for name, tid in self.CLASSES
        ]
        # 播放优化缓存
        self._seg_hosts = []         # 测出的最快分片子域（多个轮询）
        self._seg_host_ts = 0.0
        self._seg_lock = threading.Lock()
        self._m3u8_cache = OrderedDict()
        self._key_cache = None
        self._measuring = False
        # 字幕：记录每个 infoid 可用的字幕语言（从详情页 sub='|en|cn|tw|' 解析）
        self._subs_by_info = {}
        return None

    def getName(self):
        return 'PPnix'

    def isVideoFormat(self, url):
        value = str(url or '').lower()
        return any(m in value for m in ('.m3u8', '.mp4', '.m4v', '.flv', '.webm', '.ts'))

    def homeContent(self, filter):
        result = {'class': self.classes, 'filters': {}}
        if filter:
            filters = {}
            for _, tid in self.CLASSES:
                filters[tid] = self._build_filter(tid)
            result['filters'] = filters
        return result

    def homeVideoContent(self):
        try:
            response = self._fetch(self.host + self.LANG + '/')
            videos = self._parse_cards(response)
            return {'list': videos}
        except Exception:
            return {'list': []}

    def categoryContent(self, tid, pg, filter, extend):
        page = max(1, self._int(pg, 1))
        try:
            url = self._category_url(tid, page, extend)
            html_text = self._fetch(url)
            videos = self._parse_cards(html_text)
            pagecount = self._page_count(html_text, page)
            limit = len(videos) or self.PAGE_SIZE
            return {
                'list': videos,
                'page': page,
                'pagecount': pagecount,
                'limit': limit,
                'total': pagecount * limit if pagecount else len(videos),
            }
        except Exception:
            return {
                'list': [],
                'page': page,
                'pagecount': page,
                'limit': self.PAGE_SIZE,
                'total': 0,
            }

    def detailContent(self, ids):
        raw_id = str(ids[0] if ids else '').strip()
        if not raw_id:
            return {'list': []}
        try:
            detail_url = self._fix_url(raw_id)
            page_text = self._fetch(detail_url)
            tree = self._tree(page_text)

            title = self._clean(self._xpath(tree, '//h1[contains(@class,"product-title")]/text()'))
            title = self._clean_title(title) or raw_id

            picture = ''
            img_src = self._xpath(tree, '//div[contains(@class,"product-header")]//img[contains(@class,"thumb")]/@src')
            if not img_src:
                img_src = self._xpath(tree, '//article//img[contains(@class,"thumb")]/@src')
            if img_src:
                picture = self._picture(img_src, detail_url)

            directors = self._xpath_all(tree, '//div[contains(@class,"product-excerpt")][contains(.,"导演") or contains(.,"Directors")]//a/text()')
            casts = self._xpath_all(tree, '//div[contains(@class,"product-excerpt")][contains(.,"主演") or contains(.,"Casts")]//a/text()')
            genres = self._xpath_all(tree, '//div[contains(@class,"product-excerpt")][contains(.,"类型") or contains(.,"Genres")]//a/text()')
            countries = self._xpath_all(tree, '//div[contains(@class,"product-excerpt")][contains(.,"国家") or contains(.,"Countries")]//a/text()')
            summary = self._clean(self._xpath(tree, '//div[contains(@class,"product-excerpt")][contains(.,"简介") or contains(.,"Summary")]//span/text()'))

            year_match = re.search(r'\((\d{4})\)', title)
            year = year_match.group(1) if year_match else ''
            rate_text = self._clean(self._xpath(tree, '//h1[contains(@class,"product-title")]//span[contains(@class,"rate")]/text()'))

            match_infoid = re.search(r'infoid\s*=\s*(\d+)', page_text)
            infoid = match_infoid.group(1) if match_infoid else ''
            # 字幕：详情页 JS 变量 sub='|en|cn|tw|'，用 | 分隔可用语言
            match_sub = re.search(r"sub\s*=\s*['\"]([^'\"]*)['\"]", page_text)
            sub_langs = []
            if match_sub:
                sub_langs = [s for s in match_sub.group(1).split('|') if s.strip()]
            if infoid and sub_langs:
                self._subs_by_info[str(infoid)] = sub_langs
            match_m3u8 = re.search(r"m3u8\s*=\s*\[([^\]]*)\]", page_text)
            episodes_raw = match_m3u8.group(1) if match_m3u8 else ''
            episode_list = re.findall(r"['\"]([^'\"]+)['\"]", episodes_raw)

            from_list = []
            url_list = []

            if episode_list:
                if len(episode_list) == 1:
                    play_name = episode_list[0]
                    play_url = self.host + '/info/m3u8/%s/%s.m3u8' % (infoid, play_name)
                    from_list.append('PPnix')
                    url_list.append('%s$%s' % (self._safe_part(play_name, '播放'), play_url))
                else:
                    eps = []
                    for ep in episode_list:
                        play_url = self.host + '/info/m3u8/%s/%s.m3u8' % (infoid, ep)
                        ep_name = self._episode_name(ep)
                        eps.append('%s$%s' % (ep_name, play_url))
                    if eps:
                        from_list.append('PPnix')
                        url_list.append('#'.join(eps))
            else:
                if infoid:
                    play_url = self.host + '/info/m3u8/%s/1080P.m3u8' % infoid
                    from_list.append('PPnix')
                    url_list.append('1080P$%s' % play_url)

            if not from_list:
                return {'list': []}

            vod = {
                'vod_id': detail_url,
                'vod_name': title,
                'vod_pic': picture,
                'type_name': ', '.join(genres) or '',
                'vod_year': year,
                'vod_area': ', '.join(countries) or '',
                'vod_actor': ', '.join(casts) or '',
                'vod_director': ', '.join(directors) or '',
                'vod_remarks': rate_text or '',
                'vod_content': summary or title,
                'vod_play_from': '$$$'.join(from_list),
                'vod_play_url': '$$$'.join(url_list),
            }
            return {'list': [vod]}
        except Exception:
            return {'list': []}

    def searchContent(self, key, quick, pg='1'):
        page = max(1, self._int(pg, 1))
        keyword = str(key or '').strip()
        if not keyword:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': self.PAGE_SIZE, 'total': 0}
        try:
            encoded = quote(keyword.replace(' ', '-'), safe='')
            if page > 1:
                url = self.host + self.LANG + '/search/%s---%d-.html' % (encoded, page)
            else:
                url = self.host + self.LANG + '/search/%s--.html' % encoded
            html_text = self._fetch(url)
            videos = self._parse_cards(html_text)
            pagecount = self._page_count(html_text, page)
            limit = len(videos) or self.PAGE_SIZE
            return {
                'list': videos,
                'page': page,
                'pagecount': pagecount,
                'limit': limit,
                'total': pagecount * limit if pagecount else len(videos),
            }
        except Exception:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': self.PAGE_SIZE, 'total': 0}

    def playerContent(self, flag, id, vipFlags):
        value = str(id or '').strip()
        headers = {
            'User-Agent': self.headers['User-Agent'],
            'Referer': self.host + self.LANG + '/',
        }
        if not value:
            return {'parse': 1, 'playUrl': '', 'url': self.host + '/', 'header': headers}

        # 代理模式：m3u8 走 localProxy，分片重写到固定快子域（起播/拖动提速）
        url = value
        m = re.search(r'/info/m3u8/(\d+)/([^/?]+)\.m3u8', value)
        if m:
            proxy_base = self._proxy_base()
            if proxy_base:
                url = self._proxy_m3u8_url(m.group(1), m.group(2), proxy_base)

        result = {
            'parse': 0,
            'playUrl': '',
            'url': url,
            'header': headers,
            'type': 'm3u8',
        }

        # 字幕：网页端用 /info/subtitle/{infoid}/{param}/{lang}.srt 提供外挂字幕。
        # 之前的版本完全没返回 subs 字段，所以播放器端一直没字幕。
        if m:
            subs = self._build_subs(m.group(1), m.group(2))
            if subs:
                result['subs'] = subs
        return result

    # 语言代码 -> 显示名 / ExoPlayer 语言标签
    SUB_LANG_MAP = {
        'cn': ('简体中文', 'zh'),
        'tw': ('繁體中文', 'zh-Hant'),
        'en': ('English', 'en'),
        'jp': ('日本語', 'ja'),
        'kr': ('한국어', 'ko'),
    }

    def _build_subs(self, infoid, param):
        langs = self._subs_by_info.get(str(infoid))
        if not langs:
            return []
        subs = []
        for lang in langs:
            key = lang.strip().lower()
            if not key:
                continue
            name, iso = self.SUB_LANG_MAP.get(key, (key.upper(), key))
            sub_url = '%s/info/subtitle/%s/%s/%s.srt' % (self.host, infoid, param, lang)
            subs.append({
                'name': name,
                'url': sub_url,
                'lang': iso,
                'format': 'application/x-subrip',   # .srt 的 MIME
            })
        return subs

    def localProxy(self, param):
        try:
            path = param.get('path') or ''
            if not path:
                return [404, 'text/plain; charset=utf-8', b'not found']
            if path.startswith('/m3u8/'):
                return self._serve_m3u8(path)
            if path.startswith('/key'):
                return self._serve_key()
            return [404, 'text/plain; charset=utf-8', b'unknown']
        except Exception:
            return [500, 'text/plain; charset=utf-8', b'proxy error']

    # ---------- 代理：m3u8（重写分片到固定快子域 + LRU 缓存） ----------

    def _serve_m3u8(self, path):
        parts = path.strip('/').split('/')
        if len(parts) < 3:
            return [404, 'text/plain', b'bad path']
        infoid = parts[1]
        episode = parts[2]
        if episode.endswith('.m3u8'):
            episode = episode[:-5]
        cache_key = '%s/%s' % (infoid, episode)

        cached = self._m3u8_cache_get(cache_key)
        if cached is not None:
            return [200, 'application/vnd.apple.mpegurl', cached]

        m3u8_url = self.host + '/info/m3u8/%s/%s.m3u8' % (infoid, episode)
        resp = self.session.get(
            m3u8_url,
            headers={
                'User-Agent': self.headers['User-Agent'],
                'Referer': self.host + self.LANG + '/',
                'Accept': '*/*',
            },
            timeout=15,
            verify=False,
        )
        if resp.status_code != 200:
            return [resp.status_code, 'text/plain', b'upstream error']

        lines = resp.text.splitlines()

        # 找第一个分片 CID，用于选最快子域
        sample_cid = ''
        for line in lines:
            s = line.strip()
            if s and not s.startswith('#'):
                sample_cid = s.rstrip('/').split('/ipfs/')[-1].split('?')[0]
                break
        seg_hosts = self._pick_seg_hosts(sample_cid)

        proxy_base = self._proxy_base().rstrip('/')
        key_url = '%s&path=/key' % proxy_base if '?' in proxy_base else '%s/key' % proxy_base

        seg_idx = 0
        new_lines = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith('#EXT-X-KEY'):
                line = re.sub(
                    r'URI=["\']?[^"\'>]*["\']?',
                    'URI="%s"' % key_url,
                    line,
                )
                new_lines.append(line)
            elif stripped and not stripped.startswith('#'):
                seg_url = stripped
                if not self._is_http(seg_url):
                    seg_url = urljoin(m3u8_url, seg_url)
                # 核心：随机跳板 -> 固定快子域轮询（连接可复用 + 多网关并行带宽）
                if seg_hosts and seg_url.startswith('https://ipfs.ppnix.com/'):
                    seg_url = seg_hosts[seg_idx % len(seg_hosts)] + seg_url[len('https://ipfs.ppnix.com'):]
                    seg_idx += 1
                new_lines.append(seg_url)
            else:
                new_lines.append(line)

        body = ('\n'.join(new_lines) + '\n').encode('utf-8')
        self._m3u8_cache_put(cache_key, body)
        headers = {
            'Cache-Control': 'max-age=86400',
            'Expires': 'Thu, 31 Dec 2099 23:59:59 GMT',
        }
        return [200, 'application/vnd.apple.mpegurl', body, headers]

    # ---------- 代理：AES key（缓存） ----------

    def _serve_key(self):
        if self._key_cache is not None:
            return [200, 'application/octet-stream', self._key_cache]
        try:
            resp = self.session.get(
                self.host + '/info/m3u8/key',
                headers={
                    'User-Agent': self.headers['User-Agent'],
                    'Referer': self.host + self.LANG + '/',
                    'Accept': '*/*',
                },
                timeout=10,
                verify=False,
            )
            if resp.status_code == 200 and resp.content:
                # ppnix 的 key 接口返回 32 个 ASCII 十六进制字符
                # （例如 'ba9bf05693b9fa202d922dd43a08f281'）。
                # 关键坑：m3u8 声明 METHOD=AES-128（只要 16 字节 key），
                # 但实测正确 key 是「前 16 个 ASCII 字符的原始字节」
                #   b'ba9bf05693b9fa20'  -> 解密后 30/30 个 TS 同步字节 ✓
                # 而不是 hex 解码后的 16 字节 bytes.fromhex(...) -> 0/30 ✗
                # ExoPlayer 直连时拿到全部 32 字节按 AES-256 处理 -> 0/30，
                # 于是报 “Cannot find sync byte / container malformed”。
                # 因此这里必须把 key 归一化成前 16 字节返回。
                data = resp.content
                text = resp.text.strip()
                if len(text) == 32 and all(c in '0123456789abcdefABCDEF' for c in text):
                    data = text[:16].encode('ascii')   # 前 16 个 ASCII 字符
                elif len(data) >= 32:
                    data = data[:16]                   # 兜底：截前 16 字节
                elif len(data) > 16:
                    data = data[:16]
                headers = {
                    'Cache-Control': 'max-age=86400',
                    'Expires': 'Thu, 31 Dec 2099 23:59:59 GMT',
                }
                self._key_cache = data
                return [200, 'application/octet-stream', data, headers]
        except Exception:
            pass
        return [500, 'text/plain', b'key error']

    # ---------- 测速选最快分片子域（非阻塞：先用默认快子域，后台精测） ----------

    def _pick_seg_hosts(self, sample_cid):
        now = time.time()
        if self._seg_hosts and (now - self._seg_host_ts) < self.SEG_HOST_TTL:
            return self._seg_hosts
        if not sample_cid:
            return list(self.DEFAULT_SEG_HOSTS)
        with self._seg_lock:
            if not self._measuring:
                self._measuring = True
                try:
                    t = threading.Thread(target=self._measure_seg_hosts, args=(sample_cid,))
                    t.daemon = True
                    t.start()
                except Exception:
                    self._measuring = False
        return list(self.DEFAULT_SEG_HOSTS)

    def _measure_seg_hosts(self, sample_cid):
        try:
            results = {}

            def test(n):
                url = 'https://%s.ppnix.com/ipfs/%s' % (n, sample_cid)
                t0 = time.time()
                try:
                    r = self.session.get(url, timeout=8, verify=False, stream=True,
                                         headers={'User-Agent': self.headers['User-Agent']})
                    got = 0
                    for chunk in r.iter_content(16384):
                        got += len(chunk)
                        if got >= 262144:
                            break
                    r.close()
                    # 只认真正下到视频数据的网关，过滤秒回的错误页
                    if got >= 65536:
                        results[n] = (time.time() - t0) / got
                except Exception:
                    pass

            threads = [threading.Thread(target=test, args=(n,))
                       for n in self.SEG_HOST_CANDIDATES]
            for t in threads:
                t.daemon = True
                t.start()
            for t in threads:
                t.join(6)
            if results:
                ranked = sorted(results, key=results.get)[:self.SEG_HOST_COUNT]
                chosen = ['https://%s.ppnix.com' % n for n in ranked]
                self._seg_hosts = chosen
                self._seg_host_ts = time.time()
                self.log('PPnix 选中子域 %s' % ', '.join(ranked))
        except Exception:
            pass
        with self._seg_lock:
            self._measuring = False

    # ---------- m3u8 LRU 缓存 ----------

    def _m3u8_cache_get(self, key):
        try:
            body = self._m3u8_cache.pop(key)
            self._m3u8_cache[key] = body
            return body
        except KeyError:
            return None

    def _m3u8_cache_put(self, key, body):
        self._m3u8_cache[key] = body
        while len(self._m3u8_cache) > self.M3U8_CACHE_MAX:
            self._m3u8_cache.popitem(last=False)

    def _proxy_base(self):
        """拿 TVBox python 版的 localProxy 地址；拿不到返回 ''（退回直连）。

        关键：FongMi/PickTV 的 Chaquopy Spider 基类提供的是 getProxyUrl()，
        它返回形如 'http://127.0.0.1:<port>/proxy?do=py' 的地址。
        旧代码调用的 clients.getLocalProxyUrl() / getLocalProxyUrl() 在该基类
        上并不存在，会抛异常并退回直连——这正是 localProxy 从未生效、
        播放器直接请求原始 m3u8、进而 container malformed 的根因。
        """
        for getter in (lambda: self.getProxyUrl(True),
                       lambda: self.getProxyUrl(),
                       lambda: self.clients.getLocalProxyUrl(),
                       lambda: self.getLocalProxyUrl()):
            try:
                base = getter()
                if base and str(base).startswith('http'):
                    return str(base)
            except Exception:
                continue
        return ''

    def _proxy_m3u8_url(self, infoid, episode, proxy_base):
        base = proxy_base.rstrip('/')
        if '?' in base:
            return '%s&path=/m3u8/%s/%s.m3u8' % (base, infoid, episode)
        return '%s/m3u8/%s/%s.m3u8' % (base, infoid, episode)

    def _build_filter(self, tid):
        filters = []
        genre_list = self.GENRES_MOVIE if tid == 'movie' else self.GENRES_TV
        genre_values = [{'n': name, 'v': val} for name, val in genre_list]
        filters.append({
            'key': 'genre',
            'name': '类型',
            'value': [{'n': '全部', 'v': ''}] + genre_values,
        })
        sort_values = [
            {'n': '默认', 'v': ''},
            {'n': '时间', 'v': 'newstime'},
            {'n': '热度', 'v': 'onclick'},
            {'n': '评分', 'v': 'rating'},
        ]
        filters.append({
            'key': 'sort',
            'name': '排序',
            'value': sort_values,
        })
        return filters

    def _category_url(self, tid, page, extend):
        slug = str(tid or '').strip()
        if slug not in ('movie', 'tv'):
            slug = 'movie'
        genre = ''
        country = ''
        year = ''
        sort = ''
        if isinstance(extend, dict):
            genre = str(extend.get('genre') or '').strip()
            country = str(extend.get('country') or '').strip()
            year = str(extend.get('year') or '').strip()
            sort_raw = str(extend.get('sort') or '').strip()
            sort = self.SORT_MAP.get(sort_raw, sort_raw)
        if genre and ' ' in genre and '%20' not in genre:
            genre = genre.replace(' ', '%20')
        if country and ' ' in country and '%20' not in country:
            country = country.replace(' ', '%20')
        if page > 1:
            if genre or country or year or sort:
                path = '/%s/%s/%s-%s-%s--%s---%d-.html' % (self.LANG, slug, genre, country, year, sort, page - 1)
            else:
                path = '/%s/%s/---%d-.html' % (self.LANG, slug, page - 1)
        else:
            path = '/%s/%s/%s-%s-%s--%s.html' % (self.LANG, slug, genre, country, year, sort)
        return self.host + path

    def _parse_cards(self, html_text):
        tree = self._tree(html_text)
        items = tree.xpath('//div[contains(@class,"lists-content")]//ul//li')
        if not items:
            items = tree.xpath('//li[.//a[contains(@class,"thumbnail")]]')
        videos = []
        seen = set()
        for li in items:
            try:
                a_thumb = li.xpath('.//a[contains(@class,"thumbnail")]')
                if not a_thumb:
                    continue
                href = str(a_thumb[0].get('href') or '').strip()
                if not href or not re.search(r'/(movie|tv)/\d+\.html', href):
                    continue
                absolute = urljoin(self.host + '/', href)
                if '/cn/' not in absolute and '/tw/' not in absolute:
                    absolute = absolute.replace(self.host + '/', self.host + self.LANG + '/')
                if absolute in seen:
                    continue
                seen.add(absolute)
                a_title = li.xpath('.//h2//a')
                title = ''
                if a_title:
                    title = self._clean(a_title[0].get('title') or a_title[0].text or a_thumb[0].get('alt') or '')
                if not title:
                    continue
                img = li.xpath('.//img[contains(@class,"thumb")]')
                raw_pic = ''
                if img:
                    raw_pic = img[0].get('src') or img[0].get('data-original') or img[0].get('data-src') or ''
                picture = self._picture(raw_pic, absolute)
                year_text = self._clean(self._xpath(li, './/span[contains(@class,"countrie")]//span/text()'))
                note_text = self._clean(self._xpath(li, './/span[contains(@class,"note")]//span/text()'))
                rate_text = self._clean(self._xpath(li, './/span[contains(@class,"rate")]/text()'))
                remark_parts = []
                if year_text:
                    remark_parts.append(year_text)
                if note_text:
                    remark_parts.append(note_text)
                if rate_text and rate_text != '0':
                    remark_parts.append(rate_text + '分')
                videos.append({
                    'vod_id': absolute,
                    'vod_name': title,
                    'vod_pic': picture,
                    'vod_remarks': ' '.join(remark_parts) or '',
                    'vod_year': year_text or '',
                })
            except Exception:
                continue
        return videos

    def _episode_name(self, ep):
        ep_str = str(ep or '').strip()
        if ep_str == '1080P':
            return '1080P'
        try:
            num = int(ep_str)
            return '第%02d集' % num
        except Exception:
            return ep_str or '播放'

    def _page_count(self, html_text, current):
        tree = self._tree(html_text)
        values = [max(1, self._int(current, 1))]
        for a in tree.xpath('//div[contains(@class,"pagination")]//a'):
            href = str(a.get('href') or '')
            match = re.search(r'---(\d+)-\.html', href)
            if match:
                values.append(self._int(match.group(1), 0) + 1)
        return max(values)

    def _fetch(self, url, timeout=22):
        headers = dict(self.headers)
        headers['Referer'] = self.host + self.LANG + '/'
        response = self.session.get(
            url,
            headers=headers,
            timeout=timeout,
            verify=False,
            allow_redirects=True,
        )
        response.raise_for_status()
        if not response.encoding or response.encoding.lower() in ('iso-8859-1', 'ascii'):
            response.encoding = 'utf-8'
        return response.text

    def _tree(self, value):
        text = value.decode('utf-8', errors='ignore') if isinstance(value, bytes) else str(value or '')
        try:
            return etree.HTML(text)
        except Exception:
            return etree.HTML('<html></html>')

    def _xpath(self, node, path):
        try:
            result = node.xpath(path)
            if result:
                val = result[0] if isinstance(result, list) else result
                if isinstance(val, bytes):
                    return val.decode('utf-8', errors='ignore')
                return str(val)
        except Exception:
            pass
        return ''

    def _xpath_all(self, node, path):
        try:
            result = node.xpath(path)
            vals = []
            for x in result:
                if isinstance(x, bytes):
                    x = x.decode('utf-8', errors='ignore')
                s = self._clean(str(x))
                if s:
                    vals.append(s)
            return vals
        except Exception:
            return []

    def _picture(self, value, page_url):
        raw = html.unescape(str(value or '').strip()).strip('`"\' ')
        if not raw or 'load.gif' in raw.lower() or raw.lower().startswith('data:image'):
            return ''
        if raw.startswith('//'):
            raw = 'https:' + raw
        return urljoin(page_url or self.host + '/', raw)

    def _fix_url(self, value):
        value = html.unescape(str(value or '').strip())
        if value.startswith(('http://', 'https://')):
            if '/cn/' not in value and '/tw/' not in value and re.search(r'/(movie|tv)/\d+\.html', value):
                value = value.replace(self.host + '/', self.host + self.LANG + '/')
            return value
        if value.startswith('/cn/') or value.startswith('/tw/'):
            return urljoin(self.host + '/', value)
        if value.startswith('/'):
            return urljoin(self.host + '/', self.LANG + value)
        return urljoin(self.host + '/', self.LANG + '/' + value)

    @staticmethod
    def _is_http(value):
        return str(value or '').lower().startswith(('http://', 'https://'))

    @staticmethod
    def _safe_part(value, fallback=''):
        result = re.sub(r'[$#]+', ' ', str(value or '')).strip()
        return result or fallback

    @staticmethod
    def _clean(value):
        return re.sub(r'\s+', ' ', html.unescape(str(value or ''))).strip()

    @staticmethod
    def _clean_title(value):
        text = str(value or '')
        text = re.sub(r'\s*\d+(\.\d+)?\s*$', '', text).strip()
        text = re.sub(r'\s*PPnix.*$', '', text, flags=re.I).strip()
        return text

    @staticmethod
    def _int(value, default=0):
        try:
            return int(value)
        except Exception:
            return default