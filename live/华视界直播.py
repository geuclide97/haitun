# -*- coding: utf-8 -*-
"""
华视界 (huashijie.tv) 直播源 —— TVBox 动态直播 Spider
=====================================================
直播列表直接使用 194 中转那份全量 txt（含央视/卫视/港澳台/海外，约 1070+ 条）。

优先读 GitHub 仓库缓存（live/hsj194.txt，由 Actions 每 6 小时刷新），
缓存不可用时回退到直连 194 原始地址。

列表格式：分类,#genre#  /  频道名,地址
地址都是中转地址（194.147.100.152 的 p3.php 等），302 到真实流，
播放器跟随 302 即可，无需本地代理。
"""

import sys

sys.path.append('..')
from base.spider import Spider

# 仓库缓存（优先，https，稳定）
CACHE_URL = "https://raw.githubusercontent.com/geuclide97/haitun/main/live/hsj194.txt"
# 194 原始地址（回退）
MIRROR_URL = "http://gc.gt.tc/o/i/hsj.txt"


class Spider(Spider):

    def init(self, extend=""):
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36',
            'Accept': '*/*',
        }

    def getName(self):
        return "华视界直播"

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def _fetch_txt(self):
        """优先仓库缓存，失败回退直连 194。返回 TXT 文本。"""
        last = None
        for u in (CACHE_URL, MIRROR_URL):
            try:
                r = self.fetch(u, headers=self.headers)
                if r.text and '#genre#' in r.text:
                    return r.text
                last = r.text
            except Exception as e:
                last = None
                continue
        return last or ""

    def _parse(self, txt):
        out, cur = [], '未分类'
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
        try:
            rows = self._parse(self._fetch_txt())
        except Exception:
            rows = []
        if not rows:
            return "#EXTM3U\n"

        # 按 名称+分组 去重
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
