/* আড্ডামেলা features (v4.0.0): sheets on the landing page, in-chat play,
   loadshedding. All text from other people goes through textContent. */
const JELA={"dhaka":[23.81,90.41],"faridpur":[23.61,89.84],"gazipur":[24.0,90.42],"gopalganj":[23.01,89.83],"kishoreganj":[24.43,90.78],"madaripur":[23.16,90.19],"manikganj":[23.86,90.0],"munshiganj":[23.54,90.53],"narayanganj":[23.62,90.5],"narsingdi":[23.92,90.72],"rajbari":[23.76,89.64],"shariatpur":[23.24,90.43],"tangail":[24.25,89.92],"bandarban":[22.2,92.22],"brahmanbaria":[23.96,91.11],"chandpur":[23.23,90.66],"chattogram":[22.36,91.78],"cumilla":[23.46,91.18],"coxsbazar":[21.45,92.01],"feni":[23.02,91.4],"khagrachhari":[23.12,91.98],"lakshmipur":[22.94,90.84],"noakhali":[22.87,91.1],"rangamati":[22.63,92.2],"bagerhat":[22.65,89.79],"chuadanga":[23.64,88.84],"jashore":[23.17,89.21],"jhenaidah":[23.54,89.17],"khulna":[22.85,89.54],"kushtia":[23.91,89.12],"magura":[23.49,89.42],"meherpur":[23.76,88.63],"narail":[23.17,89.51],"satkhira":[22.72,89.07],"bogura":[24.85,89.37],"joypurhat":[25.1,89.03],"naogaon":[24.79,88.94],"natore":[24.42,88.99],"chapainawabganj":[24.6,88.28],"pabna":[24.01,89.24],"rajshahi":[24.37,88.6],"sirajganj":[24.45,89.71],"barguna":[22.16,90.13],"barishal":[22.7,90.35],"bhola":[22.69,90.65],"jhalokati":[22.64,90.2],"patuakhali":[22.36,90.33],"pirojpur":[22.58,89.97],"habiganj":[24.37,91.42],"moulvibazar":[24.48,91.78],"sunamganj":[25.07,91.4],"sylhet":[24.9,91.87],"dinajpur":[25.63,88.64],"gaibandha":[25.33,89.54],"kurigram":[25.81,89.64],"lalmonirhat":[25.92,89.45],"nilphamari":[25.93,88.86],"panchagarh":[26.34,88.55],"rangpur":[25.74,89.24],"thakurgaon":[26.03,88.47],"jamalpur":[24.94,89.94],"mymensingh":[24.75,90.41],"netrokona":[24.88,90.73],"sherpur":[25.02,90.02]};
const jelaName=s=>[...$("districtSel").options].find(o=>o.value===s)?.textContent||s;
async function api(path,body){const r=await fetch(path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify({anon_id:anonId(),...body})});
  const d=await r.json().catch(()=>({}));if(!r.ok)throw new Error(typeof d.detail==="string"?d.detail:"আবার চেষ্টা করুন");return d}
const btn=(text,fn,cls="big-btn")=>{const b=el("button",cls,text);b.onclick=async()=>{b.disabled=true;try{await fn(b)}catch(e){toast(e.message)}b.disabled=false};return b};
const field=(tag,ph,max)=>{const f=el(tag);f.placeholder=ph;f.maxLength=max;f.style.width="100%";if(tag==="textarea")f.rows=3;f.setAttribute("aria-label",ph);return f};
const note=t=>el("p","hint",t);
/* one sheet for every feature */
let sheetStop=null;
function openSheet(title,draw){sheetStop?.();sheetStop=null;$("sheetTitle").textContent=title;const b=$("sheetBody");b.replaceChildren();$("sheet").hidden=false;
  Promise.resolve(draw(b)).catch(e=>b.append(note(e.message)))}
function closeSheet(){sheetStop?.();sheetStop=null;$("sheet").hidden=true}

