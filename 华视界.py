# -*- coding: utf-8 -*-
"""
华视界 (huashijie.tv) TVBox Python 爬虫
----------------------------------------
从「华视界影视」安卓客户端 + 站点前端还原出的接口，不需要签名 / token / Referer：

  1. 搜索   GET /api.php/v2.vod/androidsearch10086?wd=<关键词>&page=<页码>
  2. 列表   GET /api.php/vod/get_list?limit=&offset=&type_id=&orderby=
  3. 详情   GET /api.php/vod/get_detail?vod_id=<id>     （含全部分集 m3u8 地址）
  4. 标签   GET /api.php/vod/get_class?type_id_1=<一级分类id>

详情里的 vod_play_list 直接给出每集 m3u8 地址，播放无需二次解析。
"""

import json
import re

import sys

sys.path.append('..')
from base.spider import Spider


class Spider(Spider):

    def init(self, extend=""):
        self.host = "https://huashijie.tv"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36',
            'Accept': 'application/json, text/plain, */*',
            'Accept-Language': 'zh-CN,zh;q=0.9',
        }
        # 一级分类 id -> 名称（id 直接喂给 get_list 的 type_id）
        # 严格对齐网页 /index.php/vod/type/id/N.html 的分类导航
        self.types = {
            "1": "电影", "2": "连续剧", "3": "综艺", "4": "动漫", "37": "短剧", "38": "纪录片",
            "6": "动作片", "7": "喜剧片", "8": "爱情片", "9": "科幻片", "10": "恐怖片",
            "20": "犯罪片", "12": "战争片", "21": "动漫片",
            "13": "国产剧", "16": "欧美剧", "15": "日韩剧", "14": "港台剧", "25": "海外剧",
            "26": "大陆综艺", "27": "日韩综艺", "28": "港台综艺", "29": "欧美综艺", "30": "海外综艺",
            "31": "国产动漫", "32": "日本动漫", "33": "欧美动漫", "34": "海外动漫",
        }

    def getName(self):
        return "华视界"

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    # ---------------- 请求 ----------------
    def _json(self, path, params=None, referer=None):
        url = self.host + path
        if params:
            from urllib.parse import urlencode
            q = urlencode({k: v for k, v in params.items() if v is not None})
            url = url + ("&" if "?" in url else "?") + q
        headers = dict(self.headers)
        if referer:
            headers['Referer'] = referer
        r = self.fetch(url, headers=headers)
        return json.loads(r.text)

    def _pic(self, url):
        if not url:
            return ''
        if url.startswith('http'):
            return url
        return url

    @staticmethod
    def _line_rank(ln):
        """线路排序：保留站点原始顺序即可（站点已无 VIP 线路概念，from 变为 iqym3u8/bfzym3u8/hhm3u8/xlm3u8）"""
        return 0

    # ---------------- 首页 / 分类 ----------------
    def homeContent(self, filter):
        classes = []
        for tid, name in self.types.items():
            classes.append({"type_name": name, "type_id": tid})
        return {'class': classes, 'filters': {}}

    def homeVideoContent(self):
        try:
            d = self._json('/api.php/vod/get_list', {"limit": 24, "offset": 0, "orderby": "time_add"})
            info = d.get('info') or {}
            return {'list': self._parse_list(info.get('rows') or [])}
        except Exception:
            return {'list': []}

    def _parse_list(self, rows):
        vods = []
        for it in rows:
            vods.append({
                'vod_id': str(it.get('vod_id') or it.get('id') or ''),
                'vod_name': it.get('vod_name') or it.get('name') or '',
                'vod_pic': self._pic(it.get('vod_pic') or it.get('pic') or ''),
                'vod_remarks': it.get('vod_remarks') or it.get('state') or '',
                'vod_year': str(it.get('vod_year') or it.get('year') or ''),
            })
        return vods

    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg) if pg else 1
            limit = 36
            offset = (pg - 1) * limit
            d = self._json('/api.php/vod/get_list', {"limit": limit, "offset": offset,
                                                     "type_id": tid, "orderby": "time_add"})
            info = d.get('info') or {}
            total = int(info.get('total') or 0)
            pagecount = (total + limit - 1) // limit if limit else 1
            return {
                'list': self._parse_list(info.get('rows') or []),
                'page': pg,
                'pagecount': pagecount,
                'limit': limit,
                'total': total,
            }
        except Exception:
            return {'list': []}

    # ---------------- 搜索 ----------------
    def searchContent(self, key, quick, pg="1"):
        try:
            pg = int(pg) if pg else 1
            d = self._json('/api.php/v2.vod/androidsearch10086', {"wd": key, "page": pg})
            rows = d.get('data') or []
            vods = []
            for it in rows:
                vods.append({
                    'vod_id': str(it.get('id') or ''),
                    'vod_name': it.get('name') or '',
                    'vod_pic': self._pic(it.get('pic') or ''),
                    'vod_remarks': it.get('state') or '',
                    'vod_year': str(it.get('year') or ''),
                })
            return {'list': vods, 'page': pg}
        except Exception:
            return {'list': []}

    # ---------------- 详情 ----------------
    def detailContent(self, ids):
        try:
            vid = str(ids[0])
            referer = "%s/index.php/vod/detail/id/%s.html" % (self.host, vid)
            d = self._json('/api.php/vod/get_detail', {"vod_id": vid}, referer=referer)
            info = d.get('info') or {}

            vod = {}
            vod['vod_id'] = str(info.get('vod_id') or vid)
            vod['vod_name'] = info.get('vod_name') or ''
            vod['vod_pic'] = self._pic(info.get('vod_pic') or '')
            vod['vod_remarks'] = info.get('vod_remarks') or ''
            vod['vod_year'] = str(info.get('vod_year') or '')
            vod['vod_area'] = info.get('vod_area') or ''
            vod['vod_actor'] = info.get('vod_actor') or ''
            vod['vod_director'] = info.get('vod_director') or ''
            vod['vod_content'] = re.sub(r'<[^>]+>', '', info.get('vod_content') or '').strip()

            froms = []
            lines_urls = []
            # 保持站点原始线路顺序（不再做 VIP 排序，站点已无 VIP 线路概念）
            play_list = info.get('vod_play_list') or []
            for ln in play_list:
                note = ln.get('note') or (ln.get('player_info') or {}).get('show') \
                       or ln.get('from') or '线路'
                sid = ln.get('sid') or 0
                eps = []
                urls = ln.get('urls') or []
                for idx, ep in enumerate(urls):
                    name = ep.get('name') or ('第%d集' % (idx + 1))
                    nid = idx + 1
                    # 详情接口已不再返回 m3u8，改为延迟解析：
                    # token 形如 vid|sid|nid，播放时再请求播放页拿 contentUrl
                    eps.append("%s$%s|%s|%s" % (name, vid, sid, nid))
                if eps:
                    froms.append(note)
                    lines_urls.append("#".join(eps))
            if froms:
                vod['vod_play_from'] = "$$$".join(froms)
                vod['vod_play_url'] = "$$$".join(lines_urls)

            return {'list': [vod]}
        except Exception:
            return {'list': []}

    # ---------------- 播放 ----------------
    @staticmethod
    def _domain(url):
        try:
            from urllib.parse import urlparse
            return (urlparse(url).netloc or '').lower()
        except Exception:
            return ''

    @staticmethod
    def _is_dead_cdn(url):
        """已知失效的 CDN 域名（实测：hhuus 断开、bfllvip/fengbao 404）"""
        d = Spider._domain(url)
        for dead in ('hhuus', 'bfllvip', 'fengbao'):
            if dead in d:
                return True
        return False

    def _resolve(self, vid, sid, nid):
        """请求播放页 HTML，提取 ld+json 里的 contentUrl"""
        play_url = "%s/index.php/vod/play/id/%s/sid/%s/nid/%s.html" % (self.host, vid, sid, nid)
        headers = dict(self.headers)
        # 播放页是 HTML 页面，Accept 必须用 text/html，否则站点返回不含 contentUrl 的页面
        headers['Accept'] = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
        headers['Referer'] = "%s/index.php/vod/detail/id/%s.html" % (self.host, vid)
        r = self.fetch(play_url, headers=headers)
        m = re.search(r'"contentUrl":"([^"]+)"', r.text)
        return m.group(1) if m else None

    def _find_alive(self, vid, cur_sid, nid):
        """当前线路走失效 CDN 时，遍历其他线路找一条可播放的"""
        try:
            referer = "%s/index.php/vod/detail/id/%s.html" % (self.host, vid)
            d = self._json('/api.php/vod/get_detail', {"vod_id": vid}, referer=referer)
            info = d.get('info') or {}
            for ln in (info.get('vod_play_list') or []):
                sid = ln.get('sid') or 0
                if str(sid) == str(cur_sid):
                    continue
                cu = self._resolve(vid, sid, nid)
                if cu and not self._is_dead_cdn(cu):
                    return cu
        except Exception:
            pass
        return None

    def playerContent(self, flag, id, vipFlags):
        try:
            token = str(id).split('$', 1)[-1]
            # 延迟解析：token 形如 vid|sid|nid，请求播放页 HTML 里的 ld+json contentUrl
            if '|' in token:
                parts = token.split('|')
                if len(parts) >= 3:
                    vid, sid, nid = parts[0], parts[1], parts[2]
                    cu = self._resolve(vid, sid, nid)
                    # 走失效 CDN 时自动切换到其他可播放线路
                    if cu and self._is_dead_cdn(cu):
                        alt = self._find_alive(vid, sid, nid)
                        if alt:
                            cu = alt
                    if cu:
                        out_headers = dict(self.headers)
                        out_headers['Accept'] = '*/*'
                        return {'parse': 0, 'url': cu, 'header': out_headers}
            # 兼容旧格式：直接给 m3u8 地址
            if token.startswith('http'):
                return {'parse': 0, 'url': token, 'header': self.headers}
            return {'parse': 0, 'url': '', 'header': self.headers}
        except Exception:
            return {'parse': 0, 'url': '', 'header': self.headers}

    def localProxy(self, param):
        pass
