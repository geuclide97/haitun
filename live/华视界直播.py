# -*- coding: utf-8 -*-
"""
华视界 (huashijie.tv) 直播源 —— TVBox 动态直播 Spider
=====================================================
双源合并：
  1) 官方接口（网页端可播，web_playable=1，主要是央视/卫视，央视 CDN 的 HLS）
  2) 194 中转列表（第三方维护的全量 txt，含港澳台/海外，走 194.147.100.152 中转）

为什么需要两个源：
  官方接口对「仅 App」频道（web_playable=0）返回 live_url_list 为空，网页端拿不到
  地址。那些频道（港澳台/海外）只能走 194 中转那份第三方 txt 列表。

接口：
  官方分类  GET /api.php/live/get_category
  官方列表  GET /api.php/live/get_list?cate_id=&limit=&offset=&orderby=
  官方播放  GET /live_resolve.php?src=<base64>  → 302 → 真实 CDN
  194 列表  http://gc.gt.tc/o/i/hsj.txt   （格式：分类,#genre# / 频道,地址）

地址都是「中转地址」，302 到真实流，播放器跟随 302 即可，无需本地代理。
"""

import json

import sys

sys.path.append('..')
from base.spider import Spider

# 194 中转那份第三方 txt 列表
MIRROR_URL = "http://gc.gt.tc/o/i/hsj.txt"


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
        # 是否合并 194 中转全量列表（含港澳台/海外）。默认开。
        self.merge_mirror = True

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

    def _official_all(self):
        """官方接口：只取 web_playable=1（网页可播）的频道。"""
        out, offset = [], 0
        while True:
            d = self._json('/api.php/live/get_list',
                           {"cate_id": 0, "limit": 500, "offset": offset,
                            "orderby": "sort"})
            rows = d.get('list') or []
            if not rows:
                break
            for it in rows:
                if it.get('web_playable') != 1:
                    continue
                urls = it.get('live_url_list') or []
                if not urls:
                    continue
                raw = urls[0].get('url') or ''
                if not raw:
                    continue
                out.append({
                    'name': it.get('live_name') or '',
                    'cate': it.get('cate_name') or '直播',
                    'url': raw,
                })
            offset += len(rows)
            if len(rows) < 500:
                break
        return out

    def _mirror_all(self):
        """194 中转第三方 txt 列表：全量频道（含港澳台/海外）。"""
        out, cur = [], '未分类'
        try:
            r = self.fetch(MIRROR_URL, headers=self.headers)
            txt = r.text
        except Exception:
            return out
        for line in txt.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.endswith('#genre#'):
                cur = line[:-7].strip() or '未分类'
                continue
            if ',' not in line:
                continue
            name, url = line.split(',', 1)
            name = name.strip()
            url = url.strip()
            if name and url:
                out.append({'name': name, 'cate': cur, 'url': url})
        return out

    # ---------------- 直播 ----------------
    def liveContent(self, url):
        rows = []
        try:
            rows.extend(self._official_all())
        except Exception:
            pass
        if self.merge_mirror:
            try:
                rows.extend(self._mirror_all())
            except Exception:
                pass
        if not rows:
            return "#EXTM3U\n"

        # 官方源 + 194 源可能重名，按 名称+分组 去重，官方优先保留
        seen, dedup = set(), []
        for r in rows:
            k = (r['cate'], r['name'])
            if k in seen:
                continue
            seen.add(k)
            dedup.append(r)

        lines = []
        last = None
        for r in dedup:
            g = r['cate'] or '直播'
            if g != last:
                lines.append("%s,#genre#" % g)
                last = g
            lines.append("%s,%s" % (r['name'], r['url']))
        return "\n".join(lines) + "\n"

    def localProxy(self, param):
        pass