/* ---------- who I am / whom I want ---------- */
const prefs={gender:"",seek:""};
function setPref(key,val){prefs[key]=val;document.querySelectorAll(`[data-pref="${key}"] button`).forEach(b=>{const on=b.dataset.v===val;b.classList.toggle("sel",on);b.setAttribute("aria-pressed",on)});savePrefs()}
function savePrefs(){try{localStorage.setItem("addamela_prefs",JSON.stringify({...prefs,district:$("districtSel").value,want:$("wantSel").value}))}catch(e){}}
(()=>{[...$("districtSel").options].slice(1).forEach(o=>$("wantSel").append(new Option(o.textContent,o.value)));
  let p={};try{p=JSON.parse(localStorage.getItem("addamela_prefs"))||{}}catch(e){}
  $("districtSel").value=p.district||"";$("wantSel").value=p.want||"";
  document.querySelectorAll("[data-pref]").forEach(g=>{g.querySelectorAll("button").forEach(b=>b.onclick=()=>setPref(g.dataset.pref,b.dataset.v))});
  setPref("gender",p.gender||"");setPref("seek",p.seek||"");
  $("districtSel").onchange=$("wantSel").onchange=savePrefs})();
function dropFilters(){setPref("seek","");$("wantSel").value="";$("campusOnly").checked=$("strictCheck").checked=false;savePrefs();startChat()}
function drawWaitFilter(){const f=[prefs.seek==="f"?"মেয়ে":prefs.seek==="m"?"ছেলে":"",$("wantSel").value&&jelaName($("wantSel").value)].filter(Boolean);
  $("filterNote").hidden=!f.length;$("filterWhat").textContent=f.join(" + ")}

/* ---------- 📜 chirkut ---------- */
function openNotes(){openSheet("📜 অচেনার চিরকুট",async box=>{
  const draw=el("div"),mine=el("div");
  box.append(note("একজন লিখে রেখে যায়, একজন অচেনা মানুষ খুলে উত্তর দেয়। আর কেউ দেখে না।"),
    btn("🎐 একটা চিরকুট খুলুন",async()=>{const{note:n}=await api("/api/notes/draw",{});draw.replaceChildren();
      if(!n){draw.append(note("এখন খোলার মতো চিরকুট নেই। আপনারটা দিয়েই শুরু হোক।"));return}
      const t=field("textarea","আপনার উত্তর…",280),paper=el("div","paper",n.text);
      if(n.district)paper.append(el("small","","— "+jelaName(n.district)+" থেকে কেউ একজন"));
      draw.append(paper,t,btn("উত্তর পাঠান ➤",async()=>{await api("/api/notes/reply",{note_id:n.id,text:t.value});draw.replaceChildren(note("💛 উত্তর চলে গেছে। সে ফিরে এলে পড়বে।"))}),
        btn("🚩 খারাপ লেখা",async()=>{await api("/api/content/report",{kind:"note",id:n.id});draw.replaceChildren(note("সরিয়ে ফেলা হয়েছে, admin দেখবেন।"))},"ghost"))}),draw);
  const w=field("textarea","যেমন: আজ কাউকে একটা কথা বলতে চেয়েছিলাম…",280);
  box.append(el("h3","","নিজেরটা রেখে যান"),w,btn("চিরকুট রাখুন",async()=>{await api("/api/notes",{text:w.value,district:$("districtSel").value});w.value="";toast("📜 রাখা হলো। কেউ উত্তর দিলে এখানেই দেখবেন");await load()}));
  box.append(mine);
  async function load(){const{notes}=await api("/api/notes/mine",{});mine.replaceChildren();if(notes.length)mine.append(el("h3","","আমার চিরকুট"));
    notes.forEach(n=>{const p=el("div","paper"+(n.new?" fresh":""),n.text);
      if(n.reply){p.append(el("p","reply","↳ "+n.reply),btn("🚩",async()=>{await api("/api/content/report",{kind:"note",id:n.id});await load()},"ghost icon-btn"))}
      else p.append(el("small","","এখনো কেউ খোলেনি বা উত্তর দেয়নি"));mine.append(p)});$("noteBadge").hidden=true}
  await load()})}
