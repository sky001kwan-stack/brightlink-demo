#!/usr/bin/env python3
"""Automate Vercel device-code login via Chrome CDP - Email flow."""
import json
import time
import urllib.request
import websocket

EMAIL = "sky001.kwan@gmail.com"

def get_tab_ws(port=9222):
    resp = urllib.request.urlopen(f'http://localhost:{port}/json', timeout=5)
    tabs = json.loads(resp.read())
    for t in tabs:
        url = t.get('url', '')
        if 'vercel.com/oauth/device' in url:
            return t['webSocketDebuggerUrl'], t
    return None, None

def send_cmd(ws, cmd_id, method, params=None):
    if params is None: params = {}
    msg = json.dumps({'id': cmd_id, 'method': method, 'params': params})
    ws.send(msg)
    while True:
        resp = json.loads(ws.recv())
        if resp.get('id') == cmd_id:
            return resp.get('result', {})

def js(ws, expr):
    r = send_cmd(ws, int(time.time() * 1000) % 100000, 'Runtime.evaluate', {
        'expression': expr, 'returnByValue': True
    })
    exc = r.get('exceptionDetails')
    if exc:
        return f"[ERR] {exc.get('text','')}"
    return r.get('result', {}).get('value', '')

def js_raw(ws, expr):
    r = send_cmd(ws, int(time.time() * 1000) % 100000, 'Runtime.evaluate', {
        'expression': expr, 'returnByValue': True
    })
    return r

def click_text(ws, text):
    """Click element whose innerText contains the given text."""
    result = js_raw(ws, f'''
    (() => {{
        const all = document.querySelectorAll('button, a, [role="button"], span, div');
        for (const el of all) {{
            if ((el.innerText || '').trim() === {json.dumps(text)}) {{
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0) {{
                    el.dispatchEvent(new MouseEvent('click', {{bubbles:true,cancelable:true,view:window}}));
                    return 'clicked via dispatch';
                }}
            }}
        }}
        return 'not found';
    }})()
    ''')
    print(f"  Click '{text}': {result.get('result',{}).get('value','?')}")
    return True

def click_coords(ws, text_match):
    """Find element by text match and click at its center coordinates."""
    result = js_raw(ws, f'''
    (() => {{
        const all = document.querySelectorAll('button, a, [role="button"], span, div');
        for (const el of all) {{
            const t = (el.innerText || '').trim();
            const r = el.getBoundingClientRect();
            if (t.includes({json.dumps(text_match)}) && r.width > 0 && r.height > 0) {{
                return JSON.stringify({{x: r.x + r.width/2, y: r.y + r.height/2, text: t.substring(0,50), tag: el.tagName, w: r.width, h: r.height}});
            }}
        }}
        return 'null';
    }})()
    ''')
    val = result.get('result', {}).get('value', 'null')
    if val == 'null':
        print(f"  Element with '{text_match}' not found!")
        return False
    pos = json.loads(val)
    print(f"  Found '{text_match}': {pos['text']} at ({pos['x']:.0f}, {pos['y']:.0f}) size={pos['w']}x{pos['h']}")
    
    # Click at coordinates using CDP
    send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchMouseEvent', {
        'type': 'mousePressed', 'x': pos['x'], 'y': pos['y'],
        'button': 'left', 'clickCount': 1
    })
    send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchMouseEvent', {
        'type': 'mouseReleased', 'x': pos['x'], 'y': pos['y'],
        'button': 'left', 'clickCount': 1
    })
    return True

def type_text_cdp(ws, text):
    """Type text character by character using CDP."""
    for ch in text:
        evt = {'type': 'rawKeyDown', 'key': ch, 'text': ch, 'windowsVirtualKeyCode': ord(ch.upper()), 'unmodifiedText': ch}
        if len(ch) == 1:
            evt['type'] = 'keyDown'
            evt['windowsVirtualKeyCode'] = ord(ch.upper())
            send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchKeyEvent', evt)
            evt2 = dict(evt)
            evt2['type'] = 'keyUp'
            send_cmd(ws, int(time.time() * 1000) % 100000, 'Input.dispatchKeyEvent', evt2)
        time.sleep(0.03)

