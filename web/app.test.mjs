import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import assert from 'node:assert/strict';
import {artworkUrl,featuredFilms,bookingLink,cinemaSessions,consolidate,dateChoices,dayKey,filmWeek,guideStatus,matchesTitle,moviesOn,providerLinks,rollingDays,scoreFrom} from './app.mjs';
import {priorityWarnings,selectionFromURL,selectionURL,soonestSessions} from './app.mjs';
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
  const films=[null,7.9,8.2].map(n=>({title:String(n),scores:{imdb:n},sessions:[{at:'2026-06-09T08:30:00+02:00'}]}));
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
    ['IMDb',true],['FilmAffinity',false],['Letterboxd',false]
  ]);
  assert.deepEqual(providerLinks({
    imdb:{url:'https://imdb.com.foo.example/'},filmaffinity:{url:'http://www.filmaffinity.com/'},
    filmin:{url:'javascript:alert(1)'},letterboxd:{url:'https://letterboxd.com@foo.example/'}
  }),[]);
  assert.deepEqual(providerLinks(),[]);
});
test('one card across two cinemas; duplicate times are removed and IMDb determines the rank',()=>{
  const verd={cinema:'Verdi',at:'2026-12-10T18:00:00+01:00'}, balmes={cinema:'Mooby Balmes',at:'2026-12-11T19:00:00+01:00'};
  const films=consolidate([
    {title:'Ànimes',scores:{imdb:8.2,tmdb:7.2},sessions:[verd,verd]},
    {title:'Animes',scores:{imdb:8.2,letterboxd:7.6},sessions:[balmes]},
    {title:'Bosc',scores:{imdb:8},sessions:[verd]},
    {title:'Al mar',sessions:[balmes]},
    {title:'Només TMDb',scores:{tmdb:9.9},sessions:[balmes]},
  ]);
  const ranked=moviesOn(films,'','',new Date('2026-12-10T10:00:00+01:00'),'',new Set(['2026-12-10','2026-12-11']));
  assert.deepEqual(ranked.map(f=>f.title),['Ànimes','Bosc','Al mar','Només TMDb']);
  const movie=ranked[0];
  assert.equal(movie.score,8.2);
  assert.deepEqual(cinemaSessions(movie.sessions).map(([v,d])=>[v,...d.keys()]),[['Verdi','2026-12-10'],['Mooby Balmes','2026-12-11']]);
  assert.equal(movie.sessions.length,2);
});
test('localized aliases join by IMDb ID but known remakes are distinct',()=>{
  const link=id=>({imdb:{url:'https://www.imdb.com/title/'+id+'/',exact:true}});
  const grouped=consolidate([{title:'Al bosc',year:1997,links:link('tt0000001')},{title:'Into the Woods',year:1997,links:link('tt0000001')},{title:'Al bosc',year:2026,links:link('tt0000002')},{title:'Al bosc'}]);
  assert.equal(grouped.length,3);
  assert.equal(matchesTitle(grouped[0],'into woods'),true);
  assert.equal(matchesTitle(grouped[1],'into woods'),false);
});
test('search tolerates accents, order, partial words and adjacent transposition',()=>{
  const film={title:'La pel·lícula d’en Martí',aliases:['Le Père Noël']};
  for(const q of ['marti pel lic','marti','per noel','nole pere','MARTÍ']) assert.equal(matchesTitle(film,q),true,q);
  assert.equal(matchesTitle(film,'una altra pel·lícula'),false);
});
test('clicking the Sunday result can open every upcoming session across days and venues',()=>{
  const keys=new Set(['2026-12-09','2026-12-10','2026-12-11','2026-12-12','2026-12-13','2026-12-14','2026-12-15']);
  const now=new Date('2026-12-09T15:00:00+01:00');
  const movie={title:'Dune: Part Two',sessions:[
    {cinema:'Mooby Balmes',at:'2026-12-09T10:00:00+01:00'},
    {cinema:'Verdi',at:'2026-12-10T18:00:00+01:00'},
    {cinema:'Mooby Balmes',at:'2026-12-13T21:00:00+01:00'},
    {cinema:'Phenomena',at:'2026-12-15T20:00:00+01:00'},
    {cinema:'Verdi',at:'2026-12-16T18:00:00+01:00'},
  ]};
  assert.equal(moviesOn([movie],'2026-12-13','Mooby Balmes',now,'dune',keys)[0].sessions.length,1);
  assert.deepEqual(cinemaSessions(filmWeek(movie,keys,now)).map(([venue,dates])=>[venue,...dates.keys()]),[
    ['Verdi','2026-12-10'],['Mooby Balmes','2026-12-13'],['Phenomena','2026-12-15']
  ]);
});