async function noteBadge(){try{const{unread}=await api("/api/notes/unread",{});$("noteBadge").hidden=!unread;$("noteBadge").textContent=bn(unread)}catch(e){}}

/* ---------- 🗺️ adda map ---------- */
const NS="http://www.w3.org/2000/svg",svgEl=(t,a)=>{const n=document.createElementNS(NS,t);for(const k in a)n.setAttribute(k,a[k]);return n};
const jelaXY=s=>{const[la,lo]=JELA[s];return[(lo-87.95)*62,(26.65-la)*68]};
function openMap(){openSheet("🗺️ আড্ডার মানচিত্র",async box=>{const d=await api("/api/map"),mine=$("districtSel").value;
  const svg=svgEl("svg",{viewBox:"0 0 290 385",class:"adda-map",role:"img","aria-label":"জেলায় জেলায় আড্ডার মানচিত্র"}),info=el("p","center","একটা বিন্দুতে চাপুন");
  const lit={};d.rank.forEach(([k,n])=>lit[k]=n);
  d.week.forEach(([a,b,n])=>{if(a===b)return;const[x1,y1]=jelaXY(a),[x2,y2]=jelaXY(b),fresh=d.today.some(t=>t[0]===a&&t[1]===b);
    svg.append(svgEl("path",{d:`M${x1} ${y1}Q${(x1+x2)/2+(y2-y1)*.18} ${(y1+y2)/2-(x2-x1)*.18} ${x2} ${y2}`,class:"link"+(fresh?" fresh":""),"stroke-width":Math.min(4,1+Math.log2(n))}))});
  Object.keys(JELA).forEach(k=>{const[x,y]=jelaXY(k),c=svgEl("circle",{cx:x,cy:y,r:lit[k]?Math.min(8,3.5+Math.log2(lit[k])):2.6,class:(lit[k]?"lit":"")+(k===mine?" mine":"")});
    const hit=svgEl("circle",{cx:x,cy:y,r:10,class:"hit"});hit.onclick=()=>info.textContent=`${jelaName(k)}: এই সপ্তাহে ${bn(lit[k]||0)}টা আড্ডা`;svg.append(c,hit)});
  box.append(note("দুই জেলার দুজন আড্ডা শেষ করলে মাঝে আলো জ্বলে। শুধু আসল আড্ডা, GPS লাগে না।"),svg,info);
  if(!d.rank.length)box.append(note("এই সপ্তাহে এখনো কোনো রেখা নেই। নিজের জেলা বেছে Start দিন, প্রথম আলোটা আপনার হোক।"));
  d.rank.slice(0,5).forEach(([k,n],i)=>{const r=el("div","rank-row");r.append(el("b","",["🥇","🥈","🥉"][i]||bn(i+1)),el("span","",jelaName(k)),el("span","",bn(n)+" আড্ডা"));box.append(r)});
  const at=d.rank.findIndex(r=>r[0]===mine);
  if(at>=0)box.append(btn(`📤 ${jelaName(mine)} এখন ${bn(at+1)} নম্বরে, share করুন`,()=>shareCard({icon:"🗺️",over:"আড্ডার মানচিত্রে",title:`${jelaName(mine)} ${bn(at+1)} নম্বরে`,lines:[`এই সপ্তাহে ${bn(d.rank[at][1])}টা আড্ডা`],foot:"আপনার জেলা কত নম্বরে?",c:["#052e2b","#1d4ed8"],path:"/",text:`আড্ডার মানচিত্রে ${jelaName(mine)} এখন ${bn(at+1)} নম্বরে 🔥 তোমার জেলা কই?`})))})}

