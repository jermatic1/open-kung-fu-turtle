"""The captive-portal setup page: join a home network or just play. Kept small (one request)."""
PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kung Fu Turtle</title>
<style>body{font:16px sans-serif;max-width:26em;margin:0 auto;padding:1em;color:#222}
h1{font-size:1.3em;margin:.2em 0}.s{color:#666;font-size:.9em}
button{font:inherit;padding:.6em;border:0;border-radius:6px;background:#2a7;color:#fff;width:100%;margin:.3em 0}
button:disabled{opacity:.5}.g{background:#888}.n{background:#eee;color:#222;display:flex;justify-content:space-between}
.r{display:flex;gap:.4em;align-items:center}.r #k{flex:1;font:inherit;padding:.5em;min-width:0}
.r button{width:auto;margin:0}#m{margin:.8em 0;font-weight:bold}</style>
</head><body><h1 id="t">Kung Fu Turtle</h1><div class="s" id="st">&nbsp;</div>
<p>Connect the robot to your home Wi-Fi so it can be reached from your network, or skip this to
play over the robot's own hotspot.</p>
<div id="l"><button class="g" onclick="scan()">Find networks</button></div>
<div id="f" hidden><b id="ss"></b>
<div class="r"><input id="k" type="password" placeholder="Wi-Fi password" autocomplete="off">
<label onpointerdown="event.preventDefault()" onmousedown="event.preventDefault()"><input type="checkbox" onchange="k.type=checked?'text':'password'"> show</label></div>
<button id="c" onclick="go()">Connect</button><button class="g" onclick="pick()">Back</button></div>
<div id="m"></div>
<script>
var $=function(i){return document.getElementById(i)},sel='',ns=[];
function api(u,b){return fetch(u,b===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify(b)}).then(function(r){return r.json().then(function(j){if(!r.ok)throw j.error||r.status;return j})})}
function bars(r){return r>-60?'▂▄▆':r>-75?'▂▄':'▂'}
function msg(t){$('m').textContent=t}
function show(s){var w=s.wifi;$('t').textContent=s.name;
 $('st').textContent=w.sta.connected?'On '+w.sta.ssid+' at '+w.sta.ip:'Not on home Wi-Fi';return s}
function list(){$('l').innerHTML='';ns.forEach(function(n){var b=document.createElement('button');b.className='n';
 b.innerHTML='<span></span><span>'+(n.secure?'🔒 ':'')+bars(n.rssi)+'</span>';
 b.firstChild.textContent=n.ssid;b.onclick=function(){sel=n.ssid;$('ss').textContent=n.ssid;$('l').hidden=true;
 $('f').hidden=false;$('k').value='';msg('');if(n.secure)$('k').focus()};$('l').appendChild(b)})}
function scan(){$('l').textContent='Looking for networks...';api('/api/wifi/scan').then(function(r){ns=r;list()},
 function(){$('l').innerHTML='<button class="g" onclick="scan()">Try again</button>'})}
function pick(){$('f').hidden=true;$('l').hidden=false;msg('')}
function go(){$('c').disabled=true;msg('Connecting to '+sel+'...');
 api('/api/wifi/join',{ssid:sel,key:$('k').value}).then(poll,function(e){$('c').disabled=false;msg('Error: '+e)})}
function poll(){api('/api/status').then(show).then(function(s){var j=s.wifi.join||{};
 if(j.state=='connected'){msg('Connected! The robot is at '+j.ip+' on '+j.ssid+'. You can close this page.');api('/api/portal/done',{})}
 else if(j.state=='failed')msg('Could not connect: '+j.error+'.');else return setTimeout(poll,1000);$('c').disabled=false},
 function(){setTimeout(poll,1000)})}
api('/api/status').then(show);
</script></body></html>
"""
