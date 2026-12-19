import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {
  bookingLink,dayKey,moviesOn,priorityWarnings,providerLinks,rollingDays,searchWeek,
  selectionFromURL,selectionURL,soonestSessions
} from './app.mjs';
test('rolling Barcelona dates start today even midweek and cross month and DST boundaries',()=>{
  const now=new Date('2026-03-27T23:30:00Z');
  assert.deepEqual(rollingDays(now).map(dayKey),[
    '2026-03-28','2026-03-29','2026-03-30','2026-03-31','2026-04-01','2026-04-02','2026-04-03'
  ]);
});
test('sessions are dated locally, hide elapsed shows, and support priority cinema choices',()=>{
  const now=new Date('2026-06-07T21:15:00Z');
  const film={title:'Ombres',score:8,sessions:[
    {cinema:'Mooby Balmes',at:'2026-06-07T22:30:00Z'},
    {cinema:'Verdi',at:'2026-06-07T22:10:00Z'},
    {cinema:'Verdi',at:'2026-06-07T21:00:00Z'},
    {cinema:'Verdi',at:'invalid'},
  ]};
  assert.deepEqual(moviesOn([film],'2026-06-07','',now),[]);
  assert.equal(moviesOn([film],'2026-06-07','',null)[0].sessions.length,1);
  assert.deepEqual(moviesOn([film],'2026-06-08','',now)[0].sessions.map(x=>x.cinema),['Verdi','Mooby Balmes']);
  assert.deepEqual(moviesOn([film],'2026-06-08','Mooby Balmes',now)[0].sessions.map(x=>x.cinema),['Mooby Balmes']);
});
test('ratings sort numerically with unknowns last and unsafe links stay hidden',()=>{
  const films=[null,7.9,8.2].map(n=>({title:String(n),score:n,sessions:[{at:'2026-06-09T08:30:00+02:00'}]}));
  assert.deepEqual(moviesOn(films,'2026-06-09','',new Date('2026-06-09T06:00:00Z')).map(x=>x.score),[8.2,7.9,null]);
  for (const bad of [null,'javascript:alert(1)','data:text/html,test','http://name:password@foo.test','//foo.test'])
    assert.equal(bookingLink(bad),null);
  assert.equal(bookingLink('https://foo.test/tickets'),'https://foo.test/tickets');
});

test('provider links use recognized HTTPS domains and distinguish searches from exact records',()=>{
  const results=providerLinks({
    imdb:{url:'https://www.imdb.com/title/tt0068646/',label:'Untrusted display label',exact:true},
    filmaffinity:{url:'https://www.filmaffinity.com/es/search.php?stext=Test',exact:false},
    filmin:{url:'https://www.filmin.es/search/test',exact:false},
    letterboxd:{url:'https://letterboxd.com/search/films/test/',exact:false},
  });
  assert.deepEqual(results.map(({name,exact})=>[name,exact]),[
    ['IMDb',true],['FilmAffinity',false],['Filmin',false],['Letterboxd',false]
  ]);
  assert.deepEqual(providerLinks({
    imdb:{url:'https://imdb.com.foo.example/'},filmaffinity:{url:'http://www.filmaffinity.com/'},
    filmin:{url:'javascript:alert(1)'},letterboxd:{url:'https://letterboxd.com@foo.example/'}
  }),[]);
  assert.deepEqual(providerLinks(),[]);
});

const now = new Date('2026-12-19T10:00:00+01:00');
const days = rollingDays(now).map(dayKey);
const show = (day,hour,cinema = 'Verdi') => ({cinema,at:`2026-12-${day}T${hour}:00+01:00`});
const films = [
  {title:'Òrbita',score:9,sessions:[show(19,'10:00'),show(19,'15:00'),show(19,'20:00'),show(20,'13:00','Mooby Balmes')]},
  {title:'L’òrbita final',score:6,sessions:[show(19,'14:00'),show(19,'16:00','Mooby Balmes'),show(25,'20:00'),show(26,'18:00')]},
  {title:'Sol',sessions:[show(19,'18:00')]},
];

test('starting soon interleaves individual upcoming sessions after the cinema filter',() => {
  const ranked = moviesOn(films,days[0],'Verdi',now);
  assert.deepEqual(ranked.map(film => film.title),['Òrbita','L’òrbita final','Sol']);
  assert.deepEqual(soonestSessions(ranked).map(film => [film.title,film.sessions[0].at.slice(11,16)]),[
    ['L’òrbita final','14:00'],['Òrbita','15:00'],['Sol','18:00'],['Òrbita','20:00']
  ]);
});

test('title search ignores accents and case and groups future sessions by Barcelona date and cinema',() => {
  const results = searchWeek(films,'  ORBITA ',days,'',now);
  assert.deepEqual(results.map(group => [group.day,group.cinemas.map(venue => [
    venue.name,venue.films.map(film => [film.title,film.sessions.length])
  ])]),[
    [days[0],[['Verdi',[['Òrbita',2],['L’òrbita final',1]]],['Mooby Balmes',[['L’òrbita final',1]]]]],
    [days[1],[['Mooby Balmes',[['Òrbita',1]]]]],
    [days[6],[['Verdi',[['L’òrbita final',1]]]]],
  ]);
  assert.deepEqual(searchWeek(films,'orbita',days,'Mooby Balmes',now).map(group => group.day),days.slice(0,2));
});