/* ---------- 🪞 mirror ---------- */
const WORDS={mojar:"😂 মজার",shanto:"🌿 শান্ত",rohosshomoy:"🌙 রহস্যময়",monbhalo:"☀️ মন ভালো করা",buddhiman:"🧠 বুদ্ধিমান",shahoshi:"🔥 সাহসী",bhodro:"🤝 ভদ্র",srotar:"👂 ভালো শ্রোতা"};
for(const[k,l]of Object.entries(WORDS)){const b=el("button","chip",l);b.onclick=()=>wsSend({type:"mirror_give",word:k});$("mirrorWords").append(b)}
function openMirror(){openSheet("🪞 অচেনার চোখে আমি",async box=>{const d=await api("/api/mirror",{});
  if(!d.total){box.append(note("আয়না এখনো ফাঁকা। আড্ডা শেষে partner আপনার জন্য একটা শব্দ বেছে দিলে এখানে জমবে।"));return}
  box.append(note(`${bn(d.total)} জন অচেনা মানুষ আপনাকে এভাবে দেখেছে:`));const top=d.words[0];
  d.words.forEach(w=>{const r=el("div","mirror-row");r.style.setProperty("--p",w.count/top.count*100+"%");r.append(el("span","",w.label),el("b","",bn(w.count)));box.append(r)});
  const[icon,...name]=top.label.split(" ");
  box.append(btn("📤 আয়না share করুন",()=>shareCard({icon,over:`${bn(d.total)} জন অচেনা মানুষের চোখে আমি`,title:name.join(" "),lines:d.words.slice(1,4).map(w=>`${w.label} × ${bn(w.count)}`),foot:"অচেনারা আপনাকে কী বলবে?",c:["#3b0764","#0e7490"],path:"/",text:`অচেনা মানুষেরা বলেছে আমি ${name.join(" ")} ${icon}`})))})}

/* ---------- 🗣️ dialect ---------- */
function openDialect(){openSheet("🗣️ আঞ্চলিক ভাষার লড়াই",async box=>{const{questions,regions}=await api("/api/dialect");let i=0,ok=0;const play=el("div");box.append(play);
  const step=()=>{play.replaceChildren();if(i===questions.length){play.append(el("div","vibe-score",`${bn(ok)}/${bn(questions.length)}`),note(ok>=4?"আপনি তো চলন্ত অভিধান!":ok>=2?"চলে, তবে আরেকটু ঘোরাঘুরি দরকার":"ঢাকার বাইরে যান মাঝে মাঝে 😄"),
      btn("📤 Share",()=>shareCard({icon:"🗣️",over:"আঞ্চলিক ভাষার লড়াইয়ে",title:`${bn(ok)}/${bn(questions.length)} পেলাম`,lines:["চাটগাঁইয়া, সিলেটি, নোয়াখাইল্লা… সব মিলিয়ে"],foot:"আপনি কয়টা পারবেন?",c:["#14532d","#b45309"],path:"/?play=dialect",text:`আঞ্চলিক ভাষায় ${bn(ok)}/${bn(questions.length)} 🗣️ তুমি কয়টা পারো?`})),btn("🔁 আবার",openDialect,"big-btn ghost"));return}
    const q=questions[i];play.append(el("p","center",`${q.region} · ${bn(i+1)}/${bn(questions.length)}`),el("div","big-word",q.word));
    q.options.forEach((o,k)=>{const b=el("button","quiz-opt",o);b.onclick=()=>{[...play.querySelectorAll(".quiz-opt")].forEach((x,j)=>{x.disabled=true;if(j===q.answer)x.classList.add("right");else if(j===k)x.classList.add("wrong")});if(k===q.answer)ok++;i++;setTimeout(step,900)};play.append(b)})};step();
  const more=el("details");more.append(el("summary","","➕ নিজের এলাকার শব্দ যোগ করুন"));const w=field("input","শব্দ",40),m=field("input","মানে",60),r=el("select");r.append(new Option("কোন এলাকার?",""));Object.entries(regions).forEach(([k,v])=>r.append(new Option(v,k)));
  more.append(w,m,r,btn("জমা দিন",async()=>{await api("/api/dialect",{word:w.value,meaning:m.value,region:r.value});w.value=m.value="";toast("🗣️ জমা হয়েছে, admin দেখে চালু করবেন")}));box.append(more)})}

