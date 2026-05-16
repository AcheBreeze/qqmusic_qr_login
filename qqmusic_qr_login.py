#!/usr/bin/env python3
import hashlib, base64, json, time, os, sys, asyncio, struct, random, requests, io
from typing import Optional

P1I = [23, 14, 6, 36, 16, 40, 7, 19]
P2I = [16, 1, 32, 12, 19, 27, 8, 5]
SCR = [89, 39, 179, 150, 218, 82, 58, 252, 177, 52,
       186, 123, 120, 64, 242, 133, 143, 161, 121, 179]

def zzc_sign(payload: str) -> str:
    hx = hashlib.sha1(payload.encode()).hexdigest().upper()
    p1 = ''.join(hx[i] for i in P1I if i < len(hx))
    p2 = ''.join(hx[i] for i in P2I if i < len(hx))
    p3 = bytearray(20)
    for i in range(20):
        s, e = i * 2, min(i * 2 + 2, len(hx))
        p3[i] = SCR[i] ^ int(hx[s:e], 16)
    b64 = base64.b64encode(bytes(p3)).decode().replace('/', '').replace('+', '').replace('=', '')
    return ('zzc' + p1 + b64 + p2).lower()

FULL_UA = (
    "Mozilla/5.0 (Linux; Android 16; PJD110 Build/BP2A.250605.015; wv) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/148.0.7778.96 "
    "Mobile Safari/537.36 QQJSSDK/1.3 /ANDROIDQQMUSIC/20030508 "
    "QQMusic/20.3.5.8 H5/1 NetType/WIFI "
    "Mskin/white isNorch/1 statusBar/160 topBar/340 topBarShrink/232 "
    "Pixel/1440 Mcolor/3ce68eff  Bcolor/0  skinid[902] skin_css/skin2_1_902 "
    "navigationBar/0 channel/60009 teenMode/0 ReleasedForAndroid[0] "
    "isWebviewPreload/1 NewDeviceLevel/50 DeviceLevel/50 DeviceScore/880.0 "
    "H5TestFPS/0 model130200/1 TraceId/ct11.u6643576483.t1778763987035"
)

HEADERS = {
    "User-Agent": FULL_UA,
    "Origin": "https://y.qq.com",
    "Referer": "https://y.qq.com/m/client/qr_code_login/index.html",
    "Content-Type": "application/x-www-form-urlencoded",
}

def goms(method: str, params: dict) -> dict:
    body = json.dumps({
        "comm": {"g_tk": 0, "uin": 0, "format": "json", "inCharset": "utf-8",
                 "outCharset": "utf-8", "notice": 0, "platform": "h5", "needNewCode": 1,
                 "ct": 23, "cv": 0},
        "req_0": {"module": "music.login.LoginServer", "method": method, "param": params}
    }, separators=(",", ":"))
    sign = zzc_sign(body)
    url = f"https://u6.y.qq.com/cgi-bin/musics.fcg?_webcgikey={method}&sign={sign}&_={int(time.time()*1000)}"
    r = requests.post(url, data=body, headers=HEADERS, timeout=30).json()
    r0 = r.get("req_0", {})
    if r.get("code") != 0 or r0.get("code") != 0:
        raise RuntimeError(f"API error: {r.get('code')}/{r0.get('code')}")
    return r0.get("data", {})

def create_qrcode() -> dict:
    d = goms("CreateQRCode", {"tmeAppID": "qqmusic", "ct": 11, "cv": 20030508})
    return {"id": d["qrcodeID"], "url": d["qrcode"], "expires": int(d.get("expiresIn", 300)),
            "webConf": d.get("webConf", "{}")}

