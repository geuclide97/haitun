# -*- coding: utf-8 -*-
"""
🎬 SA视频（lsjys11.com）—— TVBox Python 版 Spider

协议逆向要点（从 Nuxt3 前端 JS 提取）：
  · 全部接口：POST https://www.lsjys11.com/api/<path>，Content-Type: text/plain
  · 请求体 = Base64( iv[16] + AES-256-CBC( gzip( JSON ) ) )
  · AES key = HmacSHA256( msg = bytes.fromhex(requestId去横线), key = "x3t8rvtaescfe38s" )
  · requestId = 每次请求新生成的 UUID v4，同时放在请求头里
  · 响应体同样是 Base64(iv+密文)，用同一 key 解密后 gunzip 得 JSON
  · 业务包裹：{"data": <载荷>, "token": "<token>_<user_id>", "deviceId": "<uuid>"}
  · 返回 {"status": "y"|"n", "data": ..., "error": "..."}

依赖：requests + pycryptodome
"""

import json
import gzip
import io
import os
import re
import base64
import hmac
import hashlib
import uuid
import time
import sys

import requests

try:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import pad, unpad
    _HAS_CRYPTO = True
except ImportError:
    _HAS_CRYPTO = False


# ---------- 基类：优先用 TVBox python 版的 base.spider ----------
try:
    sys.path.append('..')
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider(object):
        def log(self, msg):
            print(msg)

        def localProxy(self, param):
            return None


DEFAULT_CONFIG = {
    # 注意：API 必须带 www，裸域名 lsjys11.com 的 /api/* 返回 404
    "host": "https://www.lsjys11.com",
    # 备用域名（主站换域名时轮换，均需带 www）
    "backups": ["https://www.lsjys88.com", "https://www.lsjys666.com",
                "https://www.samovie11.com"],
    "key": "x3t8rvtaescfe38s",
    "version": "1.0.0",
    "page_size": 21,
    "timeout": 20,
}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

_TAG_RE = re.compile(r"<[^>]+>")
_VIDEO_RE = re.compile(r"(?i)\.(m3u8|mp4|flv|mkv|ts|mov|mpd)(\?|$)")