/* ---------- 📻 radio ---------- */
function openRadio(){openSheet("📻 মাঝরাতের রেডিও",async box=>{const{clips}=await api("/api/radio");
  box.append(note("নামহীন ২০ সেকেন্ডের গল্প, গান বা না বলা কথা। নতুন পর্ব আসে রাত ১২টায়।"));
  const audio=el("audio"),dial=el("div","dial",clips.length?"● ON AIR":"○ আজ নীরব");audio.controls=true;audio.style.width="100%";let i=-1;
  const next=async()=>{i=(i+1)%clips.length;const c=await api("/api/radio/"+clips[i].id);dial.textContent=`● ${c.title}`;audio.src=c.data;await audio.play().catch(()=>{})};
  box.append(dial);if(clips.length){audio.onended=()=>next().catch(()=>{});
    box.append(audio,btn("▶️ শুনুন / পরেরটা",next),btn("🚩 এটা খারাপ",async()=>{if(i<0)return;await api("/api/content/report",{kind:"radio",id:clips[i].id});audio.pause();clips.splice(i,1);i--;toast("সরিয়ে ফেলা হয়েছে");if(clips.length)await next();else dial.textContent="○ আজ নীরব"},"ghost"))}
  else box.append(note("এখনো কোনো গল্প প্রচারে নেই। প্রথম কণ্ঠটা আপনার হতে পারে।"));
  let rec=null,data="";const title=field("input","শিরোনাম, যেমন: ছাদের গল্প",60),mine=el("audio");mine.controls=true;mine.hidden=true;mine.style.width="100%";
  const send=btn("রেডিওতে পাঠান",async()=>{if(!data)throw new Error("আগে record করুন");await api("/api/radio",{title:title.value,data});data="";mine.hidden=true;title.value="";toast("📻 Admin শুনে approve করলে রাত ১২টায় বাজবে")});
  const rb=btn("🎙️ Record (২০ সেকেন্ড)",async()=>{if(rec){rec.stop();return}const s=await navigator.mediaDevices.getUserMedia({audio:true}).catch(()=>{throw new Error("Mic-এর অনুমতি দরকার")});
    if($("sheet").hidden){s.getTracks().forEach(t=>t.stop());return}
    const parts=[];rec=new MediaRecorder(s,{audioBitsPerSecond:48000});const r=rec;r.ondataavailable=e=>e.data.size&&parts.push(e.data);
    r.onstop=()=>{s.getTracks().forEach(t=>t.stop());rec=null;rb.textContent="🎙️ আবার record";const f=new FileReader();f.onload=()=>{data=f.result;mine.src=data;mine.hidden=false};f.readAsDataURL(new Blob(parts,{type:r.mimeType}))};
    r.start();rb.textContent="⏹ থামান";setTimeout(()=>{if(rec===r)r.stop()},20000)});
  sheetStop=()=>{audio.pause();rec?.stop()};
  box.append(el("h3","","নিজেরটা পাঠান"),title,rb,mine,send,note("নিজের বা অন্যের নাম, ঠিকানা, নম্বর বলবেন না। Admin আগে শোনেন।"))})}

/* ---------- ⏳ envelopes ---------- */
const myEnvs=()=>{try{return JSON.parse(localStorage.getItem("addamela_env"))||[]}catch(e){return[]}};
function saveEnv(code){try{localStorage.setItem("addamela_env",JSON.stringify([{code,at:Date.now()},...myEnvs()].slice(0,30)))}catch(e){}}
function openEnvelopes(){openSheet("⏳ ৩০ দিনের খাম",box=>{const out=el("div"),inp=field("input","খামের code",10);
  const open=async code=>{const d=await api("/api/envelope",{code});out.replaceChildren();
    if(!d.open)out.append(el("div","envelope","💌"),note(`এখনো বন্ধ। আর ${bn(d.days_left)} দিন পর খুলবে।`));else d.letters.forEach(l=>out.append(el("div","paper",l)))};
  box.append(note("আড্ডার ভেতরে দুজন মিলে দুটো চিঠি লিখে খাম বন্ধ করা যায়। ৩০ দিন পর এখানে খোলে।"),inp,btn("খাম দেখুন",()=>open(inp.value)),out);
  myEnvs().forEach(e=>box.append(btn(`💌 ${e.code} · ${new Date(e.at).toLocaleDateString("bn-BD")}`,()=>open(e.code),"big-btn ghost")))})}

