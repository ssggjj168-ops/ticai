# 每天自动抓取体彩开奖号码（含开奖日期与大乐透/七星彩奖池），写入 data.json
import json, os, re, sys, time, datetime
from curl_cffi import requests as cffi_requests

GAMES = {
    "dlt": {"no": "85",     "c500": "dlt", "rng": [(1, 35)] * 5 + [(1, 12)] * 2},
    "qxc": {"no": "04",     "c500": "qxc", "rng": [(0, 9)] * 6 + [(0, 14)]},
    "pl3": {"no": "35",     "c500": "pls", "rng": [(0, 9)] * 3},
    "pl5": {"no": "350133", "c500": "plw", "rng": [(0, 9)] * 5},
}
URL = ("https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
       "?gameNo={no}&provinceId=0&pageSize={ps}&isVerify=1&pageNo=1")
URL_500 = "https://kaijiang.500.com/static/info/kaijiang/xml/{c500}/list.xml"
HEAD = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://www.lottery.gov.cn/",
    "Origin": "https://www.lottery.gov.cn",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
KEEP = 200


def valid_nums(nums, rng):
    return len(nums) == len(rng) and all(a <= v <= b for v, (a, b) in zip(nums, rng))


def fmt_pool(val):
    s = re.sub(r"[^\d.]", "", str(val))
    if not s:
        return ""
    num = float(s)
    if num >= 1e8:
        return "%.2f 亿元（%s 元）" % (num / 1e8, "{:,.0f}".format(num))
    if num >= 1e4:
        return "%.2f 万元（%s 元）" % (num / 1e4, "{:,.0f}".format(num))
    return "%s 元" % "{:,.0f}".format(num)


def fetch_sporttery(no, ps, rng):
    url = URL.format(no=no, ps=ps)
    r = cffi_requests.get(url, headers=HEAD, impersonate="chrome124", timeout=20)
    r.raise_for_status()
    js = r.json()
    out, pool = [], ""
    for idx, it in enumerate(js["value"]["list"]):
        issue = str(it["lotteryDrawNum"]).strip()
        nums = [int(x) for x in str(it["lotteryDrawResult"]).split()]
        if valid_nums(nums, rng):
            row = {"i": issue, "n": nums}
            d = str(it.get("lotteryDrawTime", ""))[:10]
            if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                row["d"] = d
            out.append(row)
        if idx == 0 and it.get("poolBalanceAfterdraw"):
            pool = fmt_pool(it["poolBalanceAfterdraw"])
    return out, pool


