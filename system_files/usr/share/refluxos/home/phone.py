#!/usr/bin/python3
"""The phone remote for RefluxOS: a small web page, served on the home network
only while "Phone remote" is on in Settings. The address holds a secret code,
shown as a QR code on the TV; without it every request gets "not found"."""
import hmac
import html
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import steamdata  # noqa: E402

PORT = 8484
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
FIFO = os.path.join(RUNTIME, "refluxos-home.input")
TYPED_FILE = os.path.join(RUNTIME, "refluxos-typed")
CONFIG = os.path.expanduser("~/.config/refluxos/home.json")
TOKEN_FILE = os.path.expanduser("~/.config/refluxos/phone-token")
KEYS = "udlrabxm"

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<title>RefluxOS remote</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:#0d0a18;color:#fff;font-family:system-ui,sans-serif;text-align:center;
 user-select:none;-webkit-user-select:none}
h1{font-size:20px;margin:18px 0 4px;background:linear-gradient(90deg,#8b5cf6,#ec4899);
 -webkit-background-clip:text;background-clip:text;color:transparent}
#say{height:20px;font-size:13px;color:#a99fc2}
nav{display:flex;gap:8px;justify-content:center;margin:10px}
nav button{flex:1;max-width:160px;padding:10px;border-radius:12px;background:#1b1530;color:#cfc6e6;border:0;font-size:15px}
nav button.on{background:linear-gradient(90deg,#8b5cf6,#ec4899);color:#fff}
.pad{display:grid;grid-template-columns:repeat(3,84px);grid-template-rows:repeat(3,84px);gap:8px;
 justify-content:center;margin:18px auto}
button.k{border:0;border-radius:20px;background:#221a3b;color:#fff;font-size:26px}
button.k:active{background:#ec4899}
.row{display:flex;gap:10px;justify-content:center;margin:12px}
.row button{width:84px;height:60px;font-size:17px}
#a{background:linear-gradient(135deg,#8b5cf6,#ec4899)}
input{width:70%;max-width:320px;padding:12px;border-radius:12px;border:1px solid #3a2d63;background:#15102a;
 color:#fff;font-size:16px}
#send{padding:12px 16px;border-radius:12px;border:0;background:#8b5cf6;color:#fff;font-size:16px}
#shots img{width:92%;max-width:520px;border-radius:12px;margin:8px 0}
#shots p{color:#a99fc2}
.hide{display:none}
</style></head><body>
<h1>RefluxOS remote</h1><div id="say"></div>
<nav><button id="t1" class="on" onclick="tab(1)">Remote</button><button id="t2" onclick="tab(2)">Pictures</button></nav>
<div id="remote">
<div class="pad">
<span></span><button class="k" data-k="u">&#9650;</button><span></span>
<button class="k" data-k="l">&#9664;</button><button class="k" id="a" data-k="a">OK</button><button class="k" data-k="r">&#9654;</button>
<span></span><button class="k" data-k="d">&#9660;</button><span></span>
</div>
<div class="row"><button class="k" data-k="b">Back</button><button class="k" data-k="x">Info</button><button class="k" data-k="m">Menu</button></div>
<div class="row"><button class="k" data-v="down">Vol -</button><button class="k" data-v="up">Vol +</button></div>
<div class="row"><input id="text" placeholder="Type for the TV keyboard" autocomplete="off" autocapitalize="off">
<button id="send" onclick="sendText()">Send</button></div>
</div>
<div id="shots" class="hide"></div>
<script>
var say=document.getElementById('say');
function call(path,body){
  return fetch(path,{method:'POST',body:body||''}).then(function(r){return r.json()})
    .then(function(j){say.textContent=j.say||'';return j})
    .catch(function(){say.textContent='Cannot reach the PC'});
}
document.querySelectorAll('button.k').forEach(function(b){
  b.addEventListener('click',function(){
    if(navigator.vibrate)navigator.vibrate(15);
    if(b.dataset.k)call('key/'+b.dataset.k);else call('volume/'+b.dataset.v);
  });
});
function sendText(){
  var t=document.getElementById('text');
  if(t.value)call('text',t.value).then(function(){t.value=''});
}
function tab(n){
  document.getElementById('remote').className=n==1?'':'hide';
  document.getElementById('shots').className=n==2?'':'hide';
  document.getElementById('t1').className=n==1?'on':'';
  document.getElementById('t2').className=n==2?'on':'';
  if(n==2)fetch('shots').then(function(r){return r.json()}).then(function(j){
    var box=document.getElementById('shots');box.innerHTML='';
    if(!j.count){box.innerHTML='<p>No pictures yet. Take one from the Xbox button menu in a game.</p>';return}
    for(var i=0;i<j.count;i++){var a=document.createElement('a');a.href='shot/'+i;a.download='';
      var m=document.createElement('img');m.loading='lazy';m.src='shot/'+i;a.appendChild(m);box.appendChild(a)}
    var p=document.createElement('p');p.textContent='Hold a picture to save or share it.';box.appendChild(p);
  });
}
</script></body></html>
"""


def enabled():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            return json.load(f).get("phone_remote") is True
    except (OSError, ValueError, AttributeError):
        return False


def token():
    try:
        with open(TOKEN_FILE) as f:
            value = f.read().strip()
        return value if len(value) >= 12 else None
    except OSError:
        return None


def press(key):
    """Hand one button to Home. False when Home is not on screen."""
    try:
        fd = os.open(FIFO, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        os.write(fd, key.encode())
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


class Handler(BaseHTTPRequestHandler):
    server_version = "RefluxOS"
    sys_version = ""

    def log_message(self, *args):
        pass

    def reply(self, code, body, kind="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def route(self):
        """The part of the address after the secret code, or None without it."""
        path = urllib.parse.urlsplit(self.path).path
        parts = path.split("/", 2)
        secret = token()
        if len(parts) < 3 or not secret or not enabled():
            return None
        if not hmac.compare_digest(parts[1].encode(), secret.encode()):
            return None
        return parts[2]

    def do_GET(self):
        rest = self.route()
        if rest is None:
            time.sleep(0.5)                 # slows down guessing
            self.reply(404, "Not found", "text/plain")
        elif rest == "":
            self.reply(200, PAGE, "text/html; charset=utf-8")
        elif rest == "shots":
            self.reply(200, {"count": min(60, len(steamdata.screenshot_files()))})
        elif rest.startswith("shot/"):
            shots = steamdata.screenshot_files()[:60]
            try:
                path = shots[int(rest[5:])]
                with open(path, "rb") as f:
                    data = f.read()
            except (ValueError, IndexError, OSError):
                self.reply(404, "Not found", "text/plain")
                return
            self.reply(200, data, mimetypes.guess_type(path)[0] or "image/jpeg")
        else:
            self.reply(404, "Not found", "text/plain")

    def do_POST(self):
        rest = self.route()
        if rest is None:
            time.sleep(0.5)
            self.reply(404, "Not found", "text/plain")
            return
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 2000)
        except ValueError:
            length = 0
        body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        if rest.startswith("key/") and rest[4:] in tuple(KEYS):
            ok = press(rest[4:])
            self.reply(200, {"say": "" if ok else "Home is not on screen right now"})
        elif rest in ("volume/up", "volume/down"):
            subprocess.call(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@",
                             "5%+" if rest.endswith("up") else "5%-"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.reply(200, {"say": "Volume " + rest[7:]})
        elif rest == "text":
            text = "".join(ch for ch in body if ch.isprintable())[:200]
            if text:
                with open(TYPED_FILE + ".tmp", "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(TYPED_FILE + ".tmp", TYPED_FILE)
                press("\n")               # wakes Home so it looks at once
            self.reply(200, {"say": "Sent. It shows when a keyboard is open on the TV."})
        else:
            self.reply(404, "Not found", "text/plain")


def main():
    """Listen only while the switch is on; look at the switch every few seconds."""
    server = None
    while True:
        on = enabled()
        if on and server is None:
            try:
                server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
                server.daemon_threads = True
                threading.Thread(target=server.serve_forever, daemon=True).start()
            except OSError as err:
                print("refluxos-phone: cannot listen (%s)" % err, flush=True)
                server = None
        elif not on and server is not None:
            server.shutdown()
            server.server_close()
            server = None
        time.sleep(3)


if __name__ == "__main__":
    main()
