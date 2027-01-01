const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../placekeeper/web/templates/sync.html'), 'utf8').split('<script nonce="NONCE">')[1].split('</script>')[0];
const status = {connected:true,can_discover:true,running:false,running_job:null,phase:'Ready',services:{},
  books:[{key:'book',title:'Example',mode:'automatic',reading_status:'reading'}],
  last:{status:'complete',finished_at:'2026-01-01T00:00:00Z',books:[{title:'Example',status:'paused',message:'Paused.'}]},
  last_discovery:{discovery:{matches:[{title:'Example',status:'ready'}]}}};
const flush = () => new Promise(setImmediate);
function page(){
  const elements=new Map(),requests=[],timers=new Map(),events={};let next=0;
  class Element {
    constructor(){this.children=[];this.replacements=0;this.listeners={};this.classList={toggle(){}};}
    append(...children){this.children.push(...children);}
    replaceChildren(){this.children=[];this.replacements++;}
    insertRow(){const row=new Element();this.append(row);return row;}
    insertCell(){return this.insertRow();}
    setAttribute(){}
    blur(){document.activeElement=null;}
    addEventListener(name,callback){this.listeners[name]=callback;}
    contains(target){return target===this||this.children.some(child=>child.contains(target));}
  }
  const document={hidden:false,activeElement:null,createElement:()=>new Element(),
    getElementById(id){if(!elements.has(id))elements.set(id,new Element());return elements.get(id);},
    addEventListener(name,callback){events[name]=callback;}};
  const context=vm.createContext({document,Map,Date,Promise,JSON,
    fetch:()=>new Promise(resolve=>requests.push(resolve)),
    setTimeout(callback,delay){const id=++next;timers.set(id,{callback,delay});return id;},
    clearTimeout(id){timers.delete(id);}});
  vm.runInContext(source,context);
  return {context,document,elements,requests,timers,events,
    async respond(value){assert.equal(requests.length,1);requests.shift()({ok:true,json:async()=>value});await flush();}};
}
test('unchanged status preserves tables and focused book controls',async()=>{
  const p=page();await p.respond(status);
  const ids=['bookControls','results','discoveryMatches'];
  const counts=ids.map(id=>p.elements.get(id).replacements);
  p.context.render(JSON.parse(JSON.stringify(status)));
  assert.deepEqual(ids.map(id=>p.elements.get(id).replacements),counts);
  const books=p.elements.get('bookControls');p.document.activeElement=books.children[0];
  const updated={...status,books:[{...status.books[0],mode:'paused'}]};
  p.context.render(updated);assert.equal(books.replacements,counts[0]);
  p.document.activeElement=null;p.context.render(updated);assert.equal(books.replacements,counts[0]+1);
  assert.equal(p.elements.get('results').replacements,counts[1]);
});
test('polling slows while idle, stays fast during jobs, and pauses in hidden tabs',async()=>{
  const p=page();await p.respond(status);
  assert.equal([...p.timers.values()][0].delay,30000);
  p.context.refresh();await p.respond({...status,running:true});
  assert.equal([...p.timers.values()][0].delay,2500);
  p.document.hidden=true;p.events.visibilitychange();assert.equal(p.timers.size,0);
  await p.context.refresh();assert.equal(p.requests.length,0);
  p.document.hidden=false;p.events.visibilitychange();assert.equal(p.requests.length,1);
  await p.respond(status);assert.equal([...p.timers.values()][0].delay,30000);
});
test('overlapping refresh calls share the request and queue one fresh check',async()=>{
  const p=page();p.context.refresh();p.context.refresh();assert.equal(p.requests.length,1);
  await p.respond(status);
  const queued=[...p.timers.values()][0];assert.equal(queued.delay,0);
  queued.callback();assert.equal(p.requests.length,1);
  await p.respond(status);assert.equal([...p.timers.values()][0].delay,30000);
});

test('failed job request restores buttons even when status is unchanged',async()=>{
  const p=page();await p.respond(status);
  const click=p.elements.get('sync').listeners.click();
  assert.equal(p.elements.get('sync').disabled,true);
  p.requests.shift()({ok:false,json:async()=>({error:'Could not start'})});
  await flush();await p.respond(status);await click;
  assert.equal(p.elements.get('sync').disabled,false);
  assert.equal(p.elements.get('discover').disabled,false);
});

