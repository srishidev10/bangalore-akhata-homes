// Google sign-in. The page is shown only after signing in; the files behind it on GitHub Pages are
// still public, so this is a front door and not a lock. Keeps favourites and filters in the person's own account, and
// owner contacts and notes in a list only the family can open. See firestore.rules.
import config from './firebase-config.js';
const SDK='https://www.gstatic.com/firebasejs/12.0.0/';
const box=$('#account');
function gate(text,button){
  $('#gate').hidden=!text;$('main').hidden=!!text;
  if(text){$('#gatemsg').textContent=text;$('#gatebtn').hidden=!button}
}

async function start(){
  const [{initializeApp},A,F]=await Promise.all(['app','auth','firestore'].map(n=>import(`${SDK}firebase-${n}.js`)));
  const app=initializeApp(config),auth=A.getAuth(app),db=F.getFirestore(app);
  // The privacy rules check the email address, and Google sends it only when asked.
  const google=new A.GoogleAuthProvider();google.addScope('email');google.setCustomParameters({prompt:'select_account'});
  let user=null,stops=[],noEmail=false;
  const fail=what=>e=>{console.warn(what,e);const t=`${what}. Check your connection and try again.`;user?$('#accountmsg').textContent=t:gate(t,true)};
  const signIn=()=>A.signInWithPopup(auth,google).catch(e=>{
    if(/popup-blocked/.test(e.code))gate('Your browser blocked the Google window. Allow pop-ups for this page, then try again.',true);
    else if(!/popup-closed|cancelled-popup/.test(e.code))fail('Could not sign in')(e)});
  $('#gatebtn').onclick=signIn;
  const mine=()=>F.doc(db,'users',user.uid);
  const synced={get(){try{return localStorage.getItem('synced')}catch{return null}},set(v){try{v?localStorage.setItem('synced',v):localStorage.removeItem('synced')}catch{}}};

  // Family list: settings/family holds the emails, picks/{uid} a copy of each member's favourites.
  let family=null,picks=new Map(),mineLoaded=false,others='',sent=null;
  const nick=e=>String(e).split('@')[0];
  function showPicks(){
    const seen=new Map();
    if(family)for(const [id,p] of picks)if(id!==user.uid&&family.includes(p.by))for(const h of p.favs||[])seen.set(h,[...(seen.get(h)||[]),nick(p.by)]);
    famFavs=family?seen:null;
    // Redraw only when someone else's favourites change, so liking a home never moves the page.
    const now=family?JSON.stringify([...seen]):'';
    if(now!==others){others=now;draw()}else showFavs();
  }
  function share(){
    if(!family||!mineLoaded)return;
    const was=new Set(picks.get(user.uid)?.favs);
    if(picks.has(user.uid)&&was.size===fav.size&&[...fav].every(i=>was.has(i)))return;
    const key=[...fav].sort().join();if(key===sent)return;sent=key;
    F.setDoc(F.doc(db,'picks',user.uid),{by:user.email,favs:[...fav]}).catch(e=>{sent=null;fail('Could not share your favourites')(e)});
  }
  function showFamily(){
    const box=$('#family');box.hidden=!family;
    if(!family)return box.replaceChildren();
    const open=box.open,owner=family[0]===user.email,ref=F.doc(db,'settings','family');
    const msg=el('p',null,'mut');msg.setAttribute('role','status');
    const change=async(v,done)=>{msg.textContent='Saving…';try{await F.setDoc(ref,{emails:v},{merge:true});$('#fammsg').textContent=done}catch(e){console.warn(e);$('#fammsg').textContent='Could not save. Check your connection and try again.'}};
    msg.id='fammsg';
    const list=el('ul');
    family.forEach((e,i)=>{const li=el('li',e+(e===user.email?' (you)':'')+' ');
      if(owner&&i){const b=el('button','Remove');b.type='button';b.setAttribute('aria-label','Remove '+e);
        b.onclick=()=>{if(confirm(`Remove ${e}? They will no longer see family notes and favourites.`))change(F.arrayRemove(e),`${e} removed.`)};li.append(b)}
      list.append(li)});
    const f=el('form'),l=el('label','Add a family Google email '),inp=el('input'),b=el('button','Add');
    inp.type='email';inp.required=true;inp.maxLength=100;inp.placeholder='name@gmail.com';inp.autocomplete='off';l.append(inp);f.append(l,b);
    f.onsubmit=ev=>{ev.preventDefault();const e=inp.value.trim().toLowerCase();
      if(family.includes(e))msg.textContent=`${e} is already on the list.`;
      else if(!/^[a-z0-9._%+-]+@[a-z0-9.-]+$/.test(e))msg.textContent='That email address does not look right.';
      else if(family.length>=20)msg.textContent='The list is full (20 people).';
      else change(F.arrayUnion(e),`${e} added. Ask them to sign in with that address.`)};
    box.replaceChildren(el('summary',`Family (${family.length})`),el('p',"People on this list see each other's favourites and family notes, and can add others."+(owner?'':' Only the owner can remove someone.'),'mut'),list,f,msg);
    box.open=open;
  }

  function paint(){
    const msg=el('span',null,'mut');msg.id='accountmsg';
    const b=el('button','Sign out');b.type='button';
    b.onclick=()=>A.signOut(auth).catch(fail('Could not sign out'));
    box.replaceChildren(`Signed in as ${user.email}. Favourites and filters are saved to your account. `,b,' ',msg);
  }

  A.onAuthStateChanged(auth,async u=>{
    stops.forEach(f=>f());stops=[];
    const before=synced.get();user=u;window.notes=null;
    family=null;picks=new Map();mineLoaded=false;others='';sent=null;famFavs=null;showFamily();draw();  // clears the last person's family details
    if(u&&!u.email){noEmail=true;A.signOut(auth);return}
    if(!u){
      // The account keeps its own copy, so a shared phone is left clean.
      if(before){synced.set(null);saveFavs(new Set(),true);resetFilters(true)}
      gate(noEmail?'Google did not share your email address. Please sign in again.':'Sign in with your Google account to see the homes.',true);noEmail=false;return;
    }
    paint();gate();load();await ready;
    if(user!==u)return;
    try{
      // First sign-in on this device: add the favourites already saved here. Never add another person's.
      if(before!==u.uid){
        if(before)saveFavs(new Set(),true);
        else if(fav.size)await F.setDoc(mine(),{favs:F.arrayUnion(...fav)},{merge:true});
        if(user!==u)return;
        synced.set(u.uid);
      }
    }catch(e){if(user===u)fail('Could not save your favourites')(e);return}
    let first=true;
    stops.push(F.onSnapshot(mine(),s=>{
      const d=s.data()||{};
      const now=new Set(d.favs||[]);
      if(now.size!==fav.size||[...now].some(i=>!fav.has(i))){saveFavs(now,true);draw()}
      if(first&&d.filters){setFilters(d.filters);draw()}
      first=false;mineLoaded=true;share();
    },fail('Could not load your favourites')));
    // People outside the family list are refused below, and simply see no family list, favourites or notes.
    stops.push(F.onSnapshot(F.doc(db,'settings','family'),s=>{
      const was=String(family);family=s.data()?.emails||null;
      if(String(family)!==was)showFamily();showPicks();share();
    },()=>{family=null;showFamily();showPicks()}));
    stops.push(F.onSnapshot(F.collection(db,'picks'),s=>{picks=new Map(s.docs.map(d=>[d.id,d.data()]));showPicks();if(family)share()},()=>{picks=new Map();showPicks()}));
    stops.push(F.onSnapshot(F.collection(db,'notes'),s=>{window.notes=new Map(s.docs.map(d=>[d.id,d.data()]));draw()},()=>{window.notes=null}));
  });

  document.addEventListener('favs',e=>{
    if(!user)return;
    const {add,del}=e.detail;
    if(add.length)F.setDoc(mine(),{favs:F.arrayUnion(...add)},{merge:true}).catch(fail('Could not save that favourite'));
    if(del.length)F.setDoc(mine(),{favs:F.arrayRemove(...del)},{merge:true}).catch(fail('Could not remove that favourite'));
  });
  document.addEventListener('filters',e=>{if(user)F.setDoc(mine(),{filters:e.detail},{mergeFields:['filters']}).catch(fail('Could not save your filters'))});

  window.openNote=h=>{
    const d=el('dialog'),f=el('form'),old=notes?.get(h.id)||{};d.className='note';
    const field=(label,node,max)=>{const l=el('label',label);node.maxLength=max;l.append(node);f.append(l);return node};
    f.append(el('h2',`Family notes · ${h.society||h.area}`),el('p','Only people on your family list can see this. Save a number only if the owner or agent gave it to you.','mut'));
    const contact=field('Owner or agent contact',el('input'),200),text=field('Notes',el('textarea'),2000);
    contact.value=old.contact||'';text.value=old.text||'';text.rows=4;
    if(old.by)f.append(el('p',`Last changed by ${old.by}`,'mut'));
    const msg=el('p',null,'bad'),acts=el('div',null,'acts'),save=el('button','Save'),no=el('button','Cancel');no.type='button';no.onclick=()=>d.close();
    acts.append(save,no);f.append(acts,msg);
    f.onsubmit=async e=>{e.preventDefault();save.disabled=true;
      const ref=F.doc(db,'notes',h.id),c=contact.value.trim(),t=text.value.trim();
      try{await(c||t?F.setDoc(ref,{contact:c,text:t,by:user.email,at:F.serverTimestamp()}):F.deleteDoc(ref));d.close()}
      catch(err){console.warn(err);save.disabled=false;msg.textContent='Could not save. Check your connection and try again.'}};
    d.onclose=()=>d.remove();d.append(f);document.body.append(d);d.showModal();
  };
}
if(config)start().catch(e=>{console.warn(e);gate('Could not reach Google sign-in. Check your connection and refresh the page.')});
else{gate();load()}
