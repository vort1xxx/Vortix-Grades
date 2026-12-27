'use strict';
const $=id=>document.getElementById(id);
let data=[],works=[],students=[];
function el(tag,txt,cls){const node=document.createElement(tag);if(txt!==undefined)node.textContent=txt;if(cls)node.className=cls;return node;}
function status(txt,err=false){$('status').textContent=txt;$('status').classList.toggle('error',err);}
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
 const columns=catalog,rows=all;
 $('head').replaceChildren();const h=el('th','ФИО','fio');h.scope='col';$('head').append(h);
 for(const w of columns){const th=el('th',w.work);th.scope='col';$('head').append(th);}
 $('rows').replaceChildren();$('table').hidden=!columns.length&&!rows.length;$('empty').hidden=!!rows.length;
 $('emptyTitle').textContent='Пока оценок нет';
 $('emptyText').textContent=catalog.length?'Работы добавлены. Оценки пока не внесены.':'Работы и оценки появятся после заполнения журнала.';
 for(const p of rows){
  const tr=el('tr');const name=el('th',p.fio||'ФИО не указано','fio');name.scope='row';tr.append(name);
  for(const w of columns){const r=p.cells.get(norm(w.work));const c=el('td',undefined,'cell');c.append(el('span',numericGrade(r?.grade)?r.grade:'—',numericGrade(r?.grade)?'badge':'blank')); tr.append(c);}
  $('rows').append(tr);
 }
}
async function load(){status('Загрузка…');try{const r=await fetch('/api/grades',{cache:'no-store'});if(!r.ok)throw Error('Не удалось загрузить оценки');const result=await r.json();data=result.entries;students=result.students||[];works=result.works||[...new Set(data.map(x=>x.work))].map(work=>({work}));makeMatrix();status('');}catch(e){status(e.message,true);}}
load();