test('health incidents render without replacing unchanged book tables',async()=>{
  const p=page();await p.respond(status);
  const before=p.elements.get('bookControls').replacements;
  p.context.render({...status,health:{status:'needs_attention',issues:['Progress needs attention.'],jobs:{progress:{enabled:true,retry_at:100,retry_count:0}},alerts:[{message:'Test incident',opened_at:90,resolved_at:null}]}});
  assert.equal(p.elements.get('healthSummary').textContent,'Needs attention');
  assert.equal(p.elements.get('healthIssues').children[0].textContent,'Progress needs attention.');
  assert.equal(p.elements.get('bookControls').replacements,before);
});

test('remove and restore controls update the active and removed lists',async()=>{
  const p=page();await p.respond(status);
  const cell=p.elements.get('bookControls').children[0].children[1];
  const remove=cell.children[0].children[1];
  assert.equal(remove.textContent,'Remove');
  const action=remove.listeners.click();await p.respond({saved:true});
  const removed={...status,books:[],removed_books:status.books.map(book=>({...book,removed:true}))};
  await p.respond(removed);await action;
  assert.equal(p.elements.get('bookControls').children.length,0);
  assert.equal(p.elements.get('removedSection').hidden,false);
  const restore=p.elements.get('removedBooks').children[0].children[1];
  const restored=restore.listeners.click();await p.respond({saved:true});await p.respond(status);await restored;
  assert.equal(p.elements.get('bookControls').children.length,1);
  assert.equal(p.elements.get('removedSection').hidden,true);
});
test('discovery results are collapsible and render does not force them open',async()=>{
  const markup=fs.readFileSync(require('node:path').join(__dirname,'../placekeeper/web/templates/sync.html'),'utf8');
  assert.match(markup,/<details id="discoveryDetails" hidden>/);
  const p=page();await p.respond(status);
  const details=p.elements.get('discoveryDetails');details.open=true;
  p.context.render({...status,last_discovery:{discovery:{matches:[{title:'Another',status:'ready'}]}}});
  assert.equal(details.open,true);
  assert.equal(details.hidden,false);
});

test('all removed books show a restore action rather than a discovery prompt',async()=>{
  const p=page();await p.respond({...status,books:[],removed_books:status.books,last:{status:'complete',books:[]}});
  assert.match(p.elements.get('resultMessage').textContent,/Restore a removed book/);
});

test('runtime failure blocks sync prominently even when last sync succeeded',async()=>{
  const p=page();await p.respond(status);
  p.context.render({...status,runtime:{ready:false,message:'Python changed; repair required',repair_command:'bash upgrade.sh --repair-environment'}});
  assert.equal(p.elements.get('syncError').hidden,false);
  assert.match(p.elements.get('syncErrorMessage').textContent,/Python changed/);
  assert.equal(p.elements.get('runtimeRepair').hidden,false);
  assert.equal(p.elements.get('sync').disabled,true);
  assert.equal(p.elements.get('discover').disabled,true);
  assert.notEqual(p.elements.get('phase').textContent,'Ready when you are.');
  p.context.render({...status,runtime:{ready:true,message:null}});
  assert.equal(p.elements.get('syncError').hidden,true);
  assert.equal(p.elements.get('sync').disabled,false);
});
test('last failed progress job remains visible instead of showing ready',async()=>{
  const p=page();await p.respond({...status,last:{status:'error',message:'Worker could not start'}});
  assert.equal(p.elements.get('syncError').hidden,false);
  assert.equal(p.elements.get('syncErrorMessage').textContent,'Worker could not start');
  assert.equal(p.elements.get('phase').textContent,'Sync needs attention.');
});

test('discovery shows section coverage and unsupported saved positions',async()=>{
  const p=page();
  const match={title:'Sample',status:'ready',libby_sections:{matched:3,total:4,other_total:5,
    coverage:0.8721,method:'headings',current_mapped:false,unmatched:['Interlude'],other_unmatched:['Credits']}};
  await p.respond({...status,last_discovery:{discovery:{matches:[match]}}});
  const detail=p.elements.get('discoveryMatches').children[0].children.map(line=>line.textContent).join(' ');
  assert.match(detail,/3\/5 sections · 87.21% of EPUB text/);
  assert.match(detail,/saved Libby position is outside/);
  assert.match(detail,/Interlude/);
  assert.match(detail,/Credits/);
});