class Spider(_BaseSpider):

    # ============ 生命周期 ============
    def __init__(self):
        self.cfg = dict(DEFAULT_CONFIG)
        self.host = self._norm_host(self.cfg["host"])
        self.device_id = str(uuid.uuid4())
        self.token = ""
        self._filter_cache = None
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})

    def getName(self):
        return "SA视频"

    def getDependence(self):
        return [] if _HAS_CRYPTO else ["pycryptodome"]

    def init(self, extend=""):
        self._apply_ext(extend)
        return None

    def setExtendInfo(self, extend):
        self._apply_ext(extend)
        return None

    def destroy(self):
        try:
            self.session.close()
        except Exception:
            pass
        return None

    def _apply_ext(self, extend):
        ext = extend
        if isinstance(ext, str):
            ext = ext.strip()
            if not ext:
                return
            try:
                ext = json.loads(ext)
            except Exception:
                # 纯字符串当作 host
                if ext.startswith("http") or "." in ext:
                    self.cfg["host"] = self.host = self._norm_host(ext)
                return
        if not isinstance(ext, dict):
            return
        if ext.get("host"):
            self.cfg["host"] = self.host = self._norm_host(ext["host"])
        if ext.get("backups"):
            b = ext["backups"]
            self.cfg["backups"] = b if isinstance(b, list) else str(b).split(",")
        for k in ("key", "version"):
            if ext.get(k):
                self.cfg[k] = ext[k]
        if ext.get("page_size"):
            self.cfg["page_size"] = int(ext["page_size"])
        if ext.get("timeout"):
            self.cfg["timeout"] = int(ext["timeout"])

    # ============ 加解密 ============
    def _gen_key(self, request_id):
        msg = bytes.fromhex(request_id.replace("-", ""))
        return hmac.new(self.cfg["key"].encode(), msg, hashlib.sha256).digest()

    def _encrypt(self, obj, request_id):
        plain = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as f:
            f.write(plain)
        gz = buf.getvalue()
        iv = os.urandom(16)
        ct = AES.new(self._gen_key(request_id), AES.MODE_CBC, iv).encrypt(pad(gz, 16))
        return base64.b64encode(iv + ct).decode()

    def _decrypt(self, b64, request_id):
        raw = base64.b64decode(b64)
        plain = unpad(
            AES.new(self._gen_key(request_id), AES.MODE_CBC, raw[:16]).decrypt(raw[16:]), 16)
        return json.loads(gzip.decompress(plain).decode("utf-8"))

    # ============ 请求 ============
    def _post(self, path, data=None, retry_host=True):
        rid = str(uuid.uuid4())
        body = {
            "data": data if data is not None else {},
            "token": self.token,
            "deviceId": self.device_id,
        }
        headers = {
            "Content-Type": "text/plain",
            "time": str(int(time.time() * 1000))[:11],
            "version": self.cfg["version"],
            "deviceType": "web",
            "requestId": rid,
            "language": "zh-cn",
            "Origin": self.host,
            "Referer": self.host + "/",
        }
        try:
            r = self.session.post(self.host + "/api" + path,
                                  data=self._encrypt(body, rid),
                                  headers=headers, timeout=self.cfg["timeout"])
            if r.status_code != 200 or not r.text.strip():
                raise RuntimeError("HTTP %s" % r.status_code)
            res = self._decrypt(r.text, rid)
            if res.get("status") != "y":
                self.log("SA视频 %s 业务失败: %s" % (path, res.get("error")))
                return None
            return res.get("data")
        except Exception as e:
            self.log("SA视频 %s 请求失败: %s" % (path, e))
            if retry_host and self._switch_host():
                return self._post(path, data, retry_host=False)
            return None

    @staticmethod
    def _norm_host(h):
        """归一域名：补协议、去尾斜杠。裸域名自动补 www（API 不支持裸域名）。"""
        h = str(h or "").strip().rstrip("/")
        if not h:
            return ""
        if not h.startswith("http"):
            h = "https://" + h
        m = re.match(r"^(https?://)([^/]+)$", h)
        if m and m.group(2).count(".") == 1:
            h = m.group(1) + "www." + m.group(2)
        return h

    def _probe(self, host):
        """用真实加密接口探活（GET / 即使 200 也不代表 API 可用）。"""
        rid = str(uuid.uuid4())
        try:
            r = self.session.post(
                host + "/api/movie/filter",
                data=self._encrypt({"data": {}, "token": "", "deviceId": self.device_id}, rid),
                headers={
                    "Content-Type": "text/plain",
                    "time": str(int(time.time() * 1000))[:11],
                    "version": self.cfg["version"],
                    "deviceType": "web", "requestId": rid, "language": "zh-cn",
                    "Origin": host, "Referer": host + "/",
                }, timeout=10)
            return r.status_code == 200 and bool(r.text.strip()) and \
                self._decrypt(r.text, rid).get("status") == "y"
        except Exception:
            return False

    def _switch_host(self):
        cands = []
        for h in [self.cfg["host"]] + list(self.cfg["backups"]):
            h = self._norm_host(h)
            if h and h != self.host and h not in cands:
                cands.append(h)
        for h in cands:
            if self._probe(h):
                self.log("SA视频 切换域名 -> %s" % h)
                self.host = h
                return True
        return False

    def _ensure_token(self):
        if self.token:
            return
        d = self._post("/login/device", {})
        if d and d.get("token") and d.get("user_id"):
            self.token = "%s_%s" % (d["token"], d["user_id"])

    # ============ 数据转换 ============
    @staticmethod
    def _clean(s):
        return _TAG_RE.sub("", str(s or "")).strip()

    def _to_vod(self, it):
        remark = it.get("duration") or it.get("update_status_text") or ""
        if it.get("today_update_count"):
            remark = remark or ("更新 %s" % it["today_update_count"])
        return {
            "vod_id": it.get("id", ""),
            "vod_name": self._clean(it.get("name")),
            "vod_pic": it.get("img", ""),
            "vod_remarks": self._clean(remark) or self._clean(it.get("score")),
        }

    def _vod_list(self, items):
        return [self._to_vod(x) for x in (items or []) if x.get("id")]

    # ============ 首页 ============
    def homeContent(self, filter=False):
        d = self._post("/movie/filter", {})
        classes, filters = [], {}
        if d:
            self._filter_cache = d
            for c in (d.get("category", {}).get("items") or []):
                if not c.get("value"):
                    continue
                cid = str(c["value"])
                classes.append({"type_id": cid, "type_name": c.get("name", "")})
                groups = []
                sub = (c.get("filters") or {}).get("items") or []
                if sub:
                    groups.append({
                        "key": "tag_id", "name": "类型",
                        "value": [{"n": s.get("name", ""), "v": str(s.get("value", ""))} for s in sub],
                    })
                for fk, fname in (("area", "地区"), ("language", "语言"),
                                  ("year", "年份"), ("series_status", "状态"), ("sort", "排序")):
                    blk = d.get(fk)
                    if not blk:
                        continue
                    field = blk.get("field") or fk
                    groups.append({
                        "key": field, "name": fname,
                        "value": [{"n": i.get("name", ""), "v": str(i.get("value", ""))}
                                  for i in (blk.get("items") or [])],
                    })
                if groups:
                    filters[cid] = groups
        if not classes:
            classes = [{"type_id": t, "type_name": n} for t, n in
                       (("13", "电影"), ("12", "连续剧"), ("11", "综艺"),
                        ("16", "短剧"), ("14", "动漫"), ("15", "纪录片"))]
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        d = self._post("/movie/home", {})
        out, seen = [], set()
        for blk in ((d or {}).get("home_recommends") or []):
            for it in (blk.get("items") or []):
                if it.get("id") and it["id"] not in seen:
                    seen.add(it["id"])
                    out.append(self._to_vod(it))
        return {"list": out}

    # ============ 分类 ============
    def categoryContent(self, tid, pg, filter, extend):
        ext = extend if isinstance(extend, dict) else {}
        if isinstance(extend, str) and extend.strip():
            try:
                ext = json.loads(extend)
            except Exception:
                ext = {}
        ps = self.cfg["page_size"]
        params = {"cat_id": str(tid), "page": str(pg), "page_size": str(ps)}
        for k in ("tag_id", "area", "language", "year", "update_status", "order"):
            v = ext.get(k)
            if v:
                params[k] = str(v)
        d = self._post("/search/movie", params) or {}
        total = int(d.get("total") or 0)
        pagecount = int(d.get("last_page") or 0) or max(1, -(-total // ps))
        return {
            "list": self._vod_list(d.get("data")),
            "page": int(pg), "pagecount": pagecount,
            "limit": ps, "total": total,
        }

    # ============ 详情 ============
    def detailContent(self, ids):
        vid = str(ids[0])
        self._ensure_token()
        d = self._post("/movie/detail", {"id": vid})
        if not d or not d.get("data"):
            return {"list": []}
        m = d["data"]

        # 分集列表（links 是分组，如 "1-12"）
        eps = []
        for g in (m.get("links") or []):
            for it in (g.get("items") or []):
                if it.get("id"):
                    eps.append((self._clean(it.get("name")) or "正片", it["id"]))
        if not eps:
            eps = [("正片", m.get("lid") or "")]

        # 线路 = play_links 的 code；每条线路都给全部分集
        lines = [(p.get("code") or "line", self._clean(p.get("name")) or "线路")
                 for p in (m.get("play_links") or [])]
        if not lines:
            lines = [("line1", "线路1")]

        froms, urls = [], []
        for code, lname in lines:
            froms.append(lname)
            urls.append("#".join(
                "%s$%s@@%s@@%s" % (name, vid, lid, code) for name, lid in eps))

        cat = m.get("category") or {}
        actors = m.get("actors")
        if isinstance(actors, list):
            actors = "/".join(self._clean(a.get("name") if isinstance(a, dict) else a)
                              for a in actors)
        tags = "/".join(self._clean(t.get("name")) for t in (m.get("tags") or []))

        return {"list": [{
            "vod_id": vid,
            "vod_name": self._clean(m.get("name")),
            "vod_pic": m.get("img", ""),
            "type_name": self._clean(cat.get("name")) or tags,
            "vod_year": m.get("issue_year", ""),
            "vod_area": tags,
            "vod_remarks": self._clean(m.get("links_tips") or m.get("update_status_text")),
            "vod_actor": self._clean(actors),
            "vod_director": self._clean(m.get("director")),
            "vod_content": self._clean(m.get("description")),
            "vod_play_from": "$$$".join(froms),
            "vod_play_url": "$$$".join(urls),
        }]}

    # ============ 搜索 ============
    def searchContent(self, key, quick, pg="1"):
        ps = self.cfg["page_size"]
        d = self._post("/search/movie", {
            "keywords": str(key), "page": str(pg), "page_size": str(ps),
        }) or {}
        return {
            "list": self._vod_list(d.get("data")),
            "page": int(pg),
            "pagecount": int(d.get("last_page") or 1),
            "limit": ps, "total": int(d.get("total") or 0),
        }

    # ============ 播放 ============
    def playerContent(self, flag, id, vipFlags):
        value = str(id or "")
        if _VIDEO_RE.search(value) and value.startswith("http"):
            return {"parse": 0, "playUrl": "", "url": value, "header": self._play_header()}

        parts = value.split("@@")
        vid = parts[0] if parts else ""
        lid = parts[1] if len(parts) > 1 else ""
        code = parts[2] if len(parts) > 2 else ""

        self._ensure_token()
        payload = {"id": vid}
        if lid:
            payload["lid"] = lid
        d = self._post("/movie/detail", payload)
        m = (d or {}).get("data") or {}
        links = m.get("play_links") or []

        picked = None
        for p in links:
            if code and p.get("code") == code:
                picked = p
                break
        picked = picked or (links[0] if links else None)
        if not picked or not picked.get("m3u8_url"):
            return {"parse": 0, "playUrl": "", "url": "", "header": self._play_header()}

        u = picked["m3u8_url"]
        if u.startswith("/"):
            u = self.host + u
        return {"parse": 0, "playUrl": "", "url": u, "header": self._play_header()}

    def _play_header(self):
        return {"User-Agent": UA, "Referer": self.host + "/"}

    # ============ 可选 ============
    def homeLayout(self):
        return 0

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        return bool(_VIDEO_RE.search(str(url or "")))

    def localProxy(self, param):
        return None


# ============ 独立自检 ============
if __name__ == "__main__":
    print("=" * 60)
    print("SA视频（lsjys11）Spider 自检")
    print("=" * 60)
    s = Spider()

    h = s.homeContent(True)
    print("① 分类:", [c["type_name"] for c in h["class"]])
    print("   筛选组:", {k: [g["name"] for g in v] for k, v in list(h["filters"].items())[:1]})

    hv = s.homeVideoContent()
    print("② 推荐 %d 条, 前3:" % len(hv["list"]), [x["vod_name"] for x in hv["list"][:3]])

    c = s.categoryContent("13", "1", True, {})
    print("③ 电影列表 %d 条 (共%d页/%d部), 前3:" % (
        len(c["list"]), c["pagecount"], c["total"]), [x["vod_name"] for x in c["list"][:3]])

    sr = s.searchContent("盗墓", False, "1")
    print("④ 搜索“盗墓” %d 条:" % sr["total"], [x["vod_name"] for x in sr["list"][:5]])

    if sr["list"]:
        vid = sr["list"][0]["vod_id"]
        dt = s.detailContent([vid])
        if dt["list"]:
            v = dt["list"][0]
            print("⑤ 详情:", v["vod_name"], "|", v["type_name"], "|", v["vod_year"])
            print("   线路:", v["vod_play_from"])
            first = v["vod_play_url"].split("$$$")[0].split("#")
            print("   分集数:", len(first), "| 首集:", first[0][:70])
            ep = first[0].split("$")[1]
            p = s.playerContent(v["vod_play_from"].split("$$$")[0], ep, "")
            print("⑥ 播放地址:", p["url"][:100])
            if p["url"]:
                rr = requests.get(p["url"], headers=p["header"], timeout=20)
                print("   m3u8 HTTP", rr.status_code, "len", len(rr.content),
                      "| 首行:", rr.text.splitlines()[0] if rr.text else "")
    print("\n✅ 自检完成")