/* ---------- ☕ tong entry ---------- */
function openTongSheet(room=""){openSheet("☕ টং দোকান",box=>{const c=field("input","টেবিলের code",6);c.value=room;
  box.append(note("৬ জনের বেঞ্চ। সবাই আসল মানুষ, নাম লাগে না, একেকজন একেক রঙের কাপ। ১৮+।"));
  if(room)box.append(btn(`🔑 টেবিল ${room}-এ বসুন`,()=>openTong("code",room)));
  box.append(btn("🎲 যেকোনো টেবিলে বসুন",()=>openTong("public"),room?"big-btn ghost":"big-btn"),btn("🔒 বন্ধুদের নিয়ে নিজের টেবিল",()=>openTong("private"),"big-btn ghost"));
  if(!room)box.append(c,btn("Code দিয়ে বসুন",()=>{if(c.value.trim().length!==6)throw new Error("Code ৬ অক্ষরের");return openTong("code",c.value.trim())},"ghost"))})}

/* ---------- in-chat play ---------- */
const MASKS=["মন","জেলা","কণ্ঠ","মুখ"];let maskLevel=0,maskInfo=[];
function playPanel(id,type){togglePanel(id);if(!$(id).hidden&&type)wsSend({type})}
function drawMask(ask){const box=$("maskBody");box.replaceChildren();const row=el("div","mask-row");
  MASKS.forEach((m,i)=>row.append(el("span",i<maskLevel?"on":"",(i<maskLevel?"✨ ":"🎭 ")+m)));box.append(row);
  if(maskInfo.length)box.append(el("p","center",maskInfo.join(" · ")));
  if(maskLevel<4)box.append(el("p","center",ask?`Partner “${MASKS[maskLevel]}”-এর পর্দা তুলতে চান`:"দুজন রাজি হলে তবেই পর্দা ওঠে"),
    btn(["🎭 মনের পর্দা তুলি","🎭 জেলার পর্দা তুলি","📞 কণ্ঠের পর্দা তুলি (voice call শুরু হবে)","📹 মুখের পর্দা তুলি (camera চালু হবে)"][maskLevel],()=>wsSend({type:"mask_vote"})))}
function pickList(box,options,type,key="pick",byIndex=true){options.forEach((o,i)=>{const b=el("button","quiz-opt",o);b.onclick=()=>{box.querySelectorAll(".quiz-opt").forEach(x=>x.disabled=true);b.classList.add("picked");wsSend({type,[key]:byIndex?i:o})};box.append(b)})}
function show(id){if($(id).hidden)togglePanel(id)}
function envelopePanel(){togglePanel("envPanel");const b=$("envBody");if($("envPanel").hidden||b.childElementCount)return;
  const t=field("textarea","৩০ দিন পরের দুজনকে কী বলবেন?",300);b.append(note("দুজন লিখলে খাম বন্ধ হবে। কেউ কারোটা এখন দেখবে না।"),t,btn("খামে রাখুন",()=>wsSend({type:"envelope_write",text:t.value})))}
