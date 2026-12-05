# -*- coding: utf-8 -*-
"""
华视界 (huashijie.tv) 直播源 —— TVBox 动态直播 Spider
=====================================================
从华视界直播接口实时拉取频道列表（网页端可播的那批，即 web_playable=1，
主要是央视/卫视，返回的是央视 CDN 的 HLS m3u8，AES-128 加密，播放器自动取 key）。

接口：
  分类  GET /api.php/live/get_category
  列表  GET /api.php/live/get_list?cate_id=&limit=&offset=&orderby=
  播放  GET /live_resolve.php?src=<base64>  → 302 → 真实 CDN 地址

地址是「中转地址」：live_resolve.php 每次请求都会 302 到带 svrtime 时间戳的
真实 CDN 地址，所以中转地址本身是稳定的，播放器跟随 302 即可，无需本地代理。

liveContent(url) 返回 TXT 格式（分组 + 名称,地址），供 TVBox 直播列表使用。
"""

import json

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
            'Referer': 'https://huashijie.tv/',
        }
        self.playable_only = True  # 只取网页端可播（web_playable=1）的频道

    def getName(self):
        return "华视界直播"

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def _json(self, path, params=None):
        url = self.host + path
        if params:
            from urllib.parse import urlencode
            q = urlencode({k: v for k, v in params.items() if v is not None})
            url = url + ("&" if "?" in url else "?") + q
        r = self.fetch(url, headers=self.headers)
        return json.loads(r.text)

    def _live_all(self):
        """翻页取全量直播频道，返回 [{name, cate, url}, ...]"""
        out, offset = [], 0
        while True:
            d = self._json('/api.php/live/get_list',
                           {"cate_id": 0, "limit": 500, "offset": offset,
                            "orderby": "sort"})
            rows = d.get('list') or []
            if not rows:
                break
            for it in rows:
                if self.playable_only and it.get('web_playable') != 1:
                    continue
                urls = it.get('live_url_list') or []
                if not urls:
                    continue
                raw = urls[0].get('url') or ''
                if not raw:
                    continue
                out.append({
                    'name': it.get('live_name') or '',
                    'cate': it.get('cate_name') or '',
                    'url': raw,
                })
            offset += len(rows)
            if len(rows) < 500:
                break
        return out

    # ---------------- 直播 ----------------
    def liveContent(self, url):
        try:
            rows = self._live_all()
            if not rows:
                return "#EXTM3U\n"
            lines = []
            last = None
            for r in rows:
                g = r['cate'] or '直播'
                if g != last:
                    lines.append("%s,#genre#" % g)
                    last = g
                lines.append("%s,%s" % (r['name'], r['url']))
            return "\n".join(lines) + "\n"
        except Exception:
            return "#EXTM3U\n"

    def localProxy(self, param):
        pass
