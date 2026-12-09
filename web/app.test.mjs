import {test} from 'node:test';
import assert from 'node:assert/strict';
import {bookingLink,dayKey,moviesOn,providerLinks,rollingDays} from './app.mjs';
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
