# -*- coding: utf-8 -*-
"""
欧乐影院 (olevod.com) TVBox Python 爬虫 v2（换文件名绕壳缓存）
适配 2026-09 新版 API (api.olelive.com)

原爱壹帆(iyf.tv)免费档只有 576P，且 VIP 墙锁死 720P+。欧乐影院免费档即为 720P(1280x720)，
本爬虫直接对接其官方 JSON API：

1. 签名:   GET 请求附加 _vv 参数，算法 fe(时间戳) —— MD5 与二进制位重组
2. 分类:   /v1/pub/vod/list/type
3. 列表:   /v1/pub/vod/list/true/3/0/0/{typeId}/0/0/update/{page}/{size}
4. 详情:   /v1/pub/vod/detail/{vodId}/true  -> urls[] 内含 m3u8 播放地址(720P)
5. 搜索:   /v1/pub/index/search/{keyword}/vod/0/{page}/{size}
6. 图片:   https://static.olelive.com/{pic}
"""

import json
import re
import time
import hashlib

import sys

sys.path.append('..')
from base.spider import Spider


class Spider(Spider):

    def init(self, extend=""):
        self.host = "https://api.olelive.com"
        self.home = "https://www.olevod.com"
        self.image_base = "https://static.olelive.com"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36',
            'Referer': 'https://www.olevod.com/',
        }

    def getName(self):
        return "欧乐影院"

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    # ---------------- 签名 / 请求 ----------------

    @staticmethod
    def _md5(s):
        return hashlib.md5(s.encode('utf-8')).hexdigest()

    def _vv(self, timestamp):
        """复现前端 fe() 签名算法。"""
        t = str(int(timestamp))
        r = ['', '', '', '']
        for ch in t:
            b = bin(ord(ch))[2:]
            r[0] += b[2:3]
            r[1] += b[3:4]
            r[2] += b[4:5]
            r[3] += b[5:]
        a = []
        for i in range(4):
            e = format(int(r[i], 2), 'x')
            if len(e) == 2:
                e = '0' + e
            elif len(e) == 1:
                e = '00' + e
            elif len(e) == 0:
                e = '000'
            a.append(e)
        n = self._md5(t)
        return n[:3] + a[0] + n[6:11] + a[1] + n[14:19] + a[2] + n[22:27] + a[3] + n[30:]

    def _get(self, path):
        sep = '&' if '?' in path else '?'
        url = self.host + path + sep + '_vv=' + self._vv(int(time.time()))
        r = self.fetch(url, headers=self.headers)
        return json.loads(r.text)

    # 2026-12-30：cloud.yuntongclouds.com 的 HTTPS 证书 12-30 到期未续，
    # 老安卓 TV 播放器校验证书失败表现为"一直转圈"；替换为同站镜像域名 dubo.oulehdtv.tv
    # （实测同路径 200，20/20 存活）。域名恢复后可移除该映射。
    _HOST_MAP = {
        'https://cloud.yuntongclouds.com': 'https://dubo.oulehdtv.tv',
    }

    def _fix_url(self, url):
        for old_host, new_host in self._HOST_MAP.items():
            if url.startswith(old_host):
                return new_host + url[len(old_host):]
        return url

    def _pic(self, url):
        if not url:
            return ''
        if url.startswith('http'):
            return url
        return self.image_base + '/' + url

    # ---------------- 首页 / 分类 ----------------

    def homeContent(self, filter):
        classes = [
            {"type_name": "电影", "type_id": "1"},
            {"type_name": "连续剧", "type_id": "2"},
            {"type_name": "综艺", "type_id": "3"},
            {"type_name": "动漫", "type_id": "4"},
            {"type_name": "短剧", "type_id": "14"},
        ]
        return {'class': classes, 'filters': {}}

    def homeVideoContent(self):
        try:
            data = self._get('/v1/pub/vod/list/true/3/0/0/1/0/0/update/1/24')
            return {'list': self._parse_list(data['data'].get('list', []))}
        except Exception:
            return {'list': []}

    def _parse_list(self, items):
        vods = []
        for it in items:
            vod = {
                'vod_id': str(it.get('id', '')),
                'vod_name': it.get('name', ''),
                'vod_pic': self._pic(it.get('pic', '')),
                'vod_remarks': it.get('remarks', ''),
            }
            vods.append(vod)
        return vods

    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg) if pg else 1
            data = self._get(f'/v1/pub/vod/list/true/3/0/0/{tid}/0/0/update/{pg}/36')
            d = data['data']
            total = d.get('total', 0)
            size = d.get('pageSize', 36) or 36
            pagecount = (total + size - 1) // size if size else 1
            return {
                'list': self._parse_list(d.get('list', [])),
                'page': pg,
                'pagecount': pagecount,
                'limit': size,
                'total': total,
            }
        except Exception:
            return {'list': []}

    # ---------------- 搜索 ----------------

    def searchContent(self, key, quick, pg="1"):
        try:
            from urllib.parse import quote
            pg = int(pg) if pg else 1
            data = self._get(f'/v1/pub/index/search/{quote(key)}/vod/0/{pg}/20')
            d = data.get('data') or {}
            blocks = d.get('data', []) if isinstance(d, dict) else []
            vods = []
            for block in blocks:
                if isinstance(block, dict) and block.get('type') == 'vod':
                    vods.extend(self._parse_list(block.get('list', [])))
            return {'list': vods, 'page': pg}
        except Exception:
            return {'list': []}

    # ---------------- 详情 ----------------

    def detailContent(self, ids):
        try:
            vid = ids[0]
            data = self._get(f'/v1/pub/vod/detail/{vid}/true')
            d = data['data']

            vod = {}
            vod['vod_id'] = vid
            vod['vod_name'] = d.get('name', '')
            vod['vod_pic'] = self._pic(d.get('pic', ''))
            vod['vod_remarks'] = d.get('remarks', '') or d.get('version', '')
            vod['vod_year'] = str(d.get('year', ''))
            vod['vod_actor'] = d.get('actor', '')
            vod['vod_director'] = d.get('director', '')
            vod['vod_area'] = d.get('area', '')
            vod['vod_content'] = d.get('content', '') or d.get('blurb', '')

            parts = []
            # 2026-12-30 修复：短剧类详情会返回无 url 的"全集播放"条目且排在首位，
            # TVBox 默认播放第一项导致"详情/播放失败"；过滤空 url 条目并按 index 排序
            playable = [u for u in (d.get('urls') or [])
                        if u.get('url') and (u.get('title') or '') != '全集播放']
            playable.sort(key=lambda u: u.get('index') or 0)
            for u in playable:
                idx = u.get('index', 1)
                title = u.get('title', '') or f'第{idx}集'
                parts.append(f"{title}${vid}_{idx}")
            if parts:
                vod['vod_play_from'] = '欧乐影院'
                vod['vod_play_url'] = '#'.join(parts)

            return {'list': [vod]}
        except Exception:
            return {'list': []}

    # ---------------- 播放 ----------------

    def playerContent(self, flag, id, vipFlags):
        try:
            # 2026-12-30：部分壳会把"线路名$集id"整体作为 id 传入（如 "欧乐影院$89296_1"），
            # 旧代码 str(id).split('_') 拿到错误 vid 导致详情请求失败 -> 空 url -> 播放一直转圈。
            # 从尾部正则提取 vid_idx，兼容任意前缀/空白。
            mm = re.search(r'(\d+)_(\d+)\s*$', str(id).strip())
            if not mm:
                return {'parse': 0, 'url': '', 'header': self.headers}
            vid, idx = mm.group(1), int(mm.group(2))
            data = self._get(f'/v1/pub/vod/detail/{vid}/true')
            urls = data['data'].get('urls', [])
            for u in urls:
                if u.get('index') == idx and u.get('url'):
                    return {'parse': 0, 'url': self._fix_url(u.get('url', '')), 'header': self.headers}
            # 兜底：返回第一个有 url 的条目，避免选中空"全集播放"时播放失败
            for u in urls:
                if u.get('url'):
                    return {'parse': 0, 'url': self._fix_url(u.get('url', '')), 'header': self.headers}
            return {'parse': 0, 'url': '', 'header': self.headers}
        except Exception:
            return {'parse': 0, 'url': '', 'header': self.headers}

    def localProxy(self, param):
        pass