def fetch_500(c500, rng):
    url = URL_500.format(c500=c500)
    headers = {
        "User-Agent": HEAD["User-Agent"],
        "Referer": "https://kaijiang.500.com/",
        "Accept": "application/xml, text/xml, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    last = None
    for k in range(2):
        try:
            r = cffi_requests.get(url, headers=headers, impersonate="chrome124", timeout=25)
            r.raise_for_status()
            text = r.content.decode("utf-8", errors="ignore")
            out = []
            for m in re.finditer(r"<row\b([^>]*)>", text):
                attrs = m.group(1)
                em = re.search(r'expect=["\'](\d+)["\']', attrs)
                om = re.search(r'opencode=["\']([^"\']+)["\']', attrs)
                tm = re.search(r'opentime=["\'](\d{4}-\d{2}-\d{2})', attrs)
                if not em or not om:
                    continue
                issue = em.group(1).strip()
                nums = [int(x) for x in re.findall(r"\d+", om.group(1))]
                if valid_nums(nums, rng):
                    row = {"i": issue, "n": nums}
                    if tm:
                        row["d"] = tm.group(1)
                    out.append(row)
            if not out:
                raise RuntimeError("500网返回为空或格式不匹配")
            return out
        except Exception as e:
            last = e
            time.sleep(2 * (k + 1))
    raise RuntimeError(str(last))


def fetch_500_pool(c500, issue):
    try:
        url = "https://kaijiang.500.com/shtml/%s/%s.shtml" % (c500, issue)
        headers = {"User-Agent": HEAD["User-Agent"], "Referer": "https://kaijiang.500.com/"}
        r = cffi_requests.get(url, headers=headers, impersonate="chrome124", timeout=15)
        r.raise_for_status()
        head = r.content[:800].lower()
        enc = "gb18030" if (b"gb2312" in head or b"gbk" in head) else "utf-8"
        html = r.content.decode(enc, errors="ignore")
        txt = re.sub(r"<[^>]+>", " ", html)
        m = re.search(r"奖池(?:滚存)?[^0-9]{0,20}([\d,]+(?:\.\d+)?)\s*元", txt)
        return fmt_pool(m.group(1)) if m else ""
    except Exception:
        return ""


def fetch_dlt_prizes(issue):
    # 东方财富大乐透开奖页是静态 HTML，含每期“一等奖 / 一等奖追加”注数表
    # 体彩官网接口不返回注数，所以用它做注数来源；抓不到就返回 None，不报错
    try:
        url = "https://caipiao.eastmoney.com/Result/Category/dlt?type=dlt&id=25003"
        headers = {"User-Agent": HEAD["User-Agent"], "Referer": "https://caipiao.eastmoney.com/"}
        r = cffi_requests.get(url, headers=headers, impersonate="chrome124", timeout=20)
        r.raise_for_status()
        html = r.content.decode("utf-8", errors="ignore")
        seg = html.split('id="%s"' % issue, 1)
        if len(seg) < 2:
            return None
        seg = seg[1][:8000]
        m1 = re.search(r"一等奖</td>\s*<td[^>]*>([\d,]+)</td>", seg)
        m2 = re.search(r"一等奖追加</td>\s*<td[^>]*>([\d,]+)</td>", seg)
        if not m1 or not m2:
            return None
        return {"issue": str(issue), "first": int(m1.group(1).replace(",", "")),
                "first_add": int(m2.group(1).replace(",", ""))}
    except Exception:
        return None


def fetch_game(gk, g):
    try:
        rows, pool = fetch_sporttery(g["no"], 100, g["rng"])
        if rows:
            return rows, pool, "官网"
    except Exception as e1:
        try:
            rows = fetch_500(g["c500"], g["rng"])
            pool = ""
            if gk in ("dlt", "qxc"):
                latest_issue = max(rows, key=lambda r: int(r["i"]))["i"]
                pool = fetch_500_pool(g["c500"], latest_issue)
            return rows, pool, "500网"
        except Exception as e2:
            raise RuntimeError("官网(%s) / 500网(%s)" % (e1, e2))
    raise RuntimeError("官网返回数据为空")


def main():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except Exception:
        old = {}
    games = old.get("games", {})
    pools = old.get("pools", {})
    prizes = old.get("prizes", {})
    ok = 0
    for gk, g in GAMES.items():
        try:
            rows, pool, src = fetch_game(gk, g)
            merged = {r["i"]: r for r in games.get(gk, [])}
            for r in rows:
                prev = merged.get(r["i"], {})
                if "d" not in r and "d" in prev:
                    r["d"] = prev["d"]
                merged[r["i"]] = r
            lst = sorted(merged.values(), key=lambda r: int(r["i"]))[-KEEP:]
            games[gk] = lst
            if gk in ("dlt", "qxc") and pool:
                pools[gk] = {"issue": lst[-1]["i"], "amount": pool}
            if gk == "dlt":
                pz = fetch_dlt_prizes(lst[-1]["i"])
                if pz:
                    prizes["dlt"] = pz
                    print("一等奖 [%s] %s注，追加 %s注" % (pz["issue"], pz["first"], pz["first_add"]))
            print("OK  [%s] %s 共%d期，最新第%s期 %s" % (src, gk, len(lst), lst[-1]["i"], lst[-1]["n"]))
            ok += 1
        except Exception as e:
            print("失败 %s：%s" % (gk, e))
    if ok == 0:
        print("四个玩法都没抓到，data.json 保持不变")
        sys.exit(1)
    cst = datetime.timezone(datetime.timedelta(hours=8))
    out = {"updated": datetime.datetime.now(cst).strftime("%Y-%m-%d %H:%M"), "games": games, "pools": pools, "prizes": prizes}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    if ok < len(GAMES):
        sys.exit(1)


if __name__ == "__main__":
    main()
