# -*- coding: utf-8 -*-
"""
华视界 (huashijie.tv) 直播源 —— TVBox 动态直播 Spider
=====================================================
改用网站官方直播接口（旧版用 194 中转 txt，其 uid 令牌已过期导致全部失效）：

  1. 分类   GET /api.php/live/get_category
  2. 列表   GET /api.php/live/get_list?cate_id=xx&limit=200&offset=0&orderby=sort
  3. 播放地址在列表项的 live_url_list[].url（live_resolve.php 中转，302 到央视官方 m3u8）

只取 web_playable=1 的分类（可网页播放），其余分类（港澳台/海外）需 APP 观看，跳过。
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
        }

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
            url = url + "?" + urlencode(params)
        r = self.fetch(url, headers=self.headers)
        return json.loads(r.text)

    # ---------------- 直播 ----------------
    def liveContent(self, url):
        try:
            cats = (self._json('/api.php/live/get_category').get('list')) or []
        except Exception:
            cats = []
        if not cats:
            return "#EXTM3U\n"

        lines = []
        for cat in cats:
            # 仅取可网页播放的分类，其余需 APP 观看
            if int(cat.get('web_playable') or 0) != 1:
                continue
            cate_id = cat.get('cate_id')
            cate_name = cat.get('cate_name') or '直播'
            try:
                lst = (self._json('/api.php/live/get_list', {
                    'cate_id': cate_id, 'limit': 200, 'offset': 0, 'orderby': 'sort'
                }).get('list')) or []
            except Exception:
                lst = []
            if not lst:
                continue

            lines.append("%s,#genre#" % cate_name)
            for it in lst:
                name = it.get('live_name') or ''
                addrs = []
                for ln in (it.get('live_url_list') or []):
                    u = ln.get('url') or ''
                    if u:
                        addrs.append(u)
                if name and addrs:
                    # 多线路用 # 拼接（TVBox 备用源格式）
                    lines.append("%s,%s" % (name, "#".join(addrs)))

        if not lines:
            return "#EXTM3U\n"
        return "\n".join(lines) + "\n"

    def localProxy(self, param):
        pass