function featureHandle(m){
  if(m.type==="matched"){maskLevel=0;maskInfo=[];["maskBody","mysteryBody","dialectBody","envBody","missionBody"].forEach(i=>$(i).replaceChildren());$("missionChip").hidden=true;drawMask();closeSheet();return false}
  if(m.type==="mission"){$("missionChip").hidden=false;$("missionChip").textContent=`🕵️ Partner-কে দিয়ে “${m.word}” বলান`;
    const b=$("missionBody");b.replaceChildren(el("p","center","আপনার গোপন মিশন: কৌশলে partner-কে দিয়ে"),el("div","big-word",m.word),el("p","center","শব্দটা বলান। নিজে বললে মিশন শেষ!"),btn("🔎 Partner-এর মিশন ধরে ফেলেছি",()=>wsSend({type:"mission_guess"}),"big-btn ghost"));return true}
  if(m.type==="mission_hint"){toast("🕵️ Partner একটা গোপন মিশন নিয়েছে! সাবধান…");return true}
  if(m.type==="mission_none"){toast("Partner-এর হাতে এখন কোনো মিশন নেই");return true}
  if(m.type==="mission_options"){show("missionPanel");const b=$("missionBody");b.append(el("p","center","সে আপনাকে দিয়ে কোনটা বলাতে চাইছে? সুযোগ একবার"));pickList(b,m.options,"mission_guess","word",false);return true}
  if(m.type==="mission_guessed"){sysMsg(m.right?"🔎 ধরে ফেলেছেন! Partner-এর মিশন শেষ":m.right===null?"একবারই ধরা যায়":"🙈 ভুল ধরেছেন");return true}
  if(m.type==="mission_end"){sysMsg({won:`🏆 মিশন সফল! Partner “${m.word}” বলে ফেলেছে`,tricked:`😂 ফাঁদে পড়েছেন! সে আপনাকে দিয়ে “${m.word}” বলাতে চেয়েছিল`,self:`🤦 নিজেই “${m.word}” বলে ফেললেন, মিশন শেষ`,caught:`🚨 ধরা পড়ে গেছেন! “${m.word}” আর গোপন নেই`}[m.result]);
    if(m.result!=="tricked"){$("missionChip").hidden=true;$("missionBody").replaceChildren(btn("🕵️ নতুন মিশন নিন",()=>wsSend({type:"mission_new"})))}haptic(40);return true}
  if(m.type==="mystery"){show("mysteryPanel");const b=$("mysteryBody");b.replaceChildren(el("h2","",m.q),el("div","paper","🔍 আপনার সূত্র: "+m.clue),el("p","center","বাকি অর্ধেক সূত্র partner-এর কাছে। কথা বলে মেলান, দুজনকেই ঠিক হতে হবে।"));pickList(b,m.options,"mystery_answer");return true}
  if(m.type==="mystery_result"){const b=$("mysteryBody");b.replaceChildren(el("div","vibe-score",m.solved?"🎉 সমাধান!":"💨 ফসকে গেল"),el("p","center","উত্তর: "+m.answer),...m.clues.map(c=>el("div","paper",c)),btn("🧩 আরেকটা রহস্য",()=>wsSend({type:"mystery_start"})));return true}
  if(m.type==="mystery_wait"||m.type==="dialect_wait"){toast("⏳ Partner ভাবছে…");return true}
  if(m.type==="dialect"){show("dialectPanel");const b=$("dialectBody");b.replaceChildren(el("p","center",m.region),el("div","big-word",m.word));pickList(b,m.options,"dialect_answer");return true}
  if(m.type==="dialect_result"){const b=$("dialectBody");b.replaceChildren(el("div","vibe-score",m.answer),el("p","center",`আপনি ${m.me?"✅":"❌"} · Partner ${m.partner?"✅":"❌"}`),btn("🗣️ পরের শব্দ",()=>wsSend({type:"dialect_start"})));return true}
  if(m.type==="mask_ask"){show("maskPanel");drawMask(true);return true}
  if(m.type==="mask_wait"){toast("🎭 Partner-এর উত্তরের অপেক্ষা…");return true}
  if(m.type==="mask"){maskLevel=m.level;if(m.level===1)maskInfo.push(m.mood?"মন: "+MOODS[m.mood]:"মনের কথা সে লেখেনি",...(m.campus?["🎓 "+m.campus.toUpperCase()]:[]));
    if(m.level===2)maskInfo.push(m.district?"🏠 "+jelaName(m.district):"জেলা সে লেখেনি");sysMsg("🎭 পর্দা উঠল: "+MASKS[m.level-1]);drawMask();return true}
  if(m.type==="envelope_ask"){toast("⏳ Partner একটা চিঠি খামে রেখেছে, আপনারটা লিখুন");if($("envPanel").hidden)envelopePanel();return true}
  if(m.type==="envelope_wait"){toast("💌 আপনারটা রাখা হলো। Partner-এর চিঠির অপেক্ষা");return true}
  if(m.type==="envelope_sealed"){saveEnv(m.code);$("envBody").replaceChildren(el("div","envelope","💌"),el("div","big-word",m.code),note("খাম বন্ধ! ৩০ দিন পর এই code দিয়ে খুলবে। Code-টা কোথাও লিখে রাখুন, না হলে খাম আর খোলা যাবে না।"));return true}
  return false}