test('deep links round-trip all filters and retain other parameters and the anchor',() => {
  const url = 'https://example.test/guide/?dia=2026-12-20&cinema=mooby+balmes&q=Òrbita&ordre=aviat&from=telegram#guide';
  const selection = selectionFromURL(url,days,['Verdi','Mooby Balmes']);
  assert.deepEqual(selection,{day:days[1],cinema:'Mooby Balmes',query:'Òrbita',order:'aviat'});
  const next = selectionURL(url,{...selection,cinema:'Verdi',query:''});
  assert.equal(next.href,'https://example.test/guide/?dia=2026-12-20&cinema=Verdi&ordre=aviat&from=telegram#guide');
  assert.equal(selectionFromURL('https://example.test/?dia=2026-11-30',days,[]).day,'');
});

test('unverified priority cinemas are reported even when their saved sessions are still listed',() => {
  assert.deepEqual(priorityWarnings({'Cines Verdi':6,'Mooby Balmes':3},{'Cines Verdi':'Sense resposta'}),['Verdi']);
  assert.deepEqual(priorityWarnings({'Mooby Balmes':0},{}),['Verdi','Mooby Balmes']);
  assert.deepEqual(priorityWarnings({Verdi:6,'Mooby Balmes':3},{}),[]);
});

const guide = {as_of:now.toISOString(),before:'2026-12-26T00:00:00+01:00',films};
const validator = readFileSync(new URL('./guide.js',import.meta.url),'utf8');
const workerCode = readFileSync(new URL('./sw.js',import.meta.url),'utf8');

function workerHarness(fetch) {
  const scope = 'https://example.test/site/';
  const listeners = new Map(), entries = new Map(), installations = [];
  const cache = {
    addAll:requests => {installations.push(...requests);},
    match:async key => entries.get(key)?.clone(),
    put:async (key,response) => entries.set(key,response.clone()),
  };
  const globals = {
    self:{registration:{scope},addEventListener:(type,fn) => listeners.set(type,fn),skipWaiting() {}},
    caches:{open:async () => cache},
    fetch,Headers,Response,Request,URL,AbortController,setTimeout,clearTimeout,
  };
  globals.importScripts = () => runInNewContext(validator,globals);
  runInNewContext(workerCode,globals);
  return {
    entries,installations,scope,
    install:() => new Promise(resolve => listeners.get('install')({waitUntil:promise => resolve(promise)})),
    get:url => new Promise(resolve => listeners.get('fetch')({
      request:new Request(scope+url),respondWith:promise => resolve(promise)
    })),
  };
}

test('the worker fetches fresh shell assets during install', async () => {
  const worker = workerHarness(() => {throw Error('Network disabled');});
  await worker.install();
  assert.ok(worker.installations.every(request => request.cache === 'reload'));
  assert.ok(worker.installations.some(request => request.url === worker.scope+'guide.js'));
});

test('the worker retains a valid offline guide and distinguishes invalid data from a network failure', async () => {
  let payload = guide, online = true;
  const worker = workerHarness(async () => {
    if (!online) throw Error('Offline');
    return Response.json(payload);
  });
  const guideURL = worker.scope+'guide.json';
  assert.deepEqual(await (await worker.get('guide.json')).json(),guide);
  payload = {...guide,films:[{title:'Trencada',sessions:[show(32,'15:00')]}]};
  let response = await worker.get('guide.json');
  assert.equal(response.headers.get('X-Butaca-Cached'),'1');
  assert.equal(response.headers.get('X-Butaca-Error'),'invalid');
  assert.deepEqual(await response.json(),guide);
  assert.deepEqual(await worker.entries.get(guideURL).clone().json(),guide);
  online = false;
  response = await worker.get('guide.json');
  assert.equal(response.headers.get('X-Butaca-Error'),'network');
  assert.deepEqual(await response.json(),guide);
  worker.entries.set(guideURL,Response.json(payload)); // An invalid copy from an earlier worker.
  assert.equal((await worker.get('guide.json')).status,503);
  online = true;
  response = await worker.get('guide.json');
  assert.equal(response.status,502);
  assert.equal(response.headers.get('X-Butaca-Error'),'invalid');
});

test('the guide schema accepts empty guides and optional session details',() => {
  const {valid} = globalThis.ButacaGuide;
  assert.ok(valid({...guide,films:[]}));
  assert.ok(valid({...guide,films:[{title:'Prova',sessions:[{
    ...show(20,'17:00'),language:'VOSE',ticket_url:'https://example.test/entrades',room:null
  }]}]}));
  for (const film of [
    null, {title:'',sessions:[]}, {title:'Prova',sessions:null},
    {title:'Prova',sessions:[{at:show(20,'17:00').at}]},
    {title:'Prova',sessions:[{cinema:'Verdi',at:'2026-02-30T10:00:00+01:00'}]},
  ]) assert.equal(valid({...guide,films:[film]}),false);
});
