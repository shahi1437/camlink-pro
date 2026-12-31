/* আড্ডামেলা fun layer (v3.5.0): daily poll, personality quiz, share cards,
   vibe match, tic-tac-toe, match alert. Uses $, toast, wsSend, state, anonId
   from stranger.html. Partner data is only ever written with textContent. */
const el=(tag,cls,text)=>{const n=document.createElement(tag);
if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n};
const bn=n=>String(n).replace(/\d/g,d=>"০১২৩৪৫৬৭৮৯"[d]);

/* ---------- daily poll ---------- */
async function loadPoll(choice){
  try{
    const r=await fetch("/api/fun/poll",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify(choice===undefined?{anon_id:anonId()}:{anon_id:anonId(),choice})});
    const d=await r.json();if(!r.ok)throw new Error(d.detail);
    renderPoll(d);
  }catch(e){if(choice!==undefined)toast("ভোট যায়নি, আবার চেষ্টা করুন")}}
function renderPoll(d){
  $("pollCard").hidden=false;$("pollQ").textContent=d.question;
  const box=$("pollOpts");box.replaceChildren();const done=d.voted!==null;
  d.options.forEach((o,i)=>{const b=el("button","poll-opt"+(d.voted===i?" mine":""));
    b.append(el("span","",o));
    if(done){b.disabled=true;b.style.setProperty("--p",d.percents[i]+"%");
      b.append(el("b","",bn(d.percents[i])+"%"))}
    else b.onclick=()=>{haptic();box.querySelectorAll("button").forEach(x=>x.disabled=true);
      loadPoll(i).finally(()=>box.querySelectorAll(".poll-opt:not(.mine)").forEach(x=>{
        if(!box.querySelector(".mine"))x.disabled=false}))};
    box.append(b)});
  $("pollNote").textContent=done?`মোট ${bn(d.total)} ভোট · কাল নতুন তর্ক`:"ভোট দিলেই ফলাফল দেখা যাবে";
  $("pollShare").hidden=!done;
  $("pollShare").onclick=()=>shareText(`আজকের তর্ক: ${d.question}\nআমি বলেছি "${d.options[d.voted]}"। তুমি কী বলো?`,"/")}
async function shareText(text,path){const url=location.origin+path;
  try{if(navigator.share)await navigator.share({text,url});
  else{await navigator.clipboard.writeText(text+"\n"+url);toast("Copy হয়েছে, যেখানে খুশি paste করুন")}}catch(e){}}

/* ---------- personality quiz (works with nobody online) ---------- */
const TYPES={
night:{icon:"🌙",name:"রাতজাগা দার্শনিক",line:"রাত ২টায় জীবনের মানে খোঁজেন, সকাল ১০টায় অ্যালার্ম খোঁজেন।",c:["#312e81","#0f766e"]},
tong:{icon:"☕",name:"টং দোকানের নেতা",line:"এক কাপ চায়ে দেশ, দল আর বন্ধুর প্রেম, সব সমস্যার সমাধান দেন।",c:["#7c2d12","#b45309"]},
ghost:{icon:"👻",name:"Seen করা ভূত",line:"Reply মনে মনে দিয়ে ফেলেন। পাঠাতে শুধু ভুলে যান।",c:["#1e293b","#475569"]},
meme:{icon:"😂",name:"Meme সাপ্লায়ার",line:"কথা কম, meme বেশি। Group chat আপনার জন্যই বেঁচে আছে।",c:["#9d174d","#c2410c"]}};
const QUIZ=[
["রাত ১২টায় আপনি…",{night:"ছাদে, আকাশ দেখছি",tong:"মোড়ের দোকানে, আড্ডা শেষ হয়নি",ghost:"Online, কিন্তু কাউকে বলছি না",meme:"Reels-এর ৪৭ নম্বরটায়"}],
["বন্ধু লিখল “মন খারাপ”। আপনি?",{night:"লম্বা একটা message লিখি",tong:"“বাইরে আয়, চা খাই”",ghost:"দেখলাম… কাল reply দেব",meme:"একটা বিড়ালের meme পাঠাই"}],
["Group chat-এ আপনার কাজ?",{night:"রাত ৩টায় গভীর প্রশ্ন",tong:"সব plan আমিই করি",ghost:"সব পড়ি, কিছু লিখি না",meme:"Sticker আর screenshot"}],
["অচেনা কারো সাথে প্রথম কথা?",{night:"“তুমি কি সুখী?”",tong:"“বাড়ি কোথায় ভাই?”",ghost:"“hi” লিখে অপেক্ষা",meme:"সরাসরি একটা joke"}],
["ছুটির দিনের সেরা মুহূর্ত?",{night:"বৃষ্টি, গান আর একা জানালা",tong:"দশজন মিলে হইচই",ghost:"Phone silent, কেউ নেই",meme:"বন্ধুর পুরনো ছবি খুঁজে পাওয়া"}]];
let quizAt=0,quizScore={};
function openQuiz(){quizAt=0;quizScore={night:0,tong:0,ghost:0,meme:0};
  $("quizModal").hidden=false;drawQuiz()}