/* ---------- 🕯️ loadshedding ---------- */
let darkUntil=0,darkDemo=false,darkOff=false;
function setDark(left,demo){const on=left>0&&!darkOff;if(on&&$("dark").hidden&&navigator.userActivation?.hasBeenActive)haptic([200,80,60]);darkDemo=!!demo;
  darkUntil=Date.now()+left*1000;$("dark").hidden=$("darkBar").hidden=!on;document.body.classList.toggle("is-dark",on)}
function tickDark(){if($("dark").hidden)return;const s=Math.round((darkUntil-Date.now())/1000);
  if(s<=0){setDark(0);if(!darkDemo)openSheet("💡 কারেন্ট চলে এসেছে!",b=>b.append(note("আজকের লোডশেডিং-এ আপনি ছিলেন। বাকিরা জানেও না কী মিস করেছে।"),btn("📤 “আমি ছিলাম” card",()=>shareCard({icon:"🕯️",over:new Date().toLocaleDateString("bn-BD"),title:"লোডশেডিং-এ আমি ছিলাম",lines:["পুরো site অন্ধকার, হাতে শুধু একটা মোমবাতি।"],foot:"কাল কখন যাবে, কেউ জানে না",c:["#0a0a0a","#92400e"],path:"/",text:"আজকের লোডশেডিং-এ আমি ছিলাম 🕯️ তুমি কই ছিলে?"}))));return}
  $("darkLeft").textContent=`🕯️ লোডশেডিং${darkDemo?" (demo)":""} · ${bn(Math.floor(s/60))}:${bn(String(s%60).padStart(2,"0"))}`}
setInterval(tickDark,1000);
addEventListener("pointermove",e=>{const d=$("dark");d.style.setProperty("--x",e.clientX+"px");d.style.setProperty("--y",e.clientY+"px")},{passive:true});
addEventListener("pointerdown",e=>{const d=$("dark");d.style.setProperty("--x",e.clientX+"px");d.style.setProperty("--y",e.clientY+"px")},{passive:true});
function lightsOn(){darkOff=true;setDark(0)}
async function pulse(){try{const d=await api("/api/pulse");$("onlineCount").textContent=bn(d.online);
  $("tongCount").textContent=d.tong.people?`এখন ${bn(d.tong.people)} জন বসে আছে`:"৬ জনের group আড্ডা";
  if(!darkDemo&&(d.loadshedding.on||!$("dark").hidden))setDark(d.loadshedding.left)}catch(e){}}
pulse();setInterval(pulse,12000);noteBadge();
(()=>{const q=new URLSearchParams(location.search),room=(q.get("room")||"").toUpperCase().replace(/[^A-Z0-9]/g,"").slice(0,6);
  if(room)openTongSheet(room);else if(q.get("play")==="dialect")openDialect();
  if(q.get("demo")==="loadshedding")setDark(60,true)})();
