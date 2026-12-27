'use strict';
const $=id=>document.getElementById(id);
let data=[],works=[],students=[],editing=null,csrf='';
function el(tag,txt,cls){const node=document.createElement(tag);if(txt!==undefined)node.textContent=txt;if(cls)node.className=cls;return node;}
async function api(url,options={}){const res=await fetch(url.replace('/api/','/api/editor/'),{...options,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf,...(options.headers||{})},cache:'no-store'});let j={};try{j=await res.json();}catch{}if(!res.ok)throw Error(j.error||'Ошибка связи с сайтом');return j;}
function showStatus(s,err=false){$('status').textContent=s;$('status').classList.toggle('error',err);}
const norm=s=>(s||'').normalize('NFKC').trim().toLocaleLowerCase('ru').replace(/ё/g,'е');
const numericGrade=g=>/^[1-5]$/.test(g||'');
const collator=new Intl.Collator('ru',{numeric:true,sensitivity:'base'});
function makeMatrix(){
 const people=new Map(),catalog=[...works].sort((a,b)=>collator.compare(a.work,b.work));
 for(const fio of students)people.set(norm(fio),{fio,cells:new Map()});
 for(const [i,r] of data.entries()){
  const k=r.fio?norm(r.fio):'unknown:'+i;
  if(!people.has(k))people.set(k,{fio:r.fio||'',cells:new Map()});
  people.get(k).cells.set(norm(r.work),r);
 }
 const all=[...people.values()].sort((a,b)=>collator.compare(a.fio,b.fio));
 const q=norm($('search').value),selected=$('workFilter').value,grade=$('gradeFilter').value;
 const columns=catalog.filter(w=>(!selected||w.work===selected)&&(!q||norm(w.work).includes(q)||all.some(p=>norm(p.fio).includes(q))));
 const rows=all.filter(p=>(!q||norm(p.fio).includes(q)||columns.some(w=>norm(w.work).includes(q)))&&(!grade||columns.some(w=>p.cells.get(norm(w.work))?.grade===grade)));
 const numeric=data.filter(r=>numericGrade(r.grade));
 $('average').textContent=numeric.length?(numeric.reduce((a,x)=>a+Number(x.grade),0)/numeric.length).toLocaleString('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
 $('count').textContent=numeric.length;$('fives').textContent=numeric.filter(r=>r.grade==='5').length;$('pending').textContent=Math.max(0,all.length*catalog.length-numeric.length);
 $('shown').textContent=rows.length+' из '+all.length+' учеников';
 $('head').replaceChildren();const h=el('th','ФИО','fio');h.scope='col';$('head').append(h);
 for(const w of columns){const th=el('th',w.work);th.scope='col';$('head').append(th);}
 $('rows').replaceChildren();$('table').hidden=!columns.length&&!rows.length;$('empty').hidden=!!rows.length;
 $('emptyTitle').textContent=all.length?'Ничего не найдено':'Пока оценок нет';
 $('emptyText').textContent=all.length?'Попробуй изменить фильтры.':catalog.length?'Работы добавлены. Оценки пока не внесены.':'Работы и оценки появятся после заполнения журнала.';
 for(const p of rows){
  const tr=el('tr');const name=el('th',p.fio||'ФИО не указано','fio');name.scope='row';tr.append(name);
  for(const w of columns){const r=p.cells.get(norm(w.work));const c=el('td',undefined,'cell');const btn=el('button',numericGrade(r?.grade)?r.grade:'—',numericGrade(r?.grade)?'':'blank');btn.type='button';btn.title=(r?'Изменить оценку':'Добавить оценку')+' — '+(p.fio||'ФИО не указано')+', '+w.work;btn.setAttribute('aria-label',btn.title);btn.addEventListener('click',()=>open(r||null,p.fio,w.work));c.append(btn); tr.append(c);}
  $('rows').append(tr);
 }
}
function filterWorks(){
 const sel=$('workFilter'),old=sel.value;sel.replaceChildren(el('option','Все работы'));sel.firstChild.value='';
 for(const w of [...works].sort((a,b)=>collator.compare(a.work,b.work))){const o=el('option',w.work);o.value=w.work;sel.append(o);}
 if(works.some(w=>w.work===old))sel.value=old;
}

async function load(){showStatus('Загрузка…');try{const result=await api('/api/grades');data=result.entries;works=result.works;students=result.students||[];filterWorks();$('students').replaceChildren();for(const fio of [...new Set([...students,...data.map(x=>x.fio).filter(Boolean)])].sort(collator.compare)){const d=el('option');d.value=fio;$('students').append(d);}$('add').disabled=!works.length;makeMatrix();showStatus('');}catch(e){showStatus(e.message,true);}}
function open(r=null,fio='',work=''){
 if(!works.length){openWork();return;}
 editing=r;$('formTitle').textContent=r?'Изменить оценку':'Добавить оценку';$('fFio').value=r?.fio||fio;$('fGrade').value=numericGrade(r?.grade)?r.grade:'5';$('deleteGrade').hidden=!r;
 const sel=$('fWorkChoice');sel.replaceChildren(el('option','Выбрать работу'));sel.firstChild.value='';
 for(const w of [...works].sort((a,b)=>collator.compare(a.work,b.work))){const o=el('option',w.work);o.value=w.work;sel.append(o);}
 sel.value=r?.work||work||$('workFilter').value||'';$('formError').textContent='';$('dialog').showModal();$('fFio').focus();
}
function openWork(){$('workName').value='';$('workError').textContent='';$('workDialog').showModal();$('workName').focus();}
$('add').addEventListener('click',()=>open());$('addWork').addEventListener('click',openWork);
$('cancel').addEventListener('click',()=>$('dialog').close());$('cancelWork').addEventListener('click',()=>$('workDialog').close());
for(const id of ['search','workFilter','gradeFilter'])$(id).addEventListener(id==='search'?'input':'change',makeMatrix);
$('form').addEventListener('submit',async e=>{e.preventDefault();$('save').disabled=true;$('formError').textContent='';const row={fio:$('fFio').value,work:$('fWorkChoice').value,grade:$('fGrade').value,source:'manual'};try{if(!works.some(w=>w.work===row.work))throw Error('Выбери существующую работу'); const prior=editing||data.find(r=>norm(r.fio)===norm(row.fio)&&norm(r.work)===norm(row.work));if(prior)await api('/api/grades/'+prior.id,{method:'PUT',body:JSON.stringify(row)});else await api('/api/grades/batch',{method:'POST',body:JSON.stringify({entries:[row],existingWorksOnly:true})});$('dialog').close();await load();showStatus('Сохранено');}catch(e){$('formError').textContent=e.message;}finally{$('save').disabled=false;}});
$('deleteGrade').addEventListener('click',async()=>{if(!editing||!confirm('Удалить оценку за «'+editing.work+'»?'))return;try{await api('/api/grades/'+editing.id,{method:'DELETE'});$('dialog').close();await load();showStatus('Оценка удалена');}catch(e){$('formError').textContent=e.message;}});
$('workForm').addEventListener('submit',async e=>{e.preventDefault();$('saveWork').disabled=true;$('workError').textContent='';try{await api('/api/works',{method:'POST',body:JSON.stringify({work:$('workName').value})});$('workDialog').close();await load();showStatus('Работа добавлена');}catch(e){$('workError').textContent=e.message;}finally{$('saveWork').disabled=false;}});

$('manage').addEventListener('click',()=>{$('manageError').textContent='';$('newStudent').value='';for(const [id,items] of [['removeStudent',students],['removeWork',works.map(w=>w.work)]]){$(id).replaceChildren(el('option','Выбрать'));$(id).firstChild.value='';for(const name of items){const o=el('option',name);o.value=name;$(id).append(o);}}$('manageDialog').showModal();});
$('closeManage').addEventListener('click',()=>$('manageDialog').close());
async function manage(action,items){try{await api('/api/'+action,{method:'POST',body:JSON.stringify(items)});$('manageDialog').close();await load();}catch(e){$('manageError').textContent=e.message;}}
$('saveStudent').addEventListener('click',()=>manage('students/batch',{students:[$('newStudent').value]}));
$('deleteStudent').addEventListener('click',()=>{if($('removeStudent').value&&confirm('Удалить ученика?'))manage('students/delete',{students:[$('removeStudent').value]});});
$('deleteWork').addEventListener('click',()=>{if($('removeWork').value&&confirm('Удалить работу?'))manage('works/delete',{works:[$('removeWork').value]});});
$('logout').addEventListener('click',async()=>{try{await api('/api/logout',{method:'POST',body:'{}'});location.href='/login';}catch(e){showStatus(e.message,true);}});
(async()=>{try{csrf=(await api('/api/csrf')).csrf;await load();}catch{location.href='/login';}})();