test('IMDb is the only displayed/ranked score, never TMDb',()=>{
  assert.equal(scoreFrom({scores:{imdb:9,tmdb:5,filmin:10}}),9);
  assert.equal(scoreFrom({scores:{tmdb:7.8}}),null);
  assert.equal(scoreFrom({scores:{imdb:8.1}}),8.1);
  assert.equal(scoreFrom({score:9,scores:{filmin:9}}),null);
});

test('today appears first and the whole-week option is the last tab',()=>{
  const choices=dateChoices(new Date('2026-12-09T23:15:00Z'));
  assert.equal(choices.length,8);
  assert.equal(choices[0].key,'2026-12-10');
  assert.equal(choices[0].today,true);
  assert.equal(choices[6].key,'2026-12-16');
  assert.equal(choices[7].key,'');
});

test('fresh, stale, offline and backup feed status are distinguishable',()=>{
  const asOf=new Date('2026-12-09T08:00:00+01:00');
  const current=guideStatus({asOf,today:'2026-12-09',source:'github'});
  assert.equal(current.warning,false);
  assert.match(current.message,/Cartellera automàtica/);
  const old=guideStatus({asOf,today:'2026-12-10',source:'backup',cached:true,missingCore:['Verdi']});
  assert.equal(old.warning,true);
  for(const copy of [/desada al dispositiu/,/còpia de reserva/,/actualitzat avui/,/Sense horaris verificats: Verdi/]) assert.match(old.message,copy);
});

test('artwork URLs accept only a canonical path to fixed TMDb image sizes',()=>{
  assert.equal(artworkUrl('/abcd_12.jpg'),'https://image.tmdb.org/t/p/w342/abcd_12.jpg');
  assert.equal(artworkUrl('/abc.jpg','backdrop'),'https://image.tmdb.org/t/p/w1280/abc.jpg');
  for(const path of ['//host/a.jpg','https://image.tmdb.org/x.jpg','/../a.jpg','/abc.jpg?x=y','/abc.svg','/a/b.jpg',null]) {
    assert.equal(artworkUrl(path),null);
  }
  assert.equal(artworkUrl('/abc.jpg','other'),null);
});
test('featured films preserve IMDb ordering among current shows, fill with future titles and cap at four',()=>{
  const now=new Date('2026-12-09T15:00:00+01:00');
  const times=['2026-12-09T19:00:00+01:00','2026-12-10T19:00:00+01:00'];
  const films=Array.from({length:6},(_,i)=>({title:'Film '+i,lookup:i,scores:{imdb:i},sessions:[{at:times[i<2?0:1]}]}));
  const picks=featuredFilms(films,'2026-12-09',now,new Set(['2026-12-09','2026-12-10']));
  assert.deepEqual(picks.map(x=>x.lookup),[1,0,5,4]);
});
test('grouped cinema listings retain validated artwork from a matching record',()=>{
  const [film]=consolidate([{title:'Cinema'},{title:'Cinema',poster_path:'/poster.jpg',backdrop_path:'/backdrop.jpg'}]);
  assert.equal(film.poster_path,'/poster.jpg');
  assert.equal(film.backdrop_path,'/backdrop.jpg');
});

const now = new Date('2026-12-19T10:00:00+01:00');
const days = rollingDays(now).map(dayKey);
const show = (day,hour,cinema = 'Verdi') => ({cinema,at:`2026-12-${day}T${hour}:00+01:00`});
const films = [
  {title:'Òrbita',scores:{imdb:9},sessions:[show(19,'09:00'),show(19,'15:00'),show(19,'20:00'),show(20,'13:00','Mooby Balmes')]},
  {title:'L’òrbita final',scores:{imdb:6},sessions:[show(19,'14:00'),show(19,'16:00','Mooby Balmes'),show(25,'20:00'),show(26,'18:00')]},
  {title:'Sol',sessions:[show(19,'18:00')]},
];

test('starting soon interleaves individual upcoming sessions after the cinema filter',() => {
  const ranked = moviesOn(films,days[0],'Verdi',now);
  assert.deepEqual(ranked.map(film => film.title),['Òrbita','L’òrbita final','Sol']);
  assert.deepEqual(soonestSessions(ranked).map(film => [film.title,film.sessions[0].at.slice(11,16)]),[
    ['L’òrbita final','14:00'],['Òrbita','15:00'],['Sol','18:00'],['Òrbita','20:00']
  ]);
});

test('deep links round-trip all filters and retain other parameters and the anchor',() => {
  const url = 'https://example.test/guide/?dia=2026-12-20&cinema=mooby+balmes&q=Òrbita&ordre=aviat&from=telegram#guide';
  const selection = selectionFromURL(url,days,['Verdi','Mooby Balmes']);
  assert.deepEqual(selection,{day:days[1],week:false,cinema:'Mooby Balmes',query:'Òrbita',order:'aviat'});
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