def parse_mqtt_publish(data: bytes) -> Optional[dict]:
    if len(data) < 2 or (data[0] >> 4) & 0xF != 3: return None
    pos = 1
    remaining_len, mul = 0, 1
    while pos < len(data):
        d = data[pos]; pos += 1
        remaining_len += (d & 0x7F) * mul; mul *= 128
        if not (d & 0x80): break
    fhl = pos; he = fhl + remaining_len
    tl = (data[pos] << 8) | data[pos + 1]; pos += 2
    topic = data[pos:pos+tl].decode("utf-8", errors="replace"); pos += tl
    if (data[0] >> 1) & 3: pos += 2
    pl, mul = 0, 1
    while pos < len(data):
        d = data[pos]; pos += 1
        pl += (d & 0x7F) * mul; mul *= 128
        if not (d & 0x80): break
    up, pe = {}, pos + pl
    while pos < pe and pos < len(data):
        t = data[pos]; pos += 1
        if t == 0x26:
            kl = (data[pos] << 8) | data[pos+1]; pos += 2
            k = data[pos:pos+kl].decode("utf-8", errors="replace"); pos += kl
            vl = (data[pos] << 8) | data[pos+1]; pos += 2
            v = data[pos:pos+vl].decode("utf-8", errors="replace"); pos += vl; up[k] = v
        elif 0x01 <= t <= 0x25: pos += 1
        elif 0x27 <= t <= 0x2B: pos += 2
        elif 0x2C <= t <= 0x3F: pos += 4
        elif t in (0x40, 0x41):
            sl = (data[pos] << 8) | data[pos+1]; pos += 2 + sl
        elif t == 0x42:
            sl = (data[pos] << 8) | data[pos+1]; pos += 2 + sl
        else: break
    payload = data[pos:he]
    return {"topic": topic, "payload": payload, "userProperties": up, "type": up.get("type", "")}

QR_PAGE_URL = "https://y.qq.com/m/client/qr_code_login/index.html?tmeAppID=qqmusic&frame=1&ct=11&cv=20030508"