def set_input_value(ws, selector, value):
    """Set input value by evaluating JS."""
    escaped = value.replace('\\', '\\\\').replace("'", "\\'")
    r = js_raw(ws, f'''
    (() => {{
        const el = document.querySelector({json.dumps(selector)});
        if (!el) return 'no el';
        el.value = {json.dumps(value)};
        el.dispatchEvent(new Event('input', {{bubbles:true}}));
        el.dispatchEvent(new Event('change', {{bubbles:true}}));
        return 'set: ' + el.value;
    }})()
    ''')
    return r.get('result',{}).get('value','?')

# ===== MAIN =====
ws_url, _ = get_tab_ws()
if not ws_url:
    print("FATAL: No Vercel tab")
    exit(1)

print(f"Connecting...")
ws = websocket.create_connection(ws_url, timeout=30, origin='http://localhost:9222')
send_cmd(ws, 1, 'Page.enable')
send_cmd(ws, 2, 'Runtime.enable')
send_cmd(ws, 3, 'DOM.enable')
time.sleep(1)

print(f"\n--- Title: {js(ws, 'document.title')} ---")

# --- STEP 1: Click "Continue with Email" (on the initial page) ---
# The button says "Continue with Email" and there's an input field
print("\n[Step 1] Click 'Continue with Email' button...")
click_coords(ws, 'Continue with Email')
time.sleep(2)

# Check what appeared
page_text = js(ws, "document.body?.innerText || ''")
print(f"\n--- After click, page text ---\n{page_text[:2000]}")

# --- STEP 2: If there's an email input, fill it ---
# Check if input appeared
email_input = js(ws, '''
(() => {
    const inp = document.querySelector('input[type="email"], input[name="email"], input[placeholder*="mail"], input[type="text"]');
    if (inp) {
        const r = inp.getBoundingClientRect();
        return JSON.stringify({exists: true, placeholder: inp.placeholder || '', x: r.x, y: r.y, w: r.width, h: r.height});
    }
    return JSON.stringify({exists: false});
})()
''')
print(f"\n[Step 2] Email input: {email_input[:300]}")

if '"exists": true' in email_input:
    inp_info = json.loads(email_input)
    print(f"  Setting email to: {EMAIL}")
    # Click on the input first
    if inp_info.get('w', 0) > 0:
        x = inp_info['x'] + inp_info['w']/2
        y = inp_info['y'] + inp_info['h']/2
        send_cmd(ws, 99, 'Input.dispatchMouseEvent', {'type': 'mousePressed', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1})
        send_cmd(ws, 99, 'Input.dispatchMouseEvent', {'type': 'mouseReleased', 'x': x, 'y': y, 'button': 'left', 'clickCount': 1})
        time.sleep(0.5)
    
    # Clear and type
    result = set_input_value(ws, 'input[type="email"], input[name="email"], input[placeholder*="mail"], input[type="text"]', EMAIL)
    print(f"  Set input result: {result}")
    time.sleep(1)
    
    # Find and click the submit/continue button
    page_text2 = js(ws, "document.body?.innerText || ''")
    print(f"\n--- After filling email ---\n{page_text2[:1500]}")
    
    # Try clicking a "Continue" or "Send" button
    for btn_text in ['Continue', 'Send', 'Submit', 'Next']:
        if btn_text in page_text2:
            print(f"\n[Step 3] Click '{btn_text}' button...")
            click_coords(ws, btn_text)
            time.sleep(2)
            break
    
    # Check final state
    final_text = js(ws, "document.body?.innerText || ''")
    print(f"\n--- Final page state ---\n{final_text[:1500]}")
    
    # Check URL
    final_url = js(ws, "window.location.href")
    print(f"\nFinal URL: {final_url}")

ws.close()
print("\nDone!")
