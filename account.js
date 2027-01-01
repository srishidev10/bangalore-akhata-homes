// Optional Google sign-in. Keeps favourites and filters in the person's own account, and
// owner contacts and notes in a list only the family can open. See firestore.rules.
import config from './firebase-config.js';
const SDK='https://www.gstatic.com/firebasejs/12.0.0/';
const box=$('#account');

async function start(){
  const [{initializeApp},A,F]=await Promise.all(['app','auth','firestore'].map(n=>import(`${SDK}firebase-${n}.js`)));
  await ready;
  const app=initializeApp(config),auth=A.getAuth(app),db=F.getFirestore(app);
  // The privacy rules check the email address, and Google sends it only when asked.
  const google=new A.GoogleAuthProvider();google.addScope('email');google.setCustomParameters({prompt:'select_account'});
  let user=null,stops=[];
  const fail=what=>e=>{console.warn(what,e);$('#accountmsg').textContent=`${what}. Check your connection and try again.`};
  const mine=()=>F.doc(db,'users',user.uid);
  const synced={get(){try{return localStorage.getItem('synced')}catch{return null}},set(v){try{v?localStorage.setItem('synced',v):localStorage.removeItem('synced')}catch{}}};

  function paint(){
    const msg=el('span',null,'mut');msg.id='accountmsg';
    const b=el('button',user?'Sign out':'Sign in with Google');b.type='button';
    b.onclick=()=>user?A.signOut(auth).catch(fail('Could not sign out'))
      :A.signInWithPopup(auth,google).catch(e=>{if(!/popup-closed|cancelled-popup/.test(e.code))fail('Could not sign in')(e)});
    box.replaceChildren(user?`Signed in as ${user.email}. Favourites and filters are saved to your account. `:'Sign in to keep your favourites and filters on all your devices. ',b,' ',msg);
  }

  A.onAuthStateChanged(auth,async u=>{
    stops.forEach(f=>f());stops=[];
    const before=synced.get();user=u;window.notes=null;
    if(!u){
      // The account keeps its own copy, so a shared phone is left clean.
      if(before){synced.set(null);saveFavs(new Set(),true);resetFilters(true)}
      paint();draw();return;
    }
    paint();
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
      first=false;
    },fail('Could not load your favourites')));
    // People outside the family list are refused here, and simply see no notes.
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
if(config)start().catch(e=>{console.warn(e);box.textContent='Sign-in is not available right now. Favourites still work on this device.'});