async def main():
    from playwright.async_api import async_playwright

    print("=" * 60)
    print("  QQ Music 扫码登录")
    print("=" * 60)

    print("\n[1] 创建二维码...")
    qr = create_qrcode()
    qr_path = os.path.abspath("qrcode.png")
    qr_url = qr["url"]
    if qr_url.startswith("data:"):
        img = base64.b64decode(qr_url.split(",", 1)[1])
    else:
        img = requests.get(qr_url, headers=HEADERS, timeout=30).content
    with open(qr_path, "wb") as f: f.write(img)
    print(f"  [+] 二维码已保存: {qr_path}")
    # 解码二维码内容
    try:
        from pyzbar.pyzbar import decode as pyzbar_decode
        import PIL.Image as PIL_Image
        qr_img = PIL_Image.open(io.BytesIO(img))
        decoded = pyzbar_decode(qr_img)
        if decoded:
            print(f"  [+] 二维码内容: {decoded[0].data.decode()}")
    except:
        pass
    print()

    # 拦截脚本
    qr_resp = {"code": 0, "req_0": {"code": 0, "data": {"qrcodeID": qr["id"], "qrcode": qr["url"],
              "expiresIn": qr["expires"], "webConf": qr["webConf"]}}}
    qr_resp_json = json.dumps(qr_resp)
    intercept_script = f"""
    (function() {{
        const FAKE_RESP = {qr_resp_json};
        let intercepted = false;
        const origOpen = XMLHttpRequest.prototype.open;
        const origSend = XMLHttpRequest.prototype.send;
        XMLHttpRequest.prototype.open = function(m, u) {{ this._url = u; return origOpen.apply(this, arguments); }};
        XMLHttpRequest.prototype.send = function(body) {{
            const self = this;
            if (this._url && this._url.includes('musics.fcg') && body) {{
                try {{
                    const d = JSON.parse(typeof body === 'string' ? body : new TextDecoder().decode(body));
                    const r0 = d && (d.req_0 || (d.req && d.req.req_0));
                    if (r0 && r0.method === 'CreateQRCode' && !intercepted) {{
                        intercepted = true;
                        setTimeout(function() {{
                            Object.defineProperty(self,'readyState',{{value:4,writable:true}});
                            Object.defineProperty(self,'status',{{value:200,writable:true}});
                            Object.defineProperty(self,'responseText',{{value:JSON.stringify(FAKE_RESP),writable:true}});
                            Object.defineProperty(self,'response',{{value:JSON.stringify(FAKE_RESP),writable:true}});
                            if(self.onreadystatechange) self.onreadystatechange();
                            if(self.onload) self.onload();
                        }},100);
                        return;
                    }}
                }} catch(e){{}}
            }}
            window._lastRequestBody = body;
            origSend.apply(this, arguments);
        }};
    }})();
    """

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=FULL_UA,
            viewport={"width": 1440, "height": 2560}, device_scale_factor=3.5)
        page = await context.new_page()

        # 收集 MQTT cookies + 状态
        cookies_received = []
        mqtt_messages = []
        scanned = False

        def handle_ws_frame(frame):
            nonlocal scanned, cookies_received
            data = frame.payload if hasattr(frame, 'payload') else bytes(frame)
            if not isinstance(data, bytes): return
            parsed = parse_mqtt_publish(data)
            if not parsed: return
            mqtt_messages.append(parsed)
            pbytes = parsed.get("payload", b"")
            try:
                pobj = json.loads(pbytes.decode("utf-8")) if pbytes else {}
            except:
                pobj = {}
            mt = parsed.get("type", "")
            if mt == "scanned":
                scanned = True
                app = pobj.get("appName", "")
                print(f"\r  [+] 已扫码 - {app}               ")
            elif mt == "cookies" or "cookies" in pobj:
                cookies_received.append(pobj)

        def on_ws(ws):
            ws.on("framereceived", lambda f: handle_ws_frame(f))

        page.on("websocket", on_ws)

        # 注入拦截脚本
        await page.add_init_script(intercept_script)
        await page.goto(QR_PAGE_URL, wait_until="networkidle", timeout=30000)
        await page.wait_for_timeout(3000)

        print("  [*] 请用手机 QQ 音乐 App 扫描二维码")
        deadline = time.time() + 900

        while time.time() < deadline:
            if cookies_received:
                break
            remaining = int(deadline - time.time())
            status = " 已扫码,请在手机上确认..." if scanned else " 等待扫码..."
            sys.stdout.write(f"\r  [*]{status} ({remaining}s)  ")
            sys.stdout.flush()
            await asyncio.sleep(1)

        print()

        native_data = None
        if cookies_received:
            cks = cookies_received[0].get("cookies", {})
            mq_key = mq_uin = mq_qid = ""
            for k, v in cks.items():
                val = v if isinstance(v, str) else v.get("value", "")
                if k == "qqmusic_key": mq_key = val
                elif k == "qqmusic_uin": mq_uin = val
                elif k == "qrcode_id": mq_qid = val

            if mq_key and mq_uin and mq_qid:
                await page.evaluate(f"""
                    document.cookie = "qqmusic_uin={mq_uin}; domain=.qq.com; path=/";
                    document.cookie = "uin={mq_uin}; domain=.qq.com; path=/";
                """)
                await page.wait_for_timeout(500)

                login_script = f"""
                (async function() {{
                    if (typeof Music === 'undefined' || !Music.uajaxAsync) return null;
                    try {{
                        const result = await Music.uajaxAsync(
                            {{comm: {{ct: 11, cv: 20030508}}}},
                            [{{module: 'music.login.LoginServer', method: 'Login',
                              param: {{
                                loginType: 6, needCookie: 1,
                                tmeAppID: 'qqmusic',
                                str_musicid: '{mq_uin}',
                                qrCodeID: '{mq_qid}',
                                token: '{mq_key}',
                              }}}}]
                        );
                        return JSON.stringify(result);
                    }} catch(e) {{ return null; }}
                }})()
                """
                try:
                    rj = await page.evaluate(login_script)
                    if rj:
                        rd = json.loads(rj)
                        res = rd.get("res") if isinstance(rd.get("res"), dict) else (rd.get("response") or {}).get("res")
                        r0 = (res or {}).get("req_0", {}) if isinstance(res, dict) else {}
                        if r0.get("code") == 0:
                            native_data = r0.get("data", {})
                except:
                    pass

        print()
        if native_data:
            wk = native_data.get("musickey", "")
            uid = str(native_data.get("musicid", ""))
            rk = native_data.get("refresh_key", "")
            oid = native_data.get("openid", "")
            eu = native_data.get("encryptUin", "")

            all_c = {
                "login_type": "2",
                "tmeLoginMethod": "3",
                "uin": f"o{uid}",
                "euin": eu,
                "psrf_qqopenid": "",
                "psrf_qqaccess_token": "",
                "psrf_access_token_expiresAt": "",
                "tmeLoginType": str(native_data.get("loginType", "1")),
                "wxuin": f"o{uid}",
                "wxopenid": oid or "",
                "acctype": "wx",
                "qm_keyst": wk,
                "p_lskey": wk,
                "qqmusic_key": wk,
                "refresh_key": rk or "",
            }

            print()
            cookie_str = "; ".join([f"{k}={v}" for k, v in all_c.items() if v])
            print(f"  Cookie 字符串:\n  {cookie_str}")

            with open("cookies.json", "w", encoding="utf-8") as f:
                json.dump(all_c, f, ensure_ascii=False, indent=2)
            print(f"\n  [+] 已保存 cookies.json")
        else:
            print("  获取失败")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