function closeQuiz(){$("quizModal").hidden=true}
function shuffled(a){a=[...a];for(let i=a.length-1;i>0;i--){
  const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a}
function drawQuiz(){const box=$("quizBody");box.replaceChildren();
  if(quizAt>=QUIZ.length)return drawQuizResult(box);
  const[q,opts]=QUIZ[quizAt];
  const bar=el("div","quiz-bar"),fill=el("i");fill.style.width=(quizAt/QUIZ.length*100)+"%";bar.append(fill);
  box.append(bar,el("h2","",q));
  shuffled(Object.entries(opts)).forEach(([type,label])=>{const b=el("button","quiz-opt",label);
    b.onclick=()=>{haptic();quizScore[type]++;quizAt++;drawQuiz()};box.append(b)})}
function drawQuizResult(box){
  const top=Math.max(...Object.values(quizScore));
  const key=Object.keys(TYPES).find(k=>quizScore[k]===top),t=TYPES[key];
  const card=el("div","result-card");card.style.background=`linear-gradient(150deg,${t.c[0]},${t.c[1]})`;
  card.append(el("div","result-icon",t.icon),el("small","","আমি আসলে"),el("h2","",t.name),el("p","",t.line));
  const share=el("button","big-btn","📤 Card share করুন");
  share.onclick=()=>shareCard({icon:t.icon,over:"আমি আসলে",title:t.name,
    lines:[t.line],foot:"আপনি কোন টাইপ?",c:t.c,path:"/?play=quiz",
    text:`আমি “${t.name}” ${t.icon} আপনি কোন টাইপের আড্ডাবাজ?`});
  const again=el("button","ghost","🔁 আবার");again.onclick=openQuiz;
  const row=el("div","control-bar");row.append(again);
  if(state==="landing"){const go=el("button","green","▶️ আড্ডায় ঢুকুন");
    go.onclick=()=>{closeQuiz();startChat()};row.append(go)}
  box.append(card,share,row)}

/* ---------- share card: drawn in the browser, nothing is uploaded ---------- */
function wrapText(c,text,x,y,max,lh){let line="";
  for(const w of text.split(" ")){const next=line?line+" "+w:w;
    if(line&&c.measureText(next).width>max){c.fillText(line,x,y);y+=lh;line=w}else line=next}
  c.fillText(line,x,y);return y+lh}
async function shareCard(o){
  const cv=document.createElement("canvas");cv.width=1080;cv.height=1350;const c=cv.getContext("2d");
  const font='"Hind Siliguri","Noto Sans Bengali",system-ui,sans-serif';
  const g=c.createLinearGradient(0,0,1080,1350);g.addColorStop(0,o.c[0]);g.addColorStop(1,o.c[1]);
  c.fillStyle=g;c.fillRect(0,0,1080,1350);
  c.fillStyle="rgba(255,255,255,.07)";c.beginPath();c.arc(960,170,330,0,7);c.fill();
  c.beginPath();c.arc(90,1230,260,0,7);c.fill();
  c.textAlign="center";c.fillStyle="#fff";
  c.font=`220px ${font}`;c.fillText(o.icon,540,380);
  c.globalAlpha=.8;c.font=`500 46px ${font}`;c.fillText(o.over,540,500);c.globalAlpha=1;
  c.font=`800 92px ${font}`;let y=wrapText(c,o.title,540,620,940,112)+20;
  c.font=`500 44px ${font}`;for(const l of o.lines)y=wrapText(c,l,540,y,860,66);
  c.font=`700 50px ${font}`;c.fillText(o.foot,540,1165);
  c.globalAlpha=.85;c.font=`600 40px ${font}`;c.fillText("আড্ডামেলা · "+location.host,540,1240);c.globalAlpha=1;
  const blob=await new Promise(r=>cv.toBlob(r,"image/png"));
  const file=new File([blob],"addamela.png",{type:"image/png"}),url=location.origin+o.path;
  if(navigator.canShare&&navigator.canShare({files:[file]})){
    try{await navigator.share({files:[file],text:o.text+"\n"+url})}catch(e){}return}
  const a=el("a");a.href=URL.createObjectURL(blob);a.download="addamela.png";a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  try{await navigator.clipboard.writeText(o.text+"\n"+url)}catch(e){}
  toast("Card download হয়েছে, এবার story-তে দিন")}

/* ---------- vibe match ---------- */
let vibeQs=null,vibePicks=[];
function openVibe(){togglePanel("vibePanel");if(!$("vibePanel").hidden&&!vibeQs)wsSend({type:"vibe_start"})}
function drawVibe(){const box=$("vibeBody");box.replaceChildren();
  if(vibePicks.length===vibeQs.length){box.append(el("p","center","⏳ Partner উত্তর দিচ্ছেন…"));return}
  box.append(el("p","center",`${bn(vibePicks.length+1)}/${bn(vibeQs.length)} · কোনটা আপনি?`));
  const row=el("div","vibe-row");
  vibeQs[vibePicks.length].forEach((label,i)=>{const b=el("button","quiz-opt",label);
    b.onclick=()=>{haptic();vibePicks.push(i);
      if(vibePicks.length===vibeQs.length)wsSend({type:"vibe_answers",answers:vibePicks});drawVibe()};
    row.append(b)});
  box.append(row)}
function vibeLine(s){return s>=80?"একই মায়ের পেটের ভাইবোন নাকি?":s>=60?"জমবে ভালোই!":
  s>=40?"আধা মিল, আধা তর্ক":"উত্তর মেরু আর দক্ষিণ মেরু"}
function drawVibeResult(m){vibeQs=null;const box=$("vibeBody");box.replaceChildren();
  box.append(el("div","vibe-score",bn(m.score)+"%"),el("p","center",vibeLine(m.score)));
  m.rows.forEach(r=>{const d=el("div","vibe-line"+(r.same?" same":""));
    d.append(el("span","",r.me),el("b","",r.same?"💞":"⚡"),el("span","",r.partner));box.append(d)});
  const row=el("div","control-bar"),again=el("button","ghost","🔁 আবার"),share=el("button","","📤 Share");
  again.onclick=()=>wsSend({type:"vibe_start"});
  share.onclick=()=>shareCard({icon:"💞",over:"অচেনা একজনের সাথে আমার মিল",title:bn(m.score)+"%",
    lines:[vibeLine(m.score)],foot:"আপনার মিল কার সাথে?",c:["#831843","#0f766e"],path:"/",
    text:`অচেনা একজনের সাথে আমার vibe ${bn(m.score)}% মিলেছে 💞`});
  row.append(again,share);box.append(row)}

/* ---------- tic-tac-toe ---------- */
function openTtt(){togglePanel("tttPanel");if(!$("tttPanel").hidden)wsSend({type:"ttt_start"})}
function drawTtt(m){const g=$("tttGrid");g.replaceChildren();
  m.board.forEach((v,i)=>{const b=el("button","ttt-cell"+(m.line.includes(i)?" win":""),v==="X"?"❌":v==="O"?"⭕":"");
    b.setAttribute("aria-label",`ঘর ${bn(i+1)} ${v||"খালি"}`);b.disabled=!m.your_turn||!!v;
    b.onclick=()=>{haptic();wsSend({type:"ttt_move",cell:i})};g.append(b)});
  const mark=m.you==="X"?"❌":"⭕";
  $("tttMsg").textContent=m.result==="win"?"🏆 আপনি জিতলেন!":m.result==="lose"?"😅 এবার হারলেন":
    m.result==="draw"?"🤝 ড্র!":m.your_turn?`আপনার চাল ${mark}`:"Partner-এর চাল…";
  $("tttAgain").hidden=!m.result}

/* ---------- match alert: sound + tab title when you are in another tab ---------- */
let alertCtx=null;const pageTitle=document.title;
function armAlert(){try{alertCtx=alertCtx||new(window.AudioContext||window.webkitAudioContext)();
  alertCtx.resume()}catch(e){}}
function matchAlert(){
  if(document.hidden)document.title="💬 মানুষ পাওয়া গেছে!";
  try{[660,880].forEach((f,i)=>{const o=alertCtx.createOscillator(),g=alertCtx.createGain(),t=alertCtx.currentTime+i*.14;
    o.frequency.value=f;g.gain.setValueAtTime(.12,t);g.gain.exponentialRampToValueAtTime(.001,t+.25);
    o.connect(g).connect(alertCtx.destination);o.start(t);o.stop(t+.26)})}catch(e){}}
document.addEventListener("visibilitychange",()=>{if(!document.hidden)document.title=pageTitle});

/* called first by handle() in stranger.html; true = message consumed */
function funHandle(m){
  if(m.type==="matched"){closeQuiz();matchAlert();vibeQs=null;vibePicks=[];
    $("vibeBody").replaceChildren();$("tttGrid").replaceChildren();$("tttMsg").textContent="";return false}
  if(m.type==="vibe_questions"){vibeQs=m.questions;vibePicks=[];
    if($("vibePanel").hidden){togglePanel("vibePanel");toast("💞 Vibe Match শুরু!")}
    drawVibe();return true}
  if(m.type==="vibe_waiting")return true;
  if(m.type==="vibe_result"){if($("vibePanel").hidden)togglePanel("vibePanel");drawVibeResult(m);return true}
  if(m.type==="ttt"){if($("tttPanel").hidden){togglePanel("tttPanel");toast("⭕ কাটাকুটি!")}
    drawTtt(m);return true}
  return false}

loadPoll();
if(new URLSearchParams(location.search).get("play")==="quiz")openQuiz();
