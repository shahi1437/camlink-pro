/* আড্ডামেলা shield (v4.1.0). A website cannot fully stop a screenshot (another
   phone can always photograph the screen); this makes it hard, visible and
   traceable. The nudity check runs on this device only: no frame leaves it. */
const LIVE_AREA="#msgs,#tongMsgs,.call,.tong-videos,.paper";
["contextmenu","copy","cut","dragstart","selectstart"].forEach(ev=>document.addEventListener(ev,e=>{
  const t=e.target.nodeType===1?e.target:e.target.parentElement;if(t?.closest(LIVE_AREA)&&!t.closest("input,textarea"))e.preventDefault()}));
let coverTimer=null;
const isLive=()=>$("landing").hidden;
function cover(on,ms){clearTimeout(coverTimer);document.body.classList.toggle("covered",on&&isLive());if(on&&ms)coverTimer=setTimeout(()=>cover(false),ms)}
/* leaving the page (app switcher, snipping tool) hides the chat first */
document.addEventListener("visibilitychange",()=>cover(document.hidden));
addEventListener("blur",()=>cover(true));addEventListener("focus",()=>cover(false));addEventListener("pagehide",()=>cover(true));
addEventListener("pointerdown",()=>{if(document.body.classList.contains("covered")&&!coverTimer)cover(false)},true);
function shotKey(e){const k=(e.key||"").toLowerCase();
  if(k==="printscreen"||e.metaKey&&e.shiftKey&&["3","4","5","s","#","$","%"].includes(k)||(e.ctrlKey||e.metaKey)&&k==="p"){
    if(!isLive())return;e.preventDefault();cover(true,2500);navigator.clipboard?.writeText("").catch(()=>{});
    toast("📸 Screenshot নেওয়া নিষেধ। সাথের মানুষকে জানানো হয়েছে");
    if(state==="chatting")wsSend({type:"shot"});else if(typeof tws!=="undefined"&&tws)tongSend({type:"shot"})}}
addEventListener("keydown",shotKey);addEventListener("keyup",e=>{if(e.key==="PrintScreen")shotKey(e)});
/* faint code behind every line: a leaked picture names its chat */
function stampChat(id,code){const s=`<svg xmlns="http://www.w3.org/2000/svg" width="190" height="120"><text x="10" y="70" transform="rotate(-20 95 60)" font-family="sans-serif" font-size="15" fill="#94a3b8" fill-opacity=".17">addamela ${String(code).replace(/[^\w-]/g,"")}</text></svg>`;
  $(id).style.backgroundImage=`url("data:image/svg+xml,${encodeURIComponent(s)}")`}
document.querySelectorAll("video").forEach(v=>{v.disablePictureInPicture=true;v.disableRemotePlayback=true});

/* ---------- hide my IP from the other person in calls ---------- */
const ipBox=$("hideIp");try{ipBox.checked=localStorage.getItem("addamela_hideip")==="1"}catch(e){}
ipBox.onchange=()=>{try{localStorage.setItem("addamela_hideip",ipBox.checked?"1":"0")}catch(e){}};
function rtcConfig(iceServers){const relay=(iceServers||[]).some(s=>[].concat(s.urls).some(u=>/^turns?:/.test(u)));
  if(ipBox.checked&&!relay)toast("🛡️ এখন IP লুকানো যাচ্ছে না, relay server নেই");
  return{iceServers:iceServers||[],...(ipBox.checked&&relay?{iceTransportPolicy:"relay"}:{})}}

/* ---------- nudity guard on received video ---------- */
let nudeModel=null;
function loadGuard(){return nudeModel||(nudeModel=(async()=>{
  if(!window.tf)await new Promise((ok,no)=>{const s=document.createElement("script");s.src="/static/nsfw/tf.min.js";s.onload=ok;s.onerror=no;document.head.append(s)});
  return tf.loadLayersModel("/static/nsfw/model.json")})().catch(e=>{nudeModel=null;throw e}))}
/* 0..1, how sure the model is that this frame is sexual */
async function nudeScore(v){const m=await loadGuard(),out=tf.tidy(()=>m.predict(tf.browser.fromPixels(v).resizeBilinear([224,224]).toFloat().div(255).expandDims(0)));
  const p=await out.data();out.dispose();return p[1]+p[3]} // [drawing, hentai, neutral, porn, sexy]
const watched=new WeakSet();
function guardVideo(v,tile,report){if(watched.has(v))return;watched.add(v);let hits=0,trusted=null;
  const look=async()=>{if(!v.isConnected||!v.srcObject){watched.delete(v);tile.classList.remove("nude");tile.querySelector(".nude-box")?.remove();return}
    let wait=3000;
    if(v.videoWidth&&!document.hidden&&trusted!==v.srcObject&&!tile.classList.contains("nude"))try{const t=performance.now(),s=await nudeScore(v);
      hits=s>.8?hits+1:0;if(hits>=2||s>.96)hide();if(performance.now()-t>1200)wait=9000}catch(e){wait=15000}
    setTimeout(look,wait)};
  function hide(){hits=0;tile.classList.add("nude");const b=el("div","nude-box"),bad=el("button","red","🆘 Report"),ok=el("button","ghost","ভুল, দেখান");
    b.append(el("b","","🙈 আপত্তিকর মনে হওয়ায় ঢেকে দেওয়া হয়েছে"),bad,ok);
    bad.onclick=e=>{e.stopPropagation();report()};ok.onclick=e=>{e.stopPropagation();trusted=v.srcObject;tile.classList.remove("nude");b.remove()};tile.append(b)}
  setTimeout(look,1500)}

let warnedOnce=false;
function shieldHandle(m){
  if(m.type==="shot"){sysMsg("📸 সাবধান! সাথের মানুষটা screenshot নেওয়ার চেষ্টা করেছে");haptic([90,60,90]);return true}
  if(m.type==="matched"){stampChat("msgs",m.session_code||"");
    if(!warnedOnce){warnedOnce=true;setTimeout(()=>sysMsg("🔒 এই আড্ডা শুধু আপনাদের দুজনের। তবু নিজের ছবি, নাম, নম্বর দেবেন না: কেউ অন্য ফোন দিয়ে ছবি তুললে আটকানো যায় না"),0)}}
  if(m.type==="strike"&&m.kind)sysMsg(m.message);
  return false}
