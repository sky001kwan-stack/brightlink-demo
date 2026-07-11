#!/usr/bin/env python3
"""Automate Vercel device-code login via Chrome CDP."""
import json
import time
import urllib.request
import websocket

def get_vercel_tab_ws(port=9222):
    resp = urllib.request.urlopen(f'http://localhost:{port}/json', timeout=5)
    tabs = json.loads(resp.read())
    for t in tabs:
        url = t.get('url', '')
        if 'vercel.com/oauth/device' in url or 'Authorize' in t.get('title', ''):
            return t['webSocketDebuggerUrl'], t
    return None, None

def send_cmd(ws, cmd_id, method, params=None):
    if params is None:
        params = {}
    msg = json.dumps({'id': cmd_id, 'method': method, 'params': params})
    ws.send(msg)
    while True:
        resp = json.loads(ws.recv())
        if resp.get('id') == cmd_id:
            return resp.get('result', {})

def evaluate(ws, expression):
    result = send_cmd(ws, int(time.time() * 1000) % 100000, 'Runtime.evaluate', {
        'expression': expression,
        'returnByValue': True
    })
    val = result.get('result', {}).get('value', '')
    if 'exceptionDetails' in result:
        exc = result.get('exceptionDetails', {}).get('text', '')
        return f'[ERROR] {exc}'
    return val

def click_element(ws, selector):
    """Find element by selector and click it using CDP."""
    # First find the element
    result = send_cmd(ws, int(time.time() * 1000) % 100000, 'Runtime.evaluate', {
        'expression': f'''
        (() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return null;
            const rect = el.getBoundingClientRect();
            return {{
                x: rect.x + rect.width/2,
                y: rect.y + rect.height/2,
                text: (el.innerText || el.value || '').substring(0, 50),
                tag: el.tagName,
                visible: rect.width > 0 && rect.height > 0
            }};
        }})()
        ''',
        'returnByValue': True
    })
    val = result.get('result', {}).get('value', None)
    if not val:
        print(f"  Element '{selector}' not found!")
        return False
    if not val.get('visible'):
        print(f"  Element '{selector}' not visible!")
        return False
    
    print(f"  Clicking '{selector}': {val['text']} at ({val['x']:.0f}, {val['y']:.0f})")
    # Click via CDP Input.dispatchMouseEvent
    send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchMouseEvent', {
        'type': 'mousePressed',
        'x': val['x'],
        'y': val['y'],
        'button': 'left',
        'clickCount': 1
    })
    send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchMouseEvent', {
        'type': 'mouseReleased',
        'x': val['x'],
        'y': val['y'],
        'button': 'left',
        'clickCount': 1
    })
    return True

def type_text(ws, text):
    """Type text by sending key events."""
    for char in text:
        send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchKeyEvent', {
            'type': 'keyDown',
            'key': char,
            'text': char
        })
        send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchKeyEvent', {
            'type': 'keyUp',
            'key': char
        })
        time.sleep(0.02)

# Connect
ws_url, tab_info = get_vercel_tab_ws()
if not ws_url:
    print("FATAL: Vercel tab not found!")
    # Try navigating to it
    resp = urllib.request.urlopen('http://localhost:9222/json', timeout=5)
    tabs = json.loads(resp.read())
    for t in tabs:
        if t.get('type') == 'page' and 'newtab' in t.get('url', '').lower() or t.get('url') == '':
            tid = t['id']
            import urllib.parse
            nav_url = f'http://localhost:9222/devtools/page/{tid}/navigate?url={urllib.parse.quote("https://vercel.com/oauth/device?user_code=ZJQZ-NHFM", safe="")}'
            req = urllib.request.Request(nav_url, method='PUT')
            urllib.request.urlopen(req, timeout=5)
            time.sleep(2)
            resp2 = urllib.request.urlopen('http://localhost:9222/json', timeout=5)
            tabs2 = json.loads(resp2.read())
            for t2 in tabs2:
                if t2['id'] == tid:
                    ws_url = t2['webSocketDebuggerUrl']
                    break
            break
    
    if not ws_url:
        print("Could not navigate to Vercel. Aborting.")
        exit(1)

print(f"Connecting to: {ws_url}")
ws = websocket.create_connection(ws_url, timeout=30, origin='http://localhost:9222')
print("Connected!")

# Enable necessary domains
send_cmd(ws, 1, 'Page.enable')
send_cmd(ws, 2, 'Runtime.enable')
send_cmd(ws, 3, 'DOM.enable')

time.sleep(2)

# Get page info
title = evaluate(ws, 'document.title')
url = evaluate(ws, 'window.location.href')
print(f"\nTitle: {title}")
print(f"URL: {url}")

# Get all visible text
text = evaluate(ws, "document.body?.innerText || 'no body'")
print(f"\n--- Page text (first 3000) ---\n{text[:3000]}")
print("\n---")

# Find all interactive elements
buttons = evaluate(ws, '''
JSON.stringify(
    Array.from(document.querySelectorAll('button, a, input, [role="button"], [tabindex]:not([tabindex="-1"])')).map(el => ({
        tag: el.tagName,
        type: el.type || '',
        text: (el.innerText || el.value || el.placeholder || '').substring(0, 60),
        id: el.id || '',
        class: (el.className || '').substring(0, 80),
        href: el.href || '',
        role: el.getAttribute('role') || '',
        visible: el.offsetParent !== null && el.offsetWidth > 0
    })).filter(el => el.visible)
)
''')
print(f"\n--- Interactive elements ---")
try:
    btns = json.loads(buttons) if isinstance(buttons, str) else buttons
    for i, b in enumerate(btns):
        print(f"  [{i}] <{b['tag']}> text='{b['text']}'")
except:
    print(buttons[:2000])

ws.close()